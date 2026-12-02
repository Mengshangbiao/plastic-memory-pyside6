"""一键安装可选依赖（目前只有抠图引擎 rembg），带进度。

两个坑，这里各堵一次：

· **装进哪个 python**：必须用「正在运行这个程序的解释器」（`sys.executable`）。
  让用户自己去 pip install，很可能装进系统里另一个 python，装完照样 import 不到，
  界面上永远显示「没装」——不是用户的问题。
· **进度从哪来**：pip 不吐结构化进度，只能读它的输出。下载阶段有
  `45.6/45.6 MB` 这种行（用 `\\r` 原地刷新，一读就是一长串，取最后一段才是当前值），
  安装阶段只有「Installing collected packages: a, b, c」，
  所以按阶段给权重：下载 5→70、安装 70→96、结束 100。

用 `subprocess` 而不是 `QProcess`：QProcess 要建命名管道，在某些受限环境里
直接 `CreateFile failed（拒绝访问）`，连 pip 都起不来；subprocess 走的是普通管道。
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys

from plastic_memory.qt import QObject, QThread, Signal

PACKAGE = "rembg[cpu]"

#: 国内 PyPI 镜像：源站在国内常常慢到几十 kB/s，装一次要半小时
MIRROR = "https://pypi.tuna.tsinghua.edu.cn/simple"

#: pip 下载阶段的 `已下载/总大小` 行（单位可能是 kB/MB/GB）
_RE_AMOUNT = re.compile(
    r"(?P<done>\d+(?:\.\d+)?)\s*/\s*(?P<total>\d+(?:\.\d+)?)\s*(?P<unit>kB|MB|GB)")


def interpreter_name():
    """当前运行的 python —— 依赖就装到它身上。"""
    return sys.executable or "python"


def install_command(mirror=False):
    """`python -u -m pip install …`。

    `-u` 不是可有可无的：不经 tty 时 pip 的输出是按块缓冲的，不加 -u 就收不到
    一行行进度，进度条会一直卡在 2% 直到安装结束。
    """
    cmd = [interpreter_name(), "-u", "-m", "pip", "install", "--upgrade",
           "--disable-pip-version-check", "--no-input"]
    if mirror:
        cmd += ["-i", MIRROR]
    return cmd + [PACKAGE]


def rembg_installed():
    """现在能不能 import rembg（装完依赖立刻可见，所以要清一次 import 缓存）。"""
    importlib.invalidate_caches()
    try:
        return importlib.util.find_spec("rembg") is not None
    except (ImportError, ValueError):        # 坏掉的半截安装
        return False


def parse_progress(line, pct):
    """把 pip 的一行输出折算成 (进度百分比, 阶段文案)。

    没有新信息时原样返回 pct、文案为空，调用方据此决定要不要刷新界面。
    抽成纯函数是为了能离线测：真跑一次 pip 要联网、要几十兆流量。
    """
    text = (line or "").strip()
    if not text:
        return pct, ""

    amounts = _RE_AMOUNT.findall(text)
    if amounts:                      # 取最后一段：`\\r` 刷新过的旧帧都在前面
        done_s, total_s, unit = amounts[-1]
        total = float(total_s) or 1.0
        done = float(done_s)
        frac = max(0.0, min(1.0, done / total))
        label = f"正在下载依赖包… {done:.0f}/{total:.0f} {unit}"
        return max(pct, int(5 + frac * 65)), label

    low = text.lower()
    if low.startswith("successfully installed"):
        return 100, "安装完成"
    if low.startswith("installing collected packages"):
        names = text.split(":", 1)[-1]
        count = len([n for n in names.split(",") if n.strip()])
        return max(pct, 78), f"正在安装 {count} 个组件…"
    if low.startswith(("collecting ", "downloading ", "obtaining ", "using cached ")):
        return max(pct, min(70, pct + 3)), "正在解析依赖…"
    return pct, ""


class _PipThread(QThread):
    """跑 `subprocess` 并把每一行输出抛回来。"""

    line = Signal(str)
    exited = Signal(int, str)        # 退出码 / 起不来时的原因

    def __init__(self, cmd, parent=None):
        super().__init__(parent)
        self._cmd = list(cmd)
        self._proc = None
        self._cancelled = False

    def run(self):
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            self._proc = subprocess.Popen(
                self._cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                errors="replace", bufsize=1, creationflags=flags)
        except OSError as exc:
            self.exited.emit(-1, str(exc))
            return
        stream = self._proc.stdout
        if stream is not None:
            for chunk in stream:
                for piece in str(chunk).split("\r"):      # 同一次读里可能挤着几帧
                    if piece.strip():
                        self.line.emit(piece.strip())
        code = self._proc.wait()
        self.exited.emit(code, "")

    def stop(self):
        self._cancelled = True
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass


class DependencyInstaller(QObject):
    """跑一次 `pip install rembg[cpu]`，边跑边报进度。"""

    progressed = Signal(int, str)      # 百分比 / 阶段文案（空串＝沿用上次文案）
    logged = Signal(str)               # 一行原始输出（失败时给用户看/抄）
    done = Signal(bool, str)           # 成功 / 一句人话

    def __init__(self, parent=None, mirror=False):
        super().__init__(parent)
        self._mirror = bool(mirror)
        self._thread = None
        self._cancelled = False
        self._pct = 0

    # -- 状态 ---------------------------------------------------------------
    def running(self):
        return self._thread is not None

    # -- 生命周期 -----------------------------------------------------------
    def start(self):
        if self._thread is not None:
            return
        if rembg_installed():
            self._pct = 100
            self.progressed.emit(100, "已经装好了")
            self.done.emit(True, "抠图引擎已经装好了，不用再装。")
            return
        cmd = install_command(self._mirror)
        self._cancelled = False
        self._pct = 2
        self.logged.emit("$ " + " ".join(cmd))
        self.progressed.emit(2, "正在准备 pip…")
        thread = _PipThread(cmd, self)
        thread.line.connect(self._eat)
        thread.exited.connect(self._finished)
        self._thread = thread
        thread.start()

    def cancel(self):
        if self._thread is None:
            return
        self._cancelled = True
        self._thread.stop()

    # -- 输出 ---------------------------------------------------------------
    def _eat(self, line):
        pct, text = parse_progress(line, self._pct)
        self._pct = pct
        if text:
            self.progressed.emit(pct, text)
        else:
            self.logged.emit(line[:300])

    # -- 结束 ---------------------------------------------------------------
    def _finished(self, code, error):
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.wait(3000)
            thread.deleteLater()
        if self._cancelled:
            self.done.emit(False, "已取消安装。")
            return
        if error:
            self.done.emit(False, f"pip 起不来：{error}。")
        elif code == 0 and rembg_installed():
            self.progressed.emit(100, "装好了")
            self.done.emit(True, "抠图引擎装好了：现在生成人物图会自动抠成透明 PNG。")
        elif code == 0:
            self.done.emit(
                False,
                "pip 说装完了，但这次仍然 import 不到 rembg —— 可能装到了别的 python 上。")
        else:
            self.done.emit(False, f"安装失败（pip 退出码 {code}），日志最后几行通常写着原因。")
