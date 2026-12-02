"""Stage editor orchestration and editing state."""

import json

from plastic_memory.constants import (
    ACCENT,
    FONT_MONO,
    FONT_UI,
    HAIRLINE,
    NARRATOR,
    PANEL,
    STAGE_H,
    STAGE_W,
    TEXT_DIM,
    TEXT_MAIN,
)
from plastic_memory.core.stage import (
    BUTTON_ACTIONS,
    _merge_prev_image,
    _stage_button,
    _stage_image,
    _visual_state,
    blank_stage,
    default_dlg_spec,
    stage_button_action,
)
from plastic_memory.diagnostics import _trace
from plastic_memory.qt import (
    QComboBox,
    QDialog,
    QEvent,
    QFrame,
    QGraphicsBlurEffect,
    QGraphicsItem,
    QGraphicsPixmapItem,
    QGraphicsView,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QKeySequence,
    QLabel,
    QListWidget,
    QMenu,
    QMessageBox,
    QPainter,
    QPushButton,
    QRectF,
    QShortcut,
    QSpinBox,
    QTimer,
    QVBoxLayout,
    QWidget,
    Qt,
)
from plastic_memory.runtime.appearance import (
    APPEAR_LABELS,
    APPEAR_MODES,
    EXIT_LABELS,
    EXIT_MODES,
    SIMPLE_ACTIONS,
    SIMPLE_LABELS,
    simple_action_motion,
)
from plastic_memory.ui.assets import AssetShelf, ImportDialog
from plastic_memory.ui.stage_canvas import StageGridScene, StageImageItem, StageView
from plastic_memory.ui.stage_dialogs import (
    ButtonEditDialog,
    DlgEditDialog,
    DlgPreviewItem,
    MotionParamDialog,
    StagePreviewDialog,
    StageTextDialog,
)
from plastic_memory.ui.story_dialogs import SegPropsDialog


class StageEditor(QDialog):
    """演出编辑器：该段文本同步要发生的内容（图片与多段运动）。

    布局（按用户要求）：
      · 中央为舞台画布（16:9）；
      · 左上方两个可开闭小窗：人物图 / 背景图，按住素材拖到舞台上放置；
      · 图片按住可自由拖动，选中出现边缘框，拉手柄自由拉伸放大缩小；
      · 右键图片 → 隐藏 / 变化 / 透明度 / 差分（变化进入运动编辑，
        右上角出现取消与保存，以当前为锚点、调整后保存为末状态）；
      · 右侧：场景图片列表 + 所选图片的运动列表（顺序即发生顺序）；
      · 底部为该段文本框（右键可设置背景音乐/文字速度与大小/人物音）。
    开幕模式：无段落文本，图片可设为开始、读档、设置或退出按钮。
    """

    def __init__(self, parent, editor, target):
        super().__init__(parent)
        _trace(f"StageEditor init {target}")
        self.editor = editor
        self.model = editor.model
        self.assets = editor.assets
        self.target = target
        self.mode = target["kind"]                     # "seg" / "opening"
        node = self.model.nodes[target["nid"]]
        self.node = node
        if self.mode == "seg":
            self.seg = node["segments"][target["index"]]
            self.stage = json.loads(json.dumps(self.seg.get("stage") or blank_stage()))
            # 舞台继承：本段初始 = 前面所有段演出完成后的末状态
            # （Ren'Py 式链式演出：后一段接着前一段演；本段图片以此为起点再编）
            self._inherit_prev_stage(node, target["index"])
        else:
            self.seg = None
            self.stage = json.loads(json.dumps(node.get("open_stage") or blank_stage()))
        self._items = []                               # StageImageItem 列表
        self._sel = None
        self._motion_edit = None                       # {"idx", "snap"}
        self._mo_editing = None                        # (img索引, 段序)：双状态面板编辑中
        self._mo_loading = False                       # 面板回填时不触发联动

        title = (f"演出编辑 · {node['label']} · 第 {target['index'] + 1} 段"
                 if self.mode == "seg" else f"开始界面 · {node['label']}")
        self.setWindowTitle(title)
        # 可自由拉伸与最大化的窗口（含右下角尺寸柄）
        self.setWindowFlags(self.windowFlags()
                            | Qt.WindowType.WindowMaximizeButtonHint)
        self.setSizeGripEnabled(True)
        self.setMinimumSize(760, 560)
        self.resize(1180, 760)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # 顶栏
        top = QFrame()
        top.setFixedHeight(50)
        top.setStyleSheet(f"QFrame {{ background:{PANEL}; border-bottom:1px solid {HAIRLINE}; }}")
        tl = QHBoxLayout(top)
        tl.setContentsMargins(16, 8, 16, 8)
        t = QLabel(title)
        t.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:15px; font-weight:700;"
                        f" color:{TEXT_MAIN}; background:transparent;")
        tl.addWidget(t)
        tl.addStretch(1)
        self._b_max = QPushButton("放大窗口 ⤢")
        self._b_max.setObjectName("btnGhost")
        self._b_max.setToolTip("最大化/还原窗口（也可拖窗口边缘自由调整大小）")
        self._b_max.clicked.connect(self._toggle_max)
        self._b_char = QPushButton("人物图")
        self._b_char.setObjectName("btnGhost")
        self._b_char.setToolTip("开/关「人物图」素材窗口（独立小窗，可拖动）")
        self._b_bg = QPushButton("背景图")
        self._b_bg.setObjectName("btnGhost")
        self._b_bg.setToolTip("开/关「背景图」素材窗口（独立小窗，可拖动）")
        self._b_char.clicked.connect(lambda: self._toggle_shelf(self._shelf_char))
        self._b_bg.clicked.connect(lambda: self._toggle_shelf(self._shelf_bg))
        b_preview = QPushButton("▶ 预览本段演出")
        b_preview.setObjectName("btnGhost")
        b_preview.clicked.connect(self._preview)
        b_import = QPushButton("＋ 导入素材…")
        b_import.setObjectName("btnGhost")
        b_import.setToolTip("背景音/点击音/人物音/特殊音效/背景图/人物图/物品图")
        b_import.clicked.connect(self._quick_import)
        b_text = QPushButton("＋ 添加文字")
        b_text.setObjectName("btnGhost")
        b_text.setToolTip("标题或其它文字：内置得意黑 + 描边/渐变/阴影，\n"
                         "可拖动、拉框缩放、旋转，也能做运动")
        b_text.clicked.connect(self._add_text)
        if self.mode == "opening":
            b_btn = QPushButton("＋ 添加按钮")
            b_btn.setObjectName("btnGhost")
            b_btn.setToolTip("登录界面按钮：开始游戏 / 读取存档 / 设置 / 退出\n"
                             "按钮同图片一样可拖动、缩放、做运动")
            b_btn.clicked.connect(self._add_button)
            tl.addWidget(b_btn)
        else:
            b_dlg = QPushButton("💬 编辑对话框")
            b_dlg.setObjectName("btnGhost")
            b_dlg.setToolTip(
                "本段对话框：自选素材或纯色、位置大小（舞台可拖）、\n"
                "预设动作（入场/退场/简单动作，文字随框一同动画）、\n"
                "消失时机（下一段 / 保留叠放 / 第 N 段）")
            b_dlg.clicked.connect(self._edit_dlg)
            tl.addWidget(b_dlg)
        self._b_grid = QPushButton("坐标网格")
        self._b_grid.setObjectName("btnGhost")
        self._b_grid.setCheckable(True)
        self._b_grid.setChecked(True)
        self._b_grid.setToolTip("开/关舞台坐标系（左上角 0,0 · 中心 800,450 · 图片坐标即中心点）")
        self._b_grid.clicked.connect(self._toggle_grid)
        self._b_fit = QPushButton("适应窗口 ⤢")
        self._b_fit.setObjectName("btnGhost")
        self._b_fit.setToolTip("滚轮缩放后一键回到整舞台视图（快捷键 F）")
        self._b_fit.clicked.connect(self._fit_view)
        b_done = QPushButton("保存并退出")
        b_done.setObjectName("btnPrimary")
        b_done.clicked.connect(self._save_exit)
        tl.addWidget(self._b_char)
        tl.addWidget(self._b_bg)
        tl.addWidget(b_import)
        tl.addWidget(b_text)
        tl.addWidget(self._b_grid)
        tl.addWidget(self._b_fit)
        tl.addWidget(b_preview)
        tl.addWidget(self._b_max)
        tl.addWidget(b_done)
        root.addWidget(top)

        body = QHBoxLayout()
        body.setContentsMargins(10, 10, 10, 10)
        body.setSpacing(10)

        # 中央舞台：网格坐标系 + 标尺（左上角为 0,0；图片 x/y 即中心点）
        self.scene = StageGridScene()
        self.view = StageView(self.scene)
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setMouseTracking(True)
        # 全量重绘：拖动/缩放图片时避免脏区残影（与主画布同款兑底）
        self.view.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.view.installEventFilter(self)     # 鼠标坐标实时显示（过滤 viewport）
        self.view.viewport().installEventFilter(self)
        self.view.zoom_changed.connect(self._on_zoom)
        self.view.user_zoomed = False            # 手动缩放后不再自动适应
        QShortcut(QKeySequence("F"), self, activated=lambda: self._fit_view())
        QShortcut(QKeySequence("Ctrl+0"), self, activated=lambda: self._fit_view())
        QShortcut(QKeySequence("Ctrl+="), self, activated=lambda: self.view.set_zoom(self.view.zoom * 1.25) or setattr(self.view, "user_zoomed", True))
        QShortcut(QKeySequence("Ctrl+-"), self, activated=lambda: self.view.set_zoom(self.view.zoom * 0.8) or setattr(self.view, "user_zoomed", True))
        body.addWidget(self.view, 1)

        # 右侧面板
        right = QVBoxLayout()
        right.setSpacing(8)
        l1 = QLabel("场景中的图片与文字（点击选中）")
        l1.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4;")
        self._img_list = QListWidget()
        self._img_list.setMinimumWidth(200)
        self._img_list.setMaximumWidth(320)
        self._img_list.currentRowChanged.connect(self._pick_from_list)
        self._img_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._img_list.customContextMenuRequested.connect(self._img_list_menu)
        right.addWidget(l1)
        right.addWidget(self._img_list, 2)
        l2 = QLabel("所选图片的运动（点选一段＝舞台回跳该段初始状态；右键改末状态）")
        l2.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4;")
        self._motion_list = QListWidget()
        self._motion_list.setMinimumWidth(200)
        self._motion_list.setMaximumWidth(320)
        self._motion_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._motion_list.customContextMenuRequested.connect(self._motion_list_menu)
        self._motion_list.currentRowChanged.connect(self._pick_motion)
        right.addWidget(l2)
        right.addWidget(self._motion_list, 3)

        # 运动段双状态面板：选中「变化」段显示 初始状态→末状态（可改末）
        self._mo_panel = QFrame()
        self._mo_panel.setObjectName("panel")
        mv = QGridLayout(self._mo_panel)
        mv.setContentsMargins(10, 8, 10, 8)
        mv.setHorizontalSpacing(8)
        mv.setVerticalSpacing(4)
        self._mo_panel.setVisible(False)
        self._mo_init = QLabel("初始：—")
        self._mo_init.setStyleSheet(
            f"font-family:'{FONT_MONO}'; font-size:11px; color:#969CA4;"
            " background:transparent;")
        mv.addWidget(self._mo_init, 0, 0, 1, 5)
        self._mo_spin = {}
        for c, key in enumerate(("x", "y", "w", "h", "rot")):
            lab = QLabel(key.upper())
            lab.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px;"
                              f" color:{TEXT_DIM}; background:transparent;")
            mv.addWidget(lab, 1, c)
            sp = QSpinBox()
            sp.setRange(-180 if key == "rot" else 0,
                        180 if key == "rot" else (STAGE_W if key in ("x", "w") else STAGE_H))
            sp.setValue(0)
            sp.setFixedWidth(54)
            sp.setStyleSheet("font-family:'Consolas'; font-size:11px;")
            sp.valueChanged.connect(lambda _v, k=key: self._mo_spin_changed(k))
            self._mo_spin[key] = sp
            mv.addWidget(sp, 2, c)
        self._mo_apply = QPushButton("改末状态")
        self._mo_apply.setObjectName("btnPrimary")
        self._mo_apply.setMinimumHeight(32)
        self._mo_apply.clicked.connect(self._apply_motion_end)
        mv.addWidget(self._mo_apply, 1, 5, 2, 1)
        right.addWidget(self._mo_panel)
        l3 = QLabel("右键图片 → 变化 / 隐藏 / 透明度 / 差分\n直接拖动＝调整位置；选中后拉白色手柄缩放")
        l3.setWordWrap(True)
        l3.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#5C636B;")
        right.addWidget(l3)
        right_w = QWidget()
        right_w.setLayout(right)
        body.addWidget(right_w)
        root.addLayout(body, 1)

        # 底部文本条（右侧带实时坐标）
        bottom = QFrame()
        bottom.setFixedHeight(64)
        bottom.setStyleSheet(f"QFrame {{ background:{PANEL}; border-top:1px solid rgba(255,255,255,0.12); }}")
        bl = QHBoxLayout(bottom)
        bl.setContentsMargins(18, 8, 18, 8)
        self._coord = QLabel("鼠标 (—, —)")
        self._coord.setToolTip("舞台坐标：左上角 (0,0)，中心 (800,450)；图片坐标即中心点")
        self._coord.setStyleSheet(
            f"font-family:'{FONT_MONO}'; font-size:12px; color:#969CA4; background:transparent;")
        bl.addWidget(self._coord)
        if self.mode == "seg":
            who = self.seg.get("char", NARRATOR)
            color = self.model.character_color(who)
            name = QLabel(f"{who}：")
            name.setFixedWidth(110)
            name.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:14px; font-weight:700;"
                               f" color:{color}; background:transparent;")
            txt = QLabel(self.seg.get("text", ""))
            txt.setWordWrap(True)
            txt.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:13px; color:{TEXT_MAIN};"
                              " background:transparent;")
            hint = QLabel("右键此处→段落属性（背景音乐/文字速度/人物音）")
            hint.setStyleSheet("font-family:'Microsoft YaHei UI'; font-size:11px;"
                               f" color:#5C636B; background:transparent;")
            bl.addWidget(name)
            bl.addWidget(txt, 1)
            bl.addWidget(hint)
            bottom.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            bottom.customContextMenuRequested.connect(self._seg_props)
        else:
            txt = QLabel("开幕 · 游戏开始界面：右键图片→「设为按钮…」，"
                         "可选择开始游戏、读取存档、游戏设置或退出游戏；保留图片外观。"
                         "未设开始按钮时，点击画面空白处开始。")
            txt.setWordWrap(True)
            txt.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:13px; color:{TEXT_MAIN};"
                              " background:transparent;")
            bl.addWidget(txt, 1)
        root.addWidget(bottom)

        # 素材窗口：独立工具小窗（点顶部「人物图/背景图」按钮开关，不压舞台）
        self._shelf_char = AssetShelf("char", self.assets, self)
        self._shelf_bg = AssetShelf("bg", self.assets, self)
        self._shelf_char.dropped_out.connect(self._shelf_drop)
        self._shelf_bg.dropped_out.connect(self._shelf_drop)

        # 运动编辑模式悬浮条（顶部：说明 + 时长 + 音效 + 取消/保存）
        vp = self.view.viewport()
        self._bar = QFrame(vp)
        self._bar.setStyleSheet(
            f"QFrame {{ background:{PANEL}; border:1px solid {ACCENT}; border-radius:4px; }}")
        bly = QHBoxLayout(self._bar)
        bly.setContentsMargins(14, 6, 14, 6)
        bly.setSpacing(8)
        self._bar_tip = QLabel("运动编辑中：把图片移动/拉伸到末状态，再点保存")
        self._bar_tip.setStyleSheet("font-family:'Microsoft YaHei UI'; font-size:12px;"
                                    f" color:{ACCENT}; background:transparent;")
        self._bar_dur = QSpinBox()
        self._bar_dur.setRange(100, 10000)
        self._bar_dur.setSingleStep(100)
        self._bar_dur.setValue(800)
        self._bar_dur.setSuffix(" ms")
        self._bar_sfx = QComboBox()
        self._bar_sfx.addItem("音效：无")
        for name in self.assets.list("sfx"):
            self._bar_sfx.addItem(name)
        b_cancel = QPushButton("取消")
        b_cancel.setObjectName("btnGhost")
        b_cancel.clicked.connect(self._cancel_motion)
        b_save = QPushButton("保存这段运动")
        b_save.setObjectName("btnPrimary")
        b_save.clicked.connect(self._save_motion)
        bly.addWidget(self._bar_tip, 1)
        bly.addWidget(self._bar_dur)
        bly.addWidget(self._bar_sfx)
        bly.addWidget(b_cancel)
        bly.addWidget(b_save)
        self._bar.adjustSize()
        self._bar.hide()

        # 事件级背景参考底图（与游玩一致，含模糊化处理）
        self._bg_ref = None
        if self.mode == "seg":
            ep = node.get("event_props") or {}
            if ep.get("bg"):
                pm = self.assets.pixmap("bg", ep["bg"])
                if pm is not None:
                    it = QGraphicsPixmapItem(pm)
                    sc = max(STAGE_W / pm.width(), STAGE_H / pm.height())
                    it.setScale(sc)
                    it.setPos((STAGE_W - pm.width() * sc) / 2,
                              (STAGE_H - pm.height() * sc) / 2)
                    it.setZValue(-10)
                    if ep.get("blur"):
                        ef = QGraphicsBlurEffect()
                        ef.setBlurRadius(18)
                        it.setGraphicsEffect(ef)
                    self.scene.addItem(it)
                    self._bg_ref = it

        self._rebuild()
        self.view.fitInView(QRectF(0, 0, STAGE_W, STAGE_H), Qt.AspectRatioMode.KeepAspectRatio)
        _trace("StageEditor init done")

    # -- 舞台继承：本段起点 = 前面段落演出完成后的样子 -----------------------
    def _inherit_prev_stage(self, node, seg_i):
        """把第 0..seg_i-1 段的演出末状态并入本段舞台的初始状态。

        规则（对齐游玩器的真实播放链）：
        · 同 uid 图（cat/asset 相同）＝同一张图：取前面最后出现的末状态
          （位置/大小/旋转/透明度/差分替换后的素材名）作为本段锚点，
          前段的 motions 不带入（已播完）；本段新 motions 从这里继续演。
        · 前段出现过但本段没有的图：作为「遗留图」加入舞台（锚点＝末状态），
          播放时保持在场（除非本段给它新运动）。
        · 本段新图：保留自己的锚点不动。
        遗留图会随本段 stage 一起保存——它就是"这一段开始时舞台上已有的
        东西"，游玩播放时 animator 按本段 stage 就位，链路一致。
        """
        prev = {}
        for i in range(seg_i):
            pstage = (node["segments"][i].get("stage") or {}).get("images") or []
            for p in pstage:
                uid = (p.get("cat"), p.get("asset"))
                if not p.get("asset"):
                    continue
                prev[uid] = _merge_prev_image(p)     # 同图多次出现：取最后状态
        if not prev:
            return
        merged = {}
        for img in self.stage["images"]:
            merged[(img.get("cat"), img.get("asset"))] = img
        # 遗留图（前面有、本段没有）：加进本段舞台
        for (cat, asset), p in prev.items():
            if (cat, asset) not in merged:
                self.stage["images"].insert(0, p)
        # 本段已有图：锚点更新为前面段落的末状态（该图在这一段开始时的样子）
        for img in self.stage["images"]:
            p = prev.get((img.get("cat"), img.get("asset")))
            if p is None or img is p:
                continue
            for k in ("x", "y", "w", "h"):
                img[k] = p[k]
            img["rot"] = p.get("rot", 0.0)
            img["opacity"] = p.get("opacity", 1.0)
            img.pop("asset_diff", None)              # 清废弃旧键
            # 差分继承：不改 asset（身份不变，不触发"新图出现"）；
            # 带附图进场（2 号已实），编辑器与播放都按附图显示。
            # 本段自己的 motions（含差分）保留——那是本段要演的内容；
            # 只有图源自前段遗留（motions 为空壳）时才不带前段旧运动。
            if p.get("diff_replace"):
                img["diff_replace"] = p["diff_replace"]
                img["diff_cat"] = p.get("diff_cat", img.get("cat", "char"))
            else:
                img.pop("diff_replace", None)
                img.pop("diff_cat", None)

    # -- 布局辅助 ---------------------------------------------------------
    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not getattr(self.view, "user_zoomed", False):
            self.view.fitInView(QRectF(0, 0, STAGE_W, STAGE_H),
                                Qt.AspectRatioMode.KeepAspectRatio)
        self._relayout_overlays()

    def _fit_view(self):
        """回到整舞台视图（取消手动缩放）。"""
        self.view.user_zoomed = False
        self.view.reset_zoom()
        self.view.fitInView(QRectF(0, 0, STAGE_W, STAGE_H),
                            Qt.AspectRatioMode.KeepAspectRatio)
        self._refresh_zoom_label()

    def _on_zoom(self, z):
        """滚轮/快捷键缩放回调：标记手动缩放并刷新比例显示。"""
        self.view.user_zoomed = True
        self._refresh_zoom_label()

    def _refresh_zoom_label(self):
        if hasattr(self, "_b_fit"):
            pct = int(round(self.view.zoom * 100))
            self._b_fit.setText(f"适应窗口 ⤢（{pct}%）" if pct != 100 else "适应窗口 ⤢")

    def _relayout_overlays(self):
        vp = self.view.viewport()
        self._bar.move(max(10, (vp.width() - self._bar.width()) // 2), 8)

    def _toggle_shelf(self, shelf):
        """开关素材窗口：独立小窗，首次打开停在编辑器旁边。"""
        if shelf.isVisible():
            shelf.hide()
            return
        shelf.place_beside(self)
        shelf.show()
        shelf.raise_()

    def _toggle_grid(self, on):
        self.scene.grid_visible = bool(on)
        self.view.viewport().update()

    def _toggle_max(self):
        if self.isMaximized():
            self.showNormal()
            self._b_max.setText("放大窗口 ⤢")
        else:
            self.showMaximized()
            self._b_max.setText("还原窗口 ⤡")

    def say(self, text):
        """转发到编辑器状态栏（StageImageItem 等通过它报提示）。"""
        self.editor.say(text)

    def _quick_import(self):
        dlg = ImportDialog(self, self.assets)
        dlg.exec()
        self._shelf_char.reload(self.assets)
        self._shelf_bg.reload(self.assets)

    def _add_button(self):
        """在开幕中央添加一个登录按钮（默认“开始游戏”）。"""
        _trace("add_button begin")
        imgs = self.stage["images"]
        n = sum(1 for x in imgs if x.get("is_button")) + 1
        y = 560 + (n - 1) * 104
        img = _stage_button("开始游戏" if n == 1 else f"按钮 {n}",
                            "start" if n == 1 else "none",
                            STAGE_W / 2, min(y, STAGE_H - 60))
        imgs.append(img)
        self._rebuild()
        self.select_image(self._items[-1])
        self.say("已添加按钮：双击或右键→「编辑按钮文字与行为」，"
                 "拖动/拉伸摆好位置，右键还能给它做运动。")
        _trace("add_button done")

    def _add_text(self):
        """在舞台上添加一段文字（默认标题位），随即打开编辑对话框。"""
        from plastic_memory.stage_text import make_text_image
        imgs = self.stage["images"]
        n = sum(1 for x in imgs if x.get("is_text"))
        text = "标题" if n == 0 else f"文字 {n + 1}"
        # 依次往下错开，避免连续添加时几段文字叠在同一处（超出舞台就贴底）
        top = 180.0 if self.mode == "seg" else 260.0
        y = min(top + n * 150.0, STAGE_H - 90.0)
        img = make_text_image(text, STAGE_W / 2, y)
        imgs.append(img)
        self._rebuild()
        self.select_image(self._items[-1])
        self.say("已添加文字：双击或右键→「编辑文字与效果」，"
                 "可改内容、字号、颜色、描边、渐变、阴影。")
        self._edit_stage_text(len(imgs) - 1)

    def _edit_stage_text(self, idx):
        """编辑舞台文字：内容/字号/颜色 + 描边/渐变/阴影，确定后重排文字框。"""
        if not (0 <= idx < len(self.stage["images"])):
            return
        img = self.stage["images"][idx]
        if not img.get("is_text"):
            return
        from plastic_memory.stage_text import fit_text_box
        _trace(f"edit_stage_text begin idx={idx}")
        dlg = StageTextDialog(self, img)
        accepted = dlg.exec() == QDialog.DialogCode.Accepted
        values = dlg.image() if accepted else None
        dlg.deleteLater()
        if not accepted:
            return
        for key, value in values.items():
            img[key] = value
        fit_text_box(img)                      # 字号/内容变了：重算文字框尺寸
        self.editor.mark_dirty()
        if 0 <= idx < len(self._items):
            it = self._items[idx]
            it._vis = _visual_state(img)
            it.refresh()
            self.select_image(it)
        self._refresh_lists()

    def _edit_button(self, idx):
        if not (0 <= idx < len(self.stage["images"])):
            return
        _trace(f"edit_button begin idx={idx}")
        img = self.stage["images"][idx]
        dlg = ButtonEditDialog(self, img)
        _trace("ButtonEditDialog constructed")
        accepted = dlg.exec() == QDialog.DialogCode.Accepted
        values = dlg.values() if accepted else None
        dlg.deleteLater()
        _trace(f"edit_button dialog closed accepted={accepted}")
        if accepted:
            if img.get("is_button"):
                img["text"], img["action"] = values
            else:
                self._set_image_button_action(idx, values[1])
                return
            self.editor.mark_dirty()
            # paint() 直接读取 img 中的文字。保留现有图元，避免销毁 Qt
            # 仍在双击、右键菜单或鼠标释放流程中引用的按钮及其他图片。
            self._items[idx].update()
            self._refresh_lists()

    # -- 舞台数据同步 -------------------------------------------------------
    def _rebuild(self):
        for it in self._items:
            self.scene.removeItem(it)
        self._items = []
        for i, img in enumerate(self.stage["images"]):
            it = StageImageItem(self, img)
            it.setZValue((0 if img.get("layer") == "bg" else 10) + i)
            self.scene.addItem(it)
            self._items.append(it)
        self._sel = None
        self._refresh_lists()

    def _refresh_lists(self):
        self._img_list.blockSignals(True)
        self._img_list.clear()
        for i, img in enumerate(self.stage["images"]):
            mark = []
            action = stage_button_action(img)
            if action != "none":
                mark.append(dict(BUTTON_ACTIONS)[action].split("（", 1)[0])
            if img.get("motions"):
                mark.append(f"{len(img['motions'])}段运动")
            tag = f"（{' · '.join(mark)}）" if mark else ""
            if img.get("is_text"):
                name = f"文字「{(img.get('text') or '').replace(chr(10), ' ')}」"
            elif img.get("is_button"):
                name = img.get("text", "按钮")
            else:
                name = img.get("asset", "")
            self._img_list.addItem(f"{i + 1}. {name}{tag}")
        if self._sel is not None and self._sel in self._items:
            # 在信号屏蔽区内同步选中行，避免 currentRowChanged 回环递归
            self._img_list.setCurrentRow(self._items.index(self._sel))
        self._img_list.blockSignals(False)
        self._refresh_motions()

    def select_image(self, it):
        if self._sel is not None and self._sel is not it:
            self._sel._selected = False
            self._sel.update()
        if it is None or (self._sel is not None and self._sel is not it):
            self._clear_mo_panel()          # 换选图片：收回运动段面板
        self._sel = it
        if it is not None:
            it._selected = True
            it.update()
            it.setFocus()
            # 记录「上次中心点」：舞台画参考标记，方便下一张图对齐定位
            self._mark_last_center(it._vis["x"], it._vis["y"])
        self._refresh_lists()
        self._update_coord()

    def _mark_last_center(self, x, y):
        """记录上次操作图片的中心，舞台显示参考标记（暖黄虚线十字）。"""
        self.scene.last_center = (float(x), float(y))
        self.view.viewport().update()

    def _pick_from_list(self, row):
        if 0 <= row < len(self._items):
            self.select_image(self._items[row])

    def stage_changed(self):
        self._refresh_lists()
        self._update_coord()

    def _update_coord(self, mouse_scene=None):
        """底部坐标条：鼠标位置 + 选中图中心/尺寸 + 上次中心（舞台坐标系）。"""
        if not hasattr(self, "_coord"):
            return
        if mouse_scene is not None and 0 <= mouse_scene.x() <= STAGE_W \
                and 0 <= mouse_scene.y() <= STAGE_H:
            txt = f"鼠标 ({mouse_scene.x():.0f}, {mouse_scene.y():.0f})"
        else:
            txt = "鼠标 (—, —)"
        if self._sel is not None:
            v = self._sel._vis
            txt += f"　·　选中中心 ({v['x']:.0f}, {v['y']:.0f}) {v['w']:.0f}×{v['h']:.0f}"
        if self.scene.last_center is not None:
            lx, ly = self.scene.last_center
            txt += f"　·　上次中心 ({lx:.0f}, {ly:.0f})"
        self._coord.setText(txt)

    def eventFilter(self, obj, ev):
        """监听舞台 viewport：鼠标移动实时显示舞台坐标（view 本体收不到鼠标事件）。"""
        try:
            if obj is self.view.viewport() and ev.type() == QEvent.Type.MouseMove:
                sp = self.view.mapToScene(ev.position().toPoint())
                self._update_coord(sp)
        except RuntimeError:
            # 进程退出阶段 C++ 视图已销毁而事件仍在派发：安静跳过
            return True
        return super().eventFilter(obj, ev)

    # -- 素材拖入 ---------------------------------------------------------
    def _shelf_drop(self, cat, name, gpos):
        vp = self.view.viewport()
        local = vp.mapFromGlobal(gpos)
        if not vp.rect().contains(local):
            self.say("要放到舞台上：按住素材拖到舞台区域里再松手。")
            return
        pos = self.view.mapToScene(local)
        pm = self.assets.pixmap(cat, name)
        if pm is None:
            QMessageBox.warning(self, "放置失败", f"素材「{name}」读取失败。")
            return
        if cat == "bg":
            w, h = STAGE_W, STAGE_H
            x, y = STAGE_W / 2, STAGE_H / 2
        else:
            h = min(720.0, pm.height() * 1.0)
            w = pm.width() * (h / pm.height())
            x = max(w / 2, min(STAGE_W - w / 2, pos.x()))
            y = max(h / 2, min(STAGE_H - h / 2, pos.y()))
        img = _stage_image(cat, name, x, y, w, h)
        self.stage["images"].append(img)
        self._rebuild()
        self.select_image(self._items[-1])
        self.editor.say(f"已把「{name}」放上舞台，按住可拖动，拉边缘框可缩放。")

    # -- 图片右键菜单 -------------------------------------------------------
    def image_menu(self, it, gpos):
        idx = self._items.index(it)
        img = self.stage["images"][idx]
        menu = QMenu(self)
        if img.get("is_text"):
            menu.addAction("编辑文字与效果…").triggered.connect(
                lambda: self._edit_stage_text(idx))
            menu.addSeparator()
        elif img.get("is_button"):
            menu.addAction("编辑按钮文字与行为…").triggered.connect(
                lambda: self._edit_button(idx))
            menu.addSeparator()
        elif self.mode == "opening":
            is_button = stage_button_action(img) != "none"
            menu.addAction("编辑图片按钮行为…" if is_button else "设为按钮…").triggered.connect(
                lambda: self._edit_button(idx))
            if is_button:
                menu.addAction("取消按钮功能").triggered.connect(
                    lambda: self._set_image_button_action(idx, "none"))
            menu.addSeparator()
        rot_menu = menu.addMenu("旋转")
        rot_menu.addAction("精确设置角度…").triggered.connect(
            lambda: self._set_rotation(idx))
        for a in (-90, -45, -15, 0, 15, 45, 90):
            rot_menu.addAction(f"{a:+d}°" if a else "归零 (0°)").triggered.connect(
                lambda _=False, a=a: self._rotate_by(idx, a))
        act = menu.addAction("变化…（移动/拉伸/旋转成一段运动）")
        act.triggered.connect(lambda: self._begin_motion(idx))
        act = menu.addAction("隐藏…")
        act.triggered.connect(lambda: self._hide_motion(idx))
        act = menu.addAction("透明度…")
        act.triggered.connect(lambda: self._set_opacity(idx))
        act = menu.addAction("差分…")
        act.triggered.connect(lambda: self._diff_motion(idx))
        # 预设动作：入场动作 / 退场动作 / 一键循环的简单动作
        preset_menu = menu.addMenu("预设动作")
        enter_menu = preset_menu.addMenu("入场动作")
        cur_ap = img.get("appear") or "none"
        for label, val in APPEAR_MODES:
            mark = "● " if val == cur_ap else ""
            enter_menu.addAction(mark + label).triggered.connect(
                lambda _=False, v=val: self._set_appear(idx, v))
        exit_menu = preset_menu.addMenu("退场动作")
        cur_exit = img.get("exit") or "none"
        for label, val in EXIT_MODES:
            mark = "● " if val == cur_exit else ""
            exit_menu.addAction(mark + label).triggered.connect(
                lambda _=False, v=val: self._set_exit(idx, v))
        simple_menu = preset_menu.addMenu("简单动作")
        active_simple = {m.get("preset") for m in (img.get("motions") or [])
                         if m.get("preset")}
        for label, val in SIMPLE_ACTIONS:
            mark = "● " if val in active_simple else ""
            simple_menu.addAction(mark + label).triggered.connect(
                lambda _=False, v=val: self._apply_simple_action(idx, v))
        simple_menu.addSeparator()
        simple_menu.addAction("清除简单动作").triggered.connect(
            lambda: self._remove_simple_actions(idx))
        preset_menu.addSeparator()
        preset_menu.addAction("清除全部预设动作").triggered.connect(
            lambda: self._clear_preset_actions(idx))
        # 重复（往返循环）：对已编好的最后一段运动一键设置
        motions = img.get("motions") or []
        if motions:
            if motions[-1].get("loop"):
                menu.addAction("取消最后一段运动的重复").triggered.connect(
                    lambda: self._toggle_motion_loop(motions, len(motions) - 1))
            else:
                menu.addAction("最后一段运动设为重复（往返循环）").triggered.connect(
                    lambda: self._toggle_motion_loop(motions, len(motions) - 1))
        menu.addSeparator()
        menu.addAction("移到最前").triggered.connect(lambda: self._reorder(idx, -1))
        menu.addAction("移到最后").triggered.connect(lambda: self._reorder(idx, 1))
        menu.addSeparator()
        menu.addAction("删除这段文字" if img.get("is_text") else "删除这张图").triggered.connect(
            lambda: self._remove_image(idx))
        menu.exec(gpos)

    def _rotate_by(self, idx, delta):
        """把当前视觉角度加 delta，写回锚点（或最后一段变化的末状态）。"""
        it = self._items[idx]
        it._vis["rot"] = ((it._vis.get("rot", 0.0) + delta + 180) % 360) - 180
        it._commit_visual()
        it.refresh()
        self._refresh_lists()
        self._update_coord()

    def _set_appear(self, idx, val):
        """设置入场动作（none 不落盘，保持工程干净）。"""
        img = self.stage["images"][idx]
        if val == "none":
            img.pop("appear", None)
        else:
            img["appear"] = val
        self.editor.mark_dirty()
        self.editor.say(
            f"入场动作已设为「{APPEAR_LABELS.get(val, val)}」（预览本段演出可见效果）。")

    def _set_exit(self, idx, val):
        """设置退场动作：离开节点/被替换时播放。"""
        img = self.stage["images"][idx]
        if val == "none":
            img.pop("exit", None)
        else:
            img["exit"] = val
        self.editor.mark_dirty()
        self.editor.say(
            f"退场动作已设为「{EXIT_LABELS.get(val, val)}」"
            "（切换节点、角色被换下时播放）。")

    def _apply_simple_action(self, idx, preset):
        """一键追加循环简单动作；同类旧预设先清掉，避免叠加跑偏。"""
        img = self.stage["images"][idx]
        it = self._items[idx]
        img["motions"] = [m for m in (img.get("motions") or [])
                          if not m.get("preset")]
        it.sync_vis()                        # 先回到非预设运动的末状态
        img.setdefault("motions", []).append(
            simple_action_motion(preset, dict(it._vis)))
        self._refresh_lists()
        self._motion_list.setCurrentRow(len(img["motions"]) - 1)
        self.editor.mark_dirty()
        self.editor.say(
            f"已加入简单动作「{SIMPLE_LABELS.get(preset, preset)}」："
            "循环播放，预览本段演出可见。")

    def _remove_simple_actions(self, idx):
        img = self.stage["images"][idx]
        kept = [m for m in (img.get("motions") or []) if not m.get("preset")]
        if len(kept) == len(img.get("motions") or []):
            return
        img["motions"] = kept
        self._items[idx].sync_vis()
        self._refresh_lists()
        self.editor.mark_dirty()
        self.editor.say("已清除简单动作。")

    def _clear_preset_actions(self, idx):
        """清除入场、退场与全部简单动作，保留手编的变化/隐藏/差分。"""
        img = self.stage["images"][idx]
        img.pop("appear", None)
        img.pop("exit", None)
        img["motions"] = [m for m in (img.get("motions") or [])
                          if not m.get("preset")]
        self._items[idx].sync_vis()
        self._refresh_lists()
        self.editor.mark_dirty()
        self.editor.say("已清除全部预设动作。")

    def _set_rotation(self, idx):
        it = self._items[idx]
        cur = round(it._vis.get("rot", 0.0))
        val, ok = QInputDialog.getInt(
            self, "旋转角度", "旋转角度（−180 ～ 180，正为顺时针）：", cur, -180, 180, 1)
        if not ok:
            return
        it._vis["rot"] = float(val)
        it._commit_visual()
        it.refresh()
        self._refresh_lists()
        self._update_coord()

    def _set_image_button_action(self, idx, action):
        """只修改行为，不重建正接收鼠标事件的图元。"""
        img = self.stage["images"][idx]
        img.pop("start_button", None)
        if action == "none":
            img.pop("action", None)
        else:
            img["action"] = action
        self.editor.mark_dirty()
        self._items[idx].update()
        self._refresh_lists()
        label = dict(BUTTON_ACTIONS).get(action, "普通图片").split("（", 1)[0]
        self.say(f"图片点击行为已设为「{label}」。")

    def _reorder(self, idx, where):
        imgs = self.stage["images"]
        img = imgs.pop(idx)
        imgs.insert(0 if where < 0 else len(imgs), img)
        self._rebuild()

    def _remove_image(self, idx):
        # 先断开所有指向该图的引用（选中项/运动段面板/运动编辑态），
        # 再删数据重建——否则悬空的 QGraphicsObject 引用会在 removeItem
        # 与后续重绘/事件派发中崩溃（带差分图的 pixmap 引用尤其致命）。
        victim = self._items[idx] if 0 <= idx < len(self._items) else None
        self._clear_mo_panel()
        if self._motion_edit is not None and self._motion_edit.get("idx") == idx:
            self._cancel_motion()
        if victim is not None:
            if self._sel is victim:
                self._sel._selected = False
                self._sel = None
            victim.setAcceptHoverEvents(False)
            victim.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
            victim.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
            victim._pm = None                     # 断 pixmap 引用
            victim._diff_pm = None                # 断附图 pixmap 引用（防悬空）
            try:
                victim.update()
            except RuntimeError:
                pass
        del self.stage["images"][idx]
        self._rebuild()

    # -- 四种运动 / 透明度 ---------------------------------------------------
    def _begin_motion(self, idx):
        """变化：进入运动编辑——其他图片淡出干扰，调整后保存为末状态。

        两定型工作流（对齐用户心智模型）：
        ① 进入时先把图元摆到「现有全部运动叠加后的末态」并快照为本次起点；
        ② 拖动/拉伸只改工作区视觉（不写数据），点保存才追加新「变化」段；
        初始锚点（播放起点）不受影响。"""
        if self._motion_edit is not None:
            self._cancel_motion()
        self._clear_mo_panel()                 # 与运动段选中编辑互斥
        it = self._items[idx]
        img = self.stage["images"][idx]
        # 起点＝全部运动叠加后的末态（新运动从这里继续演，不会凭空跳）
        it.set_visual_upto(len(img.get("motions") or []))
        self._motion_edit = {"idx": idx, "vis": dict(it._vis)}
        for i, other in enumerate(self._items):
            if i != idx:
                other.setOpacity(0.14)
        self.select_image(it)
        self._bar.move(max(10, (self.view.viewport().width() - self._bar.width()) // 2), 8)
        self._bar.show()
        self._bar.raise_()

    def _save_motion(self):
        me = self._motion_edit
        if me is None:
            return
        idx = me["idx"]
        it = self._items[idx]
        img = self.stage["images"][idx]
        to = {k: it._vis[k] for k in ("x", "y", "w", "h", "rot")}
        sfx = "" if self._bar_sfx.currentIndex() == 0 else self._bar_sfx.currentText()
        img.setdefault("motions", []).append(
            {"kind": "变化", "dur": self._bar_dur.value(), "sfx": sfx, "to": to})
        self._motion_edit = None
        self._bar.hide()
        for other in self._items:
            other.setOpacity(other._vis.get("opacity", 1.0))
        self._refresh_lists()
        # 保存后自动选中新段（面板可继续微调）；此时舞台应停在新末状态，
        # 不回跳——挂一次性豁免标记，_pick_motion 见到即跳过回跳。
        if img.get("motions"):
            self._mo_skip_jump = True
            self._motion_list.setCurrentRow(len(img["motions"]) - 1)
        self.say("已保存这段「变化」：从进入编辑时的起点，变化到你摆的末状态。")

    def _cancel_motion(self):
        me = self._motion_edit
        if me is None:
            return
        it = self._items[me["idx"]]
        it._vis = dict(me["vis"])
        it.refresh()
        self._motion_edit = None
        self._bar.hide()
        for other in self._items:
            other.setOpacity(other._vis.get("opacity", 1.0))

    def _hide_motion(self, idx):
        img = self.stage["images"][idx]
        dlg = MotionParamDialog(self, "隐藏", self.assets, img.get("cat", "char"))
        if dlg.exec() != QDialog.DialogCode.Accepted or "op" not in dlg.result_value():
            return
        v = dlg.result_value()
        img.setdefault("motions", []).append(
            {"kind": "隐藏", "dur": v["dur"], "sfx": v["sfx"], "to_op": v["op"]})
        self._items[idx].sync_vis()          # 编辑器即时反馈隐藏后的样子
        self._refresh_lists()
        self.select_image(self._items[idx])
        self.say("已加入「隐藏」运动：透明度将渐变到设定值。")

    def _set_opacity(self, idx):
        """透明度＝设置图片的初始透明度（锚点属性，不是运动）。"""
        img = self.stage["images"][idx]
        dlg = MotionParamDialog(self, "透明度", self.assets, img.get("cat", "char"))
        if dlg.exec() != QDialog.DialogCode.Accepted or "op" not in dlg.result_value():
            return
        img["opacity"] = dlg.result_value()["op"]
        self._items[idx].sync_vis()
        self._refresh_lists()
        self.select_image(self._items[idx])

    def _diff_motion(self, idx):
        img = self.stage["images"][idx]
        dlg = MotionParamDialog(self, "差分", self.assets, img.get("cat", "char"))
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        v = dlg.result_value()
        if not v.get("replace"):
            return
        img.setdefault("motions", []).append(
            {"kind": "差分", "dur": v["dur"], "sfx": v["sfx"],
             "replace": v["replace"], "cat": img.get("cat", "char")})
        self._items[idx].sync_vis()           # 附图立即变实（1 号透明化）
        self._refresh_lists()
        self.say("已加入「差分」附图：切换时原图透明化、差分图变实（同一张图，不重新登场）。")

    # -- 右侧列表右键 -------------------------------------------------------
    def _img_list_menu(self, pos):
        row = self._img_list.row(self._img_list.itemAt(pos))
        if 0 <= row < len(self._items):
            self.image_menu(self._items[row], self._img_list.mapToGlobal(pos))

    def _motion_list_menu(self, pos):
        if self._sel is None:
            return
        idx = self._items.index(self._sel)
        img = self.stage["images"][idx]
        motions = img.get("motions") or []
        it = self._motion_list.itemAt(pos)
        if it is None:
            return
        j = self._motion_list.row(it)
        if not (0 <= j < len(motions)):
            return
        m = motions[j]
        menu = QMenu(self)
        if m.get("kind") == "变化":
            menu.addAction("改末状态…（跳回该段初始状态编辑）").triggered.connect(
                lambda: self._edit_motion_end(idx, j))
        menu.addAction("删除这段运动").triggered.connect(
            lambda: (motions.pop(j), self._clear_mo_panel(), self._refresh_motions()))
        menu.addAction("设为重复（往返循环）" if not m.get("loop")
                       else "取消重复").triggered.connect(
            lambda: self._toggle_motion_loop(motions, j))
        menu.addAction("上移").triggered.connect(
            lambda: self._move_motion(motions, j, -1))
        menu.addAction("下移").triggered.connect(
            lambda: self._move_motion(motions, j, 1))
        menu.exec(self._motion_list.mapToGlobal(pos))

    # -- 选中运动段：回跳初始状态 + 双状态面板 ------------------------------
    def _pick_motion(self, row):
        """点选运动列表某段：舞台回跳该段的初始状态并显示双状态面板。

        初始状态 = 锚点叠加前 j-1 段运动（第 j 段播放前的样子）；
        面板显示初始值与末状态值，末状态可直接改数值保存。
        """
        if self._sel is None or self._motion_edit is not None:
            return
        if not (0 <= row):
            return
        try:
            idx = self._items.index(self._sel)
        except ValueError:                  # 选中项已被删（时序窗口）：安全退出
            self._sel = None
            self._clear_mo_panel()
            return
        if idx >= len(self.stage["images"]):
            self._clear_mo_panel()
            return
        img = self.stage["images"][idx]
        motions = img.get("motions") or []
        if row >= len(motions):
            return
        m = motions[row]
        if m.get("kind") != "变化":
            # 差分/隐藏等段：同样回跳该段初始状态（差分段选中＝看切换前的原图）
            self._clear_mo_panel()
            if not getattr(self, "_mo_skip_jump", False):
                it = self._items[idx]
                it.set_visual_upto(row)
                self._update_coord()
            else:
                self._mo_skip_jump = False
            return
        self._mo_editing = (idx, row)
        st0 = _visual_state(img, upto=row)          # 该段初始状态
        to = m.get("to") or {}
        self._mo_init.setText(
            f"初始：X {st0['x']:.0f} · Y {st0['y']:.0f} · "
            f"W {st0['w']:.0f} · H {st0['h']:.0f} · ROT {st0['rot']:.0f}°")
        self._mo_panel.setVisible(True)
        self._mo_loading = True
        for k, sp in self._mo_spin.items():
            sp.setValue(int(round(float(to.get(k, st0[k])))))
        self._mo_loading = False
        # 舞台图元回跳初始状态（位形+差分一并还原：直观看到运动从哪里出发）
        # 例外：刚保存的新段（豁免标记）——停在末状态不回跳
        if getattr(self, "_mo_skip_jump", False):
            self._mo_skip_jump = False
        else:
            it = self._items[idx]
            it.set_visual_upto(row)
            self._update_coord()

    def _mo_spin_changed(self, key):
        if getattr(self, "_mo_loading", False) or not self._mo_panel.isVisible():
            return
        me = self._mo_editing
        if me is None:                        # 面板收起后仍到达的信号：忽略
            return
        idx, j = me
        if idx >= len(self.stage["images"]) or idx >= len(self._items):
            self._clear_mo_panel()            # 图已删：收回面板防悬空
            return
        img = self.stage["images"][idx]
        motions = img.get("motions") or []
        if j >= len(motions):
            self._clear_mo_panel()            # 段已删：收回面板防悬空
            return
        m = motions[j]
        if m.get("kind") != "变化":           # 段被重排成差分等：非数值段不写
            self._clear_mo_panel()
            return
        to = m.setdefault("to", {})
        to[key] = self._mo_spin[key].value()
        # 联动显示：直接预览到末状态看效果（位形+差分）
        it = self._items[idx]
        it.set_visual_upto(j + 1)
        self._update_coord()

    def _apply_motion_end(self):
        """「改末状态」：把面板数值写回该段运动的 to（舞台已实时联动）。"""
        if not self._mo_panel.isVisible() or self._mo_editing is None:
            return
        idx, j = self._mo_editing
        if idx >= len(self.stage["images"]) or idx >= len(self._items):
            self._clear_mo_panel()
            return
        img = self.stage["images"][idx]
        motions = img.get("motions") or []
        if j >= len(motions) or motions[j].get("kind") != "变化":
            self._clear_mo_panel()
            return
        m = motions[j]
        to = m.setdefault("to", {})
        for k, sp in self._mo_spin.items():
            to[k] = sp.value()
        self.editor.mark_dirty()
        self.say("已改这段「变化」的末状态（舞台所见即新末状态）。")
        self._refresh_motions()
        # 保持选中该段：面板继续可调
        self._mo_editing = (idx, j)
        m2 = (img.get("motions") or [])[j]
        self._mo_loading = True
        for k, sp in self._mo_spin.items():
            sp.setValue(int(round(float((m2.get("to") or {}).get(k, 0)))))
        self._mo_loading = False

    def _edit_motion_end(self, idx, j):
        """右键「改末状态」：聚焦该段并走 _pick_motion 流程（回跳+面板）。"""
        self.select_image(self._items[idx])
        self._motion_list.setCurrentRow(j)
        self._pick_motion(j)

    def _clear_mo_panel(self):
        """清掉双状态面板与编辑标记（换选图片/取消运动编辑时调用）。"""
        self._mo_editing = None
        self._mo_panel.setVisible(False)

    def _refresh_motions(self):
        self._motion_list.clear()
        if self._sel is None:
            self._clear_mo_panel()
            return
        idx = self._items.index(self._sel)
        img = self.stage["images"][idx]
        for j, m in enumerate(img.get("motions") or []):
            kind = m.get("kind", "变化")
            extra = ""
            if kind == "变化":
                if m.get("preset"):
                    extra = "（相对当前位置往返）"
                else:
                    to = m.get("to") or {}
                    extra = f"→ ({to.get('x', 0):.0f},{to.get('y', 0):.0f}) {to.get('w', 0):.0f}×{to.get('h', 0):.0f}"
            elif kind == "隐藏":
                extra = f"→ 透明度 {m.get('to_op', 0) * 100:.0f}%"
            elif kind == "差分":
                extra = f"→ 换成 {m.get('replace', '')}"
            loop_mark = "  ∞重复" if m.get("loop") else ""
            preset = m.get("preset")
            preset_mark = (f"  · 预设：{SIMPLE_LABELS.get(preset, preset)}"
                           if preset else "")
            self._motion_list.addItem(
                f"{j + 1}. {kind} {m.get('dur', 500)}ms{extra}{loop_mark}{preset_mark}")
        # 编辑标记过期（段被删/移动）：收回面板
        if self._mo_editing is not None:
            m_idx, m_j = self._mo_editing
            if m_idx >= len(self.stage["images"]) \
                    or m_j >= len(self.stage["images"][m_idx].get("motions") or []):
                self._clear_mo_panel()

    def _toggle_motion_loop(self, motions, j):
        """设置/取消某段运动的「重复」：播放时从始到末、末到始往返循环。"""
        m = motions[j]
        if m.get("loop"):
            m["loop"] = False
            self.say("已取消重复：这段运动只做一次。")
        else:
            m["loop"] = True
            self.say("已设为重复：这段运动将从始到末、末到始反复变化"
                     "（之后的运动不再执行）。")
        self._refresh_motions()

    def _move_motion(self, motions, j, d):
        k = j + d
        if not (0 <= k < len(motions)):
            return
        motions[j], motions[k] = motions[k], motions[j]
        self._refresh_motions()

    # -- 预览 / 保存 ---------------------------------------------------------
    def _preview(self):
        self._commit(to_model=False)
        seg = None
        if self.mode == "seg":
            seg = dict(self.seg)
            seg["_event_bg"] = (self.node.get("event_props") or {}).get("bg", "")
            seg["_event_blur"] = (self.node.get("event_props") or {}).get("blur", False)
        StagePreviewDialog(self, self.editor, self.stage, seg).exec()

    def _seg_props(self, pos):
        if self.mode != "seg":
            return
        dlg = SegPropsDialog(self, self.editor, self.node, self.seg)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            dlg.apply_to(self.seg)
            self.editor.mark_dirty()

    def _edit_dlg(self):
        """编辑本段对话框：编辑器 + 舞台虚线框拖动定位，保存写 seg["dlg"]。"""
        if self.mode != "seg" or self.seg is None:
            return
        spec = self.seg.get("dlg") or default_dlg_spec()
        preview = DlgPreviewItem(spec)
        self.scene.addItem(preview)
        dlg = DlgEditDialog(self, self.editor, self.seg, preview_item=preview)

        def on_moved(x, y):
            for k, v in (("x", int(x)), ("y", int(y))):
                sp = dlg._sp[k]
                sp.blockSignals(True)
                sp.setValue(v)
                sp.blockSignals(False)
                dlg._spec[k] = v
        preview.moved.connect(on_moved)
        try:
            ret = dlg.exec()
        finally:
            self.scene.removeItem(preview)
            preview.deleteLater()
        if ret == QDialog.DialogCode.Accepted:
            out = dlg.spec()
            if out.get("use"):
                self.seg["dlg"] = out
                self.editor.say("本段对话框已保存（演出保存并退出时生效）。")
            else:
                self.seg.pop("dlg", None)
                self.editor.say("本段已恢复全局皮肤对话框。")
            self.editor.mark_dirty()

    def _commit(self, to_model=True):
        if self.mode == "seg":
            self.seg["stage"] = self.stage
            if to_model:
                self.node["segments"][self.target["index"]] = self.seg
        elif to_model:
            self.node["open_stage"] = self.stage

    def _save_exit(self):
        _trace("save_exit begin")
        self._commit(to_model=True)
        self._close_shelves()
        self.editor.mark_dirty()
        self.editor.say("演出已保存。")
        self.accept()
        _trace("save_exit accepted")

    def reject(self):
        _trace("StageEditor reject")
        # 运动编辑中按 Esc：先退出运动编辑而不是关窗
        if self._motion_edit is not None:
            self._cancel_motion()
            return
        self._close_shelves()
        super().reject()
        _trace("StageEditor rejected")

    def _close_shelves(self):
        _trace("close_shelves begin")
        for shelf in (self._shelf_char, self._shelf_bg):
            if shelf is not None and shelf.isVisible():
                shelf.close()
        _trace("close_shelves done")
