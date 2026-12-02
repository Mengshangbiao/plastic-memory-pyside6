"""差分集工作区：确认基准立绘 → 勾选表情 → 批量图生图。

流程刻意做成两级，因为一致性只可能来自一张被人确认过的基准图：

1. 画师先出一张站立、中性表情的基准立绘，用户挑中并确认；
2. 这里以那张图为参考图，逐个表情生成差分，提示词只描述脸和手。

入库名沿用 ``角色_表情.png``，因此完成后素材目录、导演的 ``expr:<表情>``
和舞台的差分替换都能直接认出来，不需要额外接线。
"""

from pathlib import Path

from plastic_memory.ai.config import PAINTER_PRESETS
from plastic_memory.ai.diff import (
    DEFAULT_EXPRESSIONS,
    MAX_DIFFS,
    plan_diffs,
    refine_prompt,
)
from plastic_memory.ai.workers import DiffSetWorker
from plastic_memory.constants import ACCENT, FONT_UI, TEXT_MAIN
from plastic_memory.services.matting import MattingWorker, matting_available, reset_probe
from plastic_memory.services.deps import rembg_installed
from plastic_memory.ui.deps_dialog import run_installer
from plastic_memory.qt import (
    QCheckBox,
    QColor,
    QDialog,
    QHBoxLayout,
    QImageReader,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPainter,
    QPixmap,
    QProgressBar,
    QPushButton,
    QRect,
    QSize,
    Qt,
    QTextEdit,
    QThread,
    QVBoxLayout,
    QWidget,
    Signal,
    Slot,
)

READY, RUNNING, DONE, FAILED = "待生成", "生成中", "已入库", "失败"


def _thumb(path, side):
    """只解码到缩略图尺寸，几百张差分预览也不会把大图整张塞进内存。"""
    if path is None:
        return QPixmap()
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and max(size.width(), size.height()) > side:
        reader.setScaledSize(size.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    return QPixmap() if image.isNull() else QPixmap.fromImage(image)


def _placeholder(tone="#161A21"):
    """没图时的占位格：IconMode 里空图标会让格子缩成一条竖排文字。"""
    pix = QPixmap(150, 200)
    pix.fill(QColor(tone))
    return pix


def _icon(path):
    """成图缩略图：等比缩进 150×200，透明立绘不会被拉变形。"""
    pix = _thumb(path, 300)
    if pix.isNull():
        return _placeholder()
    return pix.scaled(150, 200, Qt.AspectRatioMode.KeepAspectRatio,
                      Qt.TransformationMode.SmoothTransformation)


class _BasePreview(QWidget):
    """基准图预览：自己画。

    QLabel 的 sizeHint 跟着 pixmap 走，塞一张大图进去会反过来撑大布局、
    再触发更大的缩放——自己画就没有这个尺寸回灌。
    """

    def __init__(self):
        super().__init__()
        self._pix = QPixmap()
        self._text = "（无基准图）"
        self.setMinimumSize(220, 240)

    def set_source(self, pix):
        self._pix = pix
        self._text = "" if not pix.isNull() else "（基准图无法预览）"
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = self.rect().adjusted(0, 0, -1, -1)
        painter.fillRect(rect, QColor("#10141B"))
        if not self._pix.isNull():
            size = self._pix.size().scaled(
                rect.size(), Qt.AspectRatioMode.KeepAspectRatio)
            target = QRect(0, 0, size.width(), size.height())
            target.moveCenter(rect.center())
            painter.drawPixmap(target, self._pix)
        elif self._text:
            painter.setPen(QColor("#5C636B"))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._text)
        painter.setPen(QColor("#262B33"))
        painter.drawRect(rect)


class DiffSetPage(QWidget):
    """差分集页面：一张基准图，一组表情，逐张失败可单独重来。"""

    generated = Signal(list)                 # 本次成功入库的文件名
    request_painter = Signal(str)            # 这张送去画师继续改（文件名）

    def __init__(self, parent, editor, character, base_path, category="char_full",
                 style="日系赛璐璐", expressions=(), extra_exprs=(), on_back=None):
        super().__init__(parent)
        self.editor = editor
        self._on_back = on_back
        self.settings = getattr(getattr(editor, "shell", None), "settings", {}) or {}
        self.assets = getattr(editor, "assets", None)
        self.character = str(character or "").strip() or "角色"
        self.base_path = Path(base_path) if base_path else None
        self.category = category if category in PAINTER_PRESETS else "char_full"
        self.style = str(style or "")          # 空 = 沿用原图风格
        self.bust = self.category == "char_bust"
        self._thread = None
        self._worker = None
        self._matte_thread = None
        self._matte_worker = None
        self._rematte_target = (None, "")
        self._done = {}                       # 表情 -> 已入库文件名
        self._delivered = {}                  # 本轮新增的（用来决定要不要通报）
        self._extra = {}                      # 表情 -> 这一张的补充描述

        preset = PAINTER_PRESETS[self.category]
        self._size = preset["size"]
        self._transparent = bool(preset["transparent"])

        self.setMinimumSize(920, 660)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(48, 32, 48, 24)
        lay.setSpacing(12)

        # 顶部返回按钮
        top_bar = QHBoxLayout()
        b_back = QPushButton("← 返回")
        b_back.setObjectName("btnGhost")
        b_back.clicked.connect(self._go_back)
        top_bar.addWidget(b_back)
        top_bar.addStretch(1)
        lay.addLayout(top_bar)

        head = QHBoxLayout()
        title = QLabel(f"差分集 · {self.character}")
        title.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:18px; font-weight:700; color:{TEXT_MAIN};")
        self._head_note = QLabel("")
        self._head_note.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#5C636B;")
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self._head_note)
        lay.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(16)

        # -- 左：基准图 + 表情清单 -------------------------------------------
        left = QWidget()
        left.setFixedWidth(310)
        lcol = QVBoxLayout(left)
        lcol.setContentsMargins(0, 0, 0, 0)
        lcol.setSpacing(8)
        cap = QLabel("基准立绘（参考图）")
        cap.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4;")
        lcol.addWidget(cap)
        self._base_view = _BasePreview()
        lcol.addWidget(self._base_view, 1)
        self._base_name = QLabel("")
        self._base_name.setWordWrap(True)
        self._base_name.setTextFormat(Qt.TextFormat.PlainText)
        self._base_name.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#5C636B;")
        lcol.addWidget(self._base_name)

        self._matte_box = QCheckBox("生成后自动抠成透明 PNG")
        self._matte_box.setChecked(self._transparent)
        self._matte_box.setEnabled(self._transparent)
        lcol.addWidget(self._matte_box)
        self._matte_warn = QLabel("")
        self._matte_warn.setWordWrap(True)
        self._matte_warn.setTextFormat(Qt.TextFormat.PlainText)
        self._matte_warn.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:11px; color:#D98A6A;")
        self._matte_warn.setVisible(False)
        lcol.addWidget(self._matte_warn)
        self._b_deps = QPushButton("一键安装抠图引擎")
        self._b_deps.setVisible(False)
        self._b_deps.clicked.connect(self._install_deps)
        lcol.addWidget(self._b_deps)

        pick = QHBoxLayout()
        self._expr_input = QLineEdit()
        self._expr_input.setPlaceholderText("再加一个表情名，例如 破防")
        self._b_add = QPushButton("加入")
        self._b_add.clicked.connect(self._add_expression)
        self._expr_input.returnPressed.connect(self._add_expression)
        pick.addWidget(self._expr_input, 1)
        pick.addWidget(self._b_add)
        lcol.addLayout(pick)

        expr_cap = QLabel(f"表情（勾选的才生成，最多 {MAX_DIFFS} 个）")
        expr_cap.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4;")
        lcol.addWidget(expr_cap)
        self._exprs = QListWidget()
        self._exprs.setMinimumHeight(96)
        self._exprs.setMaximumHeight(180)
        lcol.addWidget(self._exprs)
        self._b_del = QPushButton("移除所选表情")
        self._b_del.setObjectName("btnGhost")
        self._b_del.clicked.connect(self._remove_expression)
        lcol.addWidget(self._b_del)
        body.addWidget(left)

        # -- 右：结果网格 ----------------------------------------------------
        right = QVBoxLayout()
        right.setSpacing(8)
        res_cap = QLabel("结果（双击看大图；同名重跑会覆盖）")
        res_cap.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4;")
        right.addWidget(res_cap)
        self._grid = QListWidget()
        self._grid.setViewMode(QListWidget.ViewMode.IconMode)
        self._grid.setIconSize(QSize(150, 200))
        self._grid.setResizeMode(QListWidget.ResizeMode.Adjust)
        self._grid.setMovement(QListWidget.Movement.Static)
        self._grid.setWordWrap(True)
        self._grid.itemDoubleClicked.connect(self._preview)
        self._grid.currentItemChanged.connect(self._load_extra)
        right.addWidget(self._grid, 1)

        extra_cap = QLabel("这一张的补充描述（选中结果格后写，只作用于这一张）")
        extra_cap.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4;")
        right.addWidget(extra_cap)
        self._extra_edit = QTextEdit()
        self._extra_edit.setPlaceholderText(
            "例如：手里攥着那张工牌、视线看向左下、头发被风吹起一点")
        self._extra_edit.setFixedHeight(58)
        self._extra_edit.textChanged.connect(self._store_extra)
        right.addWidget(self._extra_edit)
        extra_row = QHBoxLayout()
        self._b_retry_one = QPushButton("按这段描述重绘这一张")
        self._b_retry_one.clicked.connect(self._retry_one)
        self._b_refine = QPushButton("以这张为底继续修")
        self._b_refine.setToolTip(
            "把已生成的这张图本身当参考图，只按上面的描述继续改；\n"
            "改好会覆盖同名文件，舞台和导演按文件名引用，所以是就地更新。")
        self._b_refine.clicked.connect(self._refine_one)
        self._b_rematte = QPushButton("重新抠图")
        self._b_rematte.setObjectName("btnGhost")
        self._b_rematte.setToolTip("已经入库的这张图再抠一次（不重新生成，不花钱）")
        self._b_rematte.clicked.connect(self._rematte)
        self._b_painter = QPushButton("送到画师继续改")
        self._b_painter.setObjectName("btnGhost")
        self._b_painter.setToolTip(
            "关掉差分集，把这张放进画师当底图，用画师的完整参数（张数/seed/参考图）继续折腾")
        self._b_painter.clicked.connect(self._ask_painter)
        for button in (self._b_retry_one, self._b_refine, self._b_rematte, self._b_painter):
            extra_row.addWidget(button)
        extra_row.addStretch(1)
        right.addLayout(extra_row)
        self._extra_note = QLabel("")
        self._extra_note.setWordWrap(True)
        self._extra_note.setTextFormat(Qt.TextFormat.PlainText)
        self._extra_note.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:11px; color:#5C636B;")
        right.addWidget(self._extra_note)
        body.addLayout(right, 1)
        lay.addLayout(body, 1)

        self._progress = QProgressBar()
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.setTextVisible(False)
        self._progress.setFixedHeight(6)
        lay.addWidget(self._progress)
        self._status = QLabel("")
        self._status.setWordWrap(True)
        self._status.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:12px; color:{ACCENT};")
        lay.addWidget(self._status)

        ops = QHBoxLayout()
        self._b_run = QPushButton("生成所选差分")
        self._b_run.setObjectName("btnPrimary")
        self._b_run.clicked.connect(self._start)
        self._b_stop = QPushButton("停止")
        self._b_stop.setObjectName("btnGhost")
        self._b_stop.clicked.connect(self._stop)
        self._b_retry = QPushButton("只重试失败的")
        self._b_retry.clicked.connect(self._retry_failed)
        self._b_check = QPushButton("全选")
        self._b_check.setObjectName("btnGhost")
        self._b_check.clicked.connect(lambda: self._set_all_checked(True))
        self._b_uncheck = QPushButton("全不选")
        self._b_uncheck.setObjectName("btnGhost")
        self._b_uncheck.clicked.connect(lambda: self._set_all_checked(False))
        for button in (self._b_run, self._b_stop, self._b_retry):
            ops.addWidget(button)
        ops.addStretch(1)
        for button in (self._b_check, self._b_uncheck):
            ops.addWidget(button)
        lay.addLayout(ops)

        self._load_base()
        self._fill_expressions(list(expressions) or list(DEFAULT_EXPRESSIONS),
                               list(extra_exprs))
        self._load_existing()
        self._update_controls()

    # -- 初始化 --------------------------------------------------------------
    def _load_base(self):
        if self.base_path is None or not self.base_path.is_file():
            self._base_name.setText("缺少基准立绘，无法生成差分。请回画师确认一张基准图。")
            self._warn_if_matte_unavailable()
            return
        self._base_view.set_source(_thumb(self.base_path, 640))
        self._base_name.setText(f"{self.base_path.name}\n{self._size} · "
                                f"{'自动抠图' if self._transparent else '保留原背景'}")
        self._head_note.setText(f"{self._size} · 图生图 · 参考图已锁定")
        self._warn_if_matte_unavailable()

    def _warn_if_matte_unavailable(self):
        """抠图引擎缺失时先说清楚，别等生成完才发现全是白底。"""
        missing = not rembg_installed()
        self._b_deps.setVisible(missing)
        if not self._transparent:
            self._matte_warn.setVisible(False)
            return
        ok, reason = matting_available()
        if not reason:
            self._matte_warn.setVisible(False)
            return
        self._matte_warn.setText(reason)
        self._matte_warn.setVisible(True)
        if not ok:
            self._matte_box.setChecked(False)

    def _install_deps(self):
        """就地装依赖；装完复位探测缓存，橙字自己就消失了。"""
        if not run_installer(self):
            return
        reset_probe()
        self._matte_box.setEnabled(self._transparent)
        if self._transparent:
            self._matte_box.setChecked(True)
        self._warn_if_matte_unavailable()

    def _fill_expressions(self, expressions, extra):
        seen = set()
        for name in list(expressions) + list(extra):
            text = str(name or "").strip()
            if not text or text in seen:
                continue
            seen.add(text)
            self._add_expression(text, checked=True, quiet=True)
        if self._exprs.count() == 0:
            for name in DEFAULT_EXPRESSIONS:
                self._add_expression(name, checked=True, quiet=True)

    # -- 已经生成过的差分 ----------------------------------------------------
    def _expression_of(self, filename):
        """`角色_表情.png` / `角色_半身_表情.png` → 表情名；不是这个角色的返回 None。"""
        stem = Path(str(filename or "")).stem
        prefix = f"{self.character}_"
        if not stem.startswith(prefix):
            return None
        rest = stem[len(prefix):]
        if rest.startswith("半身_"):
            if not self.bust:
                return None
            rest = rest[len("半身_"):]
        elif self.bust:
            return None
        return rest or None

    def _load_existing(self):
        """把素材库里这个角色的已有差分拉进网格。

        重开窗口也能接着修；已经有的默认**不勾选**，点「生成所选差分」
        只补缺的那些，想重画再手动勾上。
        """
        if self.assets is None:
            return
        cat = PAINTER_PRESETS[self.category]["cat"]
        found = 0
        for name in self.assets.list(cat):
            expression = self._expression_of(name)
            if expression is None:
                continue
            self._add_expression(expression, checked=False, quiet=True)
            index, item = self._grid_row(expression)
            if item is None:
                continue
            item.setData(Qt.ItemDataRole.UserRole,
                         {"expression": expression, "file": name, "state": DONE})
            item.setText(f"{expression} · {DONE}")
            item.setIcon(_icon(self.assets.path(cat, name)))
            self._done[expression] = name
            found += 1
            for row in range(self._exprs.count()):
                cell = self._exprs.item(row)
                if cell.text() == expression:
                    cell.setCheckState(Qt.CheckState.Unchecked)
                    break
        if found:
            self._status.setText(
                f"已载入 {found} 张已有差分（未勾选）。勾上要重画的，或直接选一张继续修。")

    def _add_expression(self, text=None, checked=True, quiet=False):
        if isinstance(text, bool):                      # 从按钮信号的默认参数进来
            text = None
        name = (text if isinstance(text, str) else self._expr_input.text()) or ""
        name = name.strip()
        if not name:
            return
        if self._exprs.count() >= MAX_DIFFS:
            self._status.setText(f"一次最多 {MAX_DIFFS} 个表情，先去掉几个。")
            return
        for row in range(self._exprs.count()):
            if self._exprs.item(row).text() == name:
                self._exprs.item(row).setCheckState(
                    Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
                return
        item = QListWidgetItem(name)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self._exprs.addItem(item)
        self._grid.addItem(self._grid_item(name))
        if not quiet:
            self._expr_input.clear()
            self._exprs.setCurrentItem(item)
            self._status.setText(f"已加入表情「{name}」。")

    def _remove_expression(self):
        row = self._exprs.currentRow()
        if row < 0:
            return
        item = self._exprs.takeItem(row)
        for index in range(self._grid.count()):
            if self._grid.item(index).text().startswith(item.text() + " ·"):
                self._grid.takeItem(index)
                break
        self._status.setText(f"已移除表情「{item.text()}」。")

    def _set_all_checked(self, checked):
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for row in range(self._exprs.count()):
            self._exprs.item(row).setCheckState(state)

    def _grid_item(self, expression):
        item = QListWidgetItem(f"{expression} · {READY}")
        item.setIcon(_placeholder())
        item.setSizeHint(QSize(170, 240))
        item.setData(Qt.ItemDataRole.UserRole, {"expression": expression,
                                               "file": "", "state": READY})
        item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
        return item

    def _grid_row(self, expression):
        for index in range(self._grid.count()):
            item = self._grid.item(index)
            data = item.data(Qt.ItemDataRole.UserRole) or {}
            if data.get("expression") == expression:
                return index, item
        return -1, None

    # -- 生成 ----------------------------------------------------------------
    def _checked_expressions(self):
        out = []
        for row in range(self._exprs.count()):
            item = self._exprs.item(row)
            if item.checkState() == Qt.CheckState.Checked:
                out.append(item.text())
        return out

    def _update_controls(self):
        idle = self._thread is None and self._matte_thread is None
        has_base = self.base_path is not None and self.base_path.is_file()
        self._b_run.setEnabled(idle and has_base and bool(self._checked_expressions()))
        self._b_stop.setEnabled(self._thread is None and self._worker is not None)
        self._b_retry.setEnabled(idle and any(
            (self._grid.item(i).data(Qt.ItemDataRole.UserRole) or {}).get("state") == FAILED
            for i in range(self._grid.count())))
        current = self._current_expression()
        current_file = self._current_file()
        self._b_retry_one.setEnabled(idle and has_base and bool(current))
        self._b_refine.setEnabled(idle and bool(current) and bool(current_file))
        self._b_painter.setEnabled(idle and bool(current_file))
        self._b_rematte.setEnabled(idle and bool(current_file))
        self._extra_edit.setEnabled(idle and bool(current))
        self._b_add.setEnabled(idle and self._exprs.count() < MAX_DIFFS)
        self._expr_input.setEnabled(idle and self._exprs.count() < MAX_DIFFS)
        self._matte_box.setEnabled(idle and self._transparent)
        self._b_del.setEnabled(idle)
        self._b_check.setEnabled(idle)
        self._b_uncheck.setEnabled(idle)

    # -- 单张补充描述 --------------------------------------------------------
    def _current_expression(self):
        item = self._grid.currentItem()
        data = (item.data(Qt.ItemDataRole.UserRole) or {}) if item is not None else {}
        return str(data.get("expression") or "")

    def _current_file(self):
        item = self._grid.currentItem()
        data = (item.data(Qt.ItemDataRole.UserRole) or {}) if item is not None else {}
        return str(data.get("file") or "")

    def _load_extra(self, *_):
        """切结果格时把这一张的补充描述换出来。"""
        expression = self._current_expression()
        self._extra_edit.blockSignals(True)
        self._extra_edit.setPlainText(self._extra.get(expression, ""))
        self._extra_edit.blockSignals(False)
        self._extra_note.setText(
            f"当前：{expression}（{self._extra_note_text(expression)}）" if expression else "")
        self._update_controls()

    def _extra_note_text(self, expression):
        if not expression:
            return "未选中"
        data = {}
        index, item = self._grid_row(expression)
        if item is not None:
            data = item.data(Qt.ItemDataRole.UserRole) or {}
        return data.get("state") or "待生成"

    def _store_extra(self):
        expression = self._current_expression()
        if expression:
            self._extra[expression] = self._extra_edit.toPlainText().strip()

    def _retry_one(self):
        expression = self._current_expression()
        if not expression:
            self._status.setText("先在右边结果格里选一张要重绘的。")
            return
        self._store_extra()
        self._start(only=[expression])

    # -- 就地重新抠图 --------------------------------------------------------
    def _rematte(self):
        """已入库的图再抠一次：不重新调画师，也就不会再花一次钱。"""
        filename = self._current_file()
        if not filename or self.assets is None or self._thread is not None:
            self._status.setText("先选一张已经入库的差分。")
            return
        path = self.assets.path(PAINTER_PRESETS[self.category]["cat"], filename)
        if not path.is_file():
            self._status.setText("这张图已经不在素材库里了。")
            return
        self._status.setText(f"正在抠图…（{filename}，CPU 上通常十几秒）")
        thread = QThread(self)
        worker = MattingWorker([path], "isnet-anime")
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progressed.connect(lambda _i, _n, name: self._status.setText(f"正在抠图… {name}"))
        worker.done.connect(self._matte_done)
        worker.failed.connect(self._matte_failed)
        worker.done.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._matte_thread_done)
        self._matte_thread = thread
        self._matte_worker = worker
        self._rematte_target = (self._grid.currentItem(), filename)
        MattingWorker._active.append(thread)
        MattingWorker._alive.append(worker)
        self._update_controls()
        thread.start()

    @Slot(int, int, int)
    def _matte_done(self, ok, skip, bad):
        item, filename = self._rematte_target
        if ok and item is not None:
            path = self.assets.path(PAINTER_PRESETS[self.category]["cat"], filename)
            item.setIcon(_icon(path))
            self._status.setText(f"{filename} 已抠成透明 PNG。")
        elif skip:
            self._status.setText(f"{filename} 本来就是透明 PNG，不用重抠。")
        else:
            self._status.setText(f"{filename} 抠图没成功（{bad} 张失败），见下方提示。")

    @Slot(str)
    def _matte_failed(self, message):
        self._status.setText("抠图引擎出错：" + message)

    def _matte_thread_done(self):
        self._matte_thread = None
        self._matte_worker = None
        self._rematte_target = (None, "")
        self._update_controls()

    def _start(self, only=()):
        if self._thread is not None:
            return
        if isinstance(only, bool):                       # 按钮 clicked 带出来的 bool
            only = ()
        self._store_extra()
        expressions = list(only) or self._checked_expressions()
        if not expressions:
            self._status.setText("先勾选要生成的表情。")
            return
        if self.base_path is None or not self.base_path.is_file():
            self._status.setText("基准立绘已经不在了，请回画师重新确认一张。")
            return
        jobs = plan_diffs(self.character, expressions, self._extra, self.style, self.bust)
        self._run(jobs)

    def _refine_one(self):
        """在这张已生成的差分上继续修：参考图就是它自己，只按这句话改。

        覆盖同名文件是**故意的**——舞台和导演按 `角色_表情` 引用素材，
        另存一个新名字等于换了个人，舞台那边不会跟着变。
        """
        if self._thread is not None:
            return
        expression = self._current_expression()
        filename = self._current_file()
        if not expression or not filename or self.assets is None:
            self._status.setText("先选一张已经生成的差分，再写要改什么。")
            return
        instruction = self._extra_edit.toPlainText().strip()
        if not instruction:
            self._status.setText("先在上面写这一张要怎么改，例如「眉毛再压低一点」。")
            return
        source = self.assets.path(PAINTER_PRESETS[self.category]["cat"], filename)
        if not source.is_file():
            self._status.setText("这张图已经不在素材库里了。")
            return
        self._run([{
            "expression": expression,
            "name": Path(filename).stem,
            "prompt": refine_prompt(instruction, self.style, self.bust),
            "base": source,
        }])

    def _ask_painter(self):
        """把这张丢回画师：那边有张数/seed/多参考图，适合大改。"""
        filename = self._current_file()
        if not filename or self._thread is not None:
            self._status.setText("先选一张已经生成的差分。")
            return
        self.request_painter.emit(filename)
        if self._on_back:
            self._on_back()

    def _go_back(self):
        """返回编辑器"""
        if self._thread is not None and self._thread.isRunning():
            self._status.setText("差分还在生成，等它跑完或先点「停止」。")
            return
        if self._on_back:
            self._on_back()

    def _run(self, jobs):
        if not jobs:
            return
        for job in jobs:
            index, item = self._grid_row(job["expression"])
            if item is not None:
                item.setData(Qt.ItemDataRole.UserRole,
                             {"expression": job["expression"], "file": "", "state": RUNNING})
                item.setText(f"{job['expression']} · {RUNNING}")
                item.setIcon(_placeholder("#1B2634"))
        self._progress.setRange(0, len(jobs))
        self._progress.setValue(0)
        matte = self._matte_box.isChecked() and self._transparent
        self._status.setText(
            f"开始生成 {len(jobs)} 张差分……" + ("（生成后自动抠图）" if matte else "（不抠图，保留白底）"))
        thread = QThread(self)
        worker = DiffSetWorker(self.settings, self.assets, self.base_path, jobs,
                               category=self.category, style=self.style,
                               size=self._size, transparent=matte)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._status.setText)
        worker.result.connect(self._on_result)
        worker.done.connect(self._on_done)
        worker.done.connect(thread.quit)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._thread_done)
        self._thread, self._worker = thread, worker
        DiffSetWorker._alive.append(worker)
        self._update_controls()
        thread.start()

    def _stop(self):
        if self._worker is not None:
            self._worker.stop()
            self._status.setText("这一张跑完就停。")
            self._b_stop.setEnabled(False)

    def _retry_failed(self):
        failed = []
        for index in range(self._grid.count()):
            data = self._grid.item(index).data(Qt.ItemDataRole.UserRole) or {}
            if data.get("state") == FAILED:
                failed.append(data.get("expression"))
        if failed:
            self._start(only=failed)

    @Slot(str, str, str)
    def _on_result(self, expression, filename, note):
        index, item = self._grid_row(expression)
        if item is None:
            return
        if filename:
            self._done[expression] = filename
            self._delivered[expression] = filename
            item.setData(Qt.ItemDataRole.UserRole,
                         {"expression": expression, "file": filename, "state": DONE})
            # 抠图失败时结果仍是白底图，这里必须写在卡片上而不是只进 tooltip
            item.setText(f"{expression} · {DONE}" + (f"（{note}）" if note else ""))
            if note:
                item.setToolTip(note)
            if self.assets is not None:
                path = self.assets.path(PAINTER_PRESETS[self.category]["cat"], filename)
                item.setIcon(_icon(path))
        else:
            item.setData(Qt.ItemDataRole.UserRole,
                         {"expression": expression, "file": "", "state": FAILED})
            item.setText(f"{expression} · {FAILED}")
            item.setIcon(_placeholder("#2A1A1E"))
            if note:
                item.setToolTip(note)
        self._progress.setValue(self._progress.value() + 1)

    @Slot(int, int)
    def _on_done(self, ok, bad):
        self._status.setText(
            f"完成：成功 {ok} 张" + (f"，失败 {bad} 张（可点「只重试失败的」）。" if bad else "。"))

    def _thread_done(self):
        self._thread = None
        self._worker = None
        self._update_controls()
        if self._delivered:
            files = sorted(self._delivered.values())
            self._delivered = {}
            self._refresh_editor(len(files))
            self.generated.emit(files)

    def _refresh_editor(self, count):
        refresh = getattr(self.editor, "reload_ai_shelves", None)
        if callable(refresh):
            refresh()
        say = getattr(self.editor, "say", None)
        if callable(say):
            say(f"差分集已入库 {count} 张：{self.character}_表情。")

    def _preview(self, item):
        data = item.data(Qt.ItemDataRole.UserRole) or {}
        filename = data.get("file")
        if not filename or self.assets is None:
            return
        path = self.assets.path(PAINTER_PRESETS[self.category]["cat"], filename)
        pix = _thumb(path, 900)
        if pix.isNull():
            self._status.setText("这张图无法预览。")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(filename)
        box = QVBoxLayout(dialog)
        label = QLabel()
        label.setPixmap(pix)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(label)
        close = QPushButton("关闭")
        close.clicked.connect(dialog.accept)
        box.addWidget(close)
        dialog.exec()


# 保留旧的 Dialog 类作为向后兼容包装
class DiffSetDialog(QDialog):
    """向后兼容的弹窗包装"""

    generated = Signal(list)
    request_painter = Signal(str)

    def __init__(self, parent, editor, character, base_path, category="char_full",
                 style="日系赛璐璐", expressions=(), extra_exprs=()):
        super().__init__(parent)
        self.setWindowTitle(f"差分集 · {character}")
        self.setMinimumSize(920, 660)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        def _wrap_back():
            self.accept()

        self._page = DiffSetPage(
            self, editor, character, base_path, category,
            style, expressions, extra_exprs, _wrap_back
        )
        self._page.generated.connect(self.generated)
        self._page.request_painter.connect(self.request_painter)
        lay.addWidget(self._page)

    def __getattr__(self, name):
        """把页面属性透出来，旧的 dialog._xxx 调用不受影响。"""
        page = self.__dict__.get("_page")
        if page is not None:
            return getattr(page, name)
        raise AttributeError(name)

    def __setattr__(self, name, value):
        """给页面同名的属性赋值时写进页面，旧代码 patch(object, "_xxx") 才会生效。"""
        page = self.__dict__.get("_page")
        if page is not None and name != "_page" and hasattr(page, name):
            setattr(page, name, value)
            return
        super().__setattr__(name, value)

    def __delattr__(self, name):
        """patch 还原时会 delattr，同样交给页面那份属性。"""
        page = self.__dict__.get("_page")
        if page is not None and name != "_page" and name in page.__dict__:
            delattr(page, name)
            return
        super().__delattr__(name)

    def reject(self):
        self._page._go_back()
        # 只有在没有运行任务时才真正关闭
        if self._page._thread is None or not self._page._thread.isRunning():
            super().reject()

    def closeEvent(self, event):
        if self._page._thread is not None and self._page._thread.isRunning():
            self._page._status.setText("差分还在生成，等它跑完或先点「停止」。")
            event.ignore()
            return
        super().closeEvent(event)
