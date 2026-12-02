"""Stage buttons, motions, dialog appearance, and playback previews."""

from plastic_memory.constants import (
    ACCENT_BRIGHT,
    ASSET_CATS,
    AUDIO_CATS,
    FONT_UI,
    STAGE_H,
    STAGE_W,
    TEXT_DIM,
    TEXT_MAIN,
    TEXT_SUB,
)
from plastic_memory.core.stage import BUTTON_ACTIONS, default_dlg_spec, stage_button_action
from plastic_memory.qt import (
    QCheckBox,
    QColor,
    QColorDialog,
    QComboBox,
    QDialog,
    QFont,
    QFormLayout,
    QFrame,
    QGraphicsItem,
    QGraphicsObject,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsTextItem,
    QGraphicsView,
    QHBoxLayout,
    QIcon,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPainter,
    QPainterPath,
    QPen,
    QPlainTextEdit,
    QPointF,
    QPushButton,
    QRectF,
    QSize,
    QSpinBox,
    QTransform,
    QVBoxLayout,
    QWidget,
    Qt,
    Signal,
)
from plastic_memory.runtime.appearance import APPEAR_MODES, animate_appear
from plastic_memory.runtime.stage import StageAnimator, Typer
from plastic_memory.ui.story_dialogs import _no_default


class ButtonEditDialog(QDialog):
    """登录界面按钮编辑：文字按钮可改文字，图片按钮保留原图。"""

    def __init__(self, parent, img):
        super().__init__(parent)
        image_button = not img.get("is_button")
        self.setWindowTitle("图片按钮行为" if image_button else "编辑按钮")
        self.setMinimumWidth(430)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 24, 14)
        lay.setSpacing(10)
        form = QFormLayout()
        form.setSpacing(10)
        self._text = QLineEdit(self)
        self._text.setText(img.get("text", ""))
        self._text.setPlaceholderText("例：开始游戏 / 继续游戏 / 设置 / 退出")
        if image_button:
            self._text.hide()
        else:
            form.addRow("按钮文字：", self._text)
        self._action = QComboBox()
        self._action.addItem("普通图片（不作为按钮）" if image_button else "未设置行为", "none")
        for key, label in BUTTON_ACTIONS:
            self._action.addItem(label, key)
        cur = stage_button_action(img)
        i = self._action.findData(cur)
        self._action.setCurrentIndex(max(0, i))
        form.addRow("点击行为：", self._action)
        lay.addLayout(form)
        note = QLabel(("保留图片外观、位置和运动，只改变点击功能。\n" if image_button else
                       "按钮可拖动、拉手柄缩放、右键做运动（含重复往返）。\n")
                      + "开幕至少留一个「开始游戏」，否则点画面空白处开始。")
        note.setWordWrap(True)
        note.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:{TEXT_SUB};")
        lay.addWidget(note)
        box = QHBoxLayout()
        b_cancel = QPushButton("取消")
        b_cancel.setObjectName("btnGhost")
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("确定")
        b_ok.setObjectName("btnPrimary")
        b_ok.clicked.connect(self.accept)
        _no_default(b_cancel)
        _no_default(b_ok)
        box.addStretch(1)
        box.addWidget(b_cancel)
        box.addWidget(b_ok)
        lay.addLayout(box)

    def values(self):
        return self._text.text().strip() or "按钮", self._action.currentData()


class MotionParamDialog(QDialog):
    """运动/透明度参数：隐藏（目标透明度）、透明度（初始值）、差分（替换图）。

    共同子选项：运动的时间、运动发生时同步发生的音效。
    """

    def __init__(self, parent, kind, assets, cat):
        super().__init__(parent)
        self.setWindowTitle({"隐藏": "隐藏 · 运动参数", "透明度": "透明度",
                             "差分": "差分 · 运动参数"}[kind])
        self.setMinimumWidth(340)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 14)
        lay.setSpacing(10)
        form = QFormLayout()
        form.setSpacing(10)

        self._op = None
        if kind == "隐藏":
            tip = QLabel("隐藏＝在运动时间内透明度逐渐变化到设定值。")
            tip.setWordWrap(True)
            tip.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#969CA4;")
            lay.addWidget(tip)
            self._op = QSpinBox()
            self._op.setRange(0, 100)
            self._op.setValue(0)
            self._op.setSuffix(" %")
            form.addRow("隐藏到透明度：", self._op)
        elif kind == "透明度":
            tip = QLabel("透明度＝设置这张图片的初始透明度（不是运动）。")
            tip.setWordWrap(True)
            tip.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#969CA4;")
            lay.addWidget(tip)
            self._op = QSpinBox()
            self._op.setRange(1, 100)
            self._op.setValue(100)
            self._op.setSuffix(" %")
            form.addRow("初始透明度：", self._op)

        self._replace = None
        if kind == "差分":
            tip = QLabel("差分＝发生这段运动时，图片被替换为另一张图片。")
            tip.setWordWrap(True)
            tip.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#969CA4;")
            lay.addWidget(tip)
            self._replace = QComboBox()
            for name in assets.list(cat):
                self._replace.addItem(name)
            if self._replace.count() == 0:
                QMessageBox.information(self, "差分",
                                        "该类别还没有其他素材可替换，先去「导入」里添加。")
            form.addRow("替换为：", self._replace)

        self._dur = QSpinBox()
        self._dur.setRange(100, 10000)
        self._dur.setSingleStep(100)
        self._dur.setValue(800)
        self._dur.setSuffix(" ms")
        form.addRow("运动时间：", self._dur)

        self._sfx = QComboBox()
        self._sfx.addItem("（无音效）")
        for name in assets.list("sfx"):
            self._sfx.addItem(name)
        form.addRow("同步音效：", self._sfx)
        lay.addLayout(form)

        box = QHBoxLayout()
        b_cancel = QPushButton("取消")
        b_cancel.setObjectName("btnGhost")
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("确定")
        b_ok.setObjectName("btnPrimary")
        b_ok.clicked.connect(self.accept)
        box.addStretch(1)
        box.addWidget(b_cancel)
        box.addWidget(b_ok)
        lay.addLayout(box)

    def result_value(self):
        sfx = "" if self._sfx.currentIndex() == 0 else self._sfx.currentText()
        v = {"dur": self._dur.value(), "sfx": sfx}
        if self._op is not None:
            v["op"] = self._op.value() / 100.0
        if self._replace is not None:
            v["replace"] = self._replace.currentText()
        return v


class DlgPreviewItem(QGraphicsObject):
    """舞台上的对话框拖动预览：虚线圆角框 + 角标，拖动即改位置。

    拖动用与 StageImageItem 同款的自管鼠标事件方案（按住→记录场景起点，
    move→位移加到 rect），不复用 ItemIsMovable+itemChange：后者在
    PySide6 6.12 下 value 已解包（无 toPointF），且拦截返回 (0,0) 会与
    Qt 内部位移累计互相打架，导致坐标漂移（“无法拖动”根因二）。
    """

    moved = Signal(float, float)              # 左上角 x/y（舞台坐标）

    def __init__(self, spec):
        super().__init__()
        self.setZValue(9)                     # 舞台图元(10)之下、网格之上
        self.setCursor(Qt.SizeAllCursor)
        self._press = None                    # 拖动起点（场景坐标）
        self._r0 = None                       # 按下时的 rect
        self._sync_rect(spec)

    def _sync_rect(self, spec):
        self.prepareGeometryChange()
        self._r = QRectF(float(spec.get("x", 70)), float(spec.get("y", STAGE_H - 236)),
                         float(spec.get("w", STAGE_W - 140)), float(spec.get("h", 196)))
        self.update()

    def _clamp(self, x, y):
        x = max(0.0, min(STAGE_W - self._r.width(), x))
        y = max(0.0, min(STAGE_H - self._r.height(), y))
        return x, y

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press = QPointF(e.scenePos())
            self._r0 = QRectF(self._r)
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._press is not None:
            d = e.scenePos() - self._press
            x, y = self._clamp(self._r0.x() + d.x(), self._r0.y() + d.y())
            self.prepareGeometryChange()
            self._r.moveTo(x, y)
            self.update()
            self.moved.emit(x, y)
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._press is not None:
            self._press = None
            self._r0 = None
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def boundingRect(self):
        return self._r.adjusted(-30, -34, 30, 34)

    def paint(self, qp, *_):
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(ACCENT_BRIGHT), 2.2, Qt.PenStyle.DashLine)
        qp.setPen(pen)
        qp.setBrush(QColor(20, 25, 58, 150))
        qp.drawRoundedRect(self._r, 14, 14)
        f = QFont(FONT_UI)
        f.setPixelSize(15)
        qp.setFont(f)
        qp.setPen(QColor(ACCENT_BRIGHT))
        qp.drawText(QRectF(self._r.x(), self._r.y() - 30, self._r.width(), 24),
                    Qt.AlignmentFlag.AlignLeft, "对话框（拖动定位 · 双击编辑关闭）")

    def itemChange(self, change, value):
        # 保留兜底：万一有代码 setPos（非拖动路径），同样把位置写进 rect
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange and \
                self.scene() is not None and not self._press:
            p = value if isinstance(value, QPointF) else QPointF(value)
            if (p.x(), p.y()) != (0.0, 0.0):
                self.prepareGeometryChange()
                x, y = self._clamp(p.x(), p.y())
                self._r.moveTo(x, y)
                self.update()
                self.moved.emit(x, y)
            return QPointF(0, 0)
        return super().itemChange(change, value)

    def rect(self):
        return QRectF(self._r)


class DlgEditDialog(QDialog):
    """段落对话框编辑：素材/纯色、大小位置（九宫格+数值+舞台拖动）、
    预设动作（入场）、消失规则（下一段/保留/第 N 段）。"""

    GRID = (  # 九宫格预设（左上/中上/右上…左下/中下/右下）
        ("左上", 24, 24), ("中上", None, 24), ("右上", -24, 24),
        ("左中", 24, None), ("居中", None, None), ("右中", -24, None),
        ("左下", 24, -24), ("下中", None, -24), ("右下", -24, -24),
    )

    def __init__(self, parent, editor, seg, preview_item=None):
        super().__init__(parent)
        self.setWindowTitle("编辑本段对话框")
        self.editor = editor
        self.seg = seg
        self.preview = preview_item
        self.assets = editor.assets
        self.setMinimumSize(560, 560)
        spec = dict(seg.get("dlg") or default_dlg_spec())
        self._spec = spec

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 16, 22, 14)
        lay.setSpacing(8)
        t = QLabel("本段对话框（只影响这一段；文字与对话框一同动画出场）")
        t.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4;")
        lay.addWidget(t)

        self._ck_use = QCheckBox("本段使用自定义对话框")
        self._ck_use.setChecked(bool(spec.get("use", True)))
        self._ck_use.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:13px; color:{TEXT_MAIN};")
        lay.addWidget(self._ck_use)

        # -- 素材 / 颜色 ------------------------------------------------
        g1 = QFrame()
        g1.setObjectName("panel")
        v1 = QVBoxLayout(g1)
        v1.setContentsMargins(12, 8, 12, 8)
        v1.setSpacing(6)
        v1.addWidget(QLabel("底图素材（可选背景图/人物图/物品图，或纯色）："))
        row1 = QHBoxLayout()
        self._cb_cat = QComboBox()
        self._cb_cat.addItem("纯色填充")
        for cat, label in ASSET_CATS:
            if cat not in AUDIO_CATS:
                self._cb_cat.addItem(label, cat)
        ast = spec.get("asset") or {}
        if ast.get("cat"):
            i = self._cb_cat.findData(ast["cat"])
            if i >= 0:
                self._cb_cat.setCurrentIndex(i)
        self._cb_cat.currentIndexChanged.connect(self._reload_assets)
        self._lw_assets = QListWidget()
        self._lw_assets.setIconSize(QSize(52, 52))
        self._lw_assets.setViewMode(QListWidget.ViewMode.IconMode)
        self._lw_assets.setResizeMode(QListWidget.ResizeMode.Adjust)
        self._lw_assets.setMaximumHeight(116)
        self._lw_assets.setWordWrap(False)
        if ast.get("name"):
            self._sel_name = ast["name"]
        else:
            self._sel_name = ""
        self._reload_assets()
        self._lw_assets.itemClicked.connect(self._pick_asset)
        row1.addWidget(self._cb_cat)
        row1.addStretch(1)
        v1.addLayout(row1)
        v1.addWidget(self._lw_assets)
        row_c = QHBoxLayout()
        self._b_fill = self._color_btn("填充色", spec.get("fill", "#141820"))
        self._b_border = self._color_btn("边框色", spec.get("border", "#5C8DFF"))
        self._b_text = self._color_btn("文字色", spec.get("text_color", TEXT_MAIN))
        row_c.addWidget(self._b_fill)
        row_c.addWidget(self._b_border)
        row_c.addWidget(self._b_text)
        row_c.addStretch(1)
        v1.addLayout(row_c)
        lay.addWidget(g1)

        # -- 位置大小 ----------------------------------------------------
        g2 = QFrame()
        g2.setObjectName("panel")
        v2 = QVBoxLayout(g2)
        v2.setContentsMargins(12, 8, 12, 8)
        v2.setSpacing(6)
        v2.addWidget(QLabel("位置与大小（也可直接在舞台上拖动虚线框）："))
        grid = QHBoxLayout()
        grid.setSpacing(4)
        for label, gx, gy in self.GRID:
            b = QPushButton(label)
            b.setObjectName("btnGhost")
            b.setFixedSize(58, 30)
            b.setStyleSheet(
                f"padding: 3px 4px; min-height: 22px;"
                f" font-family:'{FONT_UI}'; font-size:12px;")
            b.clicked.connect(lambda _=False, gx=gx, gy=gy: self._apply_grid(gx, gy))
            grid.addWidget(b)
        v2.addLayout(grid)
        row_p = QHBoxLayout()
        self._sp = {}
        for key, lo, hi, val in (("x", 0, STAGE_W, spec.get("x", 70)),
                                 ("y", 0, STAGE_H, spec.get("y", STAGE_H - 236)),
                                 ("w", 200, STAGE_W, spec.get("w", STAGE_W - 140)),
                                 ("h", 80, STAGE_H, spec.get("h", 196))):
            box = QHBoxLayout()
            box.addWidget(QLabel(key.upper()))
            sp = QSpinBox()
            sp.setRange(lo, hi)
            sp.setValue(int(val))
            sp.valueChanged.connect(lambda _v, k=key: self._sync_geometry(k))
            self._sp[key] = sp
            box.addWidget(sp)
            row_p.addLayout(box)
        row_p.addStretch(1)
        v2.addLayout(row_p)
        lay.addWidget(g2)

        # -- 出现 / 消失 -------------------------------------------------
        g3 = QFrame()
        g3.setObjectName("panel")
        v3 = QVBoxLayout(g3)
        v3.setContentsMargins(12, 8, 12, 8)
        v3.setSpacing(6)
        row_a = QHBoxLayout()
        row_a.addWidget(QLabel("预设动作"))
        self._cb_appear = QComboBox()
        for label, val in APPEAR_MODES:
            self._cb_appear.addItem(label, val)
        i = self._cb_appear.findData(spec.get("appear", "fade"))
        self._cb_appear.setCurrentIndex(max(0, i))
        self._cb_appear.currentIndexChanged.connect(self._preview_appear)
        row_a.addWidget(self._cb_appear, 1)
        v3.addLayout(row_a)
        row_d = QHBoxLayout()
        row_d.addWidget(QLabel("消失时机"))
        self._cb_dis = QComboBox()
        self._cb_dis.addItem("进入下一段时消失", "next")
        self._cb_dis.addItem("保留（后续段可叠加多个对话框）", "keep")
        self._cb_dis.addItem("事件内第 N 段出现时消失", "N")
        d = spec.get("disappear", "next")
        if d == "next" or d == "keep":
            self._cb_dis.setCurrentIndex(0 if d == "next" else 1)
        else:
            self._cb_dis.setCurrentIndex(2)
        self._cb_dis.currentIndexChanged.connect(self._dis_changed)
        row_d.addWidget(self._cb_dis, 1)
        self._sp_n = QSpinBox()
        self._sp_n.setRange(2, 99)
        self._sp_n.setValue(int(d) if isinstance(d, int) else 2)
        self._sp_n.setEnabled(self._cb_dis.currentIndex() == 2)
        row_d.addWidget(self._sp_n)
        v3.addLayout(row_d)
        lay.addWidget(g3)
        lay.addStretch(1)

        box = QHBoxLayout()
        b_reset = QPushButton("恢复默认（用全局皮肤框）")
        b_reset.setObjectName("btnDanger")
        b_reset.clicked.connect(self._reset_default)
        b_cancel = QPushButton("取消")
        b_cancel.setObjectName("btnGhost")
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("保存到本段")
        b_ok.setObjectName("btnPrimary")
        b_ok.clicked.connect(self.accept)
        box.addWidget(b_reset)
        box.addStretch(1)
        box.addWidget(b_cancel)
        box.addWidget(b_ok)
        lay.addLayout(box)

    def _color_btn(self, label, color):
        b = QPushButton(f"🎨 {label}：{color}")
        b.setObjectName("btnGhost")
        cur = QColor(color)

        def pick():
            c = QColorDialog.getColor(cur, self, f"选择{label}")
            if c.isValid():
                nonlocal_cur[0] = c
                b.setText(f"🎨 {label}：{c.name().upper()}")
            b.setStyleSheet("")
        nonlocal_cur = [cur]
        b.clicked.connect(pick)
        b._cur = lambda: nonlocal_cur[0]
        return b

    def _reload_assets(self, *_):
        self._lw_assets.clear()
        i = self._cb_cat.currentIndex()
        cat = self._cb_cat.itemData(i) if i > 0 else None
        if not cat:
            it = QListWidgetItem("（纯色填充，不使用素材）")
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            it.setForeground(QColor(TEXT_DIM))
            self._lw_assets.addItem(it)
            return
        for name in self.assets.list(cat):
            pm = self.assets.pixmap(cat, name)
            it = QListWidgetItem(name)
            if pm is not None:
                it.setIcon(QIcon(pm.scaled(52, 52, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation)))
            if name == self._sel_name:
                it.setSelected(True)
            self._lw_assets.addItem(it)

    def _pick_asset(self, item):
        i = self._cb_cat.currentIndex()
        cat = self._cb_cat.itemData(i) if i > 0 else None
        if cat and item.text():
            self._sel_name = item.text()
            self._sel_cat = cat

    def _apply_grid(self, gx, gy):
        w = self._sp["w"].value()
        h = self._sp["h"].value()
        x = gx if gx is not None else (STAGE_W - w) / 2
        if gx is not None and gx < 0:
            x = STAGE_W - w + gx
        y = gy if gy is not None else (STAGE_H - h) / 2
        if gy is not None and gy < 0:
            y = STAGE_H - h + gy
        for k, v in (("x", x), ("y", y)):
            self._sp[k].blockSignals(True)
            self._sp[k].setValue(int(max(0, v)))
            self._sp[k].blockSignals(False)
        self._sync_geometry()

    def _sync_geometry(self, *_):
        """数值变化 → 舞台预览框同步（拖动框也走这里回写数值）。"""
        for k in ("x", "y", "w", "h"):
            self._spec[k] = self._sp[k].value()
        if self.preview is not None:
            self.preview._sync_rect(self._spec)

    def _dis_changed(self, *_):
        self._sp_n.setEnabled(self._cb_dis.currentIndex() == 2)

    def _preview_appear(self, *_):
        """切入场动作时在预览框上即时演示一遍。"""
        if self.preview is None:
            return
        mode = self._cb_appear.currentData()
        animate_appear(self.preview, mode, QPointF(0, 0))

    def _reset_default(self):
        self._ck_use.setChecked(False)
        self.accept()

    def spec(self):
        """收集编辑结果；use=False 表示本段回退全局皮肤框。"""
        if not self._ck_use.isChecked():
            return {"use": False}
        d = {"use": True,
             "asset": ({"cat": self._sel_cat, "name": self._sel_name}
                       if getattr(self, "_sel_cat", None) and self._sel_name else None),
             "fill": self._b_fill._cur().name(),
             "border": self._b_border._cur().name(),
             "text_color": self._b_text._cur().name(),
             "x": self._sp["x"].value(), "y": self._sp["y"].value(),
             "w": self._sp["w"].value(), "h": self._sp["h"].value(),
             "appear": self._cb_appear.currentData()}
        i = self._cb_dis.currentIndex()
        d["disappear"] = ("next" if i == 0 else "keep" if i == 1
                          else self._sp_n.value())
        return d


class StagePreviewDialog(QDialog):
    """演出预览：黑幕跑一遍动画与打字机，点击快进。"""

    def __init__(self, parent, editor, stage, seg=None):
        super().__init__(parent)
        self.setWindowTitle("演出预览")
        self.resize(1000, 620)
        self.setStyleSheet(f"QDialog {{ background:#07080A; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.scene = QGraphicsScene(0, 0, STAGE_W, STAGE_H)
        self.scene.setBackgroundBrush(QColor("#07080A"))
        self.view = QGraphicsView(self.scene)
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # viewport 深色兑底：等比留边不露窗口底色（styleSheet 优先于全局 QSS）
        self.view.viewport().setStyleSheet("background:#07080A; border:none;")
        lay.addWidget(self.view, 1)
        hint = QLabel("点击画面快进 · Esc 关闭预览")
        hint.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        hint.setStyleSheet("color:#969CA4; font-family:'Microsoft YaHei UI'; font-size:12px;"
                           " background:#07080A; padding:6px;")
        lay.addWidget(hint)

        self._dlg = QGraphicsPathItem()
        p = QPainterPath()
        p.addRoundedRect(QRectF(80, STAGE_H - 220, STAGE_W - 160, 180), 18, 18)
        self._dlg.setPath(p)
        self._dlg.setPen(QPen(QColor(255, 255, 255, 40), 1))
        self._dlg.setBrush(QColor(20, 16, 20, 190))
        self._dlg.setZValue(100)
        self.scene.addItem(self._dlg)
        self._text = QGraphicsTextItem()
        self._text.setTextWidth(STAGE_W - 220)
        self._text.setPos(110, STAGE_H - 200)
        self._text.setZValue(101)
        self.scene.addItem(self._text)
        self._typer = Typer(self._text, self)

        self.animator = StageAnimator(self.scene, editor.assets, editor.shell.audio)
        if seg is not None:
            self._typer.start(seg.get("text", ""), seg.get("text_speed") if seg.get("text_speed") is not None else 50,
                              int(seg.get("font_size") or 34), "#FFFFFF")   # 台词纯白（内容语义，不随主题）
            ep_bg = ""
            if seg.get("_event_bg"):
                ep_bg = seg["_event_bg"]
            self.animator.set_base_bg(ep_bg, bool(seg.get("_event_blur")))
        self.animator.play(stage)

    def _fit_stage(self):
        """精确铺满：与游玩页同一套适配（避免 fitInView 缝隙）。"""
        vp = self.view.viewport()
        vw, vh = max(1, vp.width()), max(1, vp.height())
        s = min(vw / STAGE_W, vh / STAGE_H)
        self.view.setTransform(QTransform().scale(s, s))
        self.view.centerOn(STAGE_W / 2, STAGE_H / 2)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit_stage()

    def showEvent(self, e):
        super().showEvent(e)
        self._fit_stage()

    def mousePressEvent(self, e):
        self.animator.skip()
        self._typer.finish()
        super().mousePressEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.animator.clear()
            self.reject()
            return
        super().keyPressEvent(e)


class _ColorButton(QPushButton):
    """小色块按钮：点开配色盘，按钮本身就是预览。"""

    def __init__(self, color, parent=None):
        super().__init__(parent)
        self._color = QColor(color)
        self.setFixedSize(64, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self._pick)
        self._apply()

    def _apply(self):
        c = self._color
        ink = "#0B0D10" if c.lightness() > 150 else "#E6E8EB"
        self.setText(c.name().upper())
        self.setStyleSheet(
            f"QPushButton {{ background:{c.name()}; color:{ink};"
            f" border:1px solid rgba(255,255,255,0.22); border-radius:5px;"
            f" font-family:'{FONT_UI}'; font-size:10px; padding:0; }}")

    def _pick(self):
        chosen = QColorDialog.getColor(self._color, self, "选择颜色")
        if chosen.isValid():
            self._color = chosen
            self._apply()
            if self.parent() is not None:
                self.parent().update()

    def color(self):
        return self._color.name()

    def set_color(self, value):
        self._color = QColor(value)
        self._apply()


class _TextPreview(QWidget):
    """文字效果实时预览：与舞台同一种画法（等比装框）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._img = None
        self.setMinimumHeight(192)

    def set_image(self, img):
        self._img = img
        self.update()

    def paintEvent(self, _e):
        from plastic_memory.stage_text import draw_stage_text, text_box_size
        qp = QPainter(self)
        qp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        area = QRectF(self.rect())
        qp.fillRect(area, QColor("#171320"))
        qp.setPen(QPen(QColor(255, 255, 255, 16), 1))
        step = 26
        x = step
        while x < area.width():
            qp.drawLine(QPointF(x, 0), QPointF(x, area.height()))
            x += step
        y = step
        while y < area.height():
            qp.drawLine(QPointF(0, y), QPointF(area.width(), y))
            y += step
        if self._img is not None:
            w, h = text_box_size(self._img)
            if w > 0 and h > 0:
                avail = area.adjusted(18, 16, -18, -16)
                s = min(1.0, avail.width() / w, avail.height() / h)
                box = QRectF(0, 0, max(1.0, w * s), max(1.0, h * s))
                box.moveCenter(avail.center())
                draw_stage_text(qp, box, self._img)
        qp.end()


class StageTextDialog(QDialog):
    """舞台文字（标题/副标题）编辑：内容、字号、颜色 + 描边/渐变/阴影。"""

    def __init__(self, parent, img):
        super().__init__(parent)
        self.setWindowTitle("舞台文字 · 标题与其它文字")
        self.setMinimumWidth(520)
        self._img = dict(img or {})
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 16, 22, 14)
        lay.setSpacing(10)

        form = QFormLayout()
        form.setSpacing(9)
        self._text = QPlainTextEdit(self)
        self._text.setFixedHeight(72)
        self._text.setPlaceholderText("例：七秒工坊\n（回车换行，做多行标题也照排）")
        self._text.setPlainText(str(self._img.get("text", "")))
        form.addRow("文字：", self._text)

        self._size = QSpinBox(self)
        self._size.setRange(8, 600)
        self._size.setSingleStep(2)
        self._size.setSuffix(" px")
        try:
            size = int(round(float(self._img.get("size", 96))))
        except (TypeError, ValueError):
            size = 96
        self._size.setValue(max(8, min(600, size)))
        form.addRow("字号：", self._size)

        self._color = _ColorButton(self._img.get("color") or TEXT_MAIN, self)
        form.addRow("文字颜色：", self._color)
        lay.addLayout(form)

        # 描边
        stroke_box = QFrame(self)
        stroke_box.setObjectName("panel")
        sf = QHBoxLayout(stroke_box)
        sf.setContentsMargins(10, 7, 10, 7)
        self._stroke_on = QCheckBox("描边")
        self._stroke_on.setChecked(float(self._img.get("stroke_w", 0) or 0) > 0)
        self._stroke_w = QSpinBox(self)
        self._stroke_w.setRange(0, 80)
        self._stroke_w.setSuffix(" px")
        self._stroke_w.setValue(int(round(float(self._img.get("stroke_w", 6) or 0))))
        self._stroke_w.setFixedWidth(96)
        self._stroke_color = _ColorButton(self._img.get("stroke_color") or "#0B0D10", self)
        sf.addWidget(self._stroke_on)
        sf.addWidget(QLabel("宽度"))
        sf.addWidget(self._stroke_w)
        sf.addWidget(self._stroke_color)
        sf.addStretch(1)
        lay.addWidget(stroke_box)

        # 渐变
        grad_box = QFrame(self)
        grad_box.setObjectName("panel")
        gf = QHBoxLayout(grad_box)
        gf.setContentsMargins(10, 7, 10, 7)
        self._grad_on = QCheckBox("渐变填充")
        self._grad_on.setChecked(bool(self._img.get("grad_on")))
        self._grad_from = _ColorButton(self._img.get("grad_from") or "#FFFFFF", self)
        self._grad_to = _ColorButton(self._img.get("grad_to") or "#8FB4FF", self)
        gf.addWidget(self._grad_on)
        gf.addWidget(QLabel("上"))
        gf.addWidget(self._grad_from)
        gf.addWidget(QLabel("下"))
        gf.addWidget(self._grad_to)
        gf.addStretch(1)
        lay.addWidget(grad_box)

        # 阴影
        shadow_box = QFrame(self)
        shadow_box.setObjectName("panel")
        shf = QHBoxLayout(shadow_box)
        shf.setContentsMargins(10, 7, 10, 7)
        self._shadow_on = QCheckBox("阴影")
        self._shadow_on.setChecked(bool(self._img.get("shadow_on", True)))
        self._shadow_dx = QSpinBox(self)
        self._shadow_dx.setRange(-80, 80)
        self._shadow_dx.setValue(int(round(float(self._img.get("shadow_dx", 5) or 0))))
        self._shadow_dy = QSpinBox(self)
        self._shadow_dy.setRange(-80, 80)
        self._shadow_dy.setValue(int(round(float(self._img.get("shadow_dy", 7) or 0))))
        self._shadow_dx.setFixedWidth(70)
        self._shadow_dy.setFixedWidth(70)
        self._shadow_color = _ColorButton(self._img.get("shadow_color") or "#000000", self)
        shf.addWidget(self._shadow_on)
        shf.addWidget(QLabel("偏移 X"))
        shf.addWidget(self._shadow_dx)
        shf.addWidget(QLabel("Y"))
        shf.addWidget(self._shadow_dy)
        shf.addWidget(self._shadow_color)
        shf.addStretch(1)
        lay.addWidget(shadow_box)

        self._preview = _TextPreview(self)
        lay.addWidget(self._preview)

        note = QLabel("文字按等比装进框里：拖角手柄只改观感大小，不会把字压扁。\n"
                      "右键还能给文字做运动（飞入、放大、淡出都行），与图片同一套。")
        note.setWordWrap(True)
        note.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:{TEXT_SUB};")
        lay.addWidget(note)

        box = QHBoxLayout()
        b_cancel = QPushButton("取消")
        b_cancel.setObjectName("btnGhost")
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("确定")
        b_ok.setObjectName("btnPrimary")
        b_ok.clicked.connect(self.accept)
        _no_default(b_cancel)
        _no_default(b_ok)
        box.addStretch(1)
        box.addWidget(b_cancel)
        box.addWidget(b_ok)
        lay.addLayout(box)

        for widget, signal in ((self._text, self._text.textChanged),
                               (self._size, self._size.valueChanged),
                               (self._stroke_on, self._stroke_on.toggled),
                               (self._stroke_w, self._stroke_w.valueChanged),
                               (self._grad_on, self._grad_on.toggled),
                               (self._shadow_on, self._shadow_on.toggled),
                               (self._shadow_dx, self._shadow_dx.valueChanged),
                               (self._shadow_dy, self._shadow_dy.valueChanged)):
            signal.connect(self._sync_preview)
        for btn in (self._color, self._stroke_color, self._grad_from,
                    self._grad_to, self._shadow_color):
            btn.clicked.connect(self._sync_preview)
        self._sync_preview()

    def _sync_preview(self, *_):
        img = self._img
        img["text"] = self._text.toPlainText()
        img["size"] = float(self._size.value())
        img["color"] = self._color.color()
        img["stroke_w"] = float(self._stroke_w.value()) if self._stroke_on.isChecked() else 0.0
        img["stroke_color"] = self._stroke_color.color()
        img["grad_on"] = self._grad_on.isChecked()
        img["grad_from"] = self._grad_from.color()
        img["grad_to"] = self._grad_to.color()
        img["shadow_on"] = self._shadow_on.isChecked()
        img["shadow_dx"] = float(self._shadow_dx.value())
        img["shadow_dy"] = float(self._shadow_dy.value())
        img["shadow_color"] = self._shadow_color.color()
        self._stroke_w.setEnabled(self._stroke_on.isChecked())
        for w in (self._grad_from, self._grad_to):
            w.setEnabled(self._grad_on.isChecked())
        for w in (self._shadow_dx, self._shadow_dy, self._shadow_color):
            w.setEnabled(self._shadow_on.isChecked())
        self._preview.set_image(img)

    def image(self):
        """返回改好的文字数据（w/h 由调用方按新字号重新量）。"""
        return dict(self._img)
