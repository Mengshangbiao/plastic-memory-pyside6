"""Node graph graphics, connections, and editing gestures."""

import math

from plastic_memory.constants import (
    ACCENT,
    ACCENT_BRIGHT,
    ACCENT_DEEP,
    ANCHOR_R,
    CANVAS_BG,
    FONT_MONO,
    FONT_UI,
    MIME_NODE,
    NODE_H,
    NODE_META,
    NODE_W,
    PANEL,
    SNAP_PAD,
    SNAP_RING_PAD,
    TEXT_DIM,
    TEXT_MAIN,
)
from plastic_memory.core.graph import GraphModel, node_tag
from plastic_memory.qt import (
    QColor,
    QEasingCurve,
    QFont,
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsObject,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsSceneContextMenuEvent,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPoint,
    QPointF,
    QPolygonF,
    QPropertyAnimation,
    QRectF,
    QTimer,
    Qt,
    Signal,
)


def _facing_sides(p1: QPointF, p2: QPointF):
    """按两端相对方位选择锚点侧：返回 (源侧单位向量, 目标侧单位向量)。"""
    dx, dy = p2.x() - p1.x(), p2.y() - p1.y()
    if abs(dx) > abs(dy):
        s1 = QPointF(1, 0) if dx >= 0 else QPointF(-1, 0)
        s2 = QPointF(-1, 0) if dx >= 0 else QPointF(1, 0)
    else:
        s1 = QPointF(0, 1) if dy >= 0 else QPointF(0, -1)
        s2 = QPointF(0, -1) if dy >= 0 else QPointF(1, 0)
    return s1, s2


def _anchor_pos(center: QPointF, side: QPointF):
    return center + QPointF(side.x() * NODE_W / 2, side.y() * NODE_H / 2)


class AnchorPoint(QGraphicsEllipseItem):
    """节点四向锚点：悬停放大，按住拖出连线。

    命中区扩到 10.5px 半径、视觉仍是 ~5.5px 小圆：起手好按，
    不再要求像素级精确（「连线不灵敏」的起手一半根因）。
    """

    HIT_R = 10.5      # 命中半径（大于视觉半径，纯手感优化）

    def __init__(self, node, side: QPointF):
        super().__init__(-self.HIT_R, -self.HIT_R, self.HIT_R * 2, self.HIT_R * 2, node)
        self.node = node
        self.side = side
        self._hovered = False
        self.setAcceptHoverEvents(True)
        self.setZValue(10)
        self._apply(False)

    def _apply(self, hovered):
        self._hovered = hovered
        self.update()

    def paint(self, qp, *_):
        r = ANCHOR_R + (1.8 if self._hovered else 0)
        qp.setPen(QPen(QColor(ACCENT), 1.5))
        qp.setBrush(QColor(ACCENT) if self._hovered else QColor(PANEL))
        qp.drawEllipse(QPointF(0, 0), r, r)

    def hoverEnterEvent(self, e):
        self._apply(True)
        self.setCursor(Qt.CrossCursor)
        super().hoverEnterEvent(e)

    def hoverLeaveEvent(self, e):
        self._apply(False)
        super().hoverLeaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            scene = self.node.scene()
            if scene.begin_edge_drag(self):
                e.accept()
            else:
                # 规则拒绝时同样吞掉按下，避免误触发父节点拖动
                e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        scene = self.node.scene()
        if scene.dragging_edge:
            scene.update_temp_edge(e.scenePos())
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        scene = self.node.scene()
        if scene.dragging_edge and e.button() == Qt.LeftButton:
            scene.end_edge_drag(e.scenePos())
            e.accept()
            return
        super().mouseReleaseEvent(e)


def _elide_center(text, limit):
    """超长文字居中截断：保留首尾，中间省略（节点副标题用）。"""
    t = (text or "").strip()
    if len(t) <= limit:
        return t
    keep = max(1, (limit - 1) // 2)
    return t[:keep] + "…" + t[-keep:]


def _draw_type_glyph(qp, ntype, cx, cy):
    """在 (cx, cy) 绘制类型小符号：形状级冗余，不单靠颜色区分类型。"""
    qp.save()
    qp.translate(cx, cy)
    line = QColor(NODE_META[ntype]["line"])
    qp.setPen(QPen(line, 1.5))
    qp.setBrush(QColor(NODE_META[ntype]["bar"]))
    if ntype == "开幕":            # 四瓣花
        for dx, dy in ((0, -4.6), (4.6, 0), (0, 4.6), (-4.6, 0)):
            qp.drawEllipse(QPointF(dx, dy), 2.6, 2.6)
    elif ntype == "事件":          # 播放三角
        qp.drawPolygon(QPolygonF([QPointF(-3.4, -4.4), QPointF(4.6, 0.0), QPointF(-3.4, 4.4)]))
    elif ntype == "选项":          # 分叉
        qp.drawLine(QPointF(-4.4, 4.4), QPointF(-4.4, -1.4))
        qp.drawLine(QPointF(-4.4, -1.4), QPointF(-0.4, -4.6))
        qp.drawLine(QPointF(-4.4, -1.4), QPointF(-0.4, 1.6))
        qp.drawEllipse(QPointF(2.8, -4.6), 1.7, 1.7)
        qp.drawEllipse(QPointF(2.8, 1.6), 1.7, 1.7)
    elif ntype == "结局":          # 小旗
        qp.drawLine(QPointF(-2.6, 5.0), QPointF(-2.6, -5.0))
        qp.drawPolygon(QPolygonF([QPointF(-2.6, -5.0), QPointF(4.4, -2.4), QPointF(-2.6, 0.4)]))
    else:                          # 乱数：骰子
        qp.drawRoundedRect(QRectF(-4.6, -4.6, 9.2, 9.2), 2.4, 2.4)
        qp.setPen(Qt.NoPen)
        qp.setBrush(line)
        qp.drawEllipse(QPointF(-1.8, -1.8), 1.1, 1.1)
        qp.drawEllipse(QPointF(1.8, 1.8), 1.1, 1.1)
        qp.drawEllipse(QPointF(1.8, -1.8), 1.1, 1.1)
    qp.restore()


class FlowNode(QGraphicsObject):
    """流程方块：顶色条 + 类型符号 + 编号，可拖动。"""

    def __init__(self, nid, ntype, label, scene, animate=True):
        super().__init__()
        self.nid, self.ntype, self.label = nid, ntype, label
        self._meta = NODE_META[ntype]
        self._sub = ""                # 选项节点：按钮文字（改后即时可见）
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsFocusable)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)
        self.setZValue(2)
        self._hovered = False
        self._force_anchors = False
        # 四向锚点（开幕仍可出边；结局锚点隐藏拖拽意义但保持一致由规则拦截）
        self.anchors = {
            "top": AnchorPoint(self, QPointF(0, -1)),
            "bottom": AnchorPoint(self, QPointF(0, 1)),
            "left": AnchorPoint(self, QPointF(-1, 0)),
            "right": AnchorPoint(self, QPointF(1, 0)),
        }
        self.anchors["top"].setPos(0, -NODE_H / 2)
        self.anchors["bottom"].setPos(0, NODE_H / 2)
        self.anchors["left"].setPos(-NODE_W / 2, 0)
        self.anchors["right"].setPos(NODE_W / 2, 0)
        self._update_anchors_visible()
        if animate:
            self.setScale(0.82)
            anim = QPropertyAnimation(self, b"scale", self)
            anim.setStartValue(0.82); anim.setEndValue(1.0)
            anim.setEasingCurve(QEasingCurve.OutBack)
            anim.setDuration(180)
            anim.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)

    def set_sub(self, text):
        """副标题（选项按钮文字等）：改动后即时重绘。"""
        self._sub = (text or "").strip()
        self.update()

    # -- 绘制 -------------------------------------------------------------
    def boundingRect(self):
        # 边距 14：覆盖子锚点外扩（≈7.3px）与笔宽，避免子项在父项包围盒外拖动留影
        m = 14
        return QRectF(-NODE_W / 2 - m, -NODE_H / 2 - m, NODE_W + 2 * m, NODE_H + 2 * m)

    def shape(self):
        # 命中区域收紧到卡片本体，边距环留给背景框选，不影响点击手感
        path = QPainterPath()
        path.addRoundedRect(QRectF(-NODE_W / 2, -NODE_H / 2, NODE_W, NODE_H), 4, 4)
        return path

    def paint(self, qp, *_):
        qp.setRenderHint(QPainter.Antialiasing)
        w, h = NODE_W, NODE_H
        body = QRectF(-w / 2, -h / 2, w, h)
        bar_c = QColor(self._meta["bar"])
        # 选中光环：类型情绪色微光（提示词 5.3 深面 + 情绪色描边）
        if self.isSelected():
            halo = QColor(bar_c); halo.setAlpha(46)
            qp.setPen(Qt.NoPen); qp.setBrush(halo)
            qp.drawRoundedRect(body.adjusted(-5, -5, 5, 5), 7, 7)
        # 体：深色面 + 1px 情绪描边，选中升 1.6px 全亮
        qp.setPen(QPen(QColor(bar_c) if self.isSelected() else QColor(self._meta["line"]),
                       1.6 if self.isSelected() else 1))
        qp.setBrush(QColor(PANEL))
        qp.drawRoundedRect(body, 4, 4)
        # 类型情绪色浸染（缩小时仍可按色相区分类型）
        tint = QColor(bar_c); tint.setAlpha(10)
        qp.setPen(Qt.NoPen); qp.setBrush(tint)
        qp.drawRoundedRect(body, 4, 4)
        # 顶色条（情绪色全亮）
        bar = QRectF(-w / 2 + 5, -h / 2 + 5, w - 10, 4)
        qp.setPen(Qt.NoPen); qp.setBrush(QColor(bar_c))
        qp.drawRoundedRect(bar, 2, 2)
        # 类型名 + 左侧类型小符号（形状冗余，色弱可辨）
        f = QFont(FONT_UI); f.setPixelSize(16); f.setBold(True)
        qp.setFont(f); qp.setPen(QColor(TEXT_MAIN))
        qp.drawText(QRectF(-w / 2, -h / 2 + 8, w, 24), Qt.AlignHCenter, self.ntype)
        qp.setPen(QPen(QColor(self._meta["line"]), 1.5))
        qp.setBrush(QColor(bar_c))
        _draw_type_glyph(qp, self.ntype, -w / 2 + 21, -h / 2 + 20)
        # 副标题：选项按钮文字（编辑保存后画布即时可见，不用进游玩才知道）
        if self._sub:
            fs = QFont(FONT_UI)
            fs.setPixelSize(12)
            qp.setFont(fs)
            qp.setPen(QColor("#FF8A8A"))
            qp.drawText(QRectF(-w / 2 + 6, -h / 2 + 30, w - 12, 18),
                        Qt.AlignHCenter | Qt.TextFlag.TextSingleLine,
                        _elide_center(self._sub, 13))
        # 编号：等宽小字（稳定短码＝node_tag；同名选项不撞号）
        f2 = QFont(FONT_MONO); f2.setPixelSize(11)
        qp.setFont(f2)
        qp.setPen(QColor(TEXT_DIM))
        sc = self.scene()
        tag = node_tag(sc.model, self.nid) if sc else (
            self.label.replace(self.ntype, "").strip() or "START")
        qp.drawText(QRectF(-w / 2, h / 2 - 22, w, 16), Qt.AlignHCenter, tag)

    # -- 交互 -------------------------------------------------------------
    def hoverEnterEvent(self, e):
        self._hovered = True
        self._update_anchors_visible()
        super().hoverEnterEvent(e)

    def hoverLeaveEvent(self, e):
        self._hovered = False
        self._update_anchors_visible()
        super().hoverLeaveEvent(e)

    def set_force_anchors(self, on):
        self._force_anchors = on
        self._update_anchors_visible()

    def _update_anchors_visible(self):
        on = self._hovered or self._force_anchors
        for a in self.anchors.values():
            a.setVisible(on)

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            scene = self.scene()
            if scene:
                scene.node_moved(self)
        elif change == QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self.update()
        return super().itemChange(change, value)

    def mouseDoubleClickEvent(self, e):
        # 双击进入编辑：事件/结局→剧情文本后接演出；选项→选项文本；开幕→开始界面
        if e.button() == Qt.MouseButton.LeftButton:
            sc = self.scene()
            if sc is None:
                return super().mouseDoubleClickEvent(e)
            ed = sc.editor
            nid = self.nid
            if self.ntype in ("事件", "结局"):
                QTimer.singleShot(0, lambda: ed.open_text_editor(nid))
            elif self.ntype == "选项":
                QTimer.singleShot(0, lambda: ed.open_choice_text(nid))
            elif self.ntype == "开幕":
                QTimer.singleShot(0, lambda: ed.open_opening_editor(nid))
            else:
                ed.say("乱数选择没有文本；游玩时会从连出的事件里随机挑一个。")
            e.accept()
            return
        super().mouseDoubleClickEvent(e)

    def contextMenuEvent(self, e: QGraphicsSceneContextMenuEvent):
        sc = self.scene()
        ed = sc.editor if sc else None
        menu = QMenu()
        if self.ntype == "开幕":
            menu.addAction("编辑开始界面（同双击）").triggered.connect(
                lambda: ed.open_opening_editor(self.nid))
            menu.addAction("开幕是流程起点，不可删除").setEnabled(False)
        elif self.ntype in ("事件", "结局"):
            menu.addAction("编写/再编辑剧情文本…").triggered.connect(
                lambda: ed.edit_texts(self.nid))
            menu.addAction("演出总览…").triggered.connect(
                lambda: ed.open_stage_hub(self.nid))
            menu.addAction("背景图与音效…").triggered.connect(
                lambda: ed.open_event_props(self.nid))
            menu.addSeparator()
            act = menu.addAction("删除这个方块（连同连线）")
            act.triggered.connect(lambda: sc.remove_node(self.nid))
        elif self.ntype == "选项":
            menu.addAction("编辑提问与按钮文字（同双击）").triggered.connect(
                lambda: ed.open_choice_text(self.nid))
            menu.addAction("出现条件…").triggered.connect(
                lambda: ed.open_choice_cond(self.nid))
            menu.addSeparator()
            act = menu.addAction("删除这个方块（连同连线）")
            act.triggered.connect(lambda: sc.remove_node(self.nid))
        else:
            menu.addAction("游玩时会从连出的事件里随机挑一个").setEnabled(False)
            menu.addSeparator()
            act = menu.addAction("删除这个方块（连同连线）")
            act.triggered.connect(lambda: sc.remove_node(self.nid))
        menu.exec(e.screenPos())

    def label_tag(self):
        sc = self.scene()
        if sc and hasattr(sc, "model"):
            return node_tag(sc.model, self.nid)
        return self.label.replace(self.ntype, "").strip()


class FlowEdge(QGraphicsItem):
    """粉色贝塞尔连线 + 目标端箭头。"""

    def __init__(self, src: FlowNode, dst: FlowNode):
        super().__init__()
        self.src, self.dst = src, dst
        self.setAcceptHoverEvents(True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setZValue(1)
        self._hovered = False
        self._path = QPainterPath()
        self._arrow = QPolygonF()
        self.rebuild()

    def rebuild(self):
        self.prepareGeometryChange()
        c1, c2 = self.src.pos(), self.dst.pos()
        s1, s2 = _facing_sides(c1, c2)
        p1, p2 = _anchor_pos(c1, s1), _anchor_pos(c2, s2)
        k = max(56.0, min(220.0, (QPointF(p2) - QPointF(p1)).manhattanLength() * 0.42))
        cp1 = p1 + QPointF(s1 * k)
        cp2 = p2 + QPointF(s2 * k)
        path = QPainterPath(p1)
        path.cubicTo(cp1, cp2, p2)
        self._path = path
        # 箭头（沿末端切线）；略放大保证暗底上可辨
        tang = (p2 - cp2)
        if tang.manhattanLength() < 0.01:
            tang = QPointF(1, 0)
        u = tang / math.hypot(tang.x(), tang.y())
        n = QPointF(-u.y(), u.x())
        tip = p2
        b1 = p2 - u * 14 + n * 5.5
        b2 = p2 - u * 14 - n * 5.5
        self._arrow.clear()
        self._arrow << tip << b1 << b2
        self.update()

    def boundingRect(self):
        m = 14
        r = self._path.boundingRect()
        return r.adjusted(-m, -m, m, m)

    def paint(self, qp, *_):
        qp.setRenderHint(QPainter.Antialiasing)
        active = self._hovered or self.isSelected()
        if active:
            # 选中/悬停：主线提亮至近白，底下铺一层 7px 哀蓝辉光（提示词 5.3）
            glow = QPen(QColor(92, 141, 255, 70), 7)
            glow.setCapStyle(Qt.PenCapStyle.RoundCap)
            qp.setPen(glow); qp.setBrush(Qt.NoBrush)
            qp.drawPath(self._path)
            line_c = QColor(191, 214, 255, 240)
            w = 2.0
        else:
            line_c = QColor(ACCENT_BRIGHT)
            line_c.setAlpha(235)        # 常规：1.6px · 近实色亮蓝，近黑底上对比度≥6:1
            w = 1.6
        pen = QPen(line_c, w)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        qp.setPen(pen)
        qp.setBrush(Qt.NoBrush)
        qp.drawPath(self._path)
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor(line_c))
        qp.drawPolygon(self._arrow)

    def hoverEnterEvent(self, e):
        self._hovered = True
        self.setCursor(Qt.PointingHandCursor)
        self.update()
        super().hoverEnterEvent(e)

    def hoverLeaveEvent(self, e):
        self._hovered = False
        self.update()
        super().hoverLeaveEvent(e)

    def contextMenuEvent(self, e: QGraphicsSceneContextMenuEvent):
        menu = QMenu()
        menu.addAction("删除这条连线").triggered.connect(
            lambda: self.scene().remove_edge(self.src.nid, self.dst.nid))
        menu.exec(e.screenPos())


class GhostPreview(QGraphicsPathItem):
    """工具栏拖放时的半透明落点预览，跟手显示在画布上。"""

    def __init__(self, ntype):
        super().__init__()
        m = NODE_META[ntype]
        path = QPainterPath()
        path.addRoundedRect(QRectF(-NODE_W / 2, -NODE_H / 2, NODE_W, NODE_H), 4, 4)
        self.setPath(path)
        self.setPen(QPen(QColor(m["line"]), 2, Qt.PenStyle.DashLine))
        fill = QColor(m["bar"])
        fill.setAlpha(46)
        self.setBrush(fill)
        self.setZValue(8)
        label = QGraphicsSimpleTextItem(ntype, self)
        f = QFont(FONT_UI)
        f.setPixelSize(16)
        f.setBold(True)
        label.setFont(f)
        label.setBrush(QColor(TEXT_MAIN))
        br = label.boundingRect()
        label.setPos(-br.width() / 2, -br.height() / 2 - 4)


class FlowScene(QGraphicsScene):
    """画布场景：渲染 GraphModel，管理锚点拖线与规则反馈。"""

    def __init__(self, model: GraphModel, editor):
        super().__init__()
        self.model = model
        self.editor = editor
        self.node_items = {}                  # nid -> FlowNode
        self.edge_items = []                  # FlowEdge list
        self.temp_edge = None
        self.drag_anchor = None
        self.dragging_edge = False
        self._reject_flash = None
        self.snap_node = None      # 拖线吸附目标（规则合法，松手即连）
        self.snap_bad = None       # 就近但规则不允许的目标（红环预警）
        self.snap_ring = None      # 吸附指示环图元
        self.snap_ring_key = None  # (nid, ok)：环缓存，目标没变不重建
        # 画布可达范围：AI 生成节点从现有内容右侧继续排，工程较大时
        # 层次会伸得很远——范围给足（±8000×±6000），拖拽不再顶到边界
        self.setSceneRect(-8000, -6000, 16000, 12000)
        self._sync_all()

    # -- 同步 -------------------------------------------------------------
    def _sync_all(self):
        # 清空场景内全部图元（含临时线/幽灵预览等杂项），防残留
        for it in self.items():
            self.removeItem(it)
        self.node_items.clear()
        self.edge_items.clear()
        self.temp_edge = None
        self.drag_anchor = None
        self.dragging_edge = False
        self.snap_node = None
        self.snap_bad = None
        self.snap_ring = None          # 场景已清空，环随之消失
        self.snap_ring_key = None
        GraphModel.ensure_opening(self.model)
        for nid, n in self.model.nodes.items():
            self._create_item(nid, n, animate=False)
        for a, b in self.model.edges:
            self._create_edge_item(a, b)

    def _create_item(self, nid, n, animate=True):
        it = FlowNode(nid, n["type"], n["label"], self, animate=animate)
        it.setPos(n["x"], n["y"])
        if n["type"] == "选项" and (n.get("btn_text") or "").strip():
            it.set_sub(n["btn_text"])       # 按钮文字直接画在节点上
        self.addItem(it)
        self.node_items[nid] = it
        return it

    def refresh_node_sub(self, nid):
        """选项按钮文字改动后：同步重绘该节点的副标题（即时可见）。"""
        n = self.model.nodes.get(nid)
        it = self.node_items.get(nid)
        if n and it:
            it.set_sub(n.get("btn_text") or "")

    def _create_edge_item(self, a, b):
        ea, eb = self.node_items.get(a), self.node_items.get(b)
        if not ea or not eb:
            return None
        ed = FlowEdge(ea, eb)
        self.addItem(ed)
        self.edge_items.append(ed)
        return ed

    # -- 画布网格 ---------------------------------------------------------
    def drawBackground(self, qp, rect):
        qp.fillRect(rect, QColor(CANVAS_BG))
        step = 28
        c = QColor(122, 100, 108); c.setAlpha(52)
        qp.setPen(QPen(c, 1.1))
        qp.setBrush(Qt.NoBrush)
        x = int(rect.left()) - int(rect.left()) % step
        y = int(rect.top()) - int(rect.top()) % step
        while x < rect.right():
            qp.drawPoint(x, rect.top() + 1)
            yy = y
            while yy < rect.bottom():
                qp.drawPoint(x, yy)
                yy += step
            x += step
        # 空画布幽灵引导（仅有开幕时显示，居中醒目）
        if len(self.model.nodes) <= 1:
            f = QFont(FONT_UI); f.setPixelSize(20)
            qp.setFont(f)
            qp.setPen(QColor(TEXT_DIM))
            qp.drawText(QRectF(-270, 120, 540, 40), Qt.AlignHCenter, "把左侧的方块拖进这片画布")
            f2 = QFont(FONT_UI); f2.setPixelSize(13)
            qp.setFont(f2)
            qp.setPen(QColor(TEXT_DIM))
            qp.drawText(QRectF(-270, 168, 540, 30), Qt.AlignHCenter,
                        "悬停方块，从边缘的圆点拉出连线，串起你的故事")

    # -- 增删 -------------------------------------------------------------
    def add_node_at(self, ntype, scene_pos, animate=True):
        nid = self.model.add_node(ntype, scene_pos.x(), scene_pos.y())
        it = self._create_item(nid, self.model.nodes[nid], animate)
        self.editor.say(f"已放置 {self.model.nodes[nid]['label']}")
        return nid

    def remove_node(self, nid):
        if self.model.remove_node(nid):
            self._sync_all()
            self.editor.say("方块已删除。")
        else:
            self.editor.say("开幕是流程的起点，不能删除。")

    def remove_edge(self, a, b):
        if self.model.disconnect(a, b):
            self._sync_all()
            self.editor.say("连线已删除。")

    def node_moved(self, node):
        n = self.model.nodes.get(node.nid)
        if n:
            n["x"], n["y"] = node.pos().x(), node.pos().y()
        for ed in self.edge_items:
            if ed.src is node or ed.dst is node:
                ed.rebuild()
        self.editor.mark_dirty()

    # -- 锚点拖线 ---------------------------------------------------------
    def begin_edge_drag(self, anchor: AnchorPoint):
        src = anchor.node
        if self.model.out_degree(src.nid) and src.ntype == "开幕":
            self.editor.say("开幕只能连出一条线。")
            return False
        # 先清掉可能残留的临时线（异常释放时防虚影累积）
        if self.temp_edge is not None:
            try:
                if self.temp_edge.scene() is self:
                    self.removeItem(self.temp_edge)
            except RuntimeError:
                pass
            self.temp_edge = None
        self.dragging_edge = True
        self.drag_anchor = anchor
        self.snap_node = None
        self.snap_bad = None
        self._update_snap_ring(None, False)
        for it in self.node_items.values():
            it.set_force_anchors(True)
        self.temp_edge = QGraphicsPathItem()
        tp = QColor(ACCENT_BRIGHT); tp.setAlpha(210)
        pen = QPen(tp, 1.2, Qt.PenStyle.DashLine)
        self.temp_edge.setPen(pen)
        self.temp_edge.setZValue(5)
        self.addItem(self.temp_edge)
        self.update_temp_edge(anchor.scenePos())
        return True

    def update_temp_edge(self, to: QPointF):
        """拖线实时更新：就近磁吸（拖近目标方块即吸附到边缘）。"""
        if not self.temp_edge or not self.drag_anchor:
            return
        p1 = self.drag_anchor.scenePos()
        s1 = self.drag_anchor.side
        src = self.drag_anchor.node
        # -- 吸附决策：就近目标（合法→磁吸；非法→红环预警不吸附） --
        cand = self._snap_candidate(to, src)
        ok = bool(cand is not None
                  and self.model.can_connect(src.nid, cand.nid)[0])
        if cand is not None and ok:
            to_draw = FlowScene._edge_point_toward(cand, p1)
            tp = QColor(ACCENT_BRIGHT); tp.setAlpha(235)
            self.temp_edge.setPen(QPen(tp, 2.4))          # 实线加粗＝将连接
        else:
            to_draw = to
            if cand is not None:                          # 就近但非法：暗红预警
                rp = QColor("#FF5C5C"); rp.setAlpha(190)
                self.temp_edge.setPen(QPen(rp, 1.6, Qt.PenStyle.DashLine))
            else:
                tp = QColor(ACCENT_BRIGHT); tp.setAlpha(210)
                self.temp_edge.setPen(QPen(tp, 1.2, Qt.PenStyle.DashLine))
        self._update_snap_ring(cand, ok)
        self.snap_node = cand if ok else None
        self.snap_bad = cand if (cand is not None and not ok) else None
        k = max(56.0, min(220.0, (to_draw - p1).manhattanLength() * 0.42))
        path = QPainterPath(p1)
        path.cubicTo(p1 + QPointF(s1 * k), to_draw - QPointF(s1 * k), to_draw)
        self.temp_edge.setPath(path)

    # -- 吸附辅助 -----------------------------------------------------------
    def _snap_candidate(self, pos, src):
        """就近吸附候选：方块外扩 SNAP_PAD 的矩形内、中心最近的节点（不含源）。"""
        best, best_d = None, 1e18
        for it in self.node_items.values():
            if it is src:
                continue
            r = QRectF(-NODE_W / 2 - SNAP_PAD, -NODE_H / 2 - SNAP_PAD,
                       NODE_W + 2 * SNAP_PAD,
                       NODE_H + 2 * SNAP_PAD).translated(it.pos())
            if not r.contains(pos):
                continue
            d = (it.pos() - pos).manhattanLength()
            if d < best_d:
                best, best_d = it, d
        return best

    @staticmethod
    def _edge_point_toward(node, src_pos):
        """目标方块边缘上朝向源方向的点（连线的吸附落点）。"""
        br = QRectF(-NODE_W / 2, -NODE_H / 2, NODE_W, NODE_H).translated(node.pos())
        c = br.center()
        dx, dy = src_pos.x() - c.x(), src_pos.y() - c.y()
        if abs(dx) * br.height() >= abs(dy) * br.width():
            return QPointF(br.right() if dx > 0 else br.left(), c.y())
        return QPointF(c.x(), br.bottom() if dy > 0 else br.top())

    def _update_snap_ring(self, node, ok):
        """吸附指示环：合法＝亮蓝虚线环；非法＝红色环；None＝撤环。"""
        key = (node.nid if node is not None else None, bool(ok))
        if key == self.snap_ring_key and self.snap_ring is not None:
            return                                   # 目标没变，不重建
        self.snap_ring_key = key
        if self.snap_ring is not None:
            try:
                if self.snap_ring.scene() is self:
                    self.removeItem(self.snap_ring)
            except RuntimeError:
                pass
            self.snap_ring = None
        if node is None:
            return
        br = QRectF(-NODE_W / 2 - SNAP_RING_PAD, -NODE_H / 2 - SNAP_RING_PAD,
                    NODE_W + 2 * SNAP_RING_PAD,
                    NODE_H + 2 * SNAP_RING_PAD).translated(node.pos())
        ring = QGraphicsPathItem()
        p = QPainterPath()
        p.addRoundedRect(br, 10, 10)
        ring.setPath(p)
        color = QColor(ACCENT_BRIGHT) if ok else QColor("#FF5C5C")
        ring.setPen(QPen(color, 2.0, Qt.PenStyle.DashLine))
        ring.setZValue(8)               # 临时线(5)之上、锚点(10)之下
        self.addItem(ring)
        self.snap_ring = ring

    def _node_under(self, pos: QPointF):
        """返回 pos 处的 FlowNode；跳过临时虚线等非节点图元。

        不能用 itemAt：临时虚线 z=5 盖在目标节点（z=2）之上，itemAt
        只返回最顶层图元→命中虚线本身→连线被静默丢弃（连线消失根因）。
        """
        try:
            for it in self.items(pos):
                if isinstance(it, FlowNode):
                    return it
                if isinstance(it, AnchorPoint):
                    return it.node
        except Exception:
            pass
        return None

    def end_edge_drag(self, to: QPointF):
        self.dragging_edge = False
        for it in self.node_items.values():
            it.set_force_anchors(False)
        src = self.drag_anchor.node if self.drag_anchor else None
        p1 = self.drag_anchor.scenePos() if self.drag_anchor else to
        # 吸附目标优先（拖近即连）；无吸附再回退精确命中（旧路径兜底）
        if self.snap_node is not None:
            target = self.snap_node
        elif self.snap_bad is not None:
            target = self.snap_bad       # 就近但非法：释放时给出规则原因
        else:
            target = self._node_under(to)
        temp = self.temp_edge
        self.temp_edge = None
        self.drag_anchor = None
        self._update_snap_ring(None, False)
        self.snap_node = self.snap_bad = None
        self.snap_ring_key = None
        if temp is not None:
            if target is None or target is src:
                self._fade_out(temp, QColor(ACCENT_DEEP))
                # 拖出一定距离却没连上：给明确提示（静默丢弃＝「不灵敏」感知根因）
                if src is not None and (to - p1).manhattanLength() > 24:
                    self.editor.say("没连上：把线拖到目标方块上再松手（靠近会自动吸附）。")
            else:
                ok, msg = self.model.connect(src.nid, target.nid)
                if ok:
                    self._create_edge_item(src.nid, target.nid)
                    self._fade_out(temp, QColor(ACCENT_DEEP))
                    self.editor.say(f"已连接：{src.label} → {target.label}")
                    self.editor.mark_dirty()
                else:
                    self._reject(temp, msg)
        self.editor.refresh_status()

    def _reject(self, temp_item, msg):
        pen = QPen(QColor("#FF5C5C"), 2.6, Qt.PenStyle.DashLine)
        temp_item.setPen(pen)
        self.editor.say(msg, warn=True)
        self._fade_out(temp_item, QColor("#FF5C5C"), hold=420)

    def _fade_out(self, item: QGraphicsPathItem, color, hold=260):
        pen = QPen(color, 2.2, Qt.PenStyle.DashLine)
        item.setPen(pen)
        item.setZValue(6)

        def _drop():
            # 用 scene() 归属判定替代 items() 成员判定：PySide6 对
            # QGraphicsItem 不保证同一 C++ 对象返回同一包装对象，
            # `item in self.items()` 会误判残留（拖拽虚影根因）
            try:
                if item.scene() is self:
                    self.removeItem(item)
            except RuntimeError:
                pass

        QTimer.singleShot(hold, _drop)

    # -- 右键空白处：快速新建 ----------------------------------------------
    def contextMenuEvent(self, e: QGraphicsSceneContextMenuEvent):
        if self.items(e.scenePos()):
            super().contextMenuEvent(e)
            return
        menu = QMenu()
        sub = menu.addMenu("在这里新建")
        for t in ("事件", "选项", "结局", "乱数选择"):
            sub.addAction(t).triggered.connect(
                lambda _=False, t=t: self.add_node_at(t, e.scenePos()))
        menu.exec(e.screenPos())


class FlowView(QGraphicsView):
    """缩放（滚轮）/ 平移（中键）/ 框选（默认）/ 接收工具栏拖放。"""

    def __init__(self, scene: FlowScene):
        super().__init__(scene)
        self.setScene(scene)
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setAcceptDrops(True)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setMouseTracking(True)
        # 全量重绘：规避节点/连线移动时的脏区残影（一揽子兜底）
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self._panning = False
        self._pan_start = None

    def wheelEvent(self, e):
        f = 1.15 if e.angleDelta().y() > 0 else 1 / 1.15
        m = self.transform().m11() * f
        if 0.35 <= m <= 2.6:
            self.scale(f, f)

    def mousePressEvent(self, e):
        if e.button() == Qt.MiddleButton:
            self._panning = True
            self._pan_start = e.position().toPoint()
            self.setCursor(Qt.ClosedHandCursor)
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._panning:
            delta = e.position().toPoint() - self._pan_start
            self._pan_start = e.position().toPoint()
            h = self.horizontalScrollBar(); v = self.verticalScrollBar()
            h.setValue(h.value() - delta.x()); v.setValue(v.value() - delta.y())
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MiddleButton:
            self._panning = False
            self.setCursor(Qt.ArrowCursor)
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Delete:
            scene = self.scene()
            removed = 0
            for ed in [x for x in scene.edge_items if x.isSelected()]:
                scene.remove_edge(ed.src.nid, ed.dst.nid)
                removed += 1
            for it in [x for x in list(scene.node_items.values()) if x.isSelected()]:
                if it.ntype == "开幕":
                    scene.editor.say("开幕是流程的起点，不能删除。", warn=True)
                    continue
                if scene.model.remove_node(it.nid):
                    removed += 1
            if removed:
                scene._sync_all()
            e.accept()
            return
        if (e.key() == Qt.Key.Key_Z
                and e.modifiers() & Qt.KeyboardModifier.ControlModifier
                and e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            # QGraphicsView 会吞掉带 Shift 的快捷方式，这里补一条重做
            scene = self.scene()
            if scene is not None:
                scene.editor.redo()
            e.accept()
            return
        if e.key() == Qt.Key.Key_0 and e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.resetTransform()
            e.accept()
            return
        super().keyPressEvent(e)

    # -- 工具栏拖放 -------------------------------------------------------
    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(MIME_NODE):
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat(MIME_NODE):
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        if e.mimeData().hasFormat(MIME_NODE):
            ntype = bytes(e.mimeData().data(MIME_NODE)).decode("utf-8")
            pos = self.mapToScene(e.position().toPoint())
            self.scene().add_node_at(ntype, pos, animate=True)
            e.acceptProposedAction()
        else:
            super().dropEvent(e)


class ToolList(QListWidget):
    """左上工具栏：按住条目拖到画布落点放置，或双击置于画布中央。

    不走系统拖放（QDrag/OLE 在部分 Windows 环境不可用），
    改用「按下→跟随→在画布上释放」自绘放置，画布同步显示幽灵预览。
    """

    placing = Signal(str, QPoint)      # 拖动中：方块类型 + 全局坐标
    placed = Signal(str, QPoint)       # 释放落点：方块类型 + 全局坐标
    place_cancel = Signal()

    def __init__(self, on_place):
        super().__init__()
        self.setObjectName("toolList")
        self._on_place = on_place
        self._press_pos = None
        self._placing = None
        for t in ("事件", "选项", "结局", "乱数选择"):
            pm = QPixmap(12, 12)
            pm.fill(QColor(NODE_META[t]["line"]))
            item = QListWidgetItem(pm, f"{t}  ·  {NODE_META[t]['note']}")
            item.setData(Qt.ItemDataRole.UserRole, t)
            self.addItem(item)
        self.setFixedWidth(216)
        self.itemDoubleClicked.connect(self._place_center)

    def _place_center(self, item):
        t = item.data(Qt.ItemDataRole.UserRole)
        self._on_place(t, center=True)

    def _type_at(self, pos):
        item = self.itemAt(pos)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press_pos = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if (e.buttons() & Qt.MouseButton.LeftButton) and self._press_pos is not None:
            d = (e.position().toPoint() - self._press_pos).manhattanLength()
            if self._placing is None and d > 10:
                self._placing = self._type_at(self._press_pos)
                if self._placing:
                    self.setCursor(Qt.ClosedHandCursor)
            if self._placing:
                self.placing.emit(self._placing, e.globalPosition().toPoint())
                e.accept()
                return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._placing and e.button() == Qt.MouseButton.LeftButton:
            self.placed.emit(self._placing, e.globalPosition().toPoint())
            self._placing = None
            self._press_pos = None
            self.unsetCursor()
            e.accept()
            return
        self._press_pos = None
        super().mouseReleaseEvent(e)

    def keyPressEvent(self, e):
        if self._placing and e.key() == Qt.Key.Key_Escape:
            self._placing = None
            self._press_pos = None
            self.unsetCursor()
            self.place_cancel.emit()
            e.accept()
            return
        super().keyPressEvent(e)
