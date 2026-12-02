"""抠图依赖的安装窗口：一条进度条、一段日志、一个按钮。

入口有两个：程序启动时问一句（`ask_then_install`），以及画师／差分集里
缺依赖时的那句橙字旁边的按钮（`run_installer`）。两处都落到这里，
装完统一复位探测缓存，界面不必重启。
"""

from plastic_memory.constants import FONT_UI, PANEL, TEXT_DIM, TEXT_SUB
from plastic_memory.qt import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QPlainTextEdit,
    QVBoxLayout,
)
from plastic_memory.services import matting
from plastic_memory.services.deps import (
    MIRROR,
    DependencyInstaller,
    interpreter_name,
    rembg_installed,
)

_MAX_LOG_LINES = 300


class DependencyDialog(QDialog):
    """跑一次 `pip install rembg[cpu]`，带进度条与日志。"""

    def __init__(self, parent=None, autostart=True):
        super().__init__(parent)
        self.setWindowTitle("安装抠图引擎")
        self.setMinimumWidth(560)
        self.succeeded = False
        self._installer = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        head = QLabel("抠图引擎（rembg）")
        head.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:15px; font-weight:600;")
        lay.addWidget(head)

        self._desc = QLabel(
            "装上之后，生成的人物／道具图会自动抠成透明 PNG，直接能上舞台。\n"
            "约 60MB；装完首次抠图还会下载一个约 180MB 的抠图模型，之后完全离线。\n"
            f"会装进当前这个 python：{interpreter_name()}")
        self._desc.setWordWrap(True)
        self._desc.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:{TEXT_SUB};")
        lay.addWidget(self._desc)

        self._mirror = QCheckBox("用国内镜像下载（快很多）")
        self._mirror.setChecked(True)
        self._mirror.setToolTip(MIRROR)
        lay.addWidget(self._mirror)

        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setValue(0)
        self._bar.setTextVisible(True)
        lay.addWidget(self._bar)

        self._status = QLabel("准备中…")
        self._status.setWordWrap(True)
        self._status.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:{TEXT_SUB};")
        lay.addWidget(self._status)

        self._log = QPlainTextEdit()
        self._log.setReadOnly(True)
        self._log.setMaximumBlockCount(_MAX_LOG_LINES)   # 自动丢旧行，不必手动裁
        self._log.setFixedHeight(120)
        self._log.setStyleSheet(
            f"font-family:Consolas,monospace; font-size:11px; color:{TEXT_DIM};"
            f" background:{PANEL}; border:1px solid #262B33; border-radius:6px;")
        lay.addWidget(self._log)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet("color:#262B33;")
        lay.addWidget(line)

        row = QHBoxLayout()
        row.addStretch(1)
        self._b_retry = QPushButton("重试")
        self._b_retry.setVisible(False)
        self._b_cancel = QPushButton("取消")
        self._b_close = QPushButton("关闭")
        self._b_close.setVisible(False)
        row.addWidget(self._b_retry)
        row.addWidget(self._b_cancel)
        row.addWidget(self._b_close)
        lay.addLayout(row)

        self._b_retry.clicked.connect(self._start)
        self._b_cancel.clicked.connect(self._cancel)
        self._b_close.clicked.connect(self.accept)

        if autostart:
            self._start()

    # -- 行为 ---------------------------------------------------------------
    def _start(self):
        self.succeeded = False
        self._installer = DependencyInstaller(self, mirror=self._mirror.isChecked())
        self._installer.progressed.connect(self._on_progress)
        self._installer.logged.connect(self._on_log)
        self._installer.done.connect(self._on_done)
        self._bar.setValue(0)
        self._log.clear()
        self._b_retry.setVisible(False)
        self._b_close.setVisible(False)
        self._b_cancel.setVisible(True)
        self._b_cancel.setEnabled(True)
        self._status.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:12px; color:{TEXT_SUB};")
        self._status.setText("正在安装…")
        self._installer.start()

    def _installer_running(self):
        return self._installer is not None and self._installer.running()

    def _cancel(self):
        if self._installer_running():
            self._installer.cancel()
            self._status.setText("正在停止…")
            self._b_cancel.setEnabled(False)
        else:
            self.reject()

    def _on_progress(self, pct, text):
        if pct >= 0:
            self._bar.setValue(max(self._bar.value(), pct) if pct < 100 else 100)
        if text:
            self._status.setText(text)

    def _on_log(self, line):
        self._log.appendPlainText(line)
        bar = self._log.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _on_done(self, ok, message):
        self.succeeded = bool(ok)
        self._bar.setValue(100 if ok else self._bar.value())
        color = "#6FBF8B" if ok else "#D98A6A"
        self._status.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:12px; color:{color};")
        self._status.setText(message)
        self._b_cancel.setVisible(False)
        self._b_close.setVisible(True)
        self._b_retry.setVisible(not ok)
        if ok:
            matting.reset_probe()

    def closeEvent(self, event):
        if self._installer_running():
            self._installer.cancel()
        super().closeEvent(event)


def run_installer(parent=None):
    """打开安装窗口并立刻开始装；用户中途关掉或失败返回 False。"""
    dialog = DependencyDialog(parent, autostart=True)
    dialog.exec()
    return dialog.succeeded


def ask_then_install(parent=None):
    """启动时问一句「要不要下载抠图依赖」，要就一路装完。"""
    if rembg_installed():
        return True
    box = QMessageBox(parent)
    box.setWindowTitle("可塑性记忆")
    box.setIcon(QMessageBox.Icon.Question)
    box.setText("还没有抠图引擎（rembg）。")
    box.setInformativeText(
        "装上之后，AI 生成的人物／道具图会自动抠成透明 PNG，直接能上舞台。\n"
        "不装也能正常用，只是生成的人物图是白底。\n\n"
        "现在下载安装吗？（约 60MB，装完离线可用）")
    yes = box.addButton("现在安装", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("以后再说", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(yes)
    box.exec()
    if box.clickedButton() is not yes:
        return False
    return run_installer(parent)
