"""Publish validation, playtesting, and export interface."""

from pathlib import Path

from plastic_memory import paths
from plastic_memory.constants import FONT_UI, SKIN_PRESETS, TEXT_MAIN
from plastic_memory.core.graph import validate_game
from plastic_memory.core.stage import default_event_props
from plastic_memory.qt import (
    QCheckBox,
    QComboBox,
    QDesktopServices,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QObject,
    QProgressBar,
    QPushButton,
    QThread,
    QUrl,
    QVBoxLayout,
    Signal,
    Slot,
)
from plastic_memory.services.project_io import (
    _package_dir_name,
    export_playable_package,
    find_player_exe,
)
from plastic_memory.services.web_export import export_web_package, web_package_path


def set_all_nodes_blackout(model, enabled=True):
    """把全部事件/结局节点的黑屏转场统一设为 enabled，返回改动节点数。"""
    changed = 0
    for node in model.nodes.values():
        if node.get("type") not in ("事件", "结局"):
            continue
        ep = node.get("event_props")
        if not isinstance(ep, dict):
            ep = default_event_props()
            node["event_props"] = ep
        ep["blackout"] = bool(enabled)
        changed += 1
    return changed


class _ExportWorker(QObject):
    progress = Signal(int, str)
    succeeded = Signal(str)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, project_path, data, dest, player_exe, *, web=False):
        super().__init__()
        self.project_path = project_path
        self.data = data
        self.dest = dest
        self.player_exe = player_exe
        self.web = web

    @Slot()
    def run(self):
        try:
            if self.web:
                out = export_web_package(
                    self.project_path, self.data, self.dest,
                    overwrite=True, progress=self.progress.emit)
            else:
                out = export_playable_package(
                    self.project_path, self.data, self.dest,
                    player_exe=self.player_exe, overwrite=True,
                    progress=self.progress.emit)
            self.succeeded.emit(str(out))
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}：{exc}")
        finally:
            self.finished.emit()


class GameBuildDialog(QDialog):
    """创建游戏：体检 → 试玩 / 换公用皮肤 / 导出桌面或网页游戏。"""

    def __init__(self, parent, editor):
        super().__init__(parent)
        self.editor = editor
        self._export_thread = None
        self._export_worker = None
        self._export_result = None
        self._export_error = ""
        self._export_web = False
        self.setWindowTitle("创建游戏")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 20, 26, 16)
        lay.setSpacing(10)

        errors, warnings = validate_game(editor.model)
        self._errors = errors

        t = QLabel("发布体检")
        t.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:16px; font-weight:700; color:{TEXT_MAIN};")
        lay.addWidget(t)

        box = QFrame()
        box.setObjectName("panel")
        bv = QVBoxLayout(box)
        bv.setContentsMargins(14, 10, 14, 10)
        if errors:
            for e in errors:
                lab = QLabel("✕ " + e)
                lab.setWordWrap(True)
                lab.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:13px; color:#FF5C5C;"
                                  " background:transparent;")
                bv.addWidget(lab)
        else:
            ok = QLabel("✓ 开幕与结局都已连接，这部回忆可以游玩了。")
            ok.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:13px; color:#A6E36B;"
                             " background:transparent;")
            bv.addWidget(ok)
        for w in warnings[:8]:
            lab = QLabel("△ " + w)
            lab.setWordWrap(True)
            lab.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:#E0C46C;"
                              " background:transparent;")
            bv.addWidget(lab)
        if len(warnings) > 8:
            lab = QLabel(f"……还有 {len(warnings) - 8} 条提醒，逐条改完再导出更稳。")
            lab.setWordWrap(True)
            lab.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:#E0C46C;"
                              " background:transparent;")
            bv.addWidget(lab)
        lay.addWidget(box)

        if not errors:
            sk = editor.model.skin
            form = QFormLayout()
            form.setSpacing(10)
            self._cb_dlg = QComboBox()
            self._cb_choice = QComboBox()
            for cb, key in ((self._cb_dlg, "dialog"), (self._cb_choice, "choice")):
                for k, label in SKIN_PRESETS.items():
                    cb.addItem(label, k)
                for name in editor.assets.list("item"):
                    cb.addItem(f"自定义图 · {name}", f"img:{name}")
                i = cb.findData(sk.get(key, "SAKURA"))
                cb.setCurrentIndex(max(0, i))
            form.addRow("对话框样式：", self._cb_dlg)
            form.addRow("选项按钮样式：", self._cb_choice)
            lay.addLayout(form)
            note = QLabel("公用素材（选项与对话框）整体替换，增强可创作性；"
                          "自定义图从「物品图」素材里选。")
            note.setWordWrap(True)
            note.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#969CA4;")
            lay.addWidget(note)

            # 一键设置：节点切换的黑屏转场（盖住人物退场）
            self._ck_blackout = QCheckBox("为全部节点启用黑屏转场（一键）")
            self._ck_blackout.setStyleSheet(
                f"font-family:'{FONT_UI}'; font-size:12px; color:{TEXT_MAIN};")
            self._ck_blackout.setToolTip(
                "勾选后，每个事件/结局节点进入前都会先压黑再切换场景。\n"
                "之后仍可在节点右键「背景、转场与音效」里单独关闭。")
            self._ck_blackout.setChecked(self._all_blackout())
            self._ck_blackout.toggled.connect(self._toggle_all_blackout)
            lay.addWidget(self._ck_blackout)
            self._blackout_note = QLabel(
                "黑屏转场会遮住人物退场与换位，适合变化较大的节点；"
                "只想给个别节点加，就去节点右键里单独勾。")
            self._blackout_note.setWordWrap(True)
            self._blackout_note.setStyleSheet(
                f"font-family:'{FONT_UI}'; font-size:11px; color:#969CA4;")
            lay.addWidget(self._blackout_note)

            # 导出：打包成「只能玩、看不到编辑器」的独立文件夹
            self._player_exe = find_player_exe()
            self._ck_player = QCheckBox("桌面包附带播放器（对方双击就能玩）")
            self._ck_player.setStyleSheet(
                f"font-family:'{FONT_UI}'; font-size:12px; color:{TEXT_MAIN};")
            if self._player_exe is not None:
                self._ck_player.setChecked(True)
                self._ck_player.setToolTip(
                    "会复制一份播放器到包里（约 200–300 MB）；不勾选则只导出工程，"
                    "对方需要有本工具才能打开。")
            else:
                self._ck_player.setChecked(False)
                self._ck_player.setEnabled(False)
                self._ck_player.setText("未找到桌面播放器：桌面包将只包含工程")
                self._ck_player.setToolTip(
                    "用 PyInstaller 打包后的主程序导出，会自动附带播放器；"
                    "源码运行时需要旁边有可塑性记忆_播放器.exe。\n"
                    "网页游戏无需桌面播放器，可直接导出。")
            lay.addWidget(self._ck_player)

        btns = QHBoxLayout()
        if not errors:
            self._b_play = QPushButton("▶ 试玩这部回忆")
            self._b_play.setObjectName("btnPrimary")
            self._b_play.clicked.connect(self._playtest)
            self._b_export = QPushButton("导出可玩包…")
            self._b_export.setObjectName("btnGhost")
            self._b_export.setToolTip("生成一个只含工程、素材和播放器的文件夹")
            self._b_export.clicked.connect(self._export)
            self._b_web = QPushButton("导出网页游戏…")
            self._b_web.setObjectName("btnGhost")
            self._b_web.setToolTip(
                "导出可在浏览器运行的游戏：打开 index.html 即可游玩，"
                "也可上传到静态网站；无需附带桌面播放器。")
            self._b_web.clicked.connect(self._export_web_game)
            btns.addWidget(self._b_play)
            btns.addWidget(self._b_export)
            btns.addWidget(self._b_web)
        self._b_close = QPushButton("关闭")
        self._b_close.setObjectName("btnGhost")
        self._b_close.clicked.connect(self.reject)
        btns.addStretch(1)
        btns.addWidget(self._b_close)
        lay.addLayout(btns)
        self._export_status = QLabel("")
        self._export_status.setWordWrap(True)
        self._export_status.hide()
        self._export_progress = QProgressBar()
        self._export_progress.hide()
        lay.addWidget(self._export_status)
        lay.addWidget(self._export_progress)

    def _all_blackout(self):
        nodes = [n for n in self.editor.model.nodes.values()
                 if n.get("type") in ("事件", "结局")]
        return bool(nodes) and all(
            (n.get("event_props") or {}).get("blackout") for n in nodes)

    def _toggle_all_blackout(self, checked):
        count = set_all_nodes_blackout(self.editor.model, checked)
        self.editor.mark_dirty()
        self._blackout_note.setText(
            f"已{'开启' if checked else '关闭'} {count} 个节点的黑屏转场；"
            "导出时会随工程一起保存。")

    def _commit_skin(self):
        """把皮肤选择写回工程并保存；存不上返回 False。"""
        if not self._errors:
            self.editor.model.skin["dialog"] = self._cb_dlg.currentData()
            self.editor.model.skin["choice"] = self._cb_choice.currentData()
        return self.editor.save_project(silent=True)

    def _playtest(self):
        if not self._commit_skin():
            return                      # 存不上就别拿旧文件去试玩，容易误判
        self.accept()
        self.editor.shell.open_player(self.editor.project_path)

    def _export(self):
        if self._export_thread is not None or self._errors or not self._commit_skin():
            return
        dest = QFileDialog.getExistingDirectory(
            self, "选择导出位置（会在里面新建可玩包文件夹）",
            str(paths.export_root()))
        if not dest:
            return
        with_player = bool(self._player_exe is not None and self._ck_player.isChecked())
        target = Path(dest) / f"{_package_dir_name(self.editor.project_path)}_可玩包"
        if target.exists():
            ret = QMessageBox.question(
                self, "已存在同名导出包",
                f"{target.name} 已经存在。\n新包完成后再替换旧包；旧包会移入回收站，"
                "回收站不可用时保留备份。",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ret != QMessageBox.Yes:
                return
        self._begin_export(dest, with_player)

    def _export_web_game(self):
        if self._export_thread is not None or self._errors or not self._commit_skin():
            return
        dest = QFileDialog.getExistingDirectory(
            self, "选择导出位置（会在里面新建网页游戏文件夹）",
            str(paths.export_root()))
        if not dest:
            return
        target = web_package_path(self.editor.project_path, dest)
        if target.exists():
            ret = QMessageBox.question(
                self, "已存在同名网页游戏",
                f"{target.name} 已经存在。\n新包完成后再替换旧包；旧包会移入回收站，"
                "回收站不可用时保留备份。",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ret != QMessageBox.Yes:
                return
        self._begin_export(dest, False, web=True)

    def _begin_export(self, dest, with_player, *, web=False):
        if self._export_thread is not None:
            return
        # 在界面线程捕获数据；后台任务不读取可变模型或接触界面控件。
        data = self.editor.model.to_dict()
        self._export_result = None
        self._export_error = ""
        self._export_with_player = with_player
        self._export_web = web
        self._set_export_busy(True)
        self._export_progress.setValue(0)
        self._export_status.setText("正在准备导出……")
        thread = QThread(self)
        worker = _ExportWorker(
            self.editor.project_path, data, dest,
            self._player_exe if with_player else None, web=web)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._export_step)
        worker.succeeded.connect(self._export_succeeded)
        worker.failed.connect(self._export_failed)
        worker.finished.connect(thread.quit)
        worker.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._export_finished)
        self._export_thread, self._export_worker = thread, worker
        thread.start()

    def _set_export_busy(self, busy):
        for widget in (self._b_play, self._b_export, self._b_web, self._b_close,
                       self._cb_dlg, self._cb_choice, self._ck_blackout):
            widget.setEnabled(not busy)
        self._ck_player.setEnabled(not busy and self._player_exe is not None)
        self._export_status.show()
        self._export_progress.setVisible(busy)

    @Slot(int, str)
    def _export_step(self, value, text):
        self._export_progress.setValue(value)
        self._export_status.setText(text)

    @Slot(str)
    def _export_succeeded(self, out):
        self._export_result = Path(out)

    @Slot(str)
    def _export_failed(self, message):
        self._export_error = message

    def _export_finished(self):
        self._export_thread = None
        self._export_worker = None
        self._set_export_busy(False)
        if self._export_error:
            self._export_status.setText("导出失败，可重试。")
            QMessageBox.critical(
                self, "导出失败",
                f"没有导出成功：\n{self._export_error}\n\n"
                "可以检查目标文件夹是否被占用、磁盘空间是否足够。")
            return
        if self._export_web:
            self._show_web_export_complete(self._export_result)
        else:
            self._show_export_complete(self._export_result, self._export_with_player)

    def _show_web_export_complete(self, out):
        box = QMessageBox(self)
        box.setWindowTitle("网页游戏导出完成")
        box.setText(f"已导出到：\n{out}")
        box.setInformativeText(
            "打开 index.html 即可在浏览器游玩；把整个文件夹上传到静态网站后，"
            "也可通过链接分享。存档保存在玩家浏览器，可导出备份。")
        b_play = box.addButton("在浏览器试玩", QMessageBox.ButtonRole.ActionRole)
        b_open = box.addButton("打开所在文件夹", QMessageBox.ButtonRole.ActionRole)
        box.addButton("好", QMessageBox.ButtonRole.AcceptRole)
        box.exec()
        if box.clickedButton() is b_play:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(out / "index.html")))
        elif box.clickedButton() is b_open:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(out)))

    def _show_export_complete(self, out, with_player):
        box = QMessageBox(self)
        box.setWindowTitle("导出完成")
        box.setText(f"已导出到：\n{out}")
        if with_player:
            box.setInformativeText(
                "把整个文件夹拷给别人，双击「启动游戏.bat」就能玩；"
                "玩家看到的是游戏，不会看到编辑器。")
        else:
            box.setInformativeText(
                "没有附带播放器：对方需要用《可塑性记忆》打开 game\\project.json，"
                "或由你打包播放器后再分发。")
        b_open = box.addButton("打开所在文件夹", QMessageBox.ButtonRole.ActionRole)
        box.addButton("好", QMessageBox.ButtonRole.AcceptRole)
        box.exec()
        if box.clickedButton() is b_open:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(out)))

    def reject(self):
        if self._export_thread is not None:
            return
        super().reject()

    def closeEvent(self, event):
        if self._export_thread is not None:
            event.ignore()
            return
        super().closeEvent(event)
