"""Optional local background removal and worker lifecycle."""

from pathlib import Path
import os

from plastic_memory import paths
from plastic_memory.qt import QObject, Signal, Slot


MATTING_CATS = {"char", "item"}       # 人物图/物品图可抠；背景图整张都是背景，不抠


class MattingWorker(QObject):
    """后台抠图线程体：rembg 去背景，逐张汇报进度。

    · 可选依赖：rembg 未安装时发 failed(指引)，不崩不卡界面；
    · 模型包随程序附带（<程序目录>/models/<名>/<名>.onnx），完全离线可用；
      包内缺的模型会自动补下载到包里（自愈）；没有包则回落联网下载；
    · 已带透明通道的图自动跳过（不做无谓重抠）；
    · 输出统一 PNG：非 png 源文件抠完换 .png 落盘、原件删除。
    """

    progressed = Signal(int, int, str)     # 已完成 / 总数 / 当前文件名
    done = Signal(int, int, int)           # 成功 / 跳过 / 失败
    failed = Signal(str)                   # 引擎级错误（缺依赖/模型下载失败）

    MODELS = (
        ("通用", "isnet-general-use"),
        ("动漫角色", "isnet-anime"),
        ("真人照片", "u2net_human_seg"),
    )
    MODELS_ROOT = paths.resource_root() / "models"      # 模型包根目录（随程序走）
    _sessions = {}                         # 模型名 -> session（进程内复用，二次即秒开）
    _active = []                           # 运行中的 QThread（退出前等待，防崩溃）
    _alive = []                            # 运行中的 worker（持引用防 Python 侧被回收）

    @classmethod
    def model_file(cls, name):
        """模型包内某个模型的文件路径。"""
        return cls.MODELS_ROOT / name / f"{name}.onnx"

    @classmethod
    def bundled_ready(cls):
        """模型包是否就绪（任一模型在即启用；缺的会自动补齐到包里）。"""
        try:
            return cls.MODELS_ROOT.is_dir() and \
                any(cls.model_file(n).is_file() for _l, n in cls.MODELS)
        except OSError:
            return False

    @classmethod
    def wait_all(cls, ms=4000):
        """退出前短暂等待在跑的抠图线程，避免“线程仍在运行”崩溃。"""
        for t in list(cls._active):
            if t.isRunning():
                t.wait(ms)

    def __init__(self, files, model_name="isnet-general-use"):
        super().__init__()
        self._files = [Path(f) for f in files]
        self._model = model_name or "isnet-general-use"

    @classmethod
    def session_for(cls, model_name):
        """取（并缓存）某个抠图模型 session；优先随包的 models 目录。"""
        if cls.bundled_ready():
            os.environ["REMBG_HOME"] = str(paths.resource_root())
        if model_name not in cls._sessions:
            from rembg import new_session
            cls._sessions[model_name] = new_session(model_name)
        return cls._sessions[model_name]

    def _session(self):
        # 优先用随程序附带的模型包：REMBG_HOME 是 rembg 的根目录变量，
        # 调用时读取（无导入顺序问题）。指到程序目录后，模型路径即
        # <程序>/models/<名>/<名>.onnx，rembg 找到文件就直接用，不联网。
        return MattingWorker.session_for(self._model)

    @Slot()
    def run(self):
        try:
            self._run()
        finally:
            # 无论成功/失败/异常，把自己从持引列表里摘掉（不依赖信号送达）
            try:
                MattingWorker._alive.remove(self)
            except ValueError:
                pass

    def _run(self):
        try:
            from PIL import Image
            from rembg import remove
        except Exception:
            self.failed.emit(
                "AI 抠图引擎还没装好，装一下就能用（只需一次）：\n\n"
                "pip install \"rembg[cpu]\"\n\n"
                "装好后首次抠图会联网下载模型（约 180MB），之后完全离线。")
            return
        try:
            sess = self._session()
        except Exception:
            if MattingWorker.bundled_ready():
                self.failed.emit(
                    "模型包里的模型文件读不出来。\n"
                    f"请检查 {MattingWorker.MODELS_ROOT} 是否完整。")
            else:
                self.failed.emit(
                    "抠图模型准备失败：本机没有模型包，需要联网下载（每个约 170MB）。\n"
                    "请检查网络后重试；下载过的模型会一直离线可用。")
            return
        ok = skip = bad = 0
        total = len(self._files)
        for i, f in enumerate(self._files):
            self.progressed.emit(i, total, f.name)
            try:
                img = Image.open(f)
                img.load()
                if img.mode in ("RGBA", "LA") and \
                        img.getchannel("A").getextrema()[0] < 250:
                    skip += 1             # 已带透明通道：无需重抠
                    continue
                out = remove(img, session=sess)
                dst = f.with_suffix(".png")
                n = 2
                while dst.exists() and dst != f:
                    dst = f.with_name(f"{f.stem} ({n}).png")
                    n += 1
                out.save(dst)
                if dst != f:
                    f.unlink()
                ok += 1
            except Exception:
                bad += 1
        self.progressed.emit(total, total, "")
        self.done.emit(ok, skip, bad)


def matte_image_file(path, model_name="isnet-anime"):
    """把一张图原地抠成透明 PNG；已透明返回 False。rembg 不可用时抛异常。"""
    from PIL import Image
    from rembg import remove
    path = Path(path)
    img = Image.open(path)
    img.load()
    if img.mode in ("RGBA", "LA") and img.getchannel("A").getextrema()[0] < 250:
        return False
    out = remove(img, session=MattingWorker.session_for(model_name))
    out.save(path)
    return True
