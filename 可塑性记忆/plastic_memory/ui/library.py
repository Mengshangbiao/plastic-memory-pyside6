"""Project library and project management."""

from pathlib import Path
import datetime
import json
import shutil

from plastic_memory.constants import ACCENT_BRIGHT, FLOAT, FONT_UI, HAIRLINE, PANEL, TEXT_MAIN
from plastic_memory.core.graph import GraphModel, validate_game
from plastic_memory.qt import (
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QKeySequence,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QShortcut,
    QTimer,
    QVBoxLayout,
    QWidget,
    Qt,
)
from plastic_memory.services.project_io import project_name_error, send_folder_to_recycle
from plastic_memory.services.storage import save_json


class LibraryPage(QWidget):
    """工程选择器页面：两种模式。

    mode="play"（纷乱回忆）：双击游玩，可打开编辑；
    mode="make"（创造回忆）：双击/主按钮＝打开编辑，可新建；
    同一个列表，两种入口各自的默认动作不同。

    current_path：编辑器当前持有的工程（若有）——这部不允许在列表里删。
    """

    def __init__(self, parent, projects_root: Path, on_open, on_play, mode="play",
                 current_path=None, on_rename=None, on_back=None):
        super().__init__(parent)
        self.mode = mode
        self.root = Path(projects_root)
        self._on_open = on_open
        self._on_play = on_play
        self._on_rename = on_rename
        self._on_back = on_back
        self._current_path = str(current_path) if current_path else None
        self.setMinimumSize(520, 420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(48, 32, 48, 24)
        lay.setSpacing(14)

        # 标题栏：带返回按钮
        head = QHBoxLayout()
        b_back = QPushButton("← 返回")
        b_back.setObjectName("btnGhost")
        b_back.clicked.connect(self._go_back)
        head.addWidget(b_back)
        head.addStretch(1)
        lay.addLayout(head)

        t = QLabel("回忆的抽屉" if mode == "play" else "选择要继续制作的回忆")
        t.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:18px; font-weight:700; color:{TEXT_MAIN};")
        if mode == "play":
            sub_text = ("双击一部已完成的回忆直接游玩；连完开幕与结局后即可玩。存放在："
                        f"{self.root}")
        else:
            sub_text = ("双击或选「打开继续编辑」回到制作界面；也可以新建一部。存放在："
                        f"{self.root}")
        sub = QLabel(sub_text)
        sub.setWordWrap(True)
        sub.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#5C636B;")

        self._list = QListWidget()
        self._list.setStyleSheet(
            f"QListWidget {{ background:{PANEL}; border:1px solid {HAIRLINE};"
            " border-radius:4px; outline:none; font-family:'Microsoft YaHei UI';"
            f" font-size:14px; color:{TEXT_MAIN}; }}"
            f"QListWidget::item {{ height:52px; padding:6px 12px; border-radius:4px; }}"
            f"QListWidget::item:hover {{ background:{FLOAT}; }}"
            f"QListWidget::item:selected {{ background:rgba(92,141,255,0.18); color:{ACCENT_BRIGHT}; }}")
        # 双击：play 模式→游玩；make 模式→打开编辑
        self._list.itemDoubleClicked.connect(
            self._play_selected if mode == "play" else self._open_selected)
        # 右键：快捷「删除这部回忆…」
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._ctx_menu)
        QShortcut(QKeySequence("F2"), self, activated=self._rename_selected)
        self._refresh()

        box = QHBoxLayout()
        b_new = QPushButton("新建回忆")
        b_new.setObjectName("btnGhost")
        if mode == "play":
            b_main = QPushButton("▶ 游玩")
            b_main.setObjectName("btnPrimary")
            b_main.clicked.connect(self._play_selected)
            b_open = QPushButton("打开编辑")
            b_open.setObjectName("btnGhost")
            b_open.clicked.connect(self._open_selected)
        else:
            b_main = QPushButton("打开继续编辑")
            b_main.setObjectName("btnPrimary")
            b_main.clicked.connect(self._open_selected)
            b_open = QPushButton("▶ 试玩")
            b_open.setObjectName("btnGhost")
            b_open.clicked.connect(self._play_selected)
        b_ren = QPushButton("重命名")
        b_ren.setObjectName("btnGhost")
        b_ren.setToolTip("给选中的回忆改名（F2）；文件夹、素材、存档一起跟着改")
        b_ren.clicked.connect(self._rename_selected)
        b_del = QPushButton("删除回忆")
        b_del.setObjectName("btnDanger")
        b_del.setToolTip("把选中的项目文件夹移入回收站（素材与存档一并删除）")
        b_del.clicked.connect(self._delete_selected)
        self._b_del = b_del
        b_new.clicked.connect(self._new_project)
        box.addWidget(b_new)
        box.addWidget(b_main)
        box.addWidget(b_open)
        box.addStretch(1)
        box.addWidget(b_ren)
        box.addWidget(b_del)

        lay.addWidget(t)
        lay.addWidget(sub)
        lay.addWidget(self._list, 1)
        lay.addLayout(box)

    def _refresh(self):
        self._list.clear()
        self.root.mkdir(parents=True, exist_ok=True)
        self._n_projects = 0
        for fn in sorted(self.root.glob("*/project.json")):
            try:
                data = json.loads(fn.read_text("utf-8"))
                nodes = len(data.get("nodes", []))
                edges = len(data.get("edges", []))
                m = GraphModel()
                m.load_dict(data)
                errors, _warn = validate_game(m)
                playable = "✓ 可游玩" if not errors else "·未完成"
            except Exception:
                nodes = edges = 0
                playable = "·未完成"
            when = datetime.datetime.fromtimestamp(fn.stat().st_mtime).strftime("%m-%d %H:%M")
            item = QListWidgetItem(
                f"{fn.parent.name}    {playable}    节点{nodes} · 连线{edges}    保存于 {when}")
            item.setData(Qt.ItemDataRole.UserRole, str(fn))
            self._list.addItem(item)
            self._n_projects += 1
        if self._list.count() == 0:
            self._list.addItem("还没有回忆躺在这里。点「新建回忆」开始第一部作品。")
        if hasattr(self, "_b_del"):
            self._b_del.setEnabled(self._n_projects > 0)

    def _selected_path(self):
        item = self._list.currentItem()
        if not item:
            return None
        path = item.data(Qt.ItemDataRole.UserRole)
        return path or None

    def _go_back(self):
        """返回主菜单"""
        if self._on_back:
            self._on_back()

    def _play_selected(self, *_):
        path = self._selected_path()
        if not path:
            return
        try:
            m = GraphModel()
            m.load_dict(json.loads(Path(path).read_text("utf-8")))
            errors, _ = validate_game(m)
        except Exception:
            errors = ["工程文件读不出来。"]
        if errors:
            QMessageBox.information(
                self, "还不能游玩",
                "这部回忆还没连完：\n· " + "\n· ".join(errors[:4]) +
                "\n\n先「打开编辑」把开幕与结局连好吧。")
            return
        self._on_play(path)

    def _open_selected(self, *_):
        path = self._selected_path()
        if not path:
            return
        self._on_open(path)

    # make 模式下新建后直接进入编辑
    def _new_project(self):
        name, ok = QInputDialog.getText(self.window(), "新建回忆", "给这部回忆起个名字：")
        name = name.strip()
        if not ok or not name:
            return
        bad = set('\\/:*?"<>|') & set(name)
        if bad:
            QMessageBox.warning(self.window(), "新建回忆",
                                f"名字里不能包含这些字符：{''.join(sorted(bad))}")
            return
        fn = self.root / name / "project.json"
        if fn.exists():
            QMessageBox.warning(self.window(), "新建回忆", "这个名字已经有回忆在用了。")
            return
        fn.parent.mkdir(parents=True, exist_ok=True)
        m = GraphModel()
        GraphModel.ensure_opening(m)
        try:
            save_json(fn, m.to_dict(), backup=False)
        except Exception as exc:
            QMessageBox.warning(self.window(), "新建回忆", f"新工程没写进去：{exc}")
            return
        if self.mode == "make":
            self._on_open(str(fn))
        else:
            self._refresh()
            for i in range(self._list.count()):
                if self._list.item(i).data(Qt.ItemDataRole.UserRole) == str(fn):
                    self._list.setCurrentRow(i)
                    break

    # -- 删除工程 ---------------------------------------------------------
    def _ctx_menu(self, gp):
        item = self._list.itemAt(gp)
        if not item or not self._selected_path():
            return
        self._list.setCurrentItem(item)
        menu = QMenu(self)
        if self.mode == "play":
            menu.addAction("▶ 游玩").triggered.connect(self._play_selected)
            menu.addAction("打开编辑").triggered.connect(self._open_selected)
        else:
            menu.addAction("打开编辑").triggered.connect(self._open_selected)
            menu.addAction("▶ 试玩").triggered.connect(self._play_selected)
        menu.addSeparator()
        menu.addAction("重命名这部回忆…").triggered.connect(self._rename_selected)
        menu.addAction("用上一版备份恢复…").triggered.connect(self._restore_backup_selected)
        menu.addAction("删除这部回忆…").triggered.connect(self._delete_selected)
        menu.exec(self._list.viewport().mapToGlobal(gp))

    # -- 重命名工程 -------------------------------------------------------
    def _rename_selected(self, *_):
        path = self._selected_path()
        if not path:
            return
        old_name = Path(path).parent.name
        name, ok = QInputDialog.getText(
            self.window(), "重命名回忆", "给这部回忆起个新名字：",
            QLineEdit.EchoMode.Normal, old_name)
        if not ok:
            return
        self._rename_project_to(path, name)

    def _rename_project_to(self, path, new_name):
        """把工程文件夹改名；当前工程会通过 on_rename 回写编辑器路径。"""
        if not path:
            return False
        new_name = str(new_name or "").strip()
        err = project_name_error(new_name)
        if err:
            QMessageBox.warning(self.window(), "重命名回忆", err)
            return False
        old_dir = Path(path).parent
        new_dir = old_dir.parent / new_name
        if old_dir.name == new_dir.name:
            return False
        if not old_dir.exists():
            QMessageBox.warning(self.window(), "重命名回忆", f"找不到「{old_dir.name}」的文件夹。")
            return False
        if new_dir.exists():
            QMessageBox.warning(self.window(), "重命名回忆",
                                f"已经有一部回忆叫「{new_name}」了，换一个吧。")
            return False
        was_current = False
        if self._current_path:
            try:
                was_current = old_dir.samefile(Path(self._current_path).parent)
            except OSError:
                was_current = (str(old_dir) == str(Path(self._current_path).parent))
        try:
            old_dir.rename(new_dir)
        except Exception as exc:
            QMessageBox.critical(
                self.window(), "重命名失败",
                f"文件夹没能改名：{exc}\n\n可能被别的程序占用，或没有权限。")
            return False
        new_path = new_dir / "project.json"
        if was_current:
            self._current_path = str(new_path)
            if self._on_rename is not None:
                try:
                    self._on_rename(old_dir, new_dir)
                except Exception:
                    pass
        self._refresh()
        for i in range(self._list.count()):
            if self._list.item(i).data(Qt.ItemDataRole.UserRole) == str(new_path):
                self._list.setCurrentRow(i)
                break
        QMessageBox.information(
            self.window(), "已改名",
            f"「{old_dir.name}」已改名为「{new_dir.name}」。\n"
            "素材、存档、备份都跟着一起搬了。")
        return True

    def _restore_backup_selected(self):
        """用同目录的 project.json.bak 覆盖工程（当前文件先另存为 .broken-时间戳）。"""
        path = self._selected_path()
        if not path:
            return
        fn = Path(path)
        name = fn.parent.name
        if self._current_path:
            try:
                if fn.parent.samefile(Path(self._current_path).parent):
                    QMessageBox.information(
                        self.window(), "先切走",
                        f"「{name}」正在编辑器里开着。\n"
                        "先切到别的回忆（或保存并退出），再回来恢复备份。")
                    return
            except OSError:
                pass
        bak = fn.with_name(fn.name + ".bak")
        if not bak.exists():
            QMessageBox.information(
                self.window(), "没有上一版",
                f"「{name}」还没有备份（.bak）。\n每次保存后才会留下上一版。")
            return
        try:
            fresh = GraphModel()
            dropped = fresh.load_dict(json.loads(bak.read_text("utf-8")))
        except Exception as exc:
            QMessageBox.warning(
                self.window(), "备份也读不出来",
                f"「{name}」的 .bak 不是有效的工程文件：\n{exc}\n\n没有改动任何东西。")
            return
        extra = (f"\n\n备份里有 {len(dropped)} 条连线不符合现行规则，恢复后会被忽略。"
                 if dropped else "")
        ret = QMessageBox.question(
            self.window(), "从上一版恢复",
            f"用上一版备份覆盖「{name}」的工程文件吗？{extra}\n\n"
            f"当前文件会先另存为 {fn.stem}.broken-时间戳{fn.suffix}，不会丢。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ret != QMessageBox.Yes:
            return
        try:
            if fn.exists():
                stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
                shutil.copy2(fn, fn.with_name(f"{fn.stem}.broken-{stamp}{fn.suffix}"))
            save_json(fn, fresh.to_dict(), backup=False)
        except Exception as exc:
            QMessageBox.warning(self.window(), "恢复失败", f"写回工程文件失败：\n{exc}")
            return
        row = self._list.currentRow()
        self._refresh()
        if self._list.count():
            self._list.setCurrentRow(min(row, self._list.count() - 1))
        QMessageBox.information(self.window(), "已恢复", f"「{name}」已回到上一版。")

    def _delete_selected(self, *_):
        """删除选中工程：整个项目文件夹移入回收站。

        三重防护：正在编辑的工程不许删（先切走）；中文确认框默认聚焦
        「先留着」；删除走系统回收站而非永久抹除，误删可找回。
        """
        path = self._selected_path()
        if not path:
            return
        item = self._list.currentItem()
        desc = item.text() if item else ""
        name = Path(path).parent.name
        if self._current_path:
            try:
                if Path(path).parent.samefile(Path(self._current_path).parent):
                    self._warn_busy(name)
                    return
            except OSError:
                pass
        if not self._confirm_delete(name, desc):
            return
        row = self._list.currentRow()
        if not send_folder_to_recycle(Path(path).parent):
            self._msg_fail(name)
            return
        self._refresh()
        if self._list.count():
            self._list.setCurrentRow(min(row, self._list.count() - 1))

    def _warn_busy(self, name):
        """选中的正是编辑器里开着的工程：拒绝删除（测试可覆盖）。"""
        QMessageBox.warning(
            self.window(), "不能删除",
            f"「{name}」正在编辑器里开着。\n先切换到别的回忆，再回来删它。")

    def _confirm_delete(self, name, desc):
        """删除确认框；默认聚焦「先留着」，删除是破坏性动作（测试可覆盖）。"""
        box = QMessageBox(self.window())
        box.setWindowTitle("删除回忆")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(f"确定删除「{name}」？\n\n{desc}\n\n"
                    "整个项目文件夹（含导入的素材与存档）将移入回收站，\n"
                    "想反悔可以从回收站找回来。")
        box.addButton("删除", QMessageBox.ButtonRole.DestructiveRole)
        b_no = box.addButton("先留着", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(b_no)
        box.exec()
        return box.clickedButton() is not None and \
            box.clickedButton().text() == "删除"

    def _msg_fail(self, name):
        """移入回收站失败：报错且不动任何数据（测试可覆盖）。"""
        QMessageBox.critical(
            self.window(), "删除失败",
            f"「{name}」没能移入回收站（文件夹可能被其他程序占用）。\n"
            "没有删除任何东西。")


# 保留旧的 Dialog 类作为向后兼容包装
class LibraryDialog(QDialog):
    """向后兼容的弹窗包装，内部使用 LibraryPage"""

    def __init__(self, parent, projects_root: Path, on_open, on_play, mode="play",
                 current_path=None, on_rename=None):
        super().__init__(parent)
        self.setWindowTitle("纷乱回忆" if mode == "play" else "创造回忆 · 选择历史项目")
        self.setMinimumSize(520, 420)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        # 包装 on_open 和 on_play，调用后自动关闭对话框
        def _wrap_open(path):
            self.accept()
            QTimer.singleShot(0, parent or self, lambda: on_open(path))

        def _wrap_play(path):
            self.accept()
            QTimer.singleShot(0, parent or self, lambda: on_play(path))

        def _wrap_back():
            self.reject()

        self._page = LibraryPage(
            self, projects_root, _wrap_open, _wrap_play, mode,
            current_path, on_rename, _wrap_back
        )
        lay.addWidget(self._page)

    def __getattr__(self, name):
        page = self.__dict__.get("_page")
        if page is not None:
            return getattr(page, name)
        raise AttributeError(name)

    def __setattr__(self, name, value):
        page = self.__dict__.get("_page")
        if page is not None and name != "_page" and hasattr(page, name):
            setattr(page, name, value)
            return
        super().__setattr__(name, value)

    def __delattr__(self, name):
        page = self.__dict__.get("_page")
        if page is not None and name != "_page" and name in page.__dict__:
            delattr(page, name)
            return
        super().__delattr__(name)
