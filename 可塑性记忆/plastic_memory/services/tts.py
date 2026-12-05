"""人物配音：内置预设音色 + edge-tts 合成。

角色卡只存 ``voice_id``（预设音色的稳定 id）和语速／音调两个旋钮；具体用哪个
云端声音名是这里的事。以后换 CozyVoice 之类的引擎，角色卡一个字都不用改。

为什么预设音色要带「人格描述」：选音色等于选人，只给一串代号，用户只能盲选。
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from plastic_memory.qt import QThread, Signal

#: 项目根下的 .vendor：装不进用户目录的机器（权限/网络古怪）可以放这里，导入时自动认。
_VENDOR = Path(__file__).resolve().parents[2] / ".vendor"
if _VENDOR.is_dir() and str(_VENDOR) not in sys.path:
    sys.path.insert(0, str(_VENDOR))

PACKAGE = "edge-tts"

#: 安装源，按顺序试：官方 PyPI 优先（清华镜像在部分网络里连不上），镜像兜底
MIRROR = "https://pypi.tuna.tsinghua.edu.cn/simple"

#: 内置预设音色。id 是工程里长期保存的稳定标识，voice 是 edge-tts 的声音名。
PRESET_VOICES = (
    {"id": "xiaoxiao", "voice": "zh-CN-XiaoxiaoNeural", "label": "晓晓",
     "desc": "温柔清亮，说话不快", "gender": "女"},
    {"id": "xiaoyi", "voice": "zh-CN-XiaoyiNeural", "label": "晓伊",
     "desc": "活泼俏皮，语速偏快", "gender": "女"},
    {"id": "yunxi", "voice": "zh-CN-YunxiNeural", "label": "云希",
     "desc": "清朗的少年感", "gender": "男"},
    {"id": "yunyang", "voice": "zh-CN-YunyangNeural", "label": "云扬",
     "desc": "稳重端正，适合旁白", "gender": "男"},
    {"id": "yunjian", "voice": "zh-CN-YunjianNeural", "label": "云健",
     "desc": "浑厚低沉，压得住场", "gender": "男"},
    {"id": "yunxia", "voice": "zh-CN-YunxiaNeural", "label": "云夏",
     "desc": "少年音，干净", "gender": "男"},
    {"id": "xiaobei", "voice": "zh-CN-liaoning-XiaobeiNeural", "label": "晓北",
     "desc": "东北口音，豪爽", "gender": "女"},
    {"id": "xiaoni", "voice": "zh-CN-shaanxi-XiaoniNeural", "label": "晓妮",
     "desc": "陕西口音，朴实", "gender": "女"},
)

VOICE_BY_ID = {v["id"]: v for v in PRESET_VOICES}

#: 试听用的固定句子：一句能听出音色、语速和断句的台词
TEST_LINE = "你好，我是{name}。让我用这个声音，给你讲一个故事。"

#: 括号里的动作/神态不朗读：`（叹气）我没事` 只读「我没事」
_BRACKET = re.compile(r"[（(【\[][^）)】\]]*[）)】\]]")
#: 台词前的说话人前缀：`橘爷：你好` 只读「你好」
_SPEAKER = re.compile(r"^\s*[^\s：:]{1,12}[：:]\s*")
_BLANK = re.compile(r"\s+")


def preset(voice_id):
    """按 id 取预设音色；没有这个 id 返回 None。"""
    return VOICE_BY_ID.get(str(voice_id or "").strip())


def voice_label(voice_id):
    """下拉里显示的一行：``晓晓 · 温柔清亮，说话不快``。"""
    p = preset(voice_id)
    return f"{p['label']} · {p['desc']}" if p else ""


def describe_hint(voice_id):
    """选完音色后旁边那行说明。"""
    p = preset(voice_id)
    if not p:
        return "不配音：这个人物在游戏里只有文字。"
    return f"{p['label']}（{p['gender']}声）：{p['desc']}。改台词后重新试听即可。"


def test_line(name=""):
    """给这个人试听用的台词。"""
    return TEST_LINE.format(name=str(name or "").strip() or "这里的人")


def clean_text(text):
    """去掉括号里的动作、说话人前缀和多余空白，只留能读的字。"""
    out = _BRACKET.sub("", str(text or ""))
    out = _SPEAKER.sub("", out)
    out = _BLANK.sub(" ", out).strip()
    return out


def clamp_knob(value):
    """语速／音调统一夹到 -50…+50。"""
    try:
        n = int(round(float(value)))
    except (TypeError, ValueError):
        return 0
    return max(-50, min(50, n))


def rate_str(value):
    """edge-tts 的语速参数：``+10%`` / ``-20%``。"""
    return f"{clamp_knob(value):+d}%"


def pitch_str(value):
    """edge-tts 的音调参数：``+10Hz`` / ``-20Hz``。"""
    return f"{clamp_knob(value):+d}Hz"


def edge_tts_installed():
    """当前这个 Python 能不能 import edge_tts（装完立刻可见，所以要清缓存）。"""
    importlib.invalidate_caches()
    try:
        return importlib.util.find_spec("edge_tts") is not None
    except (ImportError, ValueError):        # 坏掉的半截安装
        return False


def manual_command():
    """装不上时给用户抄的命令（会装进当前运行的 Python）。"""
    cmd = [sys.executable or "python", "-m", "pip", "install", "--upgrade", PACKAGE]
    return " ".join(f'"{x}"' if " " in x else x for x in cmd)


def preview_path(voice_id, rate=0, pitch=0):
    """试听文件的固定路径：同一组参数重复试听就覆盖同一个文件。"""
    folder = Path(tempfile.gettempdir()) / "可塑性记忆-试听"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{voice_id or 'none'}_{clamp_knob(rate)}_{clamp_knob(pitch)}.mp3"


def synthesize(text, voice_id, out_path, rate=0, pitch=0, timeout=40):
    """合成一段语音到 ``out_path``（mp3），返回路径。

    同步函数：调用方要么在后台线程里跑，要么自己接受卡住几秒。
    """
    if not edge_tts_installed():
        raise RuntimeError(
            "还没装语音引擎（edge-tts）。点「试听」会提示安装；"
            f"也可以手动运行：{manual_command()}")
    line = clean_text(text)
    if not line:
        raise ValueError("这段文本没有可朗读的内容。")
    p = preset(voice_id)
    voice = p["voice"] if p else str(voice_id or "").strip()
    if not voice:
        raise ValueError("还没有选音色。")

    import edge_tts

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    async def _run():
        communicate = edge_tts.Communicate(
            line, voice, rate=rate_str(rate), pitch=pitch_str(pitch))
        await asyncio.wait_for(communicate.save(str(out)), timeout)

    asyncio.run(_run())

    if not out.exists() or out.stat().st_size == 0:
        raise RuntimeError("语音引擎没有返回音频，换一句短一点的台词再试。")
    return str(out)


class VoiceWorker(QThread):
    """后台合成一句试听语音，不卡界面。"""

    done = Signal(bool, str)         # 成功 / 路径或一句人话

    def __init__(self, text, voice_id, out_path, rate=0, pitch=0, parent=None):
        super().__init__(parent)
        self._text = text
        self._voice_id = voice_id
        self._out = Path(out_path)
        self._rate = rate
        self._pitch = pitch

    def run(self):
        try:
            path = synthesize(self._text, self._voice_id, self._out,
                              self._rate, self._pitch)
        except Exception as exc:                         # 网络/依赖/文本都可能出错
            self.done.emit(False, str(exc) or exc.__class__.__name__)
        else:
            self.done.emit(True, path)


class InstallerWorker(QThread):
    """在后台 `pip install edge-tts`，装进当前运行的这个 Python。"""

    done = Signal(bool, str)

    #: 先走官方 PyPI，连不上再走镜像（有的网络只有其中一个通）
    SOURCES = (("官方源", None), ("清华镜像", MIRROR))

    def __init__(self, parent=None):
        super().__init__(parent)

    def run(self):
        errors = []
        for title, index in self.SOURCES:
            cmd = [sys.executable or "python", "-u", "-m", "pip", "install",
                   "--upgrade", "--disable-pip-version-check", "--no-input",
                   "--timeout", "20"]
            if index:
                cmd += ["-i", index]
            cmd.append(PACKAGE)
            try:
                proc = subprocess.run(
                    cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                    errors="replace", timeout=300,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except Exception as exc:
                errors.append(f"{title}：pip 起不来（{exc}）")
                continue
            output = (proc.stdout or "")[-600:]
            if proc.returncode == 0 and edge_tts_installed():
                self.done.emit(True, "")
                return
            if proc.returncode == 0:
                errors.append(f"{title}：pip 说装完了，但当前 Python 仍然 import "
                              f"不到 edge-tts —— 可能装到了别的解释器上。")
            else:
                errors.append(f"{title}：退出码 {proc.returncode}\n{output.strip()}")
        self.done.emit(False, "\n\n".join(errors))


_LIVE = set()          # 运行中的线程（持引用，防 Python 侧把 QThread 提前回收）


def start_worker(worker):
    """启动后台线程并持住引用。

    不给 worker 设父对象：页面先关了、线程还在跑时，Qt 销毁页面的子线程会直接
    崩掉进程，所以让线程自己跑完、自己退出。
    """
    _LIVE.add(worker)

    def _finished():
        _LIVE.discard(worker)
        worker.deleteLater()

    worker.finished.connect(_finished)
    worker.start()
    return worker


def clip_hash(voice_id, text, rate=0, pitch=0):
    """一句台词的缓存键：文本、音色、语速、音调任一变了就换一个新文件。"""
    raw = "|".join((str(voice_id or ""), clean_text(text),
                    str(clamp_knob(rate)), str(clamp_knob(pitch))))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]


_UNSAFE_NAME = re.compile(r"[^0-9A-Za-z_\u4e00-\u9fa5]+")


def clip_filename(char, voice_id, text, rate=0, pitch=0):
    """批量配音的文件名：``角色_hash8.mp3``。

    同一个人物说同一句台词（参数也一样）落到同一个文件上：重复台词只合成一次，
    在素材库里也认得出是谁的声音。改一个字，hash 就变，只会重做那一句。
    """
    who = _UNSAFE_NAME.sub("", str(char or "").strip()) or "旁白"
    return f"{who[:12]}_{clip_hash(voice_id, text, rate, pitch)}.mp3"


class BatchWorker(QThread):
    """整份剧情逐句合成：每完成一句通知一次，中途可以停。

    单句失败（断网、文本被洗空了）只记一笔，不影响后面的台词。
    """

    item = Signal(int, str, str)        # 序号 / 文件名 / 错误（空 = 成功）
    progressed = Signal(int, int)       # 已完成 / 总数
    done = Signal(int, int, int)        # 新合成 / 复用已有 / 失败

    def __init__(self, jobs, out_dir, parent=None):
        super().__init__(parent)
        self._jobs = list(jobs)
        self._out = Path(out_dir)
        self._stop = False

    def stop(self):
        """喊停：已合成的文件留着，没跑的句子不跑。"""
        self._stop = True

    def run(self):
        self._out.mkdir(parents=True, exist_ok=True)
        made = reused = failed = 0
        for n, job in enumerate(self._jobs):
            if self._stop:
                break
            target = self._out / job["name"]
            error = ""
            if target.exists() and target.stat().st_size > 0:
                reused += 1                 # 缓存命中：这句之前合成过
            else:
                try:
                    synthesize(job["text"], job["voice_id"], target,
                               job.get("rate", 0), job.get("pitch", 0))
                    made += 1
                except Exception as exc:    # noqa: BLE001 - 单句失败不该拖垮整批
                    failed += 1
                    error = str(exc) or exc.__class__.__name__
            self.item.emit(int(job["index"]), "" if error else job["name"], error)
            self.progressed.emit(n + 1, len(self._jobs))
        self.done.emit(made, reused, failed)
