"""Qt background workers for writing, directing, and image generation."""

from pathlib import Path
import json
from typing import ClassVar, List

from PySide6.QtGui import QImage

from plastic_memory.ai import client as ai_client
from plastic_memory.ai.client import (
    BEATS_EXPAND_SYSTEM,
    BEATS_REVISION_SYSTEM,
    BEATS_SYSTEM,
    NODES_SYSTEM,
    OUTLINE_REVISION_SYSTEM,
    OUTLINE_SYSTEM,
    painter_prompt,
    parse_ai_nodes,
    parse_director_plan,
)
from plastic_memory.ai.config import PAINTER_PRESETS
from plastic_memory.diagnostics import _trace
from plastic_memory.qt import QObject, QThread, Signal, Slot
from plastic_memory.services.matting import MATTING_CATS, matte_image_file


class BaseWorker(QObject):
    """统一 Worker 生命周期管理基类。

    自动处理注册/注销逻辑，防止 Python 侧 GC 回收导致的崩溃。
    子类只需在 run() 方法中实现业务逻辑。
    """
    _alive: ClassVar[List['BaseWorker']] = []

    def __init__(self):
        super().__init__()
        self.__class__._alive.append(self)
        self._registered = True

    def _unregister(self):
        """安全地从注册表移除"""
        if self._registered:
            try:
                self.__class__._alive.remove(self)
                self._registered = False
            except (ValueError, AttributeError) as e:
                _trace(f"Worker 注销异常: {self.__class__.__name__}, {e}")

    @classmethod
    def active_count(cls) -> int:
        """返回活跃 Worker 数量，便于调试"""
        return len(cls._alive)

    def run(self):
        """子类需覆盖此方法实现具体逻辑。

        注意：这里**不要**加 @Slot()。基类一旦把 run 声明成槽，
        子类覆盖后 PySide 仍按基类槽位投递信号，run 会跑回主线程。
        """
        raise NotImplementedError("子类必须实现 run() 方法")


class DirectorWorker(BaseWorker):
    """后台导演任务：DeepSeek JSON 模式 → 解析 → 交给对话框校验/编译。"""

    ok = Signal(dict, str)
    fail = Signal(str)
    thought = Signal(str)

    def __init__(self, settings, text, system_prompt, catalog=None):
        super().__init__()
        self._settings = settings
        self._text = text
        self._system = system_prompt
        self._catalog = catalog

    @Slot()
    def run(self):
        try:
            from plastic_memory.ai.director import validate_director_plan
            from plastic_memory.ai.director_topology import parse_story_source
            source = parse_story_source(self._text)
            request = self._text
            if source:
                request += "\n\n【原文事件索引，source_id 与选项必须保留】\n" + json.dumps(source, ensure_ascii=False)
            original_request = request
            for attempt in range(2):
                content, reasoning = ai_client.ai_chat(
                    self._settings, request, self._system,
                    role="director", json_mode=True, max_tokens=16384,
                    temperature=0.7 if attempt == 0 else 0.2)
                if reasoning:
                    self.thought.emit(reasoning)
                plan, errs = parse_director_plan(content)
                if plan is not None:
                    _, errs, _, _ = validate_director_plan(plan, self._catalog or {}, self._text)
                if not errs and plan is not None:
                    self.ok.emit(plan, reasoning)
                    return
                if attempt == 0:
                    self.thought.emit("结构校验未通过，正在自动修正一次：\n" + "\n".join(errs))
                    request = (original_request + "\n\n【上次方案】\n" + content
                               + "\n\n【必须修复的问题】\n" + "\n".join(errs)
                               + "\n请返回完整修正后的 JSON，保留原文选项、合流和结局，不得删分支绕过校验。")
            self.fail.emit("自动修正后仍不能插入：\n" + "\n".join(errs))
        except RuntimeError as exc:
            # 预期的业务错误（配置错误、网络错误等）
            self.fail.emit(str(exc))
        except Exception as exc:
            # 意外错误，记录日志
            _trace(f"DirectorWorker 未预期的错误: {exc!r}")
            self.fail.emit(f"导演任务失败: {exc}")
        finally:
            self._unregister()


def _safe_asset_stem(text, fallback="AI素材"):
    """清理用户输入，生成安全的文件名。

    防止路径遍历、特殊字符、保留名等安全问题。
    """
    s = str(text or "").strip()

    # 移除路径分隔符和文件名特殊字符
    invalid_chars = set('\\/:*?"<>|')
    s = "".join(ch for ch in s if ch not in invalid_chars)

    # 移除控制字符
    s = "".join(ch for ch in s if ord(ch) >= 32)

    # 防止点开头/结尾（隐藏文件/目录遍历）
    s = s.strip(". ")

    # 长度限制（文件名 + 扩展名不超过 255 字节）
    s = s[:240]

    # 验证不是 Windows 保留名
    _RESERVED = {"CON", "PRN", "AUX", "NUL", "COM1", "COM2", "COM3", "COM4",
                 "COM5", "COM6", "COM7", "COM8", "COM9", "LPT1", "LPT2",
                 "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9"}
    if s.upper() in _RESERVED or s.upper().split('.')[0] in _RESERVED:
        s = f"_{s}"

    return s or fallback


def unique_asset_path(assets, cat, stem, index=0, replace=False):
    """给生成图找一个不撞名的落点：名字.png / 名字 (2).png …

    replace=True 时同名直接覆盖——差分集重试同一表情要的正是覆盖，
    否则会留下「角色_笑 (2).png」这种破坏 角色_表情 约定的名字。
    """
    dirp = assets.dir(cat)
    dirp.mkdir(parents=True, exist_ok=True)
    base = _safe_asset_stem(stem)
    if index:
        base = f"{base}_{index + 1}"
    path = assets.path(cat, f"{base}.png")
    if replace:
        return path
    n = 2
    while path.exists():
        path = assets.path(cat, f"{base} ({n}).png")
        n += 1
    return path


def paint_assets(settings, assets, category, stem, brief, style, size, n,
                 seed, transparent, progress, references=(), prompt=None,
                 negative="", replace=False):
    """Generate and save images for both the painter and director queues.

    prompt 给定时整段替换自动拼的提示词（差分集只描述表情，不重复外观）；
    replace=True 时同覆盖同名素材而不是加序号。
    """
    prompt = prompt or painter_prompt(category, brief, style)
    progress("正在提交画师任务……")
    options = {"references": references} if references else {}
    if negative:
        options["negative"] = negative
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
            path = unique_asset_path(assets, cat, stem, index, replace=replace)
            temp = path.with_suffix(".tmp")
            try:
                if not image.save(str(temp), "PNG"):
                    raise OSError("无法保存 PNG")
                if transparent and cat in MATTING_CATS:
                    # Keep the valid PNG intact if optional matting fails.
                    matte = temp.with_suffix(".matting.png")
                    try:
                        # 首次抠图要把 onnxruntime 和模型拉起来，几十秒没动静不是死了
                        progress(f"{path.name} 正在抠图（首次较慢）……")
                        matte.write_bytes(temp.read_bytes())
                        matte_image_file(matte, "isnet-anime")
                        matte.replace(temp)
                    except (OSError, IOError) as exc:
                        notes.append(f"{path.name} 抠图 I/O 失败（{exc}）")
                        _trace(f"matte I/O error for {path.name}: {exc!r}")
                    except Exception as exc:
                        notes.append(f"{path.name} 抠图失败（{exc}）")
                        _trace(f"matte failed for {path.name}: {exc!r}")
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


class PainterWorker(BaseWorker):
    """后台画师：千问出图 → 落盘 →（立绘/道具）rembg 抠图。"""

    progress = Signal(str)
    done = Signal(list, list)          # 入库路径, 提示（抠图失败等）
    failed = Signal(str)

    def __init__(self, settings, assets, category, stem, brief,
                 style, size, n, seed, transparent, references=(), prompt=None):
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
        self._prompt = prompt

    @Slot()
    def run(self):
        try:
            paths, notes = paint_assets(
                self._settings, self._assets, self._category, self._stem,
                self._brief, self._style, self._size, self._n, self._seed,
                self._transparent, self.progress.emit, self._references,
                prompt=self._prompt)
            self.done.emit(paths, notes)
        except RuntimeError as exc:
            # 预期的业务错误
            self.failed.emit(str(exc))
        except Exception as exc:
            # 意外错误，记录日志
            _trace(f"PainterWorker 未预期的错误: {exc!r}")
            self.failed.emit(f"画师任务失败: {exc}")
        finally:
            self._unregister()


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


class DiffSetWorker(BaseWorker):
    """差分集后台任务：锁定基准立绘 → 逐张图生图 → 按 角色_表情 入库。

    每张独立成败：失败只记这一张，后面的继续跑；已生成的重跑即覆盖，
    不会在素材库里留下「角色_笑 (2).png」这类破坏命名约定的残片。
    """

    progress = Signal(str)
    result = Signal(str, str, str)      # 表情, 入库文件名（失败为空）, 备注
    done = Signal(int, int)             # 成功数, 失败数

    def __init__(self, settings, assets, base_path, jobs, category="char_full",
                 style="日系赛璐璐", size="928x1664", seed=None,
                 transparent=True):
        super().__init__()
        self._settings = settings
        self._assets = assets
        self._base = Path(base_path) if base_path else None
        self._jobs = list(jobs)
        self._category = category
        self._style = style
        self._size = size
        self._seed = seed
        self._transparent = transparent
        self._stopped = False

    def stop(self):
        """让队列在当前这张结束后收工（界面上的「停止」）。"""
        self._stopped = True

    @Slot()
    def run(self):
        from plastic_memory.ai.diff import DIFF_NEGATIVE

        ok = bad = 0
        try:
            total = len(self._jobs)
            for index, job in enumerate(self._jobs, 1):
                if self._stopped:
                    self.progress.emit(f"已停止：完成 {index - 1}/{total}。")
                    break
                expression = job["expression"]
                prefix = f"{index}/{total} · {expression}："
                try:
                    prompt = job.get("prompt") or job.get("brief") or expression
                    # job["base"]：在这张已生成的图上继续修时，参考图换成它本身
                    source = job.get("base") or self._base
                    if source is None:
                        raise RuntimeError("没有可用的参考图：先确认一张基准立绘。")
                    base = Path(source)
                    paths, notes = paint_assets(
                        self._settings, self._assets, self._category,
                        job["name"], prompt, self._style, self._size, 1,
                        self._seed, self._transparent,
                        lambda message: self.progress.emit(prefix + message),
                        references=[base], prompt=prompt,
                        negative=DIFF_NEGATIVE, replace=True)
                    filename = Path(paths[0]).name if paths else ""
                    note = "；".join(notes) or ("" if filename else "画师没有返回可用图片。")
                except RuntimeError as exc:
                    # 预期的业务错误
                    filename, note = "", str(exc)
                except Exception as exc:
                    # 意外错误，记录日志
                    _trace(f"DiffSetWorker 处理 {expression} 时出错: {exc!r}")
                    filename, note = "", f"生成失败: {exc}"
                if filename:
                    ok += 1
                else:
                    bad += 1
                self.result.emit(expression, filename, note)
        finally:
            self._unregister()
            self.done.emit(ok, bad)


class AiStoryWorker(BaseWorker):
    """后台 AI 任务线程体（与抠图线程同款三件套防崩溃）。

    task="beats"：灵感/修改要求 → 节拍表 Markdown；
    task="expand"：确认过的节拍表 → 故事线 Markdown；
    task="outline"/"revise"：初稿或修改上下文 → 故事线 Markdown；
    task="nodes"：故事线 Markdown → 节点 JSON（已 parse_ai_nodes 校验）。
    """

    outlined = Signal(str)                 # Markdown 全文
    noded = Signal(dict, list)             # (plan, 校验提示)
    failed = Signal(str)                   # 人话错误
    thought = Signal(str)                  # AI 思考过程（reasoning_content）

    _active = []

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
            self._unregister()

    def _run(self):
        try:
            if self._task in ("outline", "revise", "beats", "beats_revise", "expand"):
                system = ai_system_for_task(self._task)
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
            # 预期的业务错误（配置错误、API 错误等）
            self.failed.emit(str(e))
        except Exception as e:
            # 意外错误，记录详细日志
            _trace(f"AiStoryWorker 未预期的错误 (task={self._task}): {e!r}")
            self.failed.emit("AI 调用出现未知错误，请重试。")


def ai_system_for_task(task):
    """按任务挑系统提示词：beats/expand/outline/revise/nodes。"""
    if task == "beats":
        return BEATS_SYSTEM
    if task == "beats_revise":
        return BEATS_REVISION_SYSTEM
    if task == "expand":
        return BEATS_EXPAND_SYSTEM
    if task == "revise":
        return OUTLINE_REVISION_SYSTEM
    return OUTLINE_SYSTEM


def _start_ai_worker(dialog, task, payload, on_outline=None):
    """在对话框上启动后台 AI 任务（持引用防回收，完成自清）。

    on_outline：节拍表这类"输出也是 Markdown"的任务，把结果交给别的处理器，
    不要走 dialog._ai_done（那是故事线草稿）。
    """
    thread = QThread()
    worker = AiStoryWorker(task, dialog.shell.settings, payload)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.outlined.connect(on_outline or dialog._ai_done)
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
    # 注意：worker 已在 BaseWorker.__init__ 中注册到 _alive
    AiStoryWorker._active.append(thread)

    def _drop(*_a, t=thread):
        if t in AiStoryWorker._active:
            AiStoryWorker._active.remove(t)

    thread.finished.connect(_drop)
    thread.start()
