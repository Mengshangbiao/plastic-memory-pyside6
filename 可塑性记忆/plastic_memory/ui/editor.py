"""Project editor, stage overview, undo history, and autosave."""

from pathlib import Path
import datetime
import json
import hashlib
import shutil

from plastic_memory import paths
from plastic_memory.ai.cards import card_aliases, card_from_entry
from plastic_memory.constants import (
    ACCENT_BRIGHT,
    FLOAT,
    FONT_UI,
    HAIRLINE,
    NARRATOR,
    PANEL,
    TEXT_MAIN,
    TEXT_SUB,
    UNDO_LIMIT,
)
from plastic_memory.core.graph import GraphModel, sibling_options
from plastic_memory.diagnostics import _trace
from plastic_memory.qt import (
    QColor,
    QDialog,
    QFileDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QInputDialog,
    QKeySequence,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPropertyAnimation,
    QPushButton,
    QShortcut,
    QTimer,
    QVBoxLayout,
    QWidget,
    Qt,
)
from plastic_memory.services.assets import AssetManager
from plastic_memory.services.storage import save_json
from plastic_memory.ui.ai_dialogs import AiStoryDialog, DirectorDialog, PainterDialog
from plastic_memory.ui.character_cards import CharacterCardDialog
from plastic_memory.ui.assets import ImportDialog
from plastic_memory.ui.flow import FlowScene, FlowView, GhostPreview, ToolList
from plastic_memory.ui.library import LibraryDialog
from plastic_memory.ui.publishing import GameBuildDialog
from plastic_memory.ui.stage_editor import StageEditor
from plastic_memory.ui.voice_batch import VoiceBatchDialog
from plastic_memory.ui.story_dialogs import (
    ChoiceCondDialog,
    ChoiceEditDialog,
    EventPropsDialog,
    SegPropsDialog,
    SegTextEditDialog,
    TextEditorDialog,
)


class StageHubDialog(QDialog):
    """演出总览：文本编辑完成后进入；双击段落进演出编辑，右键再编辑文本/属性。"""

    def __init__(self, parent, editor, nid):
        super().__init__(parent)
        self.editor = editor
        self.model = editor.model
        self.nid = nid
        node = self.model.nodes[nid]
        self.setWindowTitle(f"演出总览 · {node['label']}")
        self.setMinimumSize(560, 420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 24, 14)
        lay.setSpacing(10)

        t = QLabel(f"演出总览 · {node['label']}")
        t.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:16px; font-weight:700; color:{TEXT_MAIN};")
        self._t = t
        tip = QLabel("双击段落进入演出编辑（图片与运动）；右键可再编辑文本或设置段落属性。")
        tip.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#5C636B;")
        lay.addWidget(t)
        lay.addWidget(tip)

        self._list = QListWidget()
        self._list.setStyleSheet(
            f"QListWidget {{ background:{PANEL}; border:1px solid {HAIRLINE};"
            " border-radius:4px; outline:none; font-family:'Microsoft YaHei UI';"
            f" font-size:13px; color:{TEXT_MAIN}; }}"
            f"QListWidget::item {{ height:44px; padding-left:12px; border-radius:4px; }}"
            f"QListWidget::item:hover {{ background:{FLOAT}; }}"
            f"QListWidget::item:selected {{ background:rgba(92,141,255,0.18); color:{ACCENT_BRIGHT}; }}")
        self._list.itemDoubleClicked.connect(self._edit_stage)
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self._list, 1)

        self._empty_hint = QLabel(
            "还没有段落——点下方「编写/再编辑文本…」写下第一段，写完后双击它编辑演出。")
        self._empty_hint.setWordWrap(True)
        self._empty_hint.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:12px; color:#E0C46C; background:transparent;")
        lay.addWidget(self._empty_hint)
        self._refresh()

        box = QHBoxLayout()
        b_text = QPushButton("编写/再编辑文本…")
        b_text.setObjectName("btnPrimary")
        b_text.clicked.connect(self._edit_texts)
        b_event = QPushButton("背景图与音效…")
        b_event.setObjectName("btnGhost")
        b_event.clicked.connect(self._event_props)
        b_done = QPushButton("完成")
        b_done.setObjectName("btnGhost")
        b_done.clicked.connect(self.accept)
        box.addWidget(b_text)
        box.addWidget(b_event)
        box.addStretch(1)
        box.addWidget(b_done)
        lay.addLayout(box)

    def _refresh(self):
        node = self.model.nodes[self.nid]
        segs = node.get("segments", [])
        self._list.clear()
        for i, seg in enumerate(segs):
            has_stage = bool((seg.get("stage") or {}).get("images"))
            txt = seg.get("text", "")
            show = txt if len(txt) <= 24 else txt[:24] + "…"
            mark = "  ✓ 已编辑演出" if has_stage else "（双击编辑演出）"
            self._list.addItem(f"{i + 1}. {seg.get('char', NARRATOR)}：{show}{mark}")
        self._empty_hint.setVisible(not segs)
        self._t.setText(f"演出总览 · {node['label']} · 共 {len(segs)} 段")

    def _edit_texts(self):
        """从总览回到文本编辑；完成后刷新列表（不串联再开总览，避免套娃）。"""
        dlg = TextEditorDialog(self, self.editor, self.nid)
        if dlg.exec():
            self._refresh()

    def _edit_stage(self, item):
        i = self._list.row(item)
        node = self.model.nodes[self.nid]
        if not (0 <= i < len(node.get("segments", []))):
            return
        dlg = StageEditor(self, self.editor, {"kind": "seg", "nid": self.nid, "index": i})
        dlg.exec()
        self._refresh()

    def _menu(self, pos):
        item = self._list.itemAt(pos)
        if item is None:
            return
        i = self._list.row(item)
        node = self.model.nodes[self.nid]
        segs = node.get("segments", [])
        if not (0 <= i < len(segs)):
            return
        seg = segs[i]
        menu = QMenu(self)
        menu.addAction("再编辑这段文本").triggered.connect(lambda: self._edit_text(i, seg))
        menu.addAction("段落属性（背景音乐/文字速度/人物音）…").triggered.connect(
            lambda: self._seg_props(i, seg))
        menu.addAction("编辑演出（同双击）").triggered.connect(
            lambda: self._edit_stage(self._list.item(i)))
        menu.exec(self._list.mapToGlobal(pos))

    def _edit_text(self, i, seg):
        dlg = SegTextEditDialog(self, self.model, seg)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            char, text = dlg.values()
            if text:
                seg["char"], seg["text"] = char, text
                self.editor.mark_dirty()
                self._refresh()

    def _seg_props(self, i, seg):
        node = self.model.nodes[self.nid]
        dlg = SegPropsDialog(self, self.editor, node, seg)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            dlg.apply_to(seg)
            self.editor.mark_dirty()

    def _event_props(self):
        node = self.model.nodes[self.nid]
        dlg = EventPropsDialog(self, self.editor, node)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            dlg.apply_to(node)
            self.editor.mark_dirty()


class EditorPage(QWidget):
    def __init__(self, shell):
        super().__init__(shell)
        self.shell = shell
        self.dirty = False
        self.model = GraphModel()
        self.project_path = paths.default_project_file()   # 当前工程文件（可在纷乱回忆中切换）
        self.assets = AssetManager(self.project_path)   # 当前工程素材库
        self._ghost = None          # 工具栏拖放幽灵预览
        self._ghost_type = None
        self._backup_locked = False  # 工程读坏过一次：下次保存别再覆盖好备份
        self._disk_fingerprint = None
        self._save_conflict = False
        self._undo_stack = []        # 快照式撤销：每次改动攒成一步，栈里放改动前的快照
        self._redo_stack = []
        self._undo_last = "{}"
        self._saved_snapshot = "{}"  # 上次落盘时的快照，用来判断「真的还有改动吗」
        self._undo_suspend = 0
        self._undo_timer = QTimer(self)
        self._undo_timer.setSingleShot(True)
        self._undo_timer.setInterval(600)      # 停手 0.6 秒算一步（拖动/连点合成一步）
        self._undo_timer.timeout.connect(self._commit_undo)
        self._message_timer = QTimer(self)
        self._message_timer.setSingleShot(True)
        self._message_timer.timeout.connect(self._clear_message)
        self._build()
        self.model.on_change.append(lambda: self.refresh_status())
        self.model.on_change.append(self._note_change)
        self.reload_project()

        self._autosave = QTimer(self)
        self._autosave.timeout.connect(self._autosave_tick)
        self._autosave.start(120_000)

        QShortcut(QKeySequence("Ctrl+S"), self, activated=lambda: self.save_project())

        def _bind(key, fn):
            # 只在编辑页获得焦点时生效：弹窗/播放页里按 Ctrl+Z 不会误改画布
            sc = QShortcut(key, self)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)

        _bind(QKeySequence.StandardKey.Undo, self.undo)
        _bind(QKeySequence.StandardKey.Redo, self.redo)
        # Ctrl+Shift+Z 交给画布自己处理：QGraphicsView 会把注册成快捷方式的
        # 带 Shift 组合吞掉，反而两边都不触发（FlowView.keyPressEvent 里有兜底）

    # -- 布局 -------------------------------------------------------------
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 顶栏
        top = QFrame()
        top.setFixedHeight(46)
        top.setStyleSheet(
            f"QFrame {{ background:{PANEL}; border-bottom:1px solid {HAIRLINE}; }}")
        tl = QHBoxLayout(top)
        tl.setContentsMargins(16, 6, 16, 6)
        title = QLabel("创造回忆 · 未命名回忆")
        title.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:15px; font-weight:600; color:{TEXT_MAIN}; background:transparent;")
        self._title = title
        self._dirty_dot = QLabel("● 未保存")
        self._dirty_dot.setStyleSheet("color:#FF5C5C; font-size:11px; background:transparent;")
        self._dirty_dot.hide()
        tl.addWidget(title)
        tl.addWidget(self._dirty_dot)
        tl.addSpacing(6)
        self._btn_undo = QPushButton("↶")
        self._btn_redo = QPushButton("↷")
        for b, tip, fn in ((self._btn_undo, "撤销（Ctrl+Z）", self.undo),
                           (self._btn_redo, "重做（Ctrl+Y；画布上也可 Ctrl+Shift+Z）", self.redo)):
            b.setFixedSize(30, 26)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(tip)
            b.setEnabled(False)
            b.setStyleSheet(
                "QPushButton { border:none; background:transparent; color:#C9CED6;"
                " font-size:15px; font-family:'Microsoft YaHei UI'; }"
                "QPushButton:hover { color:#8FB4FF; }"
                "QPushButton:disabled { color:#4A4F57; }")
            b.clicked.connect(fn)
            tl.addWidget(b)
        tl.addStretch(1)
        btn_open = QPushButton("打开其他回忆…")
        btn_open.setObjectName("btnGhost")
        btn_open.setToolTip("切换到历史项目继续编辑（当前未保存会先保存）")
        btn_open.clicked.connect(self.open_other_project)
        btn_ai = QPushButton("🧠 AI 剧情助手")
        btn_ai.setObjectName("btnGhost")
        btn_ai.setToolTip(
            "贴一段自由文本，AI 梳理成「故事线.md」；\n"
            "照文件里的修改指南改好后，AI 直接生成剧情节点插入画布。\n"
            "需在 设置→AI 工作台→编剧 AI 填入 Key。")
        btn_ai.clicked.connect(self.open_ai_story)
        btn_dir = QPushButton("AI 导演")
        btn_dir.setObjectName("btnGhost")
        btn_dir.setToolTip(
            "把故事线排成分场/分镜：可选「只用已导入素材」或「允许画师补素材」。\n"
            "需在 设置→AI 工作台→导演 AI 填入 Key。")
        btn_dir.clicked.connect(self.open_director)
        btn_paint = QPushButton("AI 画师")
        btn_paint.setObjectName("btnGhost")
        btn_paint.setToolTip(
            "用千问生成背景/人物/道具并入库；立绘和道具可自动抠图。\n"
            "需在 设置→AI 工作台→画师 AI 填入 Key。")
        btn_paint.clicked.connect(self.open_painter)
        btn_card = QPushButton("角色卡")
        btn_card.setObjectName("btnGhost")
        btn_card.setToolTip(
            "人物的外观、想要、怕、底线、表情。\\n"
            "画师生成人物图时读的就是这里，同一角色才画得一致。")
        btn_card.clicked.connect(self.open_cards)
        btn_voice = QPushButton("配音…")
        btn_voice.setObjectName("btnGhost")
        btn_voice.setToolTip(
            "按角色卡的音色，把整份剧情的台词批量合成成语音。\\n"
            "同一句台词只合成一次，改过的台词才重新生成。")
        btn_voice.clicked.connect(self.open_voice_batch)
        btn_build = QPushButton("创建游戏…")
        btn_build.clicked.connect(self.build_game)
        tl.addWidget(btn_open)
        tl.addWidget(btn_ai)
        tl.addWidget(btn_dir)
        tl.addWidget(btn_paint)
        tl.addWidget(btn_card)
        tl.addWidget(btn_voice)
        tl.addWidget(btn_build)
        root.addWidget(top)

        # 主体：左栏（可收起） + 画布
        body = QHBoxLayout()
        body.setContentsMargins(12, 12, 12, 12)
        body.setSpacing(12)

        left = QVBoxLayout()
        left.setSpacing(8)
        head = QHBoxLayout()
        self._lbl_tool = QLabel("方块")
        self._lbl_tool.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4; background:transparent;")
        self._btn_collapse = QPushButton("◀")
        self._btn_collapse.setFixedSize(26, 24)
        self._btn_collapse.setCursor(Qt.PointingHandCursor)
        self._btn_collapse.setToolTip("收起 / 展开面板")
        self._btn_collapse.setStyleSheet(
            "QPushButton { border:none; color:#A5546C; font-size:13px;"
            " background:transparent; font-family:'Microsoft YaHei UI'; }"
            "QPushButton:hover { color:#8FB4FF; }")
        self._btn_collapse.clicked.connect(self._toggle_panel)
        head.addWidget(self._lbl_tool)
        head.addStretch(1)
        head.addWidget(self._btn_collapse)
        self.tools = ToolList(self._place_from_toolbar)
        self.tools.placing.connect(self._on_placing)
        self.tools.placed.connect(self._on_placed)
        self.tools.place_cancel.connect(self._hide_ghost)
        hint = QLabel("按住拖到画布松手放置 · 双击置于中央\n双击事件/结局编写剧情 · 双击选项编提问与按钮文字\n双击开幕制作开始界面 · 拉线靠近方块自动吸附")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        self._left_stack = QWidget()
        ls = QVBoxLayout(self._left_stack)
        ls.setContentsMargins(0, 0, 0, 0)
        ls.setSpacing(8)
        ls.addWidget(self.tools)
        ls.addWidget(hint)
        left.addLayout(head)
        left.addWidget(self._left_stack)
        left.addStretch(1)
        # 左下角窗口：导入 / 保存并退出（可开闭）
        bottom_head = QHBoxLayout()
        self._lbl_io = QLabel("素材与存档")
        self._lbl_io.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4; background:transparent;")
        self._btn_io = QPushButton("▲")
        self._btn_io.setFixedSize(26, 24)
        self._btn_io.setCursor(Qt.PointingHandCursor)
        self._btn_io.setToolTip("收起 / 展开左下面板")
        self._btn_io.setStyleSheet(
            "QPushButton { border:none; color:#A5546C; font-size:13px;"
            " background:transparent; font-family:'Microsoft YaHei UI'; }"
            "QPushButton:hover { color:#8FB4FF; }")
        self._btn_io.clicked.connect(self._toggle_io_panel)
        bottom_head.addWidget(self._lbl_io)
        bottom_head.addStretch(1)
        bottom_head.addWidget(self._btn_io)
        self._io_stack = QWidget()
        io = QVBoxLayout(self._io_stack)
        io.setContentsMargins(0, 0, 0, 0)
        io.setSpacing(8)
        b_import = QPushButton("导入素材…")
        b_import.setObjectName("btnPrimary")
        b_import.setToolTip("背景音/点击音/人物音/特殊音效/背景图/人物图/物品图")
        b_import.clicked.connect(self.import_assets)
        b_save = QPushButton("保存并退出")
        b_save.clicked.connect(self.save_and_exit)
        io.addWidget(b_import)
        io.addWidget(b_save)
        left.addLayout(bottom_head)
        left.addWidget(self._io_stack)
        left.setContentsMargins(0, 0, 0, 0)

        self.scene = FlowScene(self.model, self)
        self.view = FlowView(self.scene)

        body.addLayout(left)
        body.addWidget(self.view, 1)
        body.addWidget(self._build_char_panel())
        root.addLayout(body, 1)

        # 底部全局状态栏：计数与提示贴近视线动线，不再占用左栏
        status = QFrame()
        # 状态栏同时承载「适应画布 / 删除选中」按钮：只给最小高度、不写死，
        # 让 125%/150% 缩放下按按钮 sizeHint 自动长高，避免文字被裁。
        status.setMinimumHeight(44)
        status.setStyleSheet(
            f"QFrame {{ background:{PANEL}; border-top:1px solid rgba(255,255,255,0.12); }}")
        sl = QHBoxLayout(status)
        sl.setContentsMargins(16, 6, 16, 6)
        self._counts = QLabel("节点 0 · 连线 0")
        self._counts.setObjectName("counts")
        self._msg = QLabel("双击事件方块，开始编写你的故事。")
        self._msg.setObjectName("msg")
        sl.addWidget(self._counts)
        sl.addSpacing(18)
        sl.addWidget(self._msg, 1)
        self._conflict_reload = QPushButton("保留草稿并重载")
        self._conflict_reload.clicked.connect(self._reload_external)
        self._conflict_copy = QPushButton("另存工程…")
        self._conflict_copy.clicked.connect(self._save_copy)
        for button in (self._conflict_reload, self._conflict_copy):
            button.hide()
            sl.addWidget(button)
        self._btn_fit = QPushButton("适应画布")
        self._btn_fit.setObjectName("btnGhost")
        self._btn_fit.clicked.connect(self.view.fit_nodes)
        sl.addWidget(self._btn_fit)
        self._btn_delete_selection = QPushButton("删除选中")
        self._btn_delete_selection.setObjectName("btnGhost")
        self._btn_delete_selection.setToolTip("右键拖动框选节点或连线，再点击这里或按 Delete。")
        self._btn_delete_selection.setEnabled(False)
        self._btn_delete_selection.clicked.connect(self.scene.delete_selection)
        self.scene.selectionChanged.connect(self._refresh_delete_selection)
        sl.addWidget(self._btn_delete_selection)
        root.addWidget(status)

        self._toast = QLabel(self)
        self._toast.setStyleSheet(
            f"background:{FLOAT}; color:{TEXT_MAIN}; border:1px solid {HAIRLINE}; border-radius:4px;"
            f"padding:6px 14px; font-family:'{FONT_UI}'; font-size:12px;")
        self._toast.hide()
        self._effect = QGraphicsOpacityEffect(self._toast)
        self._toast.setGraphicsEffect(self._effect)

    def _place_from_toolbar(self, ntype, center=False):
        if center:
            c = self.view.mapToScene(self.view.viewport().rect().center())
            self.scene.add_node_at(ntype, c)

    def _toggle_panel(self):
        collapsed = self._left_stack.isVisible()
        self._left_stack.setVisible(not collapsed)
        self._lbl_tool.setVisible(not collapsed)
        self._btn_collapse.setText("▶" if collapsed else "◀")

    def _toggle_io_panel(self):
        collapsed = self._io_stack.isVisible()
        self._io_stack.setVisible(not collapsed)
        self._lbl_io.setVisible(not collapsed)
        self._btn_io.setText("▼" if collapsed else "▲")

    def _toggle_char_panel(self):
        collapsed = self._char_body.isVisible()
        self._char_body.setVisible(not collapsed)
        self._btn_char_collapse.setText("◀" if collapsed else "▶")

    # -- 工具栏拖放：幽灵预览与落点 ---------------------------------------
    def _on_placing(self, ntype, gpos):
        vp = self.view.viewport()
        local = vp.mapFromGlobal(gpos)
        if vp.rect().contains(local):
            self._show_ghost(ntype, self.view.mapToScene(local))
        else:
            self._hide_ghost()

    def _on_placed(self, ntype, gpos):
        vp = self.view.viewport()
        local = vp.mapFromGlobal(gpos)
        if vp.rect().contains(local):
            self.scene.add_node_at(ntype, self.view.mapToScene(local), animate=True)
        self._hide_ghost()

    def _show_ghost(self, ntype, scene_pos):
        if (self._ghost is None or self._ghost_type != ntype
                or self._ghost.scene() is not self.scene):
            self._hide_ghost()
            self._ghost = GhostPreview(ntype)
            self._ghost_type = ntype
            self.scene.addItem(self._ghost)
        self._ghost.setPos(scene_pos)

    def _hide_ghost(self):
        g, self._ghost, self._ghost_type = self._ghost, None, None
        if g is not None:
            try:
                if g.scene() is self.scene:
                    self.scene.removeItem(g)
            except RuntimeError:
                pass

    # -- 人物面板（设计文档 4.8：右上窗口创建剧情人物，可开闭） --------
    def _build_char_panel(self):
        panel = QFrame()
        panel.setObjectName("panel")
        panel.setFixedWidth(196)
        v = QVBoxLayout(panel)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)
        head = QHBoxLayout()
        lab = QLabel("人物")
        lab.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4; background:transparent;")
        self._btn_char_collapse = QPushButton("▶")
        self._btn_char_collapse.setFixedSize(24, 22)
        self._btn_char_collapse.setCursor(Qt.PointingHandCursor)
        self._btn_char_collapse.setToolTip("收起 / 展开人物面板")
        self._btn_char_collapse.setStyleSheet(
            "QPushButton { border:none; color:#A5546C; font-size:12px;"
            " background:transparent; font-family:'Microsoft YaHei UI'; }"
            "QPushButton:hover { color:#8FB4FF; }")
        self._btn_char_collapse.clicked.connect(self._toggle_char_panel)
        b_new = QPushButton("新建")
        b_new.setObjectName("btnGhost")
        b_new.setMinimumHeight(32)
        b_new.clicked.connect(self._new_character)
        head.addWidget(lab)
        head.addStretch(1)
        head.addWidget(b_new)
        head.addWidget(self._btn_char_collapse)
        self._char_body = QWidget()
        cb = QVBoxLayout(self._char_body)
        cb.setContentsMargins(0, 0, 0, 0)
        cb.setSpacing(8)
        self._char_list = QListWidget()
        self._char_list.setStyleSheet(
            f"QListWidget {{ background:transparent; border:none; outline:none;"
            " font-family:'Microsoft YaHei UI'; font-size:13px;"
            f" color:{TEXT_MAIN}; }}"
            f"QListWidget::item {{ height:36px; padding-left:6px; border-radius:4px; }}"
            f"QListWidget::item:hover {{ background:{FLOAT}; }}"
            f"QListWidget::item:selected {{ background:{HAIRLINE}; }}")
        b_del = QPushButton("删除选中人物")
        b_del.setObjectName("btnGhost")
        b_del.clicked.connect(self._del_character)
        self._char_summary = QLabel("")
        self._char_summary.setWordWrap(True)
        self._char_summary.setMaximumHeight(74)
        self._char_summary.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:11px; color:{TEXT_SUB};"
            " background:transparent;")
        self._char_assets = QLabel("")
        self._char_assets.setWordWrap(True)
        self._char_assets.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:11px; color:#969CA4;"
            " background:transparent;")
        b_prev = QPushButton("预览与素材…")
        b_prev.setObjectName("btnGhost")
        b_prev.clicked.connect(self._preview_character)
        self._char_list.currentRowChanged.connect(
            lambda _row: self._refresh_char_preview())
        cb.addWidget(self._char_list, 1)
        cb.addWidget(self._char_summary)
        cb.addWidget(self._char_assets)
        cb.addWidget(b_prev)
        cb.addWidget(b_del)
        v.addLayout(head)
        v.addWidget(self._char_body)
        return panel

    def refresh_characters(self):
        if not hasattr(self, "_char_list"):
            return
        keep = self._current_character_name()
        self._char_list.blockSignals(True)
        self._char_list.clear()
        it = QListWidgetItem("旁白 · 内建")
        it.setForeground(QColor("#969CA4"))
        it.setFlags(Qt.ItemFlag.NoItemFlags)      # 不可选，仅展示
        self._char_list.addItem(it)
        for c in self.model.characters:
            it = QListWidgetItem(c["name"])
            it.setForeground(QColor(c["color"]))
            it.setData(Qt.ItemDataRole.UserRole, c["name"])
            aliases = card_aliases(c)
            if aliases:
                it.setToolTip("故事线里也叫：" + "、".join(aliases))
            self._char_list.addItem(it)
        self._char_list.blockSignals(False)
        if keep:
            self._select_character(keep)
        self._refresh_char_preview()

    def _select_character(self, name):
        for row in range(self._char_list.count()):
            item = self._char_list.item(row)
            if (item.data(Qt.ItemDataRole.UserRole) or "") == name:
                self._char_list.setCurrentRow(row)
                return True
        return False

    def _current_character_name(self):
        if not hasattr(self, "_char_list") or self._char_list.currentRow() <= 0:
            return ""
        item = self._char_list.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole) or "") if item else ""

    def _refresh_char_preview(self):
        """选中的角色：右边栏显示几行设定和有没有图，详细看「预览与素材…」。"""
        if not hasattr(self, "_char_summary"):
            return
        name = self._current_character_name()
        if not name:
            self._char_summary.setText("旁白没有角色卡；选中一个人看它的设定和立绘。")
            self._char_assets.setText("")
            return
        entry = next((c for c in self.model.characters
                      if str(c.get("name") or "") == name), {})
        card = card_from_entry(entry)
        self._char_summary.setText(self._compact_summary(card))
        total, exprs = self._character_image_counts(name, card_aliases(entry))
        base = total - exprs
        if not total:
            self._char_assets.setText("还没有立绘：去画师里给它生成基准图。")
        elif not base:
            self._char_assets.setText(f"差分 {exprs} 张，还没有基准立绘。")
        else:
            self._char_assets.setText(f"立绘 {base} 张、差分 {exprs} 张")

    @staticmethod
    def _compact_summary(card):
        """右边栏只有 196px 宽：三行以内说清这个人是谁。"""
        bits = []
        role = str(card.get("role") or "").strip()
        if role:
            bits.append(f"身份：{role}")
        appearance = str(card.get("appearance") or "").strip()
        if appearance:
            if len(appearance) > 38:
                appearance = appearance[:38] + "…"
            bits.append(f"外观：{appearance}")
        want = str(card.get("want") or "").strip()
        if want:
            if len(want) > 26:
                want = want[:26] + "…"
            bits.append(f"想要：{want}")
        if not bits:
            return "这张卡还是空的：点「预览与素材…」补设定。"
        return "\n".join(bits[:3])

    def _character_image_counts(self, name, aliases):
        """``(张数, 差分张数)``；只数文件名，不加载图片。"""
        assets = getattr(self, "assets", None)
        if assets is None:
            return 0, 0
        try:
            files = assets.list("char")
        except Exception:
            return 0, 0
        names = [name] + [a for a in aliases if a and a != name]
        total = 0
        exprs = 0
        for fn in files:
            stem = Path(fn).stem
            for key in names:
                if stem == key or stem == f"{key}_半身":
                    total += 1
                    break
                if stem.startswith(f"{key}_"):
                    total += 1
                    if not stem.startswith(f"{key}_半身"):
                        exprs += 1
                    break
        return total, exprs

    def _preview_character(self):
        name = self._current_character_name()
        if not name:
            self.say("先选中一个人（旁白没有角色卡）。")
            return
        try:
            from plastic_memory.ui.char_preview import CharacterPreviewDialog
        except Exception as exc:              # 少了个依赖也不该让编辑器打不开
            self.say(f"预览窗口打不开：{exc}", warn=True)
            return
        CharacterPreviewDialog(self, self, name).exec()
        self.refresh_characters()

    def _new_character(self):
        name, ok = QInputDialog.getText(self, "新建人物", "给人物起个名字：")
        name = (name or "").strip()
        if not ok or not name:
            return
        if name == NARRATOR or any(c["name"] == name for c in self.model.characters):
            QMessageBox.warning(self, "新建人物", "这个名字已经存在（或与旁白冲突）。")
            return
        self.model.add_character(name)
        self.refresh_characters()
        self.mark_dirty()
        self.say(f"已创建人物「{name}」。")

    def _del_character(self):
        row = self._char_list.currentRow()
        if row <= 0:
            self.say("旁白是内建人物，不能删除。")
            return
        name = self._char_list.item(row).data(Qt.ItemDataRole.UserRole)
        if not name:
            return
        refs = self.model.character_refs(name)
        if refs:
            ret = QMessageBox.question(
                self, "删除人物",
                f"「{name}」正被 {len(refs)} 个方块的剧情引用：\n{', '.join(refs[:6])}\n\n"
                "删除后这些段落将保留文字，但说话人不再可用。仍要删除吗？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ret != QMessageBox.Yes:
                return
        self.model.remove_character(name)
        self.refresh_characters()
        self.mark_dirty()
        self.say(f"已删除人物「{name}」。")

    # -- 剧情文本编辑（双击事件/结局进入；完成后接着进入演出编辑） -------
    def open_text_editor(self, nid):
        # 双击智能分流：还没写过文本→先写文本；已有文本→直接进演出总览
        if self.model.nodes[nid].get("segments"):
            self.open_stage_hub(nid)
        else:
            self.edit_texts(nid)

    def edit_texts(self, nid):
        dlg = TextEditorDialog(self, self, nid)
        if dlg.exec():
            # 「退出＝结束文本编辑，开始对演出进行编辑」
            self.open_stage_hub(nid)

    def open_stage_hub(self, nid):
        StageHubDialog(self, self, nid).exec()

    def open_event_props(self, nid):
        node = self.model.nodes[nid]
        dlg = EventPropsDialog(self, self, node)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            dlg.apply_to(node)
            self.mark_dirty()
            self.say(f"已保存 {node['label']} 的背景、转场与音效设置。")

    def open_choice_cond(self, nid):
        node = self.model.nodes[nid]
        dlg = ChoiceCondDialog(self, self, node)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            node["require"] = dlg.selected_tags()
            self.mark_dirty()
            self.say(f"已保存 {node['label']} 的出现条件。")

    def open_opening_editor(self, nid):
        _trace(f"open_opening_editor begin {nid}")
        dlg = StageEditor(self, self, {"kind": "opening", "nid": nid})
        _trace("StageEditor constructed")
        dlg.exec()
        _trace("StageEditor exec returned")
        dlg.deleteLater()

    def import_assets(self):
        dlg = ImportDialog(self, self.assets)
        dlg.exec()

    def build_game(self):
        GameBuildDialog(self, self).exec()

    def open_choice_text(self, nid):
        dlg = ChoiceEditDialog(self, self.model, nid)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.apply_choice_edit(nid, dlg.question_text(), dlg.button_text())

    def apply_choice_edit(self, nid, question, btn_text):
        """保存选项文字：提问同步全部同级选项，按钮文字只写本选项。"""
        sibs = sibling_options(self.model, nid)
        for sid in sibs:
            self.model.nodes[sid]["choice_text"] = question
        node = self.model.nodes[nid]
        node["btn_text"] = btn_text
        self.scene.refresh_node_sub(nid)      # 节点上的按钮文字即时更新
        self.mark_dirty()
        if len(sibs) > 1:
            self.say(f"已保存：提问同步到整组 {len(sibs)} 个选项，"
                     f"按钮文字仅 {node['label']}。")
        else:
            self.say(f"选项文字已保存到 {node['label']}。")

    def open_other_project(self):
        """编辑中途切换到历史项目（未保存先自动保存；存不上就不切）。"""
        if self.dirty and not self.save_project(silent=True):
            return
        LibraryDialog(self, paths.data_root() / "projects", self.reload_and_stay,
                      self.shell.open_player, mode="make",
                      current_path=self.project_path,
                      on_rename=self.shell.on_project_renamed).exec()

    def on_project_renamed(self, old_dir, new_dir):
        """库里边改名了：当前打开的就是它时，切换到新路径并刷新标题。"""
        old_dir, new_dir = Path(old_dir), Path(new_dir)
        try:
            cur = Path(self.project_path)
            same = (cur.parent == old_dir)
            if not same:
                try:
                    same = cur.parent.samefile(old_dir)
                except OSError:
                    same = (str(cur.parent) == str(old_dir))
            if not same:
                return
            self.project_path = new_dir / "project.json"
            self.assets = AssetManager(self.project_path)
            self._title.setText(f"创造回忆 · {new_dir.name}")
            self.say(f"工程已改名为「{new_dir.name}」，下次保存会写到新文件夹。")
        except Exception:
            pass

    def reload_and_stay(self, path):
        """从选择器回到本页并加载工程。"""
        self.reload_project(path)

    def open_ai_story(self):
        """AI 剧情助手：梳理故事线 / 依故事线生成节点。"""
        AiStoryDialog(self, self).exec()

    def open_director(self):
        """AI 导演：分场分镜 → 预览 → 插入画布。"""
        DirectorDialog(self, self).exec()

    def open_painter(self):
        """AI 画师：千问出图 → 入库。"""
        PainterDialog(self, self).exec()

    def open_cards(self):
        """角色卡：编辑/查看人物设定，画师从这里取外观。"""
        CharacterCardDialog(self, self).exec()

    def open_voice_batch(self):
        """批量配音：台词 → 按人物音色合成 mp3 → 写回段落。"""
        VoiceBatchDialog(self, self).exec()

    # -- 状态与消息 ---------------------------------------------------------
    def say(self, text, warn=False):
        self._message_timer.stop()
        self._msg.setText(text)
        self._msg.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:12px; color:{'#FF5C5C' if warn else '#969CA4'}; background:transparent;")
        if not self._save_conflict:
            self._message_timer.start(8000 if warn else 4000)

    def _clear_message(self):
        self._message_timer.stop()
        self._msg.clear()
        self._msg.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4; background:transparent;")

    def mark_dirty(self):
        if not self.dirty:
            self.dirty = True
            self._dirty_dot.show()
        self.refresh_status()
        self._note_change()

    def refresh_status(self):
        if not hasattr(self, "_counts"):
            return
        self._counts.setText(
            f"节点 {len(self.model.nodes)} · 连线 {len(self.model.edges)}")

    def _refresh_delete_selection(self):
        self._btn_delete_selection.setEnabled(self.scene.has_deletable_selection())

    def apply_canvas_change(self, change):
        """Finish pending edits and give a bulk canvas operation its own undo step."""
        self._undo_timer.stop()
        self._commit_undo()
        result = change()
        if result:
            self.scene._sync_all()
            self.mark_dirty()
            self._undo_timer.stop()
            self._commit_undo()
        return result

    # -- 撤销 / 重做（快照式：把整份工程 JSON 入栈，误操作可回退） -----------
    def _snapshot(self):
        return json.dumps(self.model.to_dict(), ensure_ascii=False, sort_keys=True)

    def _note_change(self):
        """模型改动或标脏时调用：攒 0.6 秒再落一个撤销点。

        拖动方块、连线时会连续触发很多次，攒成一步才符合直觉。
        """
        if self._undo_suspend:
            return
        self._undo_timer.start(600)

    def _commit_undo(self):
        if self._undo_suspend:
            return
        now = self._snapshot()
        if now == self._undo_last:
            return
        self._undo_stack.append(self._undo_last)
        if len(self._undo_stack) > UNDO_LIMIT:
            self._undo_stack.pop(0)
        self._undo_last = now
        self._redo_stack.clear()          # 新改动让重做线失效
        self.dirty = (now != self._saved_snapshot)
        self._dirty_dot.setVisible(self.dirty)
        self._refresh_undo_buttons()

    def _reset_undo(self):
        """换工程 / 载入成功后清空历史，别把上一条世界线的操作带过来。"""
        if not hasattr(self, "_undo_timer"):
            return
        self._undo_timer.stop()
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._undo_last = self._snapshot()
        self._saved_snapshot = self._undo_last
        self._refresh_undo_buttons()

    def _apply_snapshot(self, text):
        self._undo_suspend += 1
        try:
            self.model.load_dict(json.loads(text))
            self.scene._sync_all()
            self.refresh_status()
            self.refresh_characters()
            self.dirty = (text != self._saved_snapshot)
            self._dirty_dot.setVisible(self.dirty)
            self._undo_last = text
        except Exception as exc:
            self.say(f"这一步回不去了：{exc}", warn=True)
        finally:
            self._undo_suspend -= 1

    def undo(self):
        if self._undo_timer.isActive():   # 先把还没落栈的改动收成一步
            self._undo_timer.stop()
            self._commit_undo()
        if not self._undo_stack:
            self.say("已经退回最开始了，没有更早的操作。")
            return
        self._redo_stack.append(self._snapshot())
        self._apply_snapshot(self._undo_stack.pop())
        self._refresh_undo_buttons()
        self.say("已撤销上一步。")

    def redo(self):
        if not self._redo_stack:
            self.say("没有可以重做的操作。")
            return
        self._undo_stack.append(self._snapshot())
        self._apply_snapshot(self._redo_stack.pop())
        self._refresh_undo_buttons()
        self.say("已重做。")

    def _refresh_undo_buttons(self):
        if not hasattr(self, "_btn_undo"):
            return
        self._btn_undo.setEnabled(bool(self._undo_stack))
        self._btn_redo.setEnabled(bool(self._redo_stack))

    # -- 工程存取 -----------------------------------------------------------
    def _autosave_tick(self):
        """定时自动保存：只存有改动的工程，且写盘失败不会打断编辑。"""
        if self.dirty and not self._save_conflict:
            self.save_project(silent=True)

    def reload_project(self, path=None):
        """打开工程。读不出来时旧工程原样保留，绝不把坏文件当成空工程覆盖掉。"""
        self._hide_ghost()
        old_path, old_assets = self.project_path, self.assets
        target = Path(path) if (path and not isinstance(path, bool)) else self.project_path
        self.project_path = target
        self.assets = AssetManager(target)
        dropped = []
        try:
            if target.exists():
                data = json.loads(target.read_text("utf-8"))
                dropped = self.model.load_dict(data)
            else:
                self.model.load_dict({})
                GraphModel.ensure_opening(self.model)
        except Exception as exc:
            if not self._handle_load_failure(target, exc):
                if target != old_path:
                    # 切换失败：留在原来那部回忆里，什么都不改
                    self.project_path, self.assets = old_path, old_assets
                    self.say("这部回忆读不出来，已留在原来的工程里。", warn=True)
                else:
                    # 本来是同一个文件（启动时）：给一张干净的白纸，别留半截状态
                    self.model.load_dict({})
                    GraphModel.ensure_opening(self.model)
                    self.say("工程读不出来，已新建一张空白画布；原文件没有动。", warn=True)
                    self.dirty = False
                    self._dirty_dot.hide()
                    self._reset_undo()
                self.scene._sync_all()
                self.refresh_status()
                return
        self.scene._sync_all()
        self.view.request_fit()
        self._disk_fingerprint = self._file_fingerprint(target)
        self._set_save_conflict(False)
        self._clear_message()
        self._stop_toast_animation()
        self._toast.hide()
        self.dirty = False
        self._backup_locked = False      # 这次读成功了，备份轮换恢复正常
        self._dirty_dot.hide()
        self._title.setText(f"创造回忆 · {self.project_path.parent.name}")
        self.refresh_status()
        self.refresh_characters()
        self._reset_undo()
        if dropped:
            self.say(f"有 {len(dropped)} 条旧连线不符合现行规则，未载入（工程文件没有被改写）。",
                     warn=True)

    def _archive_broken(self, fn):
        """把读不出来的工程另存一份证据，避免后续保存把现场盖掉。"""
        if not fn.exists():
            return None
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        dst = fn.with_name(f"{fn.stem}.broken-{stamp}{fn.suffix}")
        try:
            shutil.copy2(fn, dst)
            return dst
        except Exception:
            return None

    def _handle_load_failure(self, fn, exc):
        """坏工程的处理：留证据 → 看备份 → 问用户。返回是否已从备份恢复。"""
        broken = self._archive_broken(fn)
        bak = fn.with_name(fn.name + ".bak")
        bak_ok = False
        if bak.exists():
            try:
                GraphModel().load_dict(json.loads(bak.read_text("utf-8")))
                bak_ok = True
            except Exception:
                bak_ok = False
        box = QMessageBox(self)
        box.setWindowTitle("这部回忆读不出来")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(f"「{fn.parent.name}」的工程文件读不出来，原文件没有被修改。")
        tip = f"原因：{type(exc).__name__}：{exc}"
        if broken is not None:
            tip += f"\n\n损坏文件已另存一份：{broken.name}"
        tip += ("\n\n检测到上一版备份（.bak），可以试着恢复；恢复会立刻写回工程文件，"
                "坏掉的那份仍然留在旁边。" if bak_ok else
                "\n\n没有找到可用的备份，只能先保留现场。")
        box.setInformativeText(tip)
        b_restore = (box.addButton("从备份恢复", QMessageBox.ButtonRole.AcceptRole)
                     if bak_ok else None)
        b_keep = box.addButton("先不打开", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(b_keep)
        box.exec()
        if b_restore is not None and box.clickedButton() is b_restore:
            return self._restore_backup(fn, bak)
        self._backup_locked = True      # 别让下一次保存把好备份盖成坏的
        return False

    def _restore_backup(self, fn, bak):
        """从 .bak 恢复：先验证、再写回、最后才换内存里的模型。"""
        try:
            data = json.loads(bak.read_text("utf-8"))
            fresh = GraphModel()
            fresh.load_dict(data)                       # 备份本身先过一遍
            save_json(fn, fresh.to_dict(), backup=False)  # 写回成功才算数
            self.model.load_dict(data)
        except Exception as exc:
            QMessageBox.critical(
                self, "恢复失败",
                f"备份也读不出来，或者写回失败：\n{exc}\n\n"
                "工程文件没有被改动。可以先把整个工程文件夹复制一份再排查。")
            self._backup_locked = True
            return False
        self._backup_locked = False
        self.say("已从上一版备份恢复，并写回了工程文件。")
        return True

    def save_project(self, silent=False):
        """保存工程：原子写 + 上一版 .bak；失败时原文件保持原样。"""
        try:
            if self._file_fingerprint(self.project_path) != self._disk_fingerprint:
                self._set_save_conflict(True)
                self.say("磁盘工程已被外部修改，已暂停保存。内存草稿仍在，请重载或另存。", warn=True)
                return False
            save_json(self.project_path, self.model.to_dict(),
                      backup=not self._backup_locked)
            self._disk_fingerprint = self._file_fingerprint(self.project_path)
        except Exception as exc:
            QMessageBox.critical(
                self, "这次没存上",
                f"工程没有写进去，原文件保持原样。\n\n"
                f"原因：{type(exc).__name__}：{exc}\n\n"
                "可以先把工程文件夹整个复制一份，再检查磁盘空间或文件是否被占用。")
            self.say("保存失败：工程没有被改写。", warn=True)
            return False
        self._backup_locked = False
        self._set_save_conflict(False)
        self.dirty = False
        self._saved_snapshot = self._snapshot()   # 现在磁盘上的就是这一版
        self._dirty_dot.hide()
        if not silent:
            self._toast_toast(f"已保存 · {self.project_path.parent.name}")
        self.refresh_status()
        return True

    @staticmethod
    def _file_fingerprint(path):
        try:
            return hashlib.sha256(Path(path).read_bytes()).hexdigest()
        except FileNotFoundError:
            return None

    def _set_save_conflict(self, on):
        self._save_conflict = on
        self._conflict_reload.setVisible(on)
        self._conflict_copy.setVisible(on)

    def _reload_external(self):
        # Save beside the original so relative asset paths remain valid.
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        recovery = self.project_path.with_name(f"project.unsaved-{stamp}.json")
        try:
            save_json(recovery, self.model.to_dict(), backup=False)
        except OSError as exc:
            self.say(f"草稿副本保存失败，未重载：{exc}", warn=True)
            return
        self.reload_project()
        self.say(f"已保留内存草稿：{recovery.name}。")

    def _save_copy(self):
        folder = QFileDialog.getExistingDirectory(self, "选择另存工程的父文件夹")
        if not folder:
            return False
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        destination = Path(folder) / f"{self.project_path.parent.name}_副本_{stamp}"
        source = self.project_path.parent
        try:
            # Copy the whole project, including its outline and imported references.
            # A destination inside the source would recursively copy itself.
            if destination.resolve().is_relative_to(source.resolve()):
                raise ValueError("请选当前工程文件夹以外的位置。")
            shutil.copytree(source, destination)
            target = destination / "project.json"
            save_json(target, self.model.to_dict(), backup=False)
        except (OSError, ValueError) as exc:
            self.say(f"另存失败，当前草稿仍保留：{exc}", warn=True)
            return False
        self.project_path = target
        self.assets = AssetManager(target)
        self._disk_fingerprint = self._file_fingerprint(target)
        self._set_save_conflict(False)
        self.dirty = False
        self._saved_snapshot = self._snapshot()
        self._dirty_dot.hide()
        self._title.setText(f"创造回忆 · {destination.name}")
        self.say(f"已另存工程：{destination.name}")
        return True

    def _stop_toast_animation(self):
        anim = getattr(self, "_toast_animation", None)
        if anim is not None:
            anim.stop()
            anim.deleteLater()
            self._toast_animation = None

    def _toast_toast(self, text):
        self._stop_toast_animation()
        self._toast.setText(text)
        self._toast.adjustSize()
        self._toast.move(self.width() - self._toast.width() - 28,
                         self.height() - self._toast.height() - 24)
        self._toast.show()
        self._toast.raise_()
        anim = QPropertyAnimation(self._effect, b"opacity", self)
        anim.setStartValue(1.0)
        anim.setKeyValueAt(0.6, 1.0)
        anim.setEndValue(0.0)
        anim.setDuration(1500)
        anim.finished.connect(self._toast.hide)
        self._toast_animation = anim
        anim.start()

    def save_and_exit(self):
        if self.save_project(silent=True):
            self.shell.to_menu()
