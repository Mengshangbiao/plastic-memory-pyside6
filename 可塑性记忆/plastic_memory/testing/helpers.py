"""Synthetic demo assets and helpers used only by verification tools."""

from pathlib import Path
import random

from plastic_memory.constants import FONT_UI, NARRATOR
from plastic_memory.core.graph import GraphModel
from plastic_memory.core.stage import _stage_button, _stage_image
from plastic_memory.qt import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPointF,
    QRectF,
    QTimer,
    Qt,
)


def _petal_path(w, h):
    p = QPainterPath()
    p.moveTo(0, -h / 2)
    p.quadTo(w * 0.46, -h * 0.24, 0, h / 2)
    p.quadTo(-w * 0.46, -h * 0.24, 0, -h / 2)
    return p


def _wait(app, ms):
    from PySide6.QtCore import QEventLoop
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def _save_pixmap(path: Path, w, h, draw):
    pm = QPixmap(w, h)
    pm.fill(Qt.GlobalColor.transparent)
    qp = QPainter(pm)
    qp.setRenderHint(QPainter.RenderHint.Antialiasing)
    draw(qp, w, h)
    qp.end()
    path.parent.mkdir(parents=True, exist_ok=True)
    pm.save(str(path))


def _draw_night(qp, w, h):
    grad = QLinearGradient(0, 0, 0, h)
    grad.setColorAt(0, QColor("#191932"))
    grad.setColorAt(1, QColor("#3a2a4a"))
    qp.fillRect(QRectF(0, 0, w, h), grad)
    qp.setPen(Qt.PenStyle.NoPen)
    qp.setBrush(QColor("#f4e8c8"))
    qp.drawEllipse(QRectF(w - 280, 90, 140, 140))
    rng = random.Random(3)
    qp.setBrush(QColor("#0e0e1e"))
    x = -20
    while x < w:
        bw = rng.randint(90, 230)
        bh = rng.randint(200, 430)
        qp.drawRect(QRectF(x, h - 150 - bh, bw, bh))
        qp.setBrush(QColor(255, 217, 122, 170))
        for _ in range(rng.randint(3, 7)):
            qp.drawRect(QRectF(x + rng.randint(12, max(13, bw - 40)),
                               h - 150 - bh + rng.randint(20, max(21, bh - 60)), 16, 20))
        qp.setBrush(QColor("#0e0e1e"))
        x += bw + rng.randint(12, 60)
    qp.setBrush(QColor("#241a2e"))
    qp.drawRect(QRectF(0, h - 150, w, 150))
    qp.setPen(QPen(QColor("#4a3a55"), 2))
    for i in range(9):
        qp.drawLine(0, h - 150 + i * 18, w, h - 150 + i * 18)


def _draw_char(qp, w, h, body, hair, mood, name):
    qp.setPen(Qt.PenStyle.NoPen)
    qp.setBrush(QColor(hair))
    qp.drawRoundedRect(QRectF(w * 0.16, h * 0.02, w * 0.68, h * 0.42), 70, 70)
    qp.setBrush(QColor("#ffe9d8"))
    qp.drawEllipse(QRectF(w * 0.28, h * 0.07, w * 0.44, w * 0.44))
    qp.setBrush(QColor(body))
    qp.drawRoundedRect(QRectF(w * 0.10, h * 0.44, w * 0.80, h * 0.56), 46, 46)
    qp.setPen(QPen(QColor("#4a2f35"), 8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    cx1, cx2, cy = w * 0.40, w * 0.60, h * 0.07 + w * 0.44 * 0.52
    if mood == "smile":
        qp.drawArc(QRectF(cx1 - 22, cy - 10, 44, 30), 20 * 16, 140 * 16)
        qp.drawArc(QRectF(cx2 - 22, cy - 10, 44, 30), 20 * 16, 140 * 16)
    else:
        qp.drawEllipse(QPointF(cx1, cy), 10, 13)
        qp.drawEllipse(QPointF(cx2, cy), 10, 13)
    f = QFont(FONT_UI)
    f.setPixelSize(30)
    f.setBold(True)
    qp.setFont(f)
    qp.setPen(QColor("#ffffff"))
    qp.drawText(QRectF(0, h - 54, w, 44), Qt.AlignmentFlag.AlignHCenter, name)


def _draw_title(qp, w, h):
    f = QFont(FONT_UI)
    f.setPixelSize(150)
    f.setBold(True)
    qp.setFont(f)
    qp.setPen(QColor("#FFFDFA"))
    qp.drawText(QRectF(0, h * 0.24, w, 200), Qt.AlignmentFlag.AlignHCenter, "可塑性记忆")
    f2 = QFont(FONT_UI)
    f2.setPixelSize(44)
    qp.setFont(f2)
    qp.setPen(QColor("#F6C6D3"))   # 内容美术：示例游戏标题图的薄樱字色，不随主题
    qp.drawText(QRectF(0, h * 0.58, w, 70), Qt.AlignmentFlag.AlignHCenter,
                "— 回 忆 的 抽 屉 —")
    qp.setPen(Qt.PenStyle.NoPen)
    for (dx, dy, sz, al) in ((-620, -260, 46, 120), (-540, -180, 30, 90),
                             (600, -300, 54, 110), (520, -140, 34, 95),
                             (-80, -360, 26, 80), (300, -60, 22, 70)):
        qp.save()
        qp.translate(w / 2 + dx, h / 2 + dy)
        c = QColor("#E8899E")   # 内容美术：示例游戏标题图花瓣保持樱色，不随主题
        c.setAlpha(al)
        qp.setBrush(c)
        qp.drawPath(_petal_path(sz, sz * 1.5))
        qp.restore()


def _make_demo_assets(project_root: Path):
    bg = project_root / "assets" / "bg"
    ch = project_root / "assets" / "char"
    _save_pixmap(bg / "夜街.png", 1600, 900, _draw_night)
    _save_pixmap(bg / "标题.png", 1600, 900, _draw_title)
    _save_pixmap(ch / "小樱.png", 420, 740,
                 lambda qp, w, h: _draw_char(qp, w, h, "#E8899E", "#5C3A4E", "calm", "小樱"))
    _save_pixmap(ch / "小樱_笑.png", 420, 740,
                 lambda qp, w, h: _draw_char(qp, w, h, "#F2A9BB", "#5C3A4E", "smile", "小樱"))
    _save_pixmap(ch / "绫音.png", 420, 740,
                 lambda qp, w, h: _draw_char(qp, w, h, "#8E6A9E", "#2E2838", "calm", "绫音"))


def _build_demo_model():
    """完整示例工程：开幕开始界面 → 事件(演出/差分) → 选项(条件) → 乱数 → 双结局。"""
    m = GraphModel()
    m.add_character("小樱")
    m.add_character("绫音")
    # 示例游戏对齐黑天鹅绒观感：夜色对话框（0.72 近黑+纯白台词）+ 夜色选项
    m.skin = {"dialog": "night", "choice": "night"}
    m.add_node("开幕", 0, 0, node_id="start", label="开幕")
    m.nodes["start"]["open_stage"] = {"images": [
        dict(_stage_image("bg", "夜街.png", 800, 450, 1600, 900, 1.0, "bg")),
        dict(_stage_image("bg", "标题.png", 800, 450, 1600, 900, 1.0, "bg"),
             motions=[{"kind": "变化", "dur": 1800, "sfx": "", "loop": True,
                       "to": {"x": 800, "y": 430, "w": 1600, "h": 900}}]),
        dict(_stage_button("开始游戏", "start", 800, 648),
             motions=[{"kind": "变化", "dur": 1200, "sfx": "", "loop": True,
                       "to": {"x": 800, "y": 634, "w": 320, "h": 84}}]),
        dict(_stage_button("读取存档", "load", 800, 752)),
    ]}
    e1 = m.add_node("事件", 360, 0)
    m.nodes[e1]["event_props"] = {"bg": "夜街.png", "blur": False, "click": "", "bgm": ""}
    m.nodes[e1]["segments"] = [
        {"char": NARRATOR, "text": "放学后的商店街，路灯次第亮起。",
         "bgm": "continue", "text_speed": None, "font_size": None, "voice": "",
         "stage": {"images": [
             dict(_stage_image("char", "小樱.png", 460, 500, 360, 634, 1.0, "char"),
                  motions=[{"kind": "变化", "dur": 900, "sfx": "",
                            "to": {"x": 560, "y": 500, "w": 360, "h": 634, "rot": 0}}]),
         ]}},
        {"char": "小樱", "text": "「喂——你也还没回家吗？」",
         "bgm": "continue", "voice": "", "stage": {"images": [
             dict(_stage_image("char", "小樱.png", 560, 500, 360, 634, 1.0, "char"),
                  motions=[{"kind": "差分", "dur": 600, "sfx": "",
                            "replace": "小樱_笑.png", "cat": "char"}])]}},
    ]
    o1 = m.add_node("选项", 700, -140)
    o2 = m.add_node("选项", 700, 60)
    m.nodes[o1]["choice_text"] = "要跟上去吗？"
    m.nodes[o1]["btn_text"] = "悄悄跟上去"
    m.nodes[o2]["btn_text"] = "向她道别"
    m.nodes[o2]["require"] = []
    e2 = m.add_node("事件", 1060, -140)
    m.nodes[e2]["segments"] = [
        {"char": "小樱", "text": "「那……一起走吧，反正顺路。」", "bgm": "continue",
         "stage": {"images": [
             dict(_stage_image("char", "小樱_笑.png", 800, 500, 360, 634, 1.0, "char"))]}}]
    d1 = m.add_node("结局", 1420, -140)
    m.nodes[d1]["segments"] = [
        {"char": NARRATOR, "text": "两个人的影子，被路灯拉得很长、很长。", "bgm": "continue",
         "stage": {"images": [
             dict(_stage_image("char", "小樱_笑.png", 800, 500, 360, 634, 1.0, "char"),
                  motions=[{"kind": "隐藏", "dur": 900, "sfx": "", "to_op": 0.0}])]}}]
    r1 = m.add_node("乱数选择", 700, 300)
    e3 = m.add_node("事件", 1060, 420)
    m.nodes[e3]["segments"] = [
        {"char": NARRATOR, "text": "转身时，绫音正站在街角看着你们。", "bgm": "continue",
         "stage": {"images": [
             dict(_stage_image("char", "绫音.png", 640, 500, 360, 634, 1.0, "char"))]}}]
    d2 = m.add_node("结局", 1420, 420)
    m.nodes[d2]["segments"] = [
        {"char": NARRATOR, "text": "夜风很凉，今晚的回忆却很暖。", "bgm": "continue"}]
    for a, b in (("start", e1), (e1, o1), (e1, o2), (o1, e2), (o2, r1),
                 (e2, d1), (r1, e2), (r1, e3), (e3, d2)):
        m.connect(a, b)
    return m
