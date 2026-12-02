"""Stage canvas, grid, and editable image items."""

import math

from plastic_memory.constants import (
    ACCENT,
    CHAMPAGNE,
    FONT_MONO,
    FONT_UI,
    PANEL,
    STAGE_H,
    STAGE_W,
    TEXT_MAIN,
)
from plastic_memory.core.stage import _visual_state, stage_button_action
from plastic_memory.qt import (
    QColor,
    QFont,
    QGraphicsObject,
    QGraphicsScene,
    QGraphicsSceneContextMenuEvent,
    QGraphicsView,
    QPainter,
    QPen,
    QPointF,
    QRectF,
    QTimer,
    Qt,
    Signal,
)
from plastic_memory.stage_text import draw_stage_text, fit_text_box, text_box_size


_HDL = {  # 八向缩放手柄：名称 -> (dx, dy)
    "lt": (-1, -1), "t": (0, -1), "rt": (1, -1),
    "l": (-1, 0),                  "r": (1, 0),
    "lb": (-1, 1),  "b": (0, 1),  "rb": (1, 1),
}


class StageView(QGraphicsView):
    """演出编辑器的舞台视图：滚轮缩放（以鼠标位置为锚点）+ 中键/空格平移。

    缩放范围 0.25～8.0 倍；Ctrl+滚轮反向兼容。缩放后坐标网格随之放大，
    标尺数字看得更清楚。editor 通过 zoom_changed 通知刷新比例显示。
    """

    zoom_changed = Signal(float)

    def __init__(self, scene):
        super().__init__(scene)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self._zoom = 1.0
        self._silent = False            # 复位时静默，不让回调误标手动缩放
        self._panning = False           # 中键平移进行中（move/release 转换为左键）

    def _emit_zoom(self):
        if not self._silent:
            self.zoom_changed.emit(self._zoom)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            factor = 1.25 if e.angleDelta().y() < 0 else 0.8
        else:
            factor = 1.25 if e.angleDelta().y() > 0 else 0.8
        self.apply_zoom(factor)

    def apply_zoom(self, factor):
        z = self._zoom * factor
        if not (0.25 <= z <= 8.0):
            return
        self._zoom = z
        self.scale(factor, factor)
        self._emit_zoom()

    def set_zoom(self, z):
        z = max(0.25, min(8.0, z))
        factor = z / self._zoom
        self._zoom = z
        self.scale(factor, factor)
        self._emit_zoom()

    def reset_zoom(self):
        # 复位时静默：_on_zoom 会把 user_zoomed 置回 True，所以本次不发信号
        self._silent = True
        try:
            self.resetTransform()
            self._zoom = 1.0
        finally:
            self._silent = False

    @property
    def zoom(self):
        return self._zoom

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.MiddleButton:
            # 中键平移：滚动条直调方案（与主画布 FlowView 同款，真实窗口可靠；
            # 不用 ScrollHandDrag——它要求 move 事件含左键，中键拖动会失效）
            self._panning = True
            self._pan_pos = e.position().toPoint()
            self.viewport().setCursor(Qt.ClosedHandCursor)
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._panning:
            delta = e.position().toPoint() - self._pan_pos
            self._pan_pos = e.position().toPoint()
            h = self.horizontalScrollBar()
            v = self.verticalScrollBar()
            h.setValue(h.value() - delta.x())
            v.setValue(v.value() - delta.y())
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.MiddleButton and self._panning:
            self._panning = False
            self.viewport().setCursor(Qt.ArrowCursor)
            e.accept()
            return
        super().mouseReleaseEvent(e)


class StageGridScene(QGraphicsScene):
    """编辑器舞台场景：网格坐标系 + 标尺，方便确定图片位置。

    坐标系：左上角为原点 (0, 0)，x 向右、y 向下，全舞台 1600×900；
    图片数据里的 x/y 就是图片中心点在这个坐标系中的位置。
    网格 100px 一格（细线），200px 标一次数字；中心十字标出 (800, 450)。

    网格画在前景层（图片之上、低透明度）：背景图不会盖住它，
    类似设计软件的参考线；可用「坐标网格」按钮开关。
    """

    def __init__(self):
        super().__init__(0, 0, STAGE_W, STAGE_H)
        self.grid_visible = True
        self.last_center = None          # 上次操作图片的中心点 (x, y)，参考标记

    def drawBackground(self, qp, rect):
        qp.fillRect(rect, QColor("#2A2228"))

    def drawForeground(self, qp, rect):
        # 「上次中心点」参考标记：不随网格开关，始终显示（定位编辑用）
        if self.last_center is not None:
            lx, ly = self.last_center
            if rect.contains(QPointF(lx, ly)):
                qp.save()
                qp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                qp.setPen(QPen(QColor(CHAMPAGNE), 1.2, Qt.PenStyle.DashDotLine))
                qp.setBrush(Qt.NoBrush)
                qp.drawLine(QPointF(lx - 26, ly), QPointF(lx + 26, ly))
                qp.drawLine(QPointF(lx, ly - 26), QPointF(lx, ly + 26))
                qp.setBrush(QColor(CHAMPAGNE))
                qp.drawEllipse(QPointF(lx, ly), 2.6, 2.6)
                f = QFont(FONT_MONO)
                f.setPixelSize(12)
                qp.setFont(f)
                qp.setPen(Qt.NoPen)
                qp.setBrush(QColor(7, 8, 10, 170))
                qp.drawRoundedRect(QRectF(lx + 30, ly - 10, 134, 18), 5, 5)
                qp.setPen(QColor(CHAMPAGNE))
                qp.drawText(QRectF(lx + 30, ly - 10, 134, 18), Qt.AlignCenter,
                            f"上次中心 ({lx:.0f},{ly:.0f})")
                qp.restore()
        if not self.grid_visible:
            return
        clip = rect.intersected(QRectF(0, 0, STAGE_W, STAGE_H))
        if clip.isEmpty():
            return
        qp.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        # 网格：100px 细线 / 200px 亮线（低透明度，叠加不喧宾夺主）
        pen_fine = QPen(QColor(255, 255, 255, 26), 1)
        pen_main = QPen(QColor(255, 255, 255, 60), 1)
        qp.setBrush(Qt.NoBrush)
        x = int(clip.left()) // 100 * 100
        while x <= clip.right() and x <= STAGE_W:
            if 0 <= x <= STAGE_W:
                qp.setPen(pen_main if x % 200 == 0 else pen_fine)
                qp.drawLine(QPointF(x, clip.top()), QPointF(x, min(clip.bottom(), STAGE_H)))
            x += 100
        y = int(clip.top()) // 100 * 100
        while y <= clip.bottom() and y <= STAGE_H:
            if 0 <= y <= STAGE_H:
                qp.setPen(pen_main if y % 200 == 0 else pen_fine)
                qp.drawLine(QPointF(clip.left(), y), QPointF(min(clip.right(), STAGE_W), y))
            y += 100
        # 中心十字（800, 450）
        qp.setPen(QPen(QColor(ACCENT), 1, Qt.PenStyle.DashLine))
        qp.drawLine(QPointF(STAGE_W / 2, 0), QPointF(STAGE_W / 2, STAGE_H))
        qp.drawLine(QPointF(0, STAGE_H / 2), QPointF(STAGE_W, STAGE_H / 2))
        # 标尺数字：顶部与左侧，200 间隔
        f = QFont(FONT_MONO)
        f.setPixelSize(11)
        qp.setFont(f)
        qp.setPen(QPen(QColor(255, 255, 255, 130)))
        for gx in range(200, STAGE_W, 200):
            if clip.left() - 30 <= gx <= clip.right():
                qp.drawText(QRectF(gx - 28, 4, 56, 14), Qt.AlignCenter, str(gx))
        for gy in range(200, STAGE_H, 200):
            if clip.top() - 20 <= gy <= clip.bottom():
                qp.drawText(QRectF(5, gy - 7, 40, 14), Qt.AlignLeft, str(gy))
        qp.setPen(QPen(QColor(ACCENT), 1))
        qp.drawText(QRectF(STAGE_W / 2 - 60, STAGE_H / 2 + 5, 120, 14),
                    Qt.AlignCenter, f"中心 {int(STAGE_W / 2)},{int(STAGE_H / 2)}")
        qp.setPen(QPen(QColor(255, 255, 255, 150)))
        qp.drawText(QRectF(5, 4, 60, 14), Qt.AlignLeft, "0,0")


class StageImageItem(QGraphicsObject):
    """舞台上可编辑的图片：按住拖动、选中出边缘框、拉手柄自由缩放。

    屏幕上显示 _visual_state(img) 算出的当前视觉状态；直接拖动写回规则：
    还没有「变化」运动 → 改的是初始锚点；已有 → 改最后一段变化的末状态。
    """

    def __init__(self, editor, img):
        super().__init__()
        self.editor = editor
        self.img = img
        self._pm = editor.assets.pixmap(img.get("cat", "char"), img.get("asset", ""))
        if img.get("is_text") and (not img.get("w") or not img.get("h")):
            # 旧数据/新建文字可能还没量过尺寸：按文字实测算一次，避免零尺寸图元
            fit_text_box(img)
        self._vis = _visual_state(img)
        self._bounds = self._rect().adjusted(-16, -46, 16, 16)
        self._selected = False
        self._press_scene = None
        self._press_vis = None
        self._mode = None            # None / "move" / 手柄名
        # 差分 2 号附图（与原图同位形）：已应用过差分→附图实；否则隐藏
        self._diff_pm = None
        self._diff_op = 0.0
        self._apply_diff_state()
        self.setAcceptHoverEvents(True)
        self.setOpacity(self._vis["opacity"])
        self.setZValue((0 if img.get("layer") == "bg" else 10))

    def _apply_diff_state(self, upto=None):
        """按数据同步附图：_diff_reached（含 upto 截断与继承 diff_replace）。"""
        dm = None
        ms = self.img.get("motions") or []
        if upto is not None:
            ms = ms[:max(0, upto)]
        for m in ms:
            if m.get("kind") == "差分" and m.get("replace"):
                dm = m
        if dm is None and upto is None and self.img.get("diff_replace"):
            dm = {"replace": self.img["diff_replace"],
                  "cat": self.img.get("diff_cat", self.img.get("cat", "char"))}
        if dm and dm.get("replace"):
            pm = self.editor.assets.pixmap(
                dm.get("cat") or self.img.get("cat", "char"), dm["replace"])
            self._diff_pm = pm
            self._diff_op = 1.0 if pm is not None else 0.0
        else:
            self._diff_pm = None
            self._diff_op = 0.0

    def set_visual_upto(self, upto):
        """把图元回跳到「前 upto 段运动叠加后」的状态：位形+差分附图一并还原。

        选段回跳时用——所见即该段运动开始前的真实样子。
        """
        self._vis = _visual_state(self.img, upto=upto)
        self._apply_diff_state(upto=upto)
        self.refresh()

    # -- 基础 -------------------------------------------------------------
    def set_pixmap(self, pm):
        self._pm = pm
        self.update()

    def refresh(self):
        # 拖动等操作先修改 _vis；Qt 必须在边界改变前收到通知。
        # 保留上一帧边界供 prepareGeometryChange 从场景索引中移除，
        # 否则移走/重建图元后，索引仍可能指向已销毁的旧对象。
        bounds = self._rect().adjusted(-16, -46, 16, 16)
        if bounds != self._bounds:
            self.prepareGeometryChange()
            self._bounds = bounds
        self.setOpacity(self._vis.get("opacity", 1.0))
        self.update()

    def sync_vis(self):
        """从数据重算视觉状态（增删运动后调用）。"""
        self._pm = self.editor.assets.pixmap(
            self.img.get("cat", "char"), self.img.get("asset", ""))
        self._vis = _visual_state(self.img)
        self._apply_diff_state()
        self.refresh()

    def _rect(self):
        v = self._vis
        return QRectF(v["x"] - v["w"] / 2, v["y"] - v["h"] / 2, v["w"], v["h"])

    def boundingRect(self):
        # 上方多留 46：放中心坐标标签；其余边覆盖手柄外扩与笔宽
        return self._bounds

    def paint(self, qp, *_):
        qp.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = self._rect()
        v = self._vis
        rot = math.radians(v.get("rot", 0.0))
        # 旋转：绕中心（图片数据 x/y 即中心点，旋转不改中心坐标）
        qp.save()
        qp.translate(v["x"], v["y"])
        if abs(v.get("rot", 0.0)) > 0.01:
            qp.rotate(v["rot"])
        qp.translate(-v["x"], -v["y"])
        if self.img.get("is_button"):
            # 登录界面按钮：圆角白底粉边 + 行为文字（可拖动/缩放/做运动）
            qp.setPen(QPen(QColor(ACCENT), 2.4))
            qp.setBrush(QColor(16, 18, 21, 236))
            qp.drawRoundedRect(r, 14, 14)
            f = QFont(FONT_UI)
            f.setPixelSize(max(14, int(min(r.width(), r.height()) * 0.34)))
            f.setBold(True)
            qp.setFont(f)
            qp.setPen(QColor(TEXT_MAIN))
            qp.drawText(r, Qt.AlignmentFlag.AlignCenter,
                        self.img.get("text", "按钮"))
        elif self.img.get("is_text"):
            # 舞台文字：真字体 + 描边/渐变/阴影，直接画进文字框（等比居中）
            draw_stage_text(qp, r, self.img)
        elif self._pm is not None:
            # 1 号原图：附图实时透明化（1 号变透明、2 号变实）
            if self._diff_op < 0.99:
                qp.setOpacity(1.0 - self._diff_op)
            qp.drawPixmap(r, self._pm, self._pm.rect())
            # 2 号附图：与原图同位形，同步旋转，按 _diff_op 变实
            if self._diff_pm is not None and self._diff_op > 0.01:
                qp.setOpacity(self._diff_op)
                qp.drawPixmap(r, self._diff_pm, self._diff_pm.rect())
            qp.setOpacity(1.0)
        else:
            qp.setPen(QPen(QColor("#FF5C5C"), 2, Qt.PenStyle.DashLine))
            qp.setBrush(QColor(200, 80, 80, 26))
            qp.drawRect(r)
            qp.setPen(QColor("#FF5C5C"))
            qp.drawText(r, Qt.AlignCenter, "素材丢失")
        if self._selected:
            qp.setPen(QPen(QColor(ACCENT), 2))
            qp.setBrush(Qt.NoBrush)
            qp.drawRect(r)
            qp.setPen(QPen(QColor(ACCENT), 1.6))
            qp.setBrush(QColor(PANEL))
            for dx, dy in _HDL.values():
                hx = r.x() if dx < 0 else (r.center().x() if dx == 0 else r.right())
                hy = r.y() if dy < 0 else (r.center().y() if dy == 0 else r.bottom())
                qp.drawRect(QRectF(hx - 5, hy - 5, 10, 10))
        qp.restore()
        # 中心点标记（不随旋转，始终竖直）：图片数据 x/y 即中心
        cx, cy = v["x"], v["y"]
        qp.setPen(QPen(QColor(PANEL), 1.4))
        qp.drawLine(QPointF(cx - 9, cy), QPointF(cx + 9, cy))
        qp.drawLine(QPointF(cx, cy - 9), QPointF(cx, cy + 9))
        qp.setPen(QPen(QColor(ACCENT), 1.4))
        qp.setBrush(QColor(ACCENT))
        qp.drawEllipse(QPointF(cx, cy), 3.4, 3.4)
        if self._selected:
            # 旋转手柄：边框顶中上方带箭头的圆点，按住绕中心旋转
            ra = math.radians(v.get("rot", 0.0))
            hx = cx
            hy = r.top() - 34
            rp = QPointF(cx + (hy - cy) * math.sin(ra), hy - (hy - cy) * (1 - math.cos(ra)))
            qp.setPen(QPen(QColor(ACCENT), 1.8))
            qp.setBrush(QColor(PANEL))
            qp.drawEllipse(rp, 8, 8)
            qp.setPen(QPen(QColor(ACCENT), 1.8))
            qp.drawLine(QPointF(cx, r.top()), rp)
            self._rot_handle = rp
            f = QFont(FONT_MONO)
            f.setPixelSize(13)
            qp.setFont(f)
            label = f"中心 ({cx:.0f}, {cy:.0f})  {v['w']:.0f}×{v['h']:.0f}  {v.get('rot', 0):.0f}°"
            tw = qp.fontMetrics().horizontalAdvance(label) + 16
            ty = r.top() - 30 if r.top() - 30 > 4 else r.top() + 6
            qp.setPen(Qt.NoPen)
            qp.setBrush(QColor(20, 16, 20, 200))
            qp.drawRoundedRect(QRectF(cx - tw / 2, ty, tw, 22), 6, 6)
            qp.setPen(QColor(PANEL))
            qp.drawText(QRectF(cx - tw / 2, ty, tw, 22), Qt.AlignCenter, label)

    # -- 命中 -------------------------------------------------------------
    def hit_handle(self, p):
        v = self._vis
        rp = getattr(self, "_rot_handle", None)
        if rp is not None and (QPointF(rp) - p).manhattanLength() <= 22:
            return "rot"
        r = self._rect()
        for k, (dx, dy) in _HDL.items():
            hx = r.x() if dx < 0 else (r.center().x() if dx == 0 else r.right())
            hy = r.y() if dy < 0 else (r.center().y() if dy == 0 else r.bottom())
            if (QPointF(hx, hy) - p).manhattanLength() <= 15:
                return k
        return None

    # -- 拖动 / 旋转 / 缩放 --------------------------------------------------
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.editor.select_image(self)
            h = self.hit_handle(e.pos()) if self._selected else None
            self._mode = h or "move"
            self._press_scene = QPointF(e.scenePos())
            self._press_vis = dict(self._vis)
            if h == "rot":
                v = self._vis
                self._rot_press_ang = math.degrees(math.atan2(
                    e.scenePos().y() - v["y"], e.scenePos().x() - v["x"]))
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._mode == "rot" and self._press_scene is not None:
            v = self._vis
            ang = math.degrees(math.atan2(e.scenePos().y() - v["y"],
                                           e.scenePos().x() - v["x"]))
            d = ang - self._rot_press_ang
            self._vis["rot"] = self._press_vis.get("rot", 0.0) + d
            self.refresh()
            e.accept()
            return
        if self._mode == "move" and self._press_scene is not None:
            d = e.scenePos() - self._press_scene
            self._vis["x"] = self._press_vis["x"] + d.x()
            self._vis["y"] = self._press_vis["y"] + d.y()
            self.refresh()
            e.accept()
            return
        if self._mode in _HDL:
            self._resize(self._mode, e.scenePos())
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._mode is not None:
            if self._mode == "rot":
                # 归一到 [-180, 180)，避免数值无限累积
                self._vis["rot"] = ((self._vis["rot"] + 180) % 360) - 180
            self._mode = None
            self._press_scene = None
            self._press_vis = None
            self._commit_visual()
            self.editor.stage_changed()
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def _commit_visual(self):
        """直接拖动/缩放/旋转写回数据：无「变化」运动→改初始锚点；有→改末状态。

        运动编辑模式（悬浮条在屏）期间不写回——那是在为新运动摆末状态，
        点「保存这段运动」才落库（避免把新摆位误写进上一段的 to）。
        """
        if self.editor._motion_edit is not None:
            return
        if self.img.get("is_text"):
            self._sync_text_size()
        chg = [m for m in (self.img.get("motions") or []) if m.get("kind") == "变化"]
        if chg:
            chg[-1]["to"] = {k: self._vis[k] for k in ("x", "y", "w", "h", "rot")}
            self.editor.say("直接拖动已更新最后一段「变化」的末状态；要追加新运动请右键图片。")
        else:
            for k in ("x", "y", "w", "h"):
                self.img[k] = self._vis[k]
            self.img["rot"] = self._vis.get("rot", 0.0)

    def _sync_text_size(self):
        """拉框缩放文字后，把「字号」同步成等效值，下次编辑不会跳回原大小。

        绘制仍以框为准（等比装框）；size 只作为排版基准，靠它反推等价字号。
        """
        img = self.img
        try:
            size = float(img.get("size") or 96.0)
        except (TypeError, ValueError):
            size = 96.0
        nat_w, nat_h = text_box_size(img)
        if nat_w <= 0.01 or nat_h <= 0.01:
            return
        ratio = min(self._vis["w"] / nat_w, self._vis["h"] / nat_h)
        img["size"] = max(8.0, min(600.0, size * max(0.02, ratio)))

    def _resize(self, handle, p):
        # 旋转态下缩放用本地坐标系（先平移回原点、反向旋转、再比大小）
        v = self._vis
        rot = v.get("rot", 0.0)
        if abs(rot) > 0.01:
            c = QPointF(v["x"], v["y"])
            rel = p - c
            ang = math.radians(-rot)
            p = c + QPointF(rel.x() * math.cos(ang) - rel.y() * math.sin(ang),
                            rel.x() * math.sin(ang) + rel.y() * math.cos(ang))
        left = v["x"] - v["w"] / 2
        top = v["y"] - v["h"] / 2
        right = v["x"] + v["w"] / 2
        bottom = v["y"] + v["h"] / 2
        dx, dy = _HDL[handle]
        if dx < 0:
            left = p.x()
        elif dx > 0:
            right = p.x()
        if dy < 0:
            top = p.y()
        elif dy > 0:
            bottom = p.y()
        w, h = right - left, bottom - top
        if w < 24 or h < 24:            # 不允许翻转，保底 24px
            return
        v["x"], v["y"] = (left + right) / 2, (top + bottom) / 2
        v["w"], v["h"] = w, h
        self.refresh()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            try:
                idx = self.editor._items.index(self)
            except ValueError:
                return super().mouseDoubleClickEvent(e)
            if self.img.get("is_text"):
                QTimer.singleShot(0, lambda: self.editor._edit_stage_text(idx))
                e.accept()
                return
            if self.img.get("is_button") or (self.editor.mode == "opening"
                                             and stage_button_action(self.img) != "none"):
                QTimer.singleShot(0, lambda: self.editor._edit_button(idx))
                e.accept()
                return
        super().mouseDoubleClickEvent(e)

    def contextMenuEvent(self, e: QGraphicsSceneContextMenuEvent):
        self.editor.select_image(self)
        self.editor.image_menu(self, e.screenPos())
        e.accept()
