"""Game playback, in-game controls, and save/load dialogs."""

from pathlib import Path
import datetime
import html
import json
import random

from plastic_memory.constants import (
    ACCENT,
    ACCENT_BRIGHT,
    FLOAT,
    FONT_UI,
    NARRATOR,
    PANEL,
    STAGE_H,
    STAGE_W,
    TEXT_DIM,
    TEXT_MAIN,
)
from plastic_memory.core.graph import (
    GraphModel,
    advance_target,
    choice_group,
    choice_visible,
    node_tag,
    out_targets,
    random_targets,
    resolve_bgm,
    validate_game,
)
from plastic_memory.core.stage import blank_stage, default_event_props, stage_button_action
from plastic_memory.qt import (
    QColor,
    QDialog,
    QEvent,
    QFont,
    QFrame,
    QGraphicsObject,
    QGraphicsPathItem,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsTextItem,
    QGraphicsView,
    QHBoxLayout,
    QKeySequence,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPainter,
    QPainterPath,
    QPen,
    QPointF,
    QPushButton,
    QRectF,
    QShortcut,
    QTimer,
    QTransform,
    QVBoxLayout,
    QVariantAnimation,
    QWidget,
    Qt,
    Signal,
)
from plastic_memory.runtime.appearance import animate_appear
from plastic_memory.runtime.stage import RuntimeImage, StageAnimator, Typer
from plastic_memory.services.assets import AssetManager
from plastic_memory.services.storage import save_json
from plastic_memory.ui.settings import PlayerSettingsDialog
from plastic_memory.ui.skin import SKIN_DEFS, _skin_of


class _PlayerScene(QGraphicsScene):
    """游玩场景：空白点击推进，各类按钮自行接住事件。"""

    background_clicked = Signal()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            items = self.items(e.scenePos())
            hit = (any(isinstance(it, _ClickGItem) for it in items)
                   or any(isinstance(it, RuntimeImage)
                          and it._clickable for it in items))
            super().mousePressEvent(e)
            if not hit:
                self.background_clicked.emit()
            e.accept()
            return
        super().mousePressEvent(e)


class _ClickGItem(QGraphicsObject):
    """Release the scene's mouse grab before opening dialogs or replacing items."""

    def __init__(self):
        super().__init__()
        self._pressed = False
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.timeout.connect(lambda: self.clicked.emit())

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            pressed, self._pressed = self._pressed, False
            event.accept()
            if pressed and self.boundingRect().contains(event.pos()):
                self._click_timer.start(0)
        else:
            super().mouseReleaseEvent(event)


class ChoiceGItem(_ClickGItem):
    """选项按钮（公用素材之一，可被皮肤替换）。"""

    clicked = Signal()

    def __init__(self, text, skin, w=620, h=84):
        super().__init__()
        self._text = text
        self._skin = skin
        self._w, self._h = w, h
        self._hover = False
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.PointingHandCursor)

    def boundingRect(self):
        return QRectF(0, 0, self._w, self._h)

    def paint(self, qp, *_):
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0, 0, self._w, self._h)
        qp.setClipRect(r)
        pm = self._skin.get("btn_img")
        if pm is not None:
            qp.drawPixmap(r, pm, pm.rect())
            qp.setPen(QPen(QColor(255, 255, 255, 150), 1))
        else:
            qp.setPen(QPen(self._skin["btn_border"], 2 if self._hover else 1.6))
            qp.setBrush(self._skin["btn_hover"] if self._hover else self._skin["btn_bg"])
            qp.drawRoundedRect(r, 14, 14)
        f = QFont(FONT_UI)
        f.setPixelSize(26)
        f.setBold(self._hover)
        qp.setFont(f)
        qp.setPen(QColor(self._skin["btn_text"]))
        qp.drawText(r, Qt.AlignmentFlag.AlignCenter, self._text)

    def hoverEnterEvent(self, e):
        self._hover = True
        self.update()
        super().hoverEnterEvent(e)

    def hoverLeaveEvent(self, e):
        self._hover = False
        self.update()
        super().hoverLeaveEvent(e)



class _QuitGItem(_ClickGItem):
    """右上角退出游玩小按钮。"""

    clicked = Signal()

    def __init__(self):
        super().__init__()
        self._hover = False
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.PointingHandCursor)

    def boundingRect(self):
        return QRectF(0, 0, 150, 44)

    def paint(self, qp, *_):
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0, 0, 150, 44)
        qp.setPen(QPen(QColor(255, 255, 255, 90), 1.4))
        qp.setBrush(QColor(7, 8, 10, 130 if not self._hover else 185))
        qp.drawRoundedRect(r, 4, 4)
        f = QFont(FONT_UI)
        f.setPixelSize(17)
        qp.setFont(f)
        qp.setPen(QColor(TEXT_MAIN))
        qp.drawText(r, Qt.AlignmentFlag.AlignCenter, "✕ 退出游玩")

    def hoverEnterEvent(self, e):
        self._hover = True
        self.update()
        super().hoverEnterEvent(e)

    def hoverLeaveEvent(self, e):
        self._hover = False
        self.update()
        super().hoverLeaveEvent(e)



class _SaveGItem(_ClickGItem):
    """右上角「存档」小按钮（游玩中随时 Ctrl+S 或点它）。"""

    clicked = Signal()

    def __init__(self):
        super().__init__()
        self._hover = False
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.PointingHandCursor)

    def boundingRect(self):
        return QRectF(0, 0, 158, 44)

    def paint(self, qp, *_):
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0, 0, 158, 44)
        qp.setPen(QPen(QColor(255, 255, 255, 90), 1.4))
        qp.setBrush(QColor(7, 8, 10, 170 if self._hover else 120))
        qp.drawRoundedRect(r, 12, 12)
        f = QFont(FONT_UI)
        f.setPixelSize(17)
        qp.setFont(f)
        qp.setPen(QColor(TEXT_MAIN))
        qp.drawText(r, Qt.AlignmentFlag.AlignCenter, "💾 存档")

    def hoverEnterEvent(self, e):
        self._hover = True
        self.update()
        super().hoverEnterEvent(e)

    def hoverLeaveEvent(self, e):
        self._hover = False
        self.update()
        super().hoverLeaveEvent(e)



class _LoadGItem(_ClickGItem):
    """右上角「读档」小按钮（游玩中随时 Ctrl+L 或点它）。"""

    clicked = Signal()

    def __init__(self):
        super().__init__()
        self._hover = False
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.PointingHandCursor)

    def boundingRect(self):
        return QRectF(0, 0, 158, 44)

    def paint(self, qp, *_):
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0, 0, 158, 44)
        qp.setPen(QPen(QColor(255, 255, 255, 90), 1.4))
        qp.setBrush(QColor(7, 8, 10, 170 if self._hover else 120))
        qp.drawRoundedRect(r, 12, 12)
        f = QFont(FONT_UI)
        f.setPixelSize(17)
        qp.setFont(f)
        qp.setPen(QColor(TEXT_MAIN))
        qp.drawText(r, Qt.AlignmentFlag.AlignCenter, "📂 读档")

    def hoverEnterEvent(self, e):
        self._hover = True
        self.update()
        super().hoverEnterEvent(e)

    def hoverLeaveEvent(self, e):
        self._hover = False
        self.update()
        super().hoverLeaveEvent(e)



class _SkipGItem(_ClickGItem):
    """右上角「跳过」小按钮（Tab 或点它切换）。

    on=True（跳过中）：亮蓝边框 + 亮字，一眼可辨「正在跳过」。
    """

    clicked = Signal()

    def __init__(self):
        super().__init__()
        self._hover = False
        self.on = False
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.PointingHandCursor)

    def set_on(self, on):
        self.on = bool(on)
        self.update()

    def boundingRect(self):
        return QRectF(0, 0, 158, 44)

    def paint(self, qp, *_):
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0, 0, 158, 44)
        if self.on:
            qp.setPen(QPen(QColor(ACCENT_BRIGHT), 1.6))
            qp.setBrush(QColor(26, 35, 58, 200))
        else:
            qp.setPen(QPen(QColor(255, 255, 255, 90), 1.4))
            qp.setBrush(QColor(7, 8, 10, 170 if self._hover else 120))
        qp.drawRoundedRect(r, 12, 12)
        f = QFont(FONT_UI)
        f.setPixelSize(17)
        qp.setFont(f)
        qp.setPen(QColor(ACCENT_BRIGHT if self.on else TEXT_MAIN))
        qp.drawText(r, Qt.AlignmentFlag.AlignCenter, "⏩ 跳过中" if self.on else "⏩ 跳过")

    def hoverEnterEvent(self, e):
        self._hover = True
        self.update()
        super().hoverEnterEvent(e)

    def hoverLeaveEvent(self, e):
        self._hover = False
        self.update()
        super().hoverLeaveEvent(e)



class DlgGItem(QGraphicsObject):
    """段落级自定义对话框图元：自选素材或纯色底 + 名字/文字子项。

    spec（seg["dlg"]）字段：
      use/asset{cat,name}/fill/border/text_color/x/y/w/h/appear/disappear
    · 文字与名字是子项，随整组一起做出现动画（PPT 式：飞入/浮现/抖动…）；
    · 纯展示不接鼠标（点击穿透给背景推进剧情），z 值与默认对话框同层。
    """

    def __init__(self, spec, assets):
        super().__init__()
        self.spec = dict(spec)
        self.setZValue(100)
        self.setEnabled(False)            # 点击穿透：推进剧情不受阻挡
        x = float(spec.get("x", 70))
        y = float(spec.get("y", STAGE_H - 236))
        w = float(spec.get("w", STAGE_W - 140))
        h = float(spec.get("h", 196))
        self.rect = QRectF(x, y, w, h)
        self.appear = spec.get("appear", "none")
        self.disappear = spec.get("disappear", "next")

        self._bg = QGraphicsPixmapItem(self)
        ast = spec.get("asset") or {}
        pm = assets.pixmap(ast.get("cat", ""), ast.get("name", "")) if ast.get("name") else None
        if pm is not None and not pm.isNull():
            self._bg.setPixmap(pm.scaled(int(w), int(h),
                                         Qt.AspectRatioMode.IgnoreAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation))
            self._bg.setPos(x, y)
            self._bg.setZValue(0)
        else:
            self._bg.hide()

        self._plate = QGraphicsPathItem(self)     # 纯色圆角底（素材缺时兜底/叠加）
        p = QPainterPath()
        p.addRoundedRect(self.rect, 14, 14)
        self._plate.setPath(p)
        self._plate.setPen(QPen(QColor(spec.get("border", "#5C8DFF")), 1.6))
        self._plate.setBrush(QColor(spec.get("fill", "#141820")))
        self._plate.setOpacity(1.0)
        self._plate.setZValue(1)
        if pm is not None and not pm.isNull():
            self._plate.hide()                    # 有素材：不叠纯色底

        tc = spec.get("text_color", TEXT_MAIN)
        self.name_item = QGraphicsTextItem(self)
        self.name_item.setDefaultTextColor(QColor(tc))
        self.name_item.setPos(x + 42, y + 10)
        self.name_item.setZValue(2)
        self.text_item = QGraphicsTextItem(self)
        self.text_item.setTextWidth(max(120.0, w - 84))
        self.text_item.setDefaultTextColor(QColor(tc))
        self.text_item.setPos(x + 42, y + 46)
        self.text_item.setZValue(2)
        self._anim = None

    def play_appear(self, on_done=None):
        """播放出现动画（文字随整组一同运动）。"""
        self._anim = animate_appear(self, self.appear, QPointF(0, 0),
                                    base_scale=1.0, base_op=1.0,
                                    parent=self, on_done=on_done)

    def fade_out(self, scene, ms=240):
        """淡出并从场景移除（消失动画）。"""
        anim = QVariantAnimation(self)
        anim.setDuration(ms)
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)
        anim.valueChanged.connect(lambda v: self.setOpacity(float(v)))
        anim.finished.connect(lambda: (scene.removeItem(self), self.deleteLater()))
        anim.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)

    def boundingRect(self):
        return self.rect.adjusted(-24, -24, 24, 24)

    def paint(self, *_):
        pass                            # 视觉全部由子项承载


class _SettingsGItem(_ClickGItem):
    """右上角「设置」小按钮（游玩中调音量/文字速度/全屏，实时生效）。"""

    clicked = Signal()

    def __init__(self):
        super().__init__()
        self._hover = False
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.PointingHandCursor)

    def boundingRect(self):
        return QRectF(0, 0, 158, 44)

    def paint(self, qp, *_):
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0, 0, 158, 44)
        qp.setPen(QPen(QColor(255, 255, 255, 90), 1.4))
        qp.setBrush(QColor(7, 8, 10, 170 if self._hover else 120))
        qp.drawRoundedRect(r, 12, 12)
        f = QFont(FONT_UI)
        f.setPixelSize(17)
        qp.setFont(f)
        qp.setPen(QColor(TEXT_MAIN))
        qp.drawText(r, Qt.AlignmentFlag.AlignCenter, "⚙ 设置")

    def hoverEnterEvent(self, e):
        self._hover = True
        self.update()
        super().hoverEnterEvent(e)

    def hoverLeaveEvent(self, e):
        self._hover = False
        self.update()
        super().hoverLeaveEvent(e)



class _HistGItem(_ClickGItem):
    """右上角「历史」小按钮（↑ 或点它回看本次游玩的对话）。"""

    clicked = Signal()

    def __init__(self):
        super().__init__()
        self._hover = False
        self.on = False                     # 历史浮层打开时高亮
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.PointingHandCursor)

    def set_on(self, on):
        self.on = bool(on)
        self.update()

    def boundingRect(self):
        return QRectF(0, 0, 158, 44)

    def paint(self, qp, *_):
        qp.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0, 0, 158, 44)
        if self.on:
            qp.setPen(QPen(QColor(ACCENT_BRIGHT), 1.6))
            qp.setBrush(QColor(26, 35, 58, 200))
        else:
            qp.setPen(QPen(QColor(255, 255, 255, 90), 1.4))
            qp.setBrush(QColor(7, 8, 10, 170 if self._hover else 120))
        qp.drawRoundedRect(r, 12, 12)
        f = QFont(FONT_UI)
        f.setPixelSize(17)
        qp.setFont(f)
        qp.setPen(QColor(ACCENT_BRIGHT if self.on else TEXT_MAIN))
        qp.drawText(r, Qt.AlignmentFlag.AlignCenter, "📜 历史")

    def hoverEnterEvent(self, e):
        self._hover = True
        self.update()
        super().hoverEnterEvent(e)

    def hoverLeaveEvent(self, e):
        self._hover = False
        self.update()
        super().hoverLeaveEvent(e)



class SaveSlotsDialog(QDialog):
    """存档槽选择：save 模式选槽保存；load 模式选有数据的槽读取。"""

    def __init__(self, parent, project_path, mode="save", on_save=None, on_load=None):
        super().__init__(parent)
        self.mode = mode
        self._on_save = on_save
        self._on_load = on_load
        self.saves_dir = Path(project_path).parent / "saves"
        self.setWindowTitle("保存存档" if mode == "save" else "读取存档")
        self.setMinimumSize(400, 320)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 24, 14)
        lay.setSpacing(10)
        t = QLabel("选择存档槽" + ("（覆盖已有存档）" if mode == "save" else ""))
        t.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:16px;"
                        f" font-weight:700; color:{TEXT_MAIN};")
        lay.addWidget(t)
        self._list = QListWidget()
        self._list.setStyleSheet(
            f"QListWidget {{ background:{PANEL}; border:1px solid rgba(92,141,255,90);"
            " border-radius:4px; outline:none; font-family:'Microsoft YaHei UI';"
            f" font-size:14px; color:{TEXT_MAIN}; }}"
            f"QListWidget::item {{ height:56px; padding:8px 12px; border-radius:4px; }}"
            f"QListWidget::item:hover {{ background:{FLOAT}; }}"
            f"QListWidget::item:selected {{ background:rgba(92,141,255,60);"
            f" color:{ACCENT_BRIGHT}; }}")
        self._list.itemDoubleClicked.connect(self._pick)
        lay.addWidget(self._list, 1)
        for slot in (1, 2, 3):
            meta = self._slot_meta(slot)
            it = QListWidgetItem(meta if meta else f"存档槽 {slot}　（空）")
            it.setData(Qt.ItemDataRole.UserRole, slot)
            if mode == "load" and not meta:
                it.setFlags(Qt.ItemFlag.NoItemFlags)
                it.setForeground(QColor(TEXT_DIM))
            self._list.addItem(it)
        box = QHBoxLayout()
        b_close = QPushButton("关闭")
        b_close.setObjectName("btnGhost")
        b_close.clicked.connect(self.reject)
        b_ok = QPushButton("保存到选中槽" if mode == "save" else "读取选中槽")
        b_ok.setObjectName("btnPrimary")
        b_ok.clicked.connect(self._pick_current)
        box.addStretch(1)
        box.addWidget(b_close)
        box.addWidget(b_ok)
        lay.addLayout(box)

    def _slot_meta(self, slot):
        fn = self.saves_dir / f"slot{slot}.json"
        try:
            d = json.loads(fn.read_text("utf-8"))
            return f"存档槽 {slot}　{d.get('ts', '')}　{d.get('where', '')}"
        except Exception:
            return ""

    def _pick_current(self):
        it = self._list.currentItem()
        if it is not None:
            self._pick(it)

    def _pick(self, item):
        if not (item.flags() & Qt.ItemFlag.ItemIsSelectable):
            return
        slot = item.data(Qt.ItemDataRole.UserRole)
        if self.mode == "save":
            if self._slot_meta(slot):
                ret = QMessageBox.question(
                    self, "覆盖存档",
                    f"存档槽 {slot} 已有数据，要覆盖吗？",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if ret != QMessageBox.Yes:
                    return
            if self._on_save:
                self._on_save(slot)
            self.accept()
        else:
            if self._on_load:
                self._on_load(slot)
            self.accept()


def segment_speed(seg, settings):
    """段落显示速度：写死的 0 是历史脏数据（界面上最小档是 10），按未设置处理。"""
    speed = seg.get("text_speed")
    if not speed:
        speed = settings.get("text_speed", 50)
    return max(0, min(100, int(speed)))


class PlayerPage(QWidget):
    """游玩页面：把画布上的流程跑成一部可玩的 galgame。

    · 开幕：显示开始界面（开幕编辑器摆的图），点开始按钮或任意处进入；
    · 事件/结局：逐段打字机 + 演出动画同步；点击推进（先补全文本）；
    · 选项：对话框显示提问文本，按钮按出现条件过滤，背景延续上一演出末状态；
    · 乱数选择：随机挑一条已连接的事件或结局；
    · 结局：读完停留在最终画面，玩家手动返回标题。
    """

    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        self.settings = shell.settings
        self.model = None
        self.assets = None
        self.animator = None
        self.audio = shell.audio
        self._phase = "idle"
        self._history = set()
        self._rng = random.Random()
        self._node = None
        self._seg_i = 0
        self._playback_revision = 0   # 同一节点/段落被重新进入时，旧推进回调也应失效
        self._bgm_name = ""
        self._skipping = False       # 跳过对话：文本瞬间上屏并自动推进
        self._blackout_active = False
        self._blackout_entering = False
        self._blackout_anim = None
        self._speed2x = False        # 2 倍速：打字与自动播放节奏加倍
        self._auto = False           # 自动播放：打完短停后自动进下一段
        self._auto_tag = None        # 自动播放回调校验快照（防过期推进）
        self._seg_speed = 50         # 本段基础文字速度（倍速切换即时生效用）
        self._dlg_hidden = False     # 对话框隐藏：临时看画面
        self._hist_log = []          # 本次游玩已看过的对话（回看用）
        self._hist_open = False      # 历史回看浮层状态
        self._dlg_pool = []          # 活跃的段落级自定义对话框（DlgGItem）
        self._cur_dlg = None         # 本段正在用的自定义对话框（无则默认皮肤框）
        self._typer = None           # _build 里真建（提前置空防引用序问题）
        self._click_sfx = ""
        self._choice_items = []
        self._skin_d = dict(SKIN_DEFS["SAKURA"])
        self._skin_c = dict(SKIN_DEFS["SAKURA"])
        self._has_start = False
        self._build()

    # -- 界面 -------------------------------------------------------------
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.scene = _PlayerScene(0, 0, STAGE_W, STAGE_H)
        self.scene.setBackgroundBrush(QColor("#07080A"))
        self.scene.background_clicked.connect(self._click)
        self.view = QGraphicsView(self.scene)
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        # viewport 深色兑底：非 16:9 全屏时等比留边也与舞台底色一致，
        # 不会露出窗口底色（“系统边框”观感的另一半根因）。
        # 用 styleSheet 直接覆盖：全局 QSS 的底色优先级高于 palette，
        # palette 方案会被浅粉 QSS 盖掉。
        self.view.viewport().setStyleSheet("background:#07080A; border:none;")
        root.addWidget(self.view, 1)

        # 对话框（公用素材，可被皮肤替换）
        self._dlg = QGraphicsPathItem()
        p = QPainterPath()
        p.addRoundedRect(QRectF(70, STAGE_H - 236, STAGE_W - 140, 196), 18, 18)
        self._dlg.setPath(p)
        self._dlg.setZValue(100)
        self._dlg.setEnabled(False)
        self.scene.addItem(self._dlg)
        self._dlg_img = QGraphicsPixmapItem()
        self._dlg_img.setZValue(99)
        self._dlg_img.setEnabled(False)
        self._dlg_img.hide()
        self.scene.addItem(self._dlg_img)
        self._dlg_name = QGraphicsTextItem()
        self._dlg_name.setPos(112, STAGE_H - 228)
        self._dlg_name.setZValue(101)
        self._dlg_name.setEnabled(False)
        self.scene.addItem(self._dlg_name)
        self._dlg_text = QGraphicsTextItem()
        self._dlg_text.setTextWidth(STAGE_W - 224)
        self._dlg_text.setPos(112, STAGE_H - 184)
        self._dlg_text.setZValue(101)
        self._dlg_text.setEnabled(False)
        self.scene.addItem(self._dlg_text)
        self._hint = QGraphicsSimpleTextItem("▼")
        self._hint.setPos(STAGE_W - 150, STAGE_H - 66)
        self._hint.setZValue(102)
        self._hint.setEnabled(False)
        f = QFont(FONT_UI)
        f.setPixelSize(22)
        self._hint.setFont(f)
        self._hint.setBrush(QColor(ACCENT))
        self.scene.addItem(self._hint)
        self._typer = Typer(self._dlg_text, self)
        self._typer.done.connect(self._text_done)
        self._ending_btn = ChoiceGItem("返回标题", self._skin_c, w=260, h=60)
        self._ending_btn.setPos((STAGE_W - 260) / 2, STAGE_H - 320)
        self._ending_btn.setZValue(120)
        self._ending_btn.clicked.connect(self._return_to_title)
        self.scene.addItem(self._ending_btn)
        self._ending_btn.hide()

        # 黑幕过渡（结局回开幕等）
        self._veil = QGraphicsPathItem()
        vp = QPainterPath()
        vp.addRect(QRectF(0, 0, STAGE_W, STAGE_H))
        self._veil.setPath(vp)
        self._veil.setBrush(QColor(10, 8, 10, 255))
        self._veil.setPen(Qt.PenStyle.NoPen)
        self._veil.setOpacity(0.0)
        self._veil.setZValue(200)
        self._veil.setEnabled(False)
        self.scene.addItem(self._veil)

        # 节点级黑屏转场：盖住 HUD，进入带 blackout 的事件/结局时使用。
        # 与 _veil 分开，避免结局回开幕的 480ms 黑幕和普通切场互相干扰。
        self._blackout = QGraphicsPathItem()
        bp = QPainterPath()
        bp.addRect(QRectF(0, 0, STAGE_W, STAGE_H))
        self._blackout.setPath(bp)
        self._blackout.setBrush(QColor(0, 0, 0, 255))
        self._blackout.setPen(Qt.PenStyle.NoPen)
        self._blackout.setOpacity(0.0)
        self._blackout.setZValue(220)
        self._blackout.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)
        self._blackout.hide()
        self.scene.addItem(self._blackout)

        # 退出按钮 + 存/读档 + 跳过 + 提示 toast
        # 右上角工具条（从右往左）：✕ 退出 · 💾 存档 · 📂 读档 · ⏩ 跳过
        # 观感需求：鼠标不在右上角热区时整条隐藏（淡入淡出），不挡画面
        self._quit = _QuitGItem()
        self._quit.setPos(STAGE_W - 168, 18)
        self._quit.setZValue(210)
        self._quit.clicked.connect(self._quit_play)
        self.scene.addItem(self._quit)
        self._save_btn = _SaveGItem()
        self._save_btn.setPos(STAGE_W - 336, 18)
        self._save_btn.setZValue(210)
        self._save_btn.clicked.connect(self._save_game)
        self.scene.addItem(self._save_btn)
        self._load_btn = _LoadGItem()
        self._load_btn.setPos(STAGE_W - 504, 18)
        self._load_btn.setZValue(210)
        self._load_btn.clicked.connect(self._open_load_dialog)
        self.scene.addItem(self._load_btn)
        self._skip_btn = _SkipGItem()
        self._skip_btn.setPos(STAGE_W - 672, 18)
        self._skip_btn.setZValue(210)
        self._skip_btn.clicked.connect(lambda: self._set_skipping(not self._skipping))
        self.scene.addItem(self._skip_btn)
        self._set_btn = _SettingsGItem()
        self._set_btn.setPos(STAGE_W - 840, 18)
        self._set_btn.setZValue(210)
        self._set_btn.clicked.connect(self._open_settings)
        self.scene.addItem(self._set_btn)
        self._hist_btn = _HistGItem()
        self._hist_btn.setPos(STAGE_W - 1008, 18)
        self._hist_btn.setZValue(210)
        self._hist_btn.clicked.connect(lambda: self._toggle_hist())
        self.scene.addItem(self._hist_btn)
        self._tools = [self._hist_btn, self._set_btn, self._skip_btn,
                       self._load_btn, self._save_btn, self._quit]
        self._tools_on = False            # 当前热区状态
        self._tools_anim = None           # 淡入淡出动画（单实例防叠车）
        self._hide_tools(instant=True)
        self.view.viewport().setMouseTracking(True)
        self.view.viewport().installEventFilter(self)

        # 历史回看浮层：半透明面板 + 富文本（↑ 或右上「历史」开关）
        self._hist_panel = QGraphicsPathItem()
        hp = QPainterPath()
        hp.addRoundedRect(QRectF(70, 56, STAGE_W - 140, STAGE_H - 150), 16, 16)
        self._hist_panel.setPath(hp)
        self._hist_panel.setPen(QPen(QColor(255, 255, 255, 46), 1.4))
        self._hist_panel.setBrush(QColor(7, 8, 10, 216))
        self._hist_panel.setZValue(150)
        self._hist_panel.setEnabled(False)
        self._hist_panel.hide()
        self.scene.addItem(self._hist_panel)
        self._hist_text = QGraphicsTextItem()
        self._hist_text.setTextWidth(STAGE_W - 210)
        self._hist_text.setPos(105, 84)
        self._hist_text.setZValue(151)
        self._hist_text.setEnabled(False)
        self._hist_text.hide()
        self.scene.addItem(self._hist_text)

        self._toast = QGraphicsTextItem()
        self._toast.setZValue(211)
        self._toast.setDefaultTextColor(QColor(TEXT_MAIN))
        self._toast.setEnabled(False)
        self._toast.hide()
        self.scene.addItem(self._toast)

        QShortcut(QKeySequence("Esc"), self, activated=self._quit_play)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self._save_game)
        QShortcut(QKeySequence("Ctrl+L"), self, activated=self._open_load_dialog)
        QShortcut(QKeySequence("Tab"), self, activated=self._toggle_skip)
        # 推进文本：空格/回车/Enter 同左键（历史浮层打开时由 _click 拦下）
        QShortcut(QKeySequence(Qt.Key.Key_Space), self, activated=self._click)
        QShortcut(QKeySequence(Qt.Key.Key_Return), self, activated=self._click)
        QShortcut(QKeySequence(Qt.Key.Key_Enter), self, activated=self._click)
        QShortcut(QKeySequence("A"), self, activated=lambda: self._set_auto(not self._auto))
        QShortcut(QKeySequence("F"), self, activated=lambda: self._set_2x(not self._speed2x))
        QShortcut(QKeySequence("H"), self, activated=lambda: self._set_dlg_hidden(not self._dlg_hidden))
        QShortcut(QKeySequence(Qt.Key.Key_Up), self, activated=lambda: self._toggle_hist())

    # -- 右上工具条：鼠标热区显隐 ---------------------------------------------
    TOOLS_ZONE = QRectF(STAGE_W - 1060, 0, 1060, 150)     # 热区（舞台坐标）

    def _in_tools_zone(self, gp) -> bool:
        """全局坐标是否落在右上角工具条热区。"""
        try:
            vp = self.view.viewport()
            sp = self.view.mapToScene(vp.mapFromGlobal(gp))
            return self.TOOLS_ZONE.contains(sp)
        except RuntimeError:
            return False

    def _show_tools(self):
        if self._tools_on:
            return
        self._tools_on = True
        self._anim_tools(0.0, 1.0, 180, keep=True)

    def _hide_tools(self, instant=False):
        if not self._tools_on and not instant:
            return
        self._tools_on = False
        if instant:
            if self._tools_anim is not None:
                self._tools_anim.stop()
                self._tools_anim = None
            for it in self._tools:
                it.setOpacity(0.0)
                it.setVisible(False)
            return
        self._anim_tools(1.0, 0.0, 320, keep=False)

    def _anim_tools(self, a, b, ms, keep):
        if self._tools_anim is not None:
            self._tools_anim.stop()
        if keep:
            for it in self._tools:
                it.setVisible(True)
        anim = QVariantAnimation(self)
        anim.setDuration(ms)
        anim.setStartValue(a)
        anim.setEndValue(b)

        def apply(v):
            for it in self._tools:
                it.setOpacity(float(v))

        def fin():
            if not keep:
                for it in self._tools:
                    it.setVisible(False)
            self._tools_anim = None

        anim.valueChanged.connect(apply)
        anim.finished.connect(fin)
        self._tools_anim = anim
        anim.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)

    def eventFilter(self, obj, ev):
        """监听舞台 viewport：鼠标进入右上热区显示工具条，离开淡出隐藏。"""
        try:
            if obj is self.view.viewport() and \
                    ev.type() in (QEvent.Type.MouseMove, QEvent.Type.HoverMove):
                gp = ev.globalPosition().toPoint()
                if self._in_tools_zone(gp):
                    self._show_tools()
                else:
                    self._hide_tools()
        except RuntimeError:
            pass
        return super().eventFilter(obj, ev)

    # -- 视图适配（全屏修复核心） ------------------------------------------
    def _fit_stage(self):
        """把 16:9 舞台精确铺满当前 viewport 并居中。

        不用 fitInView：它在尺寸临界时会留缝、且对隐藏页尺寸不敏感；
        这里直接按 viewport 实测尺寸计算缩放，误差为零，保证全屏/
        窗口切换后画面始终铺满（比例不同则等比留深色边）。
        """
        vp = self.view.viewport()
        vw, vh = max(1, vp.width()), max(1, vp.height())
        s = min(vw / STAGE_W, vh / STAGE_H)
        self.view.setTransform(QTransform().scale(s, s))
        self.view.centerOn(STAGE_W / 2, STAGE_H / 2)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit_stage()

    def showEvent(self, e):
        """从隐藏进入显示时重新适配：全屏切换常发生在本页隐藏期间
        （在菜单页改设置），隐藏页收不到可靠 resize，进页时必须重算。"""
        super().showEvent(e)
        self._fit_stage()

    # -- 加载 -------------------------------------------------------------
    def load(self, project_path):
        self.project_path = Path(project_path)
        try:
            data = json.loads(self.project_path.read_text("utf-8"))
        except Exception:
            QMessageBox.warning(self, "可塑性记忆", "这个工程读不出来，先回编辑器检查一下。")
            self.shell.to_menu()
            return
        self.model = GraphModel()
        try:
            self.model.load_dict(data)
        except Exception:
            QMessageBox.warning(
                self, "可塑性记忆",
                "这个工程的数据结构读不懂（可能来自更新版本的工具）。\n"
                "原文件没有被修改，可以回编辑器里看看。")
            self.shell.to_menu()
            return
        self.assets = AssetManager(self.project_path)
        self.audio.stop_all()
        if self.animator is None:
            self.animator = StageAnimator(self.scene, self.assets, self.audio)
        else:
            self.animator.assets = self.assets
        self.animator.clear()
        self._cancel_blackout()
        self._apply_skin()
        self._history = set()
        self._rng = random.Random()
        self._skipping = False
        self._skip_btn.set_on(False)
        self._clear_choices()
        starts = [nid for nid, n in self.model.nodes.items() if n["type"] == "开幕"]
        errors, _ = validate_game(self.model)
        if errors or not starts:
            QMessageBox.warning(self, "还不能游玩",
                                "这部回忆还没连完：\n· " + "\n· ".join(errors[:4]))
            self.shell.to_menu()
            return
        self._start_nid = starts[0]
        self._goto(self._start_nid)
        self._fit_stage()          # 进入游玩时按当前（可能已全屏）尺寸精确铺满
        self._toast_show("鼠标移到右上角：存档/读档/跳过/设置/历史；"
                         "空格或回车也能推进对话", 2600)

    def _apply_skin(self):
        sk = self.model.skin if self.model else {"dialog": "SAKURA", "choice": "SAKURA"}
        self._skin_d = _skin_of(sk.get("dialog", "SAKURA"), self.assets)
        self._skin_c = _skin_of(sk.get("choice", "SAKURA"), self.assets)
        self._ending_btn._skin = self._skin_c
        self._ending_btn.update()
        pm = self._skin_d.get("dlg_img")
        if pm is not None:
            self._dlg_img.setPixmap(pm.scaled(
                int(STAGE_W - 140), int(196),
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
            self._dlg_img.setPos(70, STAGE_H - 236)
            self._dlg_img.show()
            self._dlg.setBrush(QColor(0, 0, 0, 0))
            self._dlg.setPen(Qt.PenStyle.NoPen)
        else:
            self._dlg_img.hide()
            self._dlg.setBrush(self._skin_d["dlg_bg"])
            self._dlg.setPen(QPen(self._skin_d["dlg_border"], 1.6))

    # -- 自定义对话框池（段落级） -------------------------------------------
    def _retire_dialogs(self, seg_i):
        """按消失规则清退活跃对话框：进入第 seg_i 段（0 基）时调用。

        next＝进入下一段即退；整数 N＝事件内第 N 段出现时退；keep＝保留。
        """
        keep = []
        n1 = seg_i + 1                    # 当前段的 1 基序号
        for d in self._dlg_pool:
            rule = d.disappear
            if rule == "next" or (isinstance(rule, int) and n1 >= rule):
                d.fade_out(self.scene)
                continue
            keep.append(d)
        self._dlg_pool = keep

    def _clear_dlg_pool(self):
        """瞬间清空（新事件/退出/回开幕）。"""
        for d in self._dlg_pool:
            try:
                self.scene.removeItem(d)
            except Exception:
                pass
            d.deleteLater()
        self._dlg_pool = []

    # -- 流程 -------------------------------------------------------------
    def _goto(self, nid):
        while nid is not None:
            n = self.model.nodes[nid]
            t = n["type"]
            if t == "选项":                      # 选项直通其出线
                outs = out_targets(self.model, nid)
                if not outs:
                    nid = None
                    break
                nid = outs[0]
                continue
            if t == "乱数选择":                  # 随机挑一条已连接的事件
                evs = random_targets(self.model, nid)
                if not evs:
                    nid = None
                    break
                nid = self._rng.choice(evs)
                continue
            break
        if nid is None:
            self._dead_end()
            return
        self._node = nid
        t = self.model.nodes[nid]["type"]
        if t == "开幕":
            self._enter_opening()
            return
        ep = self.model.nodes[nid].get("event_props") or {}
        if ep.get("blackout") and not self._blackout_active and not self._skipping:
            self._blackout_then(lambda: self._enter_event(nid))
        else:
            self._enter_event(nid)

    def _enter_opening(self):
        self._ending_btn.hide()
        self._playback_revision += 1
        self._phase = "opening"
        self._stop_auto()
        self._typer.stop()
        self._stop_skip()                     # 回到开幕：停跳过
        self._hide_dialog()
        self._clear_choices()
        self.animator.clear_images()          # 回到开幕：场上图片全部下场
        self.animator.set_base_bg("", False)
        self._set_bgm("")
        node = self.model.nodes[self._start_nid]
        open_stage = node.get("open_stage") or blank_stage()
        self._has_start = any(
            stage_button_action(img) == "start"
            for img in open_stage["images"])
        self.animator.play(open_stage)
        for it in list(self.animator._items.values()):
            if it._clickable:
                it.clicked.connect(
                    lambda _=False, a=it._action: self._defer_button_action(a))
        if not self._has_start:
            self._toast_show("点击画面空白处开始", 0)     # 常驻直到开始

    def _defer_button_action(self, action):
        """按钮点击后下一回合再切场景：别在鼠标事件里把自己的图元清掉。"""
        QTimer.singleShot(0, lambda: self._on_button_action(action))

    def _on_button_action(self, action):
        """登录界面按钮行为分发（用户在开幕编辑器里配置）。"""
        if action == "start":
            self._start_game()
        elif action == "load":
            self._open_load_dialog()
        elif action == "settings":
            self._open_settings()
        elif action == "exit":
            self._quit_play()
        else:
            self._toast_show("这个按钮还没有设置行为（右键开幕编辑器里的按钮）", 1600)

    def _start_game(self):
        self._toast.hide()
        self._hist_log = []                 # 新开一局：历史重新记
        self._history.clear()               # 选项条件仅属于当前一局
        outs = out_targets(self.model, self._start_nid)
        self._goto(outs[0] if outs else None)

    def _set_bgm(self, name):
        self._bgm_name = name or ""
        if self._bgm_name:
            self.audio.play_bgm(self.assets.path("bgm", self._bgm_name))
        else:
            self.audio.stop_bgm()

    def _enter_event(self, nid, seg_i=0, *, restoring=False):
        self._ending_btn.hide()
        self._node = nid
        self._phase = "idle"
        node = self.model.nodes[nid]
        ep = node.get("event_props") or default_event_props()
        self._clear_choices()
        if restoring:
            self.animator.restore(seg.get("stage") for seg in node["segments"][:seg_i])
        else:
            # 新事件：只让首段不再出现的图下场；同一角色复用原图元，
            # 避免“销毁→重建”把 appear=fade 从 0 重播成节点切换闪烁。
            segs = node.get("segments") or []
            first_stage = (segs[0].get("stage") if segs else None) or {}
            self.animator.retain_images(
                first_stage.get("images") or [],
                instant_exit=bool(self._blackout_active or self._skipping))
        self._clear_dlg_pool()                # 自定义对话框同样清场
        self.animator.set_base_bg(ep.get("bg"), bool(ep.get("blur")))
        # 整段点击音：进入事件时播一次（后续段落推进不再重复触发）
        self._click_sfx = ""                  # 推进时不播（见 _advance）
        if ep.get("click") and not restoring:
            self.audio.play_sfx(self.assets.path("click", ep["click"]))
        if ep.get("bgm") and not restoring:
            self._set_bgm(ep["bgm"])
        self._seg_i = seg_i
        self._enter_seg()

    def _enter_seg(self):
        self._playback_revision += 1
        node = self.model.nodes[self._node]
        segs = node.get("segments", [])
        if self._seg_i >= len(segs):
            self._phase = "text"
            self._advance()
            return
        seg = segs[self._seg_i]
        bgm = resolve_bgm(self.model, self._node, self._seg_i)
        if bgm == "none":
            self._set_bgm("")
        elif bgm != "keep":
            self._set_bgm(bgm)
        if seg.get("voice") and not self._skipping:
            self.audio.play_voice(self.assets.path("voice", seg["voice"]))
        # 文本（打字机）
        name = seg.get("char", NARRATOR)
        color = self.model.character_color(name)
        speed = segment_speed(seg, self.settings)
        self._seg_speed = speed              # 倍速切换即时生效的基础速度
        size = int(seg.get("font_size") or 34)
        # 历史记录：本段全文（不管打没打完，回看时看得见）
        if self._hist_open:                 # 正在回看：先关掉再进新段
            self._toggle_hist()
        self._hist_log.append({"name": name, "text": seg.get("text", "")})
        # 对话框：段落级自定义（素材/位置/大小/出现方式/消失规则）或默认皮肤
        self._retire_dialogs(self._seg_i)
        dlg_spec = seg.get("dlg") or {}
        if dlg_spec.get("use"):
            self._hide_dialog()               # 本段用自定义框：默认框退场
            d = DlgGItem(dlg_spec, self.assets)
            self.scene.addItem(d)
            self._dlg_pool.append(d)
            if self._skipping:               # 跳过中：出现动画直接摆终态
                d.setPos(QPointF(0, 0))
                d.setOpacity(1.0)
            else:
                d.play_appear()
            if self._dlg_hidden:             # 隐藏对话框中：新框也藏着
                d.hide()
            self._cur_dlg = d
            name_it, text_it = d.name_item, d.text_item
            r = d.rect
            self._hint.setPos(r.right() - 40, r.bottom() - 34)
        else:
            self._cur_dlg = None
            self._show_dialog()
            name_it, text_it = self._dlg_name, self._dlg_text
            self._hint.setPos(STAGE_W - 150, STAGE_H - 66)
            if self._dlg_hidden:
                self._apply_dlg_visibility()
        if name == NARRATOR:
            name_it.setPlainText("")
        else:
            f = QFont(FONT_UI)
            f.setPixelSize(26)
            f.setBold(True)
            name_it.setFont(f)
            name_it.setDefaultTextColor(QColor(color))
            name_it.setPlainText(name)
        self._hint.hide()
        self._typer.set_item(text_it)
        self._phase = "text"
        self._typer.start(seg.get("text", ""), self._eff_speed(), size, self._skin_d["text"])
        # 演出（与文本同步发生）。黑屏转场的首段直接落位：
        # 否则黑幕揭开时，人物才刚开始从 opacity=0 淡入，仍会“闪”一下。
        instant = bool(self._blackout_entering and self._seg_i == 0)
        self.animator.play(seg.get("stage") or blank_stage(),
                           instant_appear=instant)
        if instant:
            self._blackout_entering = False
        if self._skipping:                  # 跳过中：瞬间上屏并自动推进
            self._typer.finish()
            self._schedule_skip()

    def _text_done(self):
        if self._phase == "text":
            node = self.model.nodes[self._node]
            if node["type"] == "结局" and self._seg_i == len(node.get("segments", [])) - 1:
                self._finish_ending()
                return
            self._hint.show()
            self._schedule_auto()

    def _finish_ending(self):
        self._phase = "ending"
        self._playback_revision += 1
        self._stop_skip()
        self._stop_auto()
        self._seg_i = max(0, len(self.model.nodes[self._node].get("segments", [])) - 1)
        self._hint.hide()
        self.animator.skip()
        self._ending_btn.show()

    def _return_to_title(self):
        if self._phase != "ending":
            return
        self._phase = "transition"
        self._ending_btn.hide()
        self._fade_then(lambda: self._goto(self._start_nid))

    # -- 2 倍速 / 自动播放 / 对话框隐藏 / 历史回看 ---------------------------
    AUTO_MS = 1000                   # 自动播放每段短停（2 倍速时减半）

    def _set_2x(self, on):
        """2 倍速：打字与自动播放节奏加倍，切换即时生效。"""
        on = bool(on)
        if on == self._speed2x:
            return
        self._speed2x = on
        self._toast_show("2 倍速开：按 F 关闭" if on else "已恢复常速", 1000)
        if self._typer is not None:
            self._typer.set_speed(self._eff_speed())

    def _eff_speed(self):
        """本段实际打字速度 = 段落速度 +（2 倍速时 +50）。"""
        return min(100, self._seg_speed + (50 if self._speed2x else 0))

    def _set_auto(self, on):
        """自动播放：打完短停后自动进下一段；遇选项/尽头自动停。"""
        on = bool(on)
        if on and self._phase == "ending":
            return
        if on == self._auto:
            return
        self._auto = on
        self._toast_show("自动播放开：按 A 停止" if on else "已停止自动播放", 1000)
        if on and self._phase == "text" and self._typer.is_done():
            self._schedule_auto()      # 当前段已打完：立即排程

    def _schedule_auto(self):
        """打完即排自动推进（快照校验防过期；历史浮层打开时延后）。"""
        if not self._auto or self._skipping or self._phase != "text":
            return
        tag = (self._node, self._seg_i, self._playback_revision)
        ms = self.AUTO_MS // 2 if self._speed2x else self.AUTO_MS
        QTimer.singleShot(ms, lambda: self._auto_step(tag))

    def _auto_step(self, tag):
        if (not self._auto or self._phase != "text"
                or (self._node, self._seg_i, self._playback_revision) != tag):
            return
        if self._hist_open:            # 用户正在回看历史：等关掉再推
            QTimer.singleShot(600, lambda: self._auto_step(tag))
            return
        self._advance()

    def _stop_auto(self):
        """需要玩家介入处（选项/尽头/弹窗）停自动播放（回看历史不算）。"""
        self._auto = False

    def _set_dlg_hidden(self, on):
        """临时隐藏/恢复对话框与提示：想安静看画面时用（H 或按钮）。"""
        on = bool(on)
        if on == self._dlg_hidden:
            return
        self._dlg_hidden = on
        self._apply_dlg_visibility()
        self._toast_show("对话框已隐藏：按 H 恢复" if on else "对话框已恢复", 1000)

    def _apply_dlg_visibility(self):
        """按当前状态统一控制对话框五件套与自定义框的可见性。"""
        items = [self._dlg, self._dlg_img, self._dlg_name, self._dlg_text, self._hint]
        for d in self._dlg_pool:
            items.append(d)
        if self._dlg_hidden and self._phase in ("text", "ending"):
            for it in items:
                it.hide()
        else:
            # 恢复时只显示"本应显示"的那些（_dlg_img 依皮肤、_hint 依打字进度）
            self._show_dialog()
            if self._phase == "text" and self._typer is not None and self._typer.is_done():
                self._hint.show()
            for d in self._dlg_pool:
                d.setVisible(True)

    def _toggle_hist(self):
        """开关历史回看浮层（↑ 或右上「历史」）：不中断剧情。"""
        self._hist_open = not self._hist_open
        self._hist_btn.set_on(self._hist_open)
        if self._hist_open:
            self._fill_hist()
            self._hist_panel.show()
            self._hist_text.show()
        else:
            self._hist_panel.hide()
            self._hist_text.hide()

    def _fill_hist(self):
        """把本次游玩的对话历史填进浮层（最近 40 条，人物按配色着色）。"""
        parts = ['<p style="color:#8FB4FF; font-size:20px; font-weight:700; margin:0">'
                 '📜 历史对话（↑ 关闭 · 只回看本次游玩）</p>']
        show = self._hist_log[-40:]
        if len(self._hist_log) > 40:
            parts.append(f'<p style="color:#5C636B; font-size:14px; margin:2px 0">'
                         f'（更早的 {len(self._hist_log) - 40} 条已略）</p>')
        for h in show:
            c = QColor(self.model.character_color(h["name"])).name() \
                if self.model else "#969CA4"
            name = html.escape(h["name"])
            text = html.escape(h["text"])
            parts.append(
                f'<p style="margin:7px 0; font-size:17px; line-height:1.5">'
                f'<b style="color:{c}">{name}</b>　'
                f'<span style="color:{TEXT_MAIN}">{text}</span></p>')
        doc = self._hist_text.document()
        doc.setDefaultStyleSheet("")          # 样式全内联，不依赖外部
        doc.setTextWidth(STAGE_W - 210)
        self._hist_text.setHtml("".join(parts))

    def _open_settings(self):
        """游玩中打开设置：只有声音、文字速度、全屏，没有 AI 配置。"""
        PlayerSettingsDialog(self.window(), self.shell.settings).exec()

    # -- 跳过对话（轻量：文本瞬间上屏 + 自动推进） --------------------------
    SKIP_MS = 90                    # 每段跳过停留，看到文字一闪而过的节奏

    def _toggle_skip(self):
        self._set_skipping(not self._skipping)

    def _set_skipping(self, on):
        """开关跳过；开启时当前段立即补全并入队推进。"""
        on = bool(on)
        if on and self._phase == "ending":
            return
        if on == self._skipping:
            return
        self._skipping = on
        self._skip_btn.set_on(on)
        if on:
            self._toast_show("跳过中：再点 ⏩ 或按 Tab 停止", 1200)
            if self._phase == "text" and not self._typer.is_done():
                self._typer.finish()          # 当前段立即补全
                self._schedule_skip()
        else:
            self._toast_show("已停止跳过", 800)

    def _schedule_skip(self):
        """为当前段排一次自动推进（重入同段时，旧快照同样作废）。"""
        tag = (self._node, self._seg_i, self._playback_revision)
        QTimer.singleShot(self.SKIP_MS, lambda: self._skip_step(tag))

    def _skip_step(self, tag):
        if (not self._skipping or self._phase != "text"
                or (self._node, self._seg_i, self._playback_revision) != tag):
            return
        if self._hist_open:            # 回看历史时跳过也暂停，关掉再继续
            QTimer.singleShot(600, lambda: self._skip_step(tag))
            return
        self._advance()

    def _stop_skip(self):
        """剧情走到需要玩家介入处（选项/开幕/尽头/弹窗）：停掉跳过。"""
        if self._skipping:
            self._skipping = False
            self._skip_btn.set_on(False)

    def _advance(self):
        if self._phase != "text":
            return
        # 点击音不再在这里播（整段点击音已改为进入事件时一次）；
        # _click_sfx 保留字段兼容存档，推进翻页保持安静
        node = self.model.nodes[self._node]
        self._seg_i += 1
        if self._seg_i < len(node.get("segments", [])):
            self._enter_seg()
            return
        if node["type"] == "结局":
            self._finish_ending()
            return
        nid, _note = advance_target(self.model, self._node, self._rng)
        if nid == "__choices__":
            self._show_choices()
        elif nid is None:
            self._dead_end()
        else:
            self._goto(nid)

    def _show_choices(self):
        self._stop_skip()                     # 选项必须玩家自己选
        self._stop_auto()                     # 自动播放同样交还玩家
        self._clear_dlg_pool()               # 选项提问用默认框，包含 keep 的旧框也应退场
        self._cur_dlg = None
        chs, straight = choice_group(self.model, self._node)
        vis = [c for c in chs if choice_visible(self.model, c, self._history)]
        if not vis:
            # 全部被出现条件挡住：兜底走普通出线
            self._toast_show("（没有可选的选项……）", 1200)
            self._goto(straight[0] if straight else None)
            return
        self._phase = "choices"
        question = ""
        for c in chs:
            if (self.model.nodes[c].get("choice_text") or "").strip():
                question = self.model.nodes[c]["choice_text"]
                break
        self._show_dialog()
        self._dlg_name.setPlainText("")
        f = QFont(FONT_UI)
        f.setPixelSize(24)
        self._dlg_text.setFont(f)
        self._dlg_text.setDefaultTextColor(QColor(self._skin_d["text"]))
        self._dlg_text.setPlainText(question)
        self._typer.set_item(self._dlg_text)     # 选项提问不走打字机：复位目标
        self._hint.setPos(STAGE_W - 150, STAGE_H - 66)
        self._hint.hide()
        n = len(vis)
        total = n * 84 + (n - 1) * 16
        # Keep every button above the question panel, also for four choices.
        available_bottom = STAGE_H - 260
        y0 = max(32, (available_bottom - total) / 2)
        for i, c in enumerate(vis):
            node = self.model.nodes[c]
            label = node.get("btn_text") or node_tag(self.model, c)
            btn = ChoiceGItem(label, self._skin_c)
            btn.setPos((STAGE_W - 620) / 2, y0 + i * 100)
            btn.setZValue(120)
            btn.clicked.connect(lambda checked=False, c=c: self._choose(c))
            self.scene.addItem(btn)
            self._choice_items.append(btn)

    def _choose(self, opt_nid):
        # 新记录只写唯一编号；旧存档的别名由条件解析按唯一归属兼容。
        self._history.add(node_tag(self.model, opt_nid))
        # 选项点击音：选中选项本身播一次（推进不再重复）
        node = self.model.nodes.get(self._node) or {}
        ep = node.get("event_props") or default_event_props()
        if ep.get("click"):
            self.audio.play_sfx(self.assets.path("click", ep["click"]))
        self._clear_choices()
        outs = out_targets(self.model, opt_nid)
        self._goto(outs[0] if outs else None)

    def _clear_choices(self):
        for it in self._choice_items:
            it._click_timer.stop()
            self.scene.removeItem(it)
            it.deleteLater()
        self._choice_items = []

    def _play_ui_click(self):
        """播放全局 UI 点击音；没有该素材时静默，旧工程不受影响。"""
        try:
            path = self.assets.path("click", "ui_click.wav")
            if path.exists():
                self.audio.play_sfx(path)
        except Exception:
            pass

    def _click(self):
        if self._blackout_active:           # 黑屏转场中不推进
            return
        if self._hist_open:                 # 回看历史时点击不推进（只关闭）
            return
        # 全局交互点击音：只在玩家真实点击时响，自动/跳过走 _advance 不受影响。
        self._play_ui_click()
        if self._phase == "opening":
            if not self._has_start:
                self._start_game()
        elif self._phase == "text":
            if not self._typer.is_done():
                self._typer.finish()
                return
            self._advance()

    def _dead_end(self):
        self._stop_skip()
        self._stop_auto()                 # 尽头同样停自动播放
        self._toast_show("这条路还没有铺完——回到开幕", 1400)
        self._fade_then(lambda: self._goto(self._start_nid))

    # -- 对话框 / toast / 黑幕 -----------------------------------------------
    def _show_dialog(self):
        for it in (self._dlg, self._dlg_img, self._dlg_name, self._dlg_text):
            it.show()

    def _hide_dialog(self):
        for it in (self._dlg, self._dlg_img, self._dlg_name, self._dlg_text, self._hint):
            it.hide()
        self._clear_dlg_pool()
        self._cur_dlg = None
        if self._typer is not None:
            self._typer.set_item(self._dlg_text)

    def _toast_show(self, text, ms):
        f = QFont(FONT_UI)
        f.setPixelSize(24)
        self._toast.setFont(f)
        self._toast.setPlainText(text)
        w = self._toast.boundingRect().width()
        self._toast.setPos((STAGE_W - w) / 2, STAGE_H / 2 - 120)
        self._toast.show()
        if ms:
            QTimer.singleShot(ms, self._toast.hide)

    BLACKOUT_IN_MS = 160
    BLACKOUT_HOLD_MS = 90
    BLACKOUT_OUT_MS = 240

    def _blackout_then(self, fn):
        """压黑 → 在纯黑里切场景 → 停留 → 淡入新场景。"""
        if self._blackout_active or self._skipping:
            fn()                       # 已在转场/跳过中：不再叠一层黑幕
            return
        self._blackout_active = True
        self._blackout_entering = True
        self._phase = "transition"
        self._stop_auto()
        self._stop_skip()
        self._playback_revision += 1
        self._typer.stop()
        self._blackout.setOpacity(0.0)
        self._blackout.show()
        anim = QVariantAnimation(self)
        self._blackout_anim = anim
        anim.setDuration(self.BLACKOUT_IN_MS)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.valueChanged.connect(lambda v: self._blackout.setOpacity(float(v)))

        def at_black():
            self._blackout_anim = None
            try:
                fn()
            finally:
                QTimer.singleShot(self.BLACKOUT_HOLD_MS, self._blackout_out)

        anim.finished.connect(at_black)
        anim.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)

    def _blackout_out(self):
        if not self._blackout_active:
            return
        anim = QVariantAnimation(self)
        self._blackout_anim = anim
        anim.setDuration(self.BLACKOUT_OUT_MS)
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)
        anim.valueChanged.connect(lambda v: self._blackout.setOpacity(float(v)))

        def done():
            self._blackout_anim = None
            self._blackout.hide()
            self._blackout.setOpacity(0.0)
            self._blackout_active = False
            self._blackout_entering = False

        anim.finished.connect(done)
        anim.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)

    def _cancel_blackout(self):
        anim = self._blackout_anim
        self._blackout_anim = None
        if anim is not None:
            try:
                anim.stop()
                anim.deleteLater()
            except RuntimeError:
                pass
        self._blackout_active = False
        self._blackout_entering = False
        self._blackout.hide()
        self._blackout.setOpacity(0.0)

    def _fade_then(self, fn):
        anim = QVariantAnimation(self)
        anim.setDuration(480)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.valueChanged.connect(lambda v: self._veil.setOpacity(v))
        anim.finished.connect(lambda: (fn(), self._veil_out()))
        anim.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)

    def _veil_out(self):
        anim = QVariantAnimation(self)
        anim.setDuration(420)
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)
        anim.valueChanged.connect(lambda v: self._veil.setOpacity(v))
        anim.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)

    # -- 存档 -------------------------------------------------------------
    def _saves_dir(self):
        return self.project_path.parent / "saves"

    def _save_game(self):
        self._stop_skip()                     # 弹窗期间不让剧情在背后跳走
        auto_was = self._auto                 # 自动播放：弹窗期间暂停，关窗后恢复
        self._stop_auto()
        if self._phase not in ("text", "ending"):
            self._toast_show("回到剧情文本时才能存档（开始/选项界面不可存）", 1500)
            return
        dlg = SaveSlotsDialog(self, self.project_path, mode="save",
                              on_save=self._write_save)
        dlg.exec()
        if auto_was and self._phase == "text":
            self._auto = True
            if self._typer.is_done():
                self._schedule_auto()

    def _write_save(self, slot):
        node = self.model.nodes.get(self._node)
        where = f"{node['label']} · 第 {self._seg_i + 1} 段" if node else ""
        data = {"node": self._node, "seg_index": int(self._seg_i),
                "history": sorted(self._history),
                "bgm": self._bgm_name,
                "ending_complete": self._phase == "ending",
                "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                "where": where}
        d = self._saves_dir()
        try:
            save_json(d / f"slot{slot}.json", data, backup=False)
        except Exception:
            self._toast_show("存档没写进去，可能是磁盘满了或文件被占用。", 1800)
            return
        self._toast_show(f"已保存到存档槽 {slot}（{where}）", 1600)

    def _open_load_dialog(self):
        self._stop_skip()                     # 同上：读档期间停跳过
        auto_was = self._auto                 # 自动播放：读档后按新段落状态恢复
        self._stop_auto()
        dlg = SaveSlotsDialog(self, self.project_path, mode="load",
                              on_load=self._do_load_slot)
        dlg.exec()
        if auto_was and self._phase == "text":
            self._auto = True
            if self._typer.is_done():
                self._schedule_auto()

    def _do_load_slot(self, slot):
        fn = self._saves_dir() / f"slot{slot}.json"
        try:
            data = json.loads(fn.read_text("utf-8"))
        except Exception:
            self._toast_show("这个存档读不出来。", 1400)
            return
        if not isinstance(data, dict) or not isinstance(data.get("node"), str):
            self._toast_show("这个存档的数据格式不正确。", 1400)
            return
        nid = data["node"]
        node = self.model.nodes.get(nid)
        if node is None:
            self._toast_show("存档指向的方块已不存在（工程被改过）。", 1600)
            return
        seg_i = data.get("seg_index", 0)
        if (node["type"] not in ("事件", "结局") or type(seg_i) is not int
                or not 0 <= seg_i < len(node.get("segments", []))):
            self._toast_show("存档指向的剧情段落已不存在或不正确。", 1600)
            return
        history = data.get("history", [])
        if (not isinstance(history, list) or any(not isinstance(tag, str) for tag in history)
                or not isinstance(data.get("bgm", ""), str)):
            self._toast_show("这个存档的数据格式不正确。", 1400)
            return
        # 先完成校验，再替换当前游玩状态。旧存档缺省背景音时，由事件/段落设置恢复。
        self._stop_skip()
        self._stop_auto()
        self.audio.stop_all()
        self._set_bgm(data.get("bgm", ""))
        self._toast.hide()
        self._history = set(history)
        self._hist_log = []
        self._enter_event(nid, seg_i=seg_i, restoring=True)
        if (data.get("ending_complete") is True and node["type"] == "结局"
                and seg_i == len(node.get("segments", [])) - 1):
            self._typer.finish()
            self._finish_ending()
        self._toast_show(f"已读取存档槽 {slot}", 1200)

    def _quit_play(self):
        if self._hist_open:                   # Esc 先关历史回看，不退出
            self._toggle_hist()
            return
        self._stop_skip()
        self._stop_auto()
        self._hide_tools(instant=True)         # 收起工具条
        ret = QMessageBox.question(
            self, "退出游玩", "要结束这次回忆，回到主菜单吗？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ret != QMessageBox.Yes:
            return
        self._phase = "idle"
        self._cancel_blackout()
        self._typer.stop()
        self._ending_btn.hide()
        self._clear_choices()
        if self.animator is not None:
            self.animator.clear()
        self.audio.stop_all()
        self._hide_dialog()
        self._toast.hide()
        self.shell.to_menu()
