"""舞台文字的排版与绘制：编辑器与游玩端共用同一套画法。

文字不是图片素材：舞台里新增 is_text 元素，用内置真字体（得意黑）转成
矢量路径再填充。描边、渐变、阴影都只是绘制参数，所以改字、改字号、
做运动都清晰不失真，也不会出现“AI 生成字形”那种笔画崩坏。

坐标约定与图片一致：x/y 是文字框中心，w/h 是文字框尺寸，rot 绕中心旋转。
文字按等比缩放装进框内并居中——非等比拉框只会改变字号观感，不会把字压扁。
"""

import math

from plastic_memory.constants import TEXT_MAIN
from plastic_memory.core.stage import TEXT_DEFAULTS, _stage_text, is_stage_text
from plastic_memory.fonts import ensure_title_font
from plastic_memory.qt import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QLinearGradient,
    QPainterPath,
    QPainterPathStroker,
    QRectF,
    Qt,
)

TEXT_LINE_GAP = 1.16          # 行距倍数（相对字号）
TEXT_MIN_BOX = 24.0           # 文字框最小尺寸，与图片缩放保底一致


def text_font(size):
    """按像素字号取标题字体（保证字体已注册）。"""
    family = ensure_title_font()
    font = QFont(family)
    font.setPixelSize(max(4, int(round(float(size) or TEXT_DEFAULTS["size"]))))
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return font


def text_path(text, size):
    """把多行文字转成以原点为中心的矢量路径（y 轴向下，与舞台坐标一致）。"""
    font = text_font(size)
    fm = QFontMetricsF(font)
    lines = (str(text) if text is not None else "").replace("\r", "").split("\n")
    if not lines:
        lines = [""]
    line_h = max(1.0, fm.lineSpacing() * TEXT_LINE_GAP)
    path = QPainterPath()
    top = -line_h * len(lines) / 2.0
    for i, line in enumerate(lines):
        baseline = top + i * line_h + (line_h + fm.ascent() - fm.descent()) / 2.0
        path.addText(0.0, baseline, font, line)
    bounds = path.boundingRect()
    if not bounds.isEmpty():
        path.translate(-bounds.center().x(), -bounds.center().y())
    return path


def _effects(img):
    """读出一组绘制参数（缺字段的旧数据也能正常画）。"""
    def num(key, default):
        try:
            return float(img.get(key, default))
        except (TypeError, ValueError):
            return float(default)

    def color(key, default):
        value = img.get(key, default)
        return value if isinstance(value, str) and value else default

    stroke_w = max(0.0, num("stroke_w", TEXT_DEFAULTS["stroke_w"]))
    shadow_on = bool(img.get("shadow_on", TEXT_DEFAULTS["shadow_on"]))
    dx = num("shadow_dx", TEXT_DEFAULTS["shadow_dx"]) if shadow_on else 0.0
    dy = num("shadow_dy", TEXT_DEFAULTS["shadow_dy"]) if shadow_on else 0.0
    alpha = max(0.0, min(1.0, num("shadow_alpha", TEXT_DEFAULTS["shadow_alpha"])))
    pad = stroke_w
    if shadow_on:
        pad = max(pad, max(abs(dx), abs(dy)) + max(1.5, stroke_w * 0.5))
    return {
        "stroke_w": stroke_w,
        "stroke_color": color("stroke_color", TEXT_DEFAULTS["stroke_color"]),
        "grad_on": bool(img.get("grad_on", TEXT_DEFAULTS["grad_on"])),
        "grad_from": color("grad_from", TEXT_DEFAULTS["grad_from"]),
        "grad_to": color("grad_to", TEXT_DEFAULTS["grad_to"]),
        "color": color("color", TEXT_DEFAULTS["color"]),
        "shadow_on": shadow_on,
        "dx": dx, "dy": dy, "alpha": alpha,
        "shadow_color": color("shadow_color", TEXT_DEFAULTS["shadow_color"]),
        "pad": pad,
    }


def ink_bounds(img):
    """文字路径的外接矩形（以文字框中心为原点，未含效果外扩）。"""
    size = img.get("size") or TEXT_DEFAULTS["size"]
    return text_path(img.get("text", ""), size).boundingRect()


def text_box_size(img):
    """文字元素该占的文字框尺寸：字形外接框 + 描边/阴影外扩。"""
    bounds = ink_bounds(img)
    pad = _effects(img)["pad"]
    w = max(TEXT_MIN_BOX, bounds.width() + pad * 2.0)
    h = max(TEXT_MIN_BOX, bounds.height() + pad * 2.0)
    return float(w), float(h)


def fit_text_box(img):
    """按当前文字与字号重算 w/h，并保持中心不动（编辑后调用）。"""
    w, h = text_box_size(img)
    img["w"], img["h"] = w, h
    return w, h


def make_text_image(text, x, y, size=None):
    """新建一个舞台文字元素（尺寸按文字实测算好）。"""
    img = _stage_text(text, x, y, size if size else TEXT_DEFAULTS["size"])
    fit_text_box(img)
    return img


def draw_stage_text(qp, rect, img):
    """在 rect 内等比绘制这段文字（调用方负责旋转与透明度）。"""
    if not is_stage_text(img):
        return
    size = img.get("size") or TEXT_DEFAULTS["size"]
    path = text_path(img.get("text", ""), size)
    bounds = path.boundingRect()
    if bounds.width() <= 0.01 or bounds.height() <= 0.01:
        return
    fx = _effects(img)
    # 等比装框：min 保证非等比框不会把字压扁，多出的空间留白居中
    scale = min(rect.width() / bounds.width(), rect.height() / bounds.height())
    if scale <= 0.001:
        return
    qp.save()
    qp.setRenderHint(qp.RenderHint.Antialiasing, True)
    qp.setRenderHint(qp.RenderHint.TextAntialiasing, True)
    qp.translate(rect.center())
    qp.scale(scale, scale)

    # 屏幕像素 → 路径空间的换算：效果宽度希望“看起来固定”，不随框缩放变形
    inv = 1.0 / scale
    stroke_w = fx["stroke_w"] * inv

    if fx["shadow_on"] and (fx["dx"] or fx["dy"]):
        spread = max(1.2, (fx["stroke_w"] or 2.0) * 0.5) * inv
        base = QPainterPath(path)
        base.translate(fx["dx"] * inv, fx["dy"] * inv)
        shadow_color = QColor(fx["shadow_color"])
        # 轻量柔化：中心实、四向淡，比纯硬阴影更像印刷/贴纸效果
        for k, (ox, oy) in enumerate(((0.0, 0.0), (spread, 0.0), (-spread, 0.0),
                                      (0.0, spread), (0.0, -spread))):
            sample = QPainterPath(base)
            sample.translate(ox, oy)
            c = QColor(shadow_color)
            c.setAlphaF(min(1.0, fx["alpha"] * (0.70 if k == 0 else 0.16)))
            qp.fillPath(sample, QBrush(c))

    if stroke_w > 0.01:
        stroker = QPainterPathStroker()
        stroker.setWidth(stroke_w * 2.0)     # 宽度是双侧外扩，按“外扩量”理解
        stroker.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
        outline = stroker.createStroke(path)
        stroke_color = QColor(fx["stroke_color"])
        qp.fillPath(outline, QBrush(stroke_color))

    if fx["grad_on"]:
        gradient = QLinearGradient(bounds.left(), bounds.top(),
                                   bounds.left(), bounds.bottom())
        gradient.setColorAt(0.0, QColor(fx["grad_from"]))
        gradient.setColorAt(1.0, QColor(fx["grad_to"]))
        qp.fillPath(path, QBrush(gradient))
    else:
        qp.fillPath(path, QBrush(QColor(fx["color"])))
    qp.restore()
