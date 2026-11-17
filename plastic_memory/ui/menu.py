"""Application main menu."""

from plastic_memory import paths
from plastic_memory.constants import (
    ACCENT,
    APP_VERSION,
    EMOTION,
    FONT_MONO,
    FONT_UI,
    PANEL,
    SHELL,
    TEXT_DIM,
    TEXT_MAIN,
    TEXT_SUB,
)
from plastic_memory.qt import (
    QAbstractButton,
    QColor,
    QFont,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLinearGradient,
    QPainter,
    QPen,
    QPointF,
    QRadialGradient,
    QRectF,
    QSize,
    QVBoxLayout,
    QWidget,
    Qt,
)


class MenuButton(QAbstractButton):
    """主菜单入口（提示词 5.1「两主两辅」）：
    两主＝96px 描边口袋大卡（hover 描边换情绪色 + 上沿 2px 虹彩条）；
    两辅＝12px 等宽全大写小字。"""

    def __init__(self, text, tone=None, tag=None, minor=False):
        super().__init__()
        self._tone = tone or ACCENT
        self._tag = tag
        self._minor = minor
        self.setText(text)
        self.setCursor(Qt.PointingHandCursor)
        if minor:
            self.setFixedHeight(26)
        else:
            self.setFixedHeight(96)
            self.setMinimumWidth(330)

    def sizeHint(self):
        return QSize(330 if not self._minor else 72, self.height())

    def paintEvent(self, _):
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        r = QRectF(0.5, 0.5, w - 1, h - 1)
        hovered = self.underMouse()
        if self._minor:
            f = QFont(FONT_MONO)
            f.setPixelSize(12)
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.0)
            qp.setFont(f)
            qp.setPen(QColor(TEXT_MAIN) if hovered else QColor(TEXT_DIM))
            qp.drawText(self.rect(), Qt.AlignVCenter | Qt.AlignHCenter, self.text())
            if self.hasFocus() and not hovered:
                qp.setPen(QPen(QColor(ACCENT), 1, Qt.PenStyle.DotLine))
                qp.setBrush(Qt.NoBrush)
                qp.drawRect(self.rect().adjusted(0, 0, -1, -1))
            qp.end()
            return
        # 主卡：深面 + 1px 描边口袋，hover 描边换情绪色（提示词三·形）
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor(PANEL))
        qp.drawRoundedRect(r, 4, 4)
        edge = QColor(self._tone) if hovered else QColor(255, 255, 255, 42)
        qp.setPen(QPen(edge, 1))
        qp.setBrush(Qt.NoBrush)
        qp.drawRoundedRect(r, 4, 4)
        if hovered:
            # 上沿 2px 虹彩条：八色依序 alpha 0.55，两端淡出（提示词二·虹彩）
            bar = QRectF(3, 0.5, w - 6, 2)
            grad = QLinearGradient(bar.topLeft(), bar.topRight())
            for pos, col, a in ((0.0, "#FFB86B", 0), (0.14, "#FFB86B", 140),
                                (0.34, "#5C8DFF", 140), (0.52, "#B08CFF", 140),
                                (0.70, "#FF7AC6", 140), (0.86, "#4FD1C5", 140),
                                (1.0, "#4FD1C5", 0)):
                c = QColor(col); c.setAlpha(a)
                grad.setColorAt(pos, c)
            qp.setPen(Qt.NoPen); qp.setBrush(grad)
            qp.drawRect(bar)
        # 卡内：mono 小标签（全大写 +0.08em）+ 主文字
        f = QFont(FONT_MONO)
        f.setPixelSize(11)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.9)
        qp.setFont(f)
        qp.setPen(QColor(self._tone) if hovered else QColor(TEXT_DIM))
        qp.drawText(QRectF(28, 24, w - 56, 14), Qt.AlignLeft, self._tag or "")
        f2 = QFont(FONT_UI)
        f2.setPixelSize(22)
        f2.setWeight(QFont.Weight.Light)
        f2.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 104)
        qp.setFont(f2)
        qp.setPen(QColor(TEXT_MAIN))
        qp.drawText(QRectF(28, 42, w - 56, 34), Qt.AlignLeft | Qt.AlignVCenter, self.text())
        if self.hasFocus() and not hovered:
            qp.setPen(QPen(QColor(ACCENT), 1, Qt.PenStyle.DotLine))
            qp.setBrush(Qt.NoBrush)
            qp.drawRoundedRect(QRectF(2.5, 2.5, w - 5, h - 5), 4, 4)
        qp.end()


class MainMenu(QWidget):
    """首页：黑天鹅绒 · 两主两辅 · 底部 32px 状态栏（MEMORY STUDIO）。"""

    def __init__(self, shell):
        super().__init__()
        self.shell = shell
        self.setMinimumSize(940, 600)
        self._build()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        mid = QHBoxLayout()
        mid.setContentsMargins(72, 96, 72, 24)   # logo 上方留白 96px（提示词 5.1）

        # -- 左：竖排标题（Light 字重 · 字距 +0.02em）--------------------------
        title_box = QHBoxLayout()
        chars = QVBoxLayout()
        chars.setSpacing(6)
        f_t = QFont(FONT_UI)
        f_t.setPixelSize(44)
        f_t.setWeight(QFont.Weight.Light)
        f_t.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 102)
        for ch in "可塑性记忆":
            lab = QLabel(ch)
            lab.setFont(f_t)
            lab.setStyleSheet(f"color:{TEXT_MAIN}; background:transparent;")
            chars.addWidget(lab)
        side = QFrame()
        side.setFixedWidth(1)
        side.setStyleSheet(
            "background:qlineargradient(y1:0,y2:1,stop:0 rgba(92,141,255,0.55),"
            "stop:1 rgba(92,141,255,0)); border:none;")
        title_box.addLayout(chars)
        title_box.addSpacing(24)
        title_box.addWidget(side)
        title_box.addStretch(1)

        sub_box = QVBoxLayout()
        sub_box.setSpacing(7)
        f_e = QFont(FONT_MONO)
        f_e.setPixelSize(11)
        f_e.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.9)
        eng = QLabel("PLASTIC MEMORIES")
        eng.setFont(f_e)
        eng.setStyleSheet(f"color:{TEXT_DIM}; background:transparent;")
        f_tag = QFont(FONT_UI)
        f_tag.setPixelSize(13)
        tag = QLabel("以手塑形，以心铭记。")
        tag.setFont(f_tag)
        tag.setStyleSheet(f"color:{TEXT_SUB}; background:transparent;")
        sub_box.addSpacing(2)
        sub_box.addWidget(eng)
        sub_box.addWidget(tag)

        left = QVBoxLayout()
        left.addStretch(2)          # 大屏下标题垂直居中，与右列重心对齐
        left.addLayout(title_box)
        left.addSpacing(18)
        left.addLayout(sub_box)
        left.addStretch(3)

        # -- 右：两主卡 + 底部一行两辅 ----------------------------------------
        right = QVBoxLayout()
        right.setSpacing(16)
        b_lib = MenuButton("纷乱回忆", tone=EMOTION["爱"], tag="PLAY · LIBRARY")
        b_make = MenuButton("创造回忆", tone=EMOTION["喜"], tag="CREATE · STUDIO")
        b_make.setFocus()
        b_lib.clicked.connect(self.shell.open_library)
        b_make.clicked.connect(self.shell.open_make)      # 先选历史项目或新建
        right.addStretch(2)          # 大屏下卡片列同步居中，避免左右重心分离
        right.addWidget(b_lib)
        right.addWidget(b_make)
        right.addSpacing(10)

        aux = QHBoxLayout()
        aux.setSpacing(28)
        b_set = MenuButton("设置", minor=True)
        b_quit = MenuButton("退出", minor=True)
        b_set.clicked.connect(self.shell.open_settings)
        b_quit.clicked.connect(self.shell.close)
        aux.addWidget(b_set)
        aux.addWidget(b_quit)
        aux.addStretch(1)
        right.addLayout(aux)
        right.addStretch(3)

        mid.addLayout(left, 5)
        mid.addStretch(2)
        mid.addLayout(right, 4)
        root.addLayout(mid, 1)

        # -- 底部 32px 状态栏：左 MEMORY STUDIO，右实时信息 --------------------
        bar = QFrame()
        bar.setFixedHeight(32)
        bar.setStyleSheet(f"QFrame {{ background:{PANEL}; border-top:1px solid rgba(255,255,255,0.12); }}")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(20, 0, 20, 0)
        f_s = QFont(FONT_MONO)
        f_s.setPixelSize(11)
        f_s.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.9)
        lab_l = QLabel(f"MEMORY STUDIO / V{APP_VERSION}")
        lab_r = QLabel(self._stat_text())
        for lab in (lab_l, lab_r):
            lab.setFont(f_s)
            lab.setStyleSheet(f"color:{TEXT_DIM}; background:transparent; border:none;")
        bl.addWidget(lab_l)
        bl.addStretch(1)
        bl.addWidget(lab_r)
        root.addWidget(bar)

    def _stat_text(self):
        """状态栏实时信息：项目数 · 当前节点数 · 上次打开（mono 全大写）。"""
        projs = 0
        try:
            projs = len([p for p in (paths.data_root() / "projects").iterdir() if p.is_dir()])
        except Exception:
            pass
        last = str(self.shell.settings.get("last_open", "—")) if self.shell else "—"
        return f"PROJECTS {projs} · NODES — · LAST {last}"

    def paintEvent(self, _):
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        qp.fillRect(self.rect(), QColor(SHELL))
        # 极淡多点径向微光：位置错开、alpha 0.035–0.09，制造"黑里有颜色"（提示词二）
        for (gx, gy, gr, emo, a) in ((0.14, 0.16, 0.50, "哀", 24), (0.84, 0.10, 0.36, "惧", 16),
                                     (0.72, 0.78, 0.42, "静", 14), (0.22, 0.88, 0.34, "爱", 12),
                                     (0.52, 0.46, 0.62, "惘", 9)):
            grad = QRadialGradient(QPointF(w * gx, h * gy), w * gr)
            c = QColor(EMOTION[emo]); c.setAlpha(a)
            grad.setColorAt(0, c)
            grad.setColorAt(1, QColor(0, 0, 0, 0))
            qp.fillRect(self.rect(), grad)
        qp.end()
