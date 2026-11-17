"""Appearance animations shared by stage playback and dialog previews."""

import math

from plastic_memory.qt import QEasingCurve, QObject, QPointF, QVariantAnimation


APPEAR_MODES = (
    ("立即出现", "none"),
    ("透明浮现", "fade"),
    ("左飞入", "fly_left"),
    ("右飞入", "fly_right"),
    ("下方升入", "fly_up"),
    ("上方降入", "fly_down"),
    ("缩放弹出", "zoom"),
    ("抖动出现", "shake"),
    ("回弹落下", "bounce"),
)

APPEAR_LABELS = {v: k for k, v in APPEAR_MODES}

_APPEAR_MS = {          # 各方式时长（毫秒）
    "none": 0, "fade": 360, "fly_left": 420, "fly_right": 420,
    "fly_up": 420, "fly_down": 420, "zoom": 380, "shake": 520, "bounce": 620,
}


def appear_duration(mode):
    return _APPEAR_MS.get(mode, 0)


def animate_appear(item, mode, base_pos, base_scale=1.0, base_op=1.0,
                   parent=None, on_done=None):
    """在 QGraphicsItem 上播放 PPT 式出现动画，返回 QVariantAnimation。

    item 需支持 setPos / setScale / setOpacity（QGraphicsObject 均可）。
    base_pos 是最终停留位置（QPointF）；动画从偏移/透明状态过渡到基准态。
    mode 不在表内或 "none" 时直接摆基准态并立即回调。
    """
    if parent is None:
        parent = item if isinstance(item, QObject) else None
    anim = QVariantAnimation(parent)
    dur = appear_duration(mode)
    if mode not in APPEAR_LABELS or dur <= 0:
        item.setPos(base_pos)
        item.setScale(base_scale)
        item.setOpacity(base_op)
        if on_done:
            on_done()
        return anim

    off_x = 300.0 if mode in ("fly_left", "fly_right") else 0.0
    off_y = 170.0 if mode in ("fly_up", "fly_down") else (200.0 if mode == "bounce" else 0.0)
    if mode == "fly_left":
        off_x = -off_x
    if mode == "fly_down":
        off_y = -off_y

    def reset():
        item.setPos(base_pos)
        item.setScale(base_scale)
        item.setOpacity(base_op)

    def apply(t):
        if mode == "fade":
            item.setPos(base_pos)
            item.setOpacity(base_op * t)
        elif mode in ("fly_left", "fly_right", "fly_up", "fly_down"):
            k = 1.0 - t
            item.setPos(QPointF(base_pos.x() + off_x * k, base_pos.y() + off_y * k))
            item.setOpacity(base_op)
        elif mode == "zoom":
            item.setPos(base_pos)
            item.setScale(base_scale * (0.55 + 0.45 * t))
            item.setOpacity(base_op * t)
        elif mode == "shake":
            dx = math.sin(t * math.pi * 6) * 22.0 * (1.0 - t)
            item.setPos(QPointF(base_pos.x() + dx, base_pos.y()))
            item.setOpacity(base_op)
        elif mode == "bounce":
            k = 1.0 - t
            item.setPos(QPointF(base_pos.x(), base_pos.y() + off_y * k))
            item.setOpacity(base_op)
        else:
            reset()

    anim.setDuration(dur)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    if mode in ("fly_left", "fly_right", "fly_up", "fly_down", "bounce"):
        anim.setEasingCurve(QEasingCurve.Type.InOutCubic
                            if mode != "bounce" else QEasingCurve.Type.OutBounce)
    elif mode == "zoom":
        anim.setEasingCurve(QEasingCurve.Type.OutBack)
    anim.valueChanged.connect(lambda v: apply(float(v)))
    anim.finished.connect(lambda: (reset(), on_done() if on_done else None))
    anim.start(QVariantAnimation.DeletionPolicy.DeleteWhenStopped)
    return anim
