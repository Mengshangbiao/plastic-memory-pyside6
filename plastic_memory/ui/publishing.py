"""Publish validation, playtesting, and export interface."""

from pathlib import Path

from plastic_memory.constants import FONT_UI, SKIN_PRESETS, TEXT_MAIN
from plastic_memory.core.graph import validate_game
from plastic_memory.qt import (
    QApplication,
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
    QPushButton,
    QUrl,
    QVBoxLayout,
    Qt,
)
from plastic_memory.services.project_io import (
    _package_dir_name,
    export_playable_package,
    find_player_exe,
)


class GameBuildDialog(QDialog):
    """创建游戏：体检 → 试玩 / 换公用皮肤 / 导出可玩包。"""

    def __init__(self, parent, editor):
        super().__init__(parent)
        self.editor = editor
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

            # 导出：打包成「只能玩、看不到编辑器」的独立文件夹
            self._player_exe = find_player_exe()
            self._ck_player = QCheckBox("附带播放器（对方双击就能玩）")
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
                self._ck_player.setText("未找到播放器：这次只能导出工程包")
                self._ck_player.setToolTip(
                    "用 PyInstaller 打包后的主程序导出，会自动附带播放器；"
                    "源码运行时需要旁边有可塑性记忆_播放器.exe。")
            lay.addWidget(self._ck_player)

        btns = QHBoxLayout()
        if not errors:
            b_play = QPushButton("▶ 试玩这部回忆")
            b_play.setObjectName("btnPrimary")
            b_play.clicked.connect(self._playtest)
            b_export = QPushButton("导出可玩包…")
            b_export.setObjectName("btnGhost")
            b_export.setToolTip("生成一个只含工程、素材和播放器的文件夹")
            b_export.clicked.connect(self._export)
            btns.addWidget(b_play)
            btns.addWidget(b_export)
        b_close = QPushButton("关闭")
        b_close.setObjectName("btnGhost")
        b_close.clicked.connect(self.reject)
        btns.addStretch(1)
        btns.addWidget(b_close)
        lay.addLayout(btns)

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
        if self._errors or not self._commit_skin():
            return
        dest = QFileDialog.getExistingDirectory(
            self, "选择导出位置（会在里面新建可玩包文件夹）",
            str(self.editor.project_path.parent.parent))
        if not dest:
            return
        with_player = bool(self._player_exe is not None and self._ck_player.isChecked())
        target = Path(dest) / f"{_package_dir_name(self.editor.project_path)}_可玩包"
        if target.exists():
            ret = QMessageBox.question(
                self, "已存在同名导出包",
                f"{target.name} 已经存在。\n继续会用新导出的内容替换它（旧包移入回收站）。",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ret != QMessageBox.Yes:
                return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        try:
            out = export_playable_package(
                self.editor.project_path, self.editor.model, dest,
                player_exe=(self._player_exe if with_player else None),
                overwrite=True)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(
                self, "导出失败",
                f"没有导出成功：\n{type(exc).__name__}：{exc}\n\n"
                "可以检查目标文件夹是否被占用、磁盘空间是否足够。")
            return
        QApplication.restoreOverrideCursor()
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
