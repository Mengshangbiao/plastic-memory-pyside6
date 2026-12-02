"""Application windows and editor/player composition."""

from pathlib import Path
import datetime
import sys

from plastic_memory import paths
from plastic_memory.ai.workers import AiStoryWorker
from plastic_memory.diagnostics import _trace
from plastic_memory.fonts import ensure_title_font
from plastic_memory.qt import QApplication, QMainWindow, QMessageBox, QStackedWidget, QTimer
from plastic_memory.runtime.player import PlayerPage
from plastic_memory.services.assets import AssetManager
from plastic_memory.services.audio import AudioBus
from plastic_memory.services.matting import MattingWorker
from plastic_memory.services.storage import load_settings, save_settings
from plastic_memory.ui.editor import EditorPage
from plastic_memory.ui.library import LibraryDialog, LibraryPage
from plastic_memory.ui.menu import MainMenu
from plastic_memory.ui.settings import SettingsDialog
from plastic_memory.ui.theme import QSS, _apply_dark_palette


class PlayerHost(QMainWindow):
    """播放器外壳：只建游玩页，不构造菜单与编辑器。

    `--play <工程>` 用它启动；导出的可玩包里 game.exe 走的也是这条路。
    """

    def __init__(self, project_path):
        super().__init__()
        self.player_only = True
        self.setWindowTitle("可塑性记忆")
        self.settings = load_settings()
        self.audio = AudioBus(self.settings, self)
        self.player = PlayerPage(self)
        self.setCentralWidget(self.player)
        self.resize(1280, 720)
        self._path = str(project_path)
        if self.settings.get("fullscreen"):
            self.showFullScreen()
        QTimer.singleShot(0, self._open_game)

    def _open_game(self):
        self.player.load(self._path)
        self.setWindowTitle(f"可塑性记忆 · {Path(self._path).parent.name}")

    # -- 游玩页只依赖这几个壳能力 ------------------------------------------
    def to_menu(self):
        self.close()

    def shell_apply_fullscreen(self, on):
        if on:
            self.showFullScreen()
        else:
            self.showNormal()
        if self.player is not None:
            self.player._fit_stage()

    def closeEvent(self, e):
        if self.audio is not None:
            self.audio.stop_all()
        super().closeEvent(e)


def run_player(project_path):
    """只以播放器身份启动：参数可以是 project.json，也可以是工程文件夹。"""
    app = QApplication.instance() or QApplication(sys.argv)
    _apply_dark_palette(app)
    app.setStyleSheet(QSS)
    ensure_title_font()                    # 内置得意黑（标题文字用）
    p = Path(project_path)
    if p.is_dir():
        p = p / "project.json"
    if not p.is_file():
        QMessageBox.critical(None, "打不开这部回忆",
                             f"找不到工程文件：\n{project_path}")
        return 1
    host = PlayerHost(p)
    host.show()
    if host.settings.get("fullscreen"):
        host.showFullScreen()
    return app.exec()


class Shell(QMainWindow):
    def __init__(self):
        super().__init__()
        ensure_title_font()                    # 内置得意黑（标题文字用）
        self.setWindowTitle("可塑性记忆")
        self.resize(1120, 720)
        self.settings = self._load_settings()
        # 记录本次打开时间：首页状态栏「LAST」显示上次启动时刻（键不存在时补默认键）
        self.settings.setdefault("last_open", "—")
        self.settings["last_open"] = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        try:
            save_settings(self.settings)
        except Exception as exc:
            # 上次启动时间属于辅助数据；记录失败，仍允许用户打开应用。
            _trace(f"启动时间未保存：{type(exc).__name__}：{exc}")
        self.audio = AudioBus(self.settings, self)     # 全局音频总线（音量随设置）

        # 存放保存文件的文件夹：启动即建好，随时可见可用
        (paths.data_root() / "projects" / "default").mkdir(parents=True, exist_ok=True)

        self.stack = QStackedWidget()
        self.menu = MainMenu(self)
        self.editor = EditorPage(self)
        self.player = PlayerPage(self)

        # 纷乱回忆和创造回忆页面
        self.library_play = LibraryPage(
            self, paths.data_root() / "projects",
            self.open_editor, self.open_player, mode="play",
            on_rename=self.on_project_renamed, on_back=self.to_menu
        )
        self.library_make = LibraryPage(
            self, paths.data_root() / "projects",
            self.open_editor, self.open_player, mode="make",
            on_rename=self.on_project_renamed, on_back=self.to_menu
        )

        # 节点预览页面（占位，实际在需要时创建）
        self.node_preview = None

        self.stack.addWidget(self.menu)
        self.stack.addWidget(self.editor)
        self.stack.addWidget(self.player)
        self.stack.addWidget(self.library_play)
        self.stack.addWidget(self.library_make)
        self.setCentralWidget(self.stack)

        if self.settings.get("fullscreen"):
            self.showFullScreen()
        # 可选依赖（抠图引擎）缺了就问一句：等窗口画出来再问，别挡着启动
        QTimer.singleShot(1200, self._maybe_offer_deps)

    def _maybe_offer_deps(self):
        """启动时问一次要不要装抠图引擎；已经装好就不再问。"""
        if getattr(self, "_deps_asked", False):
            return
        self._deps_asked = True
        # 自检/截图是无人值守跑的，弹一个模态框会把它挂在这里
        if any(flag in sys.argv for flag in ("--smoke", "--interact", "--screenshot")):
            return
        try:
            from plastic_memory.ui.deps_dialog import ask_then_install
            ask_then_install(self)
        except Exception as exc:
            _trace(f"抠图依赖询问跳过：{type(exc).__name__}：{exc}")

    def _load_settings(self):
        return load_settings()

    def shell_apply_fullscreen(self, on):
        if on:
            self.showFullScreen()
        else:
            self.showNormal()
        # 全屏切换常发生在菜单/设置页（游玩页隐藏），隐藏页收不到可靠
        # resize：这里立即让游玩页按新尺寸重新铺满，等切回游玩页即正常
        if self.player is not None:
            self.player._fit_stage()

    # -- 页面切换 -----------------------------------------------------------
    def open_editor(self, path=None):
        # QPushButton.clicked 会自动传入 checked=False（bool），必须归一化，
        # 否则 Path(False) 抛 TypeError、槽函数静默中断，按钮就“点不开”
        if isinstance(path, bool) or not path:
            path = None
        self.editor.reload_project(path)
        self.stack.setCurrentWidget(self.editor)
        self.setWindowTitle("可塑性记忆 · 创造回忆")

    def to_menu(self):
        self.stack.setCurrentWidget(self.menu)
        self.setWindowTitle("可塑性记忆")

    def open_library(self):
        """纷乱回忆：切换到游玩库页面"""
        self.library_play._current_path = str(self.editor.project_path) if self.editor.project_path else None
        self.library_play._refresh()
        self.stack.setCurrentWidget(self.library_play)
        self.setWindowTitle("可塑性记忆 · 纷乱回忆")

    def open_make(self):
        """创造回忆：切换到制作库页面"""
        self.library_make._current_path = str(self.editor.project_path) if self.editor.project_path else None
        self.library_make._refresh()
        self.stack.setCurrentWidget(self.library_make)
        self.setWindowTitle("可塑性记忆 · 创造回忆")

    def on_project_renamed(self, old_dir, new_dir):
        """工程文件夹改名后，把编辑/游玩页持有的旧路径换掉。"""
        old_dir, new_dir = Path(old_dir), Path(new_dir)
        self.editor.on_project_renamed(old_dir, new_dir)
        try:
            if self.player is not None and self.player.project_path is not None:
                if Path(self.player.project_path).parent == old_dir:
                    self.player.project_path = new_dir / "project.json"
                    self.player.assets = AssetManager(self.player.project_path)
        except Exception:
            pass

    def open_player(self, path=None):
        if isinstance(path, bool) or not path:
            path = None
        if path is None:
            path = self.editor.project_path
        self.stack.setCurrentWidget(self.player)
        self.setWindowTitle("可塑性记忆 · 游玩")
        self.player.load(path)

    def open_node_preview(self, plan, errs=None):
        """打开节点预览页面"""
        from plastic_memory.ui.node_preview import NodePreviewPage
        from plastic_memory.ui.node_insert_helper import insert_plan_to_canvas

        # 创建或更新节点预览页面
        if self.node_preview is not None:
            # 移除旧页面
            self.stack.removeWidget(self.node_preview)
            self.node_preview.deleteLater()

        def on_insert(plan):
            """插入节点到画布"""
            result = insert_plan_to_canvas(self.editor, plan)
            skipped = result.get("skipped", [])
            n_nodes = len(result.get("id_map", {}))
            n_edges = len(plan.get("edges", [])) - len(skipped)

            self.editor.say(
                f"AI 已插入 {n_nodes} 个节点、{n_edges} 条连线。"
                + ("演出与细节请继续用编辑器完善。" if not skipped else
                   f"有 {len(skipped)} 条连线被规则拦下：{'；'.join(skipped[:3])}")
            )
            # 切换回编辑器
            self.stack.setCurrentWidget(self.editor)
            self.setWindowTitle("可塑性记忆 · 创造回忆")

        def on_back():
            """返回编辑器"""
            self.stack.setCurrentWidget(self.editor)
            self.setWindowTitle("可塑性记忆 · 创造回忆")

        self.node_preview = NodePreviewPage(
            self, self.editor, plan,
            on_back=on_back,
            on_insert=on_insert
        )
        self.stack.addWidget(self.node_preview)
        self.stack.setCurrentWidget(self.node_preview)
        self.setWindowTitle("可塑性记忆 · 节点预览")

    def open_settings(self):
        SettingsDialog(self, self.settings).exec()

    def closeEvent(self, e):
        MattingWorker.wait_all()      # 在跑的 AI 抠图线程短暂收尾，防退出崩溃
        AiStoryWorker.wait_all(2000)  # AI 剧情任务同样收尾（弹窗模态期间通常无任务）
        if self.editor.dirty:
            ret = QMessageBox.question(
                self, "可塑性记忆",
                "有未保存的修改。要在离开前把回忆收好吗？",
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
                QMessageBox.Save)
            if ret == QMessageBox.Save:
                if not self.editor.save_project(silent=True):
                    e.ignore()          # 存不上就别关，别把回忆关没了
                    return
            elif ret == QMessageBox.Cancel:
                e.ignore()
                return
        super().closeEvent(e)
