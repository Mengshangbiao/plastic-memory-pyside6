"""Qt background workers for writing, directing, and image generation."""

from pathlib import Path

from PySide6.QtGui import QImage

from plastic_memory.ai import client as ai_client
from plastic_memory.ai.client import (
    NODES_SYSTEM,
    OUTLINE_REVISION_SYSTEM,
    OUTLINE_SYSTEM,
    painter_prompt,
    parse_ai_nodes,
    parse_director_plan,
)
from plastic_memory.ai.config import PAINTER_PRESETS
from plastic_memory.qt import QObject, QThread, Signal, Slot
from plastic_memory.services.matting import MATTING_CATS, matte_image_file


class DirectorWorker(QObject):
    """后台导演任务：DeepSeek JSON 模式 → 解析 → 交给对话框校验/编译。"""

    ok = Signal(dict, str)
    fail = Signal(str)
    thought = Signal(str)

    _alive = []

    def __init__(self, settings, text, system_prompt):
        super().__init__()
        self._settings = settings
        self._text = text
        self._system = system_prompt

    @Slot()
    def run(self):
        try:
            content, reasoning = ai_client.ai_chat(
                self._settings, self._text, self._system,
                role="director", json_mode=True, max_tokens=8192,
                temperature=0.7)
            if reasoning:
                self.thought.emit(reasoning)
            plan, errs = parse_director_plan(content)
            if plan is None:
                self.fail.emit("；".join(errs) or "导演没有返回可用方案")
                return
            self.ok.emit(plan, reasoning)
        except Exception as exc:
            self.fail.emit(str(exc))
        finally:
            try:
                DirectorWorker._alive.remove(self)
            except ValueError:
                pass


def _safe_asset_stem(text, fallback="AI素材"):
    s = "".join(ch for ch in str(text or "") if ch not in '\\/:*?"<>|').strip(" .")
    return s[:40] or fallback


def unique_asset_path(assets, cat, stem, index=0):
    """给生成图找一个不撞名的落点：名字.png / 名字 (2).png …"""
    dirp = assets.dir(cat)
    dirp.mkdir(parents=True, exist_ok=True)
    base = _safe_asset_stem(stem)
    if index:
        base = f"{base}_{index + 1}"
    path = assets.path(cat, f"{base}.png")
    n = 2
    while path.exists():
        path = assets.path(cat, f"{base} ({n}).png")
        n += 1
    return path


def paint_assets(settings, assets, category, stem, brief, style, size, n,
                 seed, transparent, progress, references=()):
    """Generate and save images for both the painter and director queues."""
    prompt = painter_prompt(category, brief, style)
    progress("正在提交画师任务……")
    options = {"references": references} if references else {}
    blobs = ai_client.generate_images(settings, prompt, size=size, n=n, seed=seed,
                                      **options)
    progress(f"收到 {len(blobs)} 张，正在入库……")
    paths, notes = [], []
    cat = PAINTER_PRESETS[category]["cat"]
    for index, blob in enumerate(blobs):
        image = QImage.fromData(blob)
        if image.isNull():
            notes.append(f"第 {index + 1} 张不是可读取的图片。")
            continue
        try:
            path = unique_asset_path(assets, cat, stem, index)
            temp = path.with_suffix(".tmp")
            try:
                if not image.save(str(temp), "PNG"):
                    raise OSError("无法保存 PNG")
                if transparent and cat in MATTING_CATS:
                    # Keep the valid PNG intact if optional matting fails.
                    matte = temp.with_suffix(".matting.png")
                    try:
                        matte.write_bytes(temp.read_bytes())
                        matte_image_file(matte, "isnet-anime")
                        matte.replace(temp)
                    except Exception as exc:
                        notes.append(f"{path.name} 没抠图（{exc}）")
                    finally:
                        matte.unlink(missing_ok=True)
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
        except OSError as exc:
            notes.append(f"第 {index + 1} 张入库失败：{exc}")
            continue
        paths.append(str(path))
    return paths, notes


class PainterWorker(QObject):
    """后台画师：千问出图 → 落盘 →（立绘/道具）rembg 抠图。"""

    progress = Signal(str)
    done = Signal(list, list)          # 入库路径, 提示（抠图失败等）
    failed = Signal(str)
    _alive = []

    def __init__(self, settings, assets, category, stem, brief,
                 style, size, n, seed, transparent, references=()):
        super().__init__()
        self._settings = settings
        self._assets = assets
        self._category = category
        self._stem = stem
        self._brief = brief
        self._style = style
        self._size = size
        self._n = n
        self._seed = seed
        self._transparent = transparent
        self._references = tuple(references)

    @Slot()
    def run(self):
        try:
            paths, notes = paint_assets(
                self._settings, self._assets, self._category, self._stem,
                self._brief, self._style, self._size, self._n, self._seed,
                self._transparent, self.progress.emit, self._references)
            self.done.emit(paths, notes)
        except Exception as exc:
            self.failed.emit(str(exc))
        finally:
            try:
                PainterWorker._alive.remove(self)
            except ValueError:
                pass


class DirectorPaintWorker(QObject):
    """Process each selected need independently, keeping partial success."""

    progress = Signal(str)
    result = Signal(str, str, str)  # need id, resulting filename, notes or error
    done = Signal()

    def __init__(self, settings, assets, jobs):
        super().__init__()
        self.settings = settings
        self.assets = assets
        self.jobs = jobs

    @Slot()
    def run(self):
        try:
            for index, job in enumerate(self.jobs, 1):
                prefix = f"{index}/{len(self.jobs)} · {job['name']}："
                preset = PAINTER_PRESETS[job["kind"]]
                try:
                    paths, notes = paint_assets(
                        self.settings, self.assets, job["kind"], job["name"], job["brief"],
                        "日系赛璐璐", preset["size"], 1, None, preset["transparent"],
                        lambda message: self.progress.emit(prefix + message))
                    filename = Path(paths[0]).name if paths else ""
                    note = "；".join(notes) or ("" if filename else "画师没有返回可用图片。")
                except Exception as exc:
                    filename, note = "", str(exc)
                self.result.emit(job["id"], filename, note)
        finally:
            self.done.emit()


class AiStoryWorker(QObject):
    """后台 AI 任务线程体（与抠图线程同款三件套防崩溃）。

    task="outline"/"revise"：初稿或修改上下文 → 故事线 Markdown；
    task="nodes"：故事线 Markdown → 节点 JSON（已 parse_ai_nodes 校验）。
    """

    outlined = Signal(str)                 # Markdown 全文
    noded = Signal(dict, list)             # (plan, 校验提示)
    failed = Signal(str)                   # 人话错误
    thought = Signal(str)                  # AI 思考过程（reasoning_content）

    _active = []
    _alive = []

    @classmethod
    def wait_all(cls, ms=4000):
        for t in list(cls._active):
            if t.isRunning():
                t.wait(ms)

    def __init__(self, task, settings, payload):
        super().__init__()
        self._task = task
        self._settings = settings
        self._payload = payload            # outline=自由文本 / nodes=MD 全文

    @Slot()
    def run(self):
        try:
            self._run()
        finally:
            try:
                AiStoryWorker._alive.remove(self)
            except ValueError:
                pass

    def _run(self):
        try:
            if self._task in ("outline", "revise"):
                system = OUTLINE_REVISION_SYSTEM if self._task == "revise" else OUTLINE_SYSTEM
                md, reasoning = ai_client.ai_chat(self._settings, self._payload, system)
                self.thought.emit(reasoning or "")
                if isinstance(md, str) and md.strip():
                    self.outlined.emit(md.strip())
                else:
                    self.failed.emit("AI 返回为空，请重试。")
            else:
                raw, reasoning = ai_client.ai_chat(self._settings, self._payload, NODES_SYSTEM)
                self.thought.emit(reasoning or "")
                plan, errs = parse_ai_nodes(raw)
                if plan is None:
                    self.failed.emit("AI 返回没能解析成节点：\n· " + "\n· ".join(errs[:4]))
                else:
                    self.noded.emit(plan, errs)
        except RuntimeError as e:
            self.failed.emit(str(e))
        except Exception:
            self.failed.emit("AI 调用出现未知错误，请重试。")


def _start_ai_worker(dialog, task, payload):
    """在对话框上启动后台 AI 任务（持引用防回收，完成自清）。"""
    thread = QThread()
    worker = AiStoryWorker(task, dialog.shell.settings, payload)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.outlined.connect(dialog._ai_done)
    worker.noded.connect(dialog._ai_nodes)
    worker.failed.connect(dialog._ai_fail)
    if hasattr(dialog, "_ai_thought"):
        worker.thought.connect(dialog._ai_thought)
    worker.outlined.connect(thread.quit)
    worker.noded.connect(thread.quit)
    worker.failed.connect(thread.quit)
    worker.outlined.connect(worker.deleteLater)
    worker.noded.connect(worker.deleteLater)
    worker.failed.connect(worker.deleteLater)
    thread.finished.connect(thread.deleteLater)
    AiStoryWorker._alive.append(worker)
    AiStoryWorker._active.append(thread)

    def _drop(*_a, t=thread):
        if t in AiStoryWorker._active:
            AiStoryWorker._active.remove(t)

    thread.finished.connect(_drop)
    thread.start()
