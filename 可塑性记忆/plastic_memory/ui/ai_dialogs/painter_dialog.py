"""AI 画师对话框"""

import os
from pathlib import Path

from plastic_memory.ai.cards import card_brief, card_from_entry, card_summary
from plastic_memory.ai.client import painter_supports_references
from plastic_memory.ai.config import PAINTER_PRESETS
from plastic_memory.ai.diff import base_prompt as diff_base_prompt, expressions_from_card
from plastic_memory.ai.history import ProjectAIHistory, REFERENCE_LIMIT
from plastic_memory.ai.workers import PainterWorker, _safe_asset_stem
from plastic_memory.constants import ACCENT, FONT_UI, TEXT_MAIN
from plastic_memory.qt import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QIcon,
    QImageReader,
    QLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPixmap,
    QPushButton,
    QScrollArea,
    QSize,
    QSizePolicy,
    QSplitter,
    QSpinBox,
    QTextEdit,
    QThread,
    QTimer,
    QVBoxLayout,
    QWidget,
    Qt,
)
from plastic_memory.services.deps import rembg_installed
from plastic_memory.services.matting import matting_available, reset_probe
from plastic_memory.ui.deps_dialog import run_installer
from plastic_memory.ui.input_guard import InputGuard


def _image_icon(path, side):
    """创建缩放后的图标"""
    if path is None or not path.is_file():
        return QIcon()
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and max(size.width(), size.height()) > side:
        reader.setScaledSize(size.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    return QIcon() if image.isNull() else QIcon(QPixmap.fromImage(image))


class PainterPage(QWidget):
    """AI画师页面：创建或修订素材，保留与工程的对话历史。"""

    def __init__(self, parent, editor, prefill=None, on_back=None):
        super().__init__(parent)
        self.editor = editor
        self.settings = editor.shell.settings
        self._on_back = on_back
        self._thread = None
        self._worker = None
        project_path = getattr(editor, "project_path", None) or editor.assets.project_path
        self._history = ProjectAIHistory(Path(project_path).parent, "painter")
        data, history_note = self._history.load()
        turns = data.get("turns", [])
        self._turns = [turn for turn in turns if isinstance(turn, dict)
                       and isinstance(turn.get("request"), str)
                       and isinstance(turn.get("images"), list)
                       and isinstance(turn.get("instructions"), list)] if isinstance(turns, list) else []
        active = data.get("active")
        self._active_turn = active if type(active) is int and 0 <= active < len(self._turns) else None
        self._base = data.get("base") if isinstance(data.get("base"), str) else ""
        references = data.get("references", [])
        self._references = [ref for ref in references[:REFERENCE_LIMIT] if isinstance(ref, dict)
                            and self._history.resolve(ref.get("path")) is not None
                            and isinstance(ref.get("label"), str)] if isinstance(references, list) else []
        self._supports_refs = painter_supports_references(self.settings)
        self._submission = None
        self.setMinimumSize(600, 420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 12, 20, 12)
        lay.setSpacing(8)

        # 顶部返回按钮
        top_bar = QHBoxLayout()
        b_back = QPushButton("← 返回")
        b_back.setObjectName("btnGhost")
        b_back.clicked.connect(self._go_back)
        top_bar.addWidget(b_back)
        top_bar.addStretch(1)
        lay.addLayout(top_bar)

        head = QHBoxLayout()
        t = QLabel("AI 画师")
        t.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:20px; font-weight:700; color:{TEXT_MAIN};")
        sub = QLabel("生成并修订素材 · 自动入库 · 可选抠图")
        sub.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4;")
        head.addWidget(t)
        head.addStretch(1)
        head.addWidget(sub)
        lay.addLayout(head)

        # 字段多（生成方式/类别/角色卡/画风/参考图…），装进滚动区：
        # 窗口再矮也只是滚动，不会把每一行挤到看不见。
        top = QWidget()
        top_lay = QVBoxLayout(top)
        top_lay.setContentsMargins(0, 0, 6, 0)
        top_lay.setSpacing(10)
        top_lay.setSizeConstraint(QLayout.SizeConstraint.SetMinAndMaxSize)

        form = QFormLayout()
        form.setSpacing(8)
        # -- 生成方式：文生图 / 图生图 --------------------------------------
        self._mode = QComboBox()
        self._mode.addItem("文生图（只靠描述）", "text")
        self._mode.addItem("图生图（以参考图或底图为底）", "image")
        self._mode.setToolTip(
            "文生图：外观全靠描述，适合从零开始画一个人物。\n"
            "图生图：以参考图或底图改，适合换表情、换服装、微调。\n"
            "人物图的两种方式都先出「站立·无表情」的基准立绘，"
            "确认之后才用基准图批量生成差分。")
        form.addRow("生成方式：", self._mode)
        wanted = data.get("mode") if data.get("mode") in ("text", "image") else ""
        if not wanted:
            wanted = "image" if (self._references or self._base) else "text"
        self._mode.setCurrentIndex(max(0, self._mode.findData(wanted)))
        self._base_char = data.get("base_char") if isinstance(data.get("base_char"), str) else ""
        self._cat = QComboBox()
        for key, meta in PAINTER_PRESETS.items():
            self._cat.addItem(meta["label"], key)
        form.addRow("类别：", self._cat)

        # -- 角色卡：人物图的外观从这里读，保证同一角色前后一致 ----------------
        self._form = form
        self._card_row = QWidget()
        crow = QHBoxLayout(self._card_row)
        crow.setContentsMargins(0, 0, 0, 0)
        crow.setSpacing(6)
        self._card = QComboBox()
        self._card.setMinimumWidth(120)
        self._expr = QComboBox()
        self._expr.setEditable(True)
        self._expr.setMinimumWidth(100)
        self._expr.setToolTip("表情名来自角色卡；也可以自己敲一个新的")
        self._b_use = QPushButton("套用")
        self._b_use.setObjectName("btnGhost")
        self._b_use.setToolTip("把角色卡的外观 + 表情写进下面的描述")
        crow.addWidget(QLabel("角色"))
        crow.addWidget(self._card, 1)
        crow.addWidget(QLabel("表情"))
        crow.addWidget(self._expr, 1)
        crow.addWidget(self._b_use)
        form.addRow("角色卡：", self._card_row)
        self._card_note = QLabel("")
        self._card_note.setWordWrap(True)
        self._card_note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._card_note.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:11px; color:#5C636B;")
        form.addRow("", self._card_note)
        self._auto_card = QCheckBox("改角色/表情时自动填充描述")
        self._auto_card.setChecked(True)
        form.addRow("", self._auto_card)
        self._cards = {}
        self._card_text = ""
        self._card_stem = ""
        self._card.currentIndexChanged.connect(self._card_changed)
        self._expr.currentTextChanged.connect(self._expr_changed)
        self._b_use.clicked.connect(lambda: self._apply_card(force=True))

        self._name = QLineEdit()
        self._name.setPlaceholderText("入库文件名，例如 小樱_笑 / 雨夜便利店")
        form.addRow("素材名：", self._name)
        self._style = QComboBox()
        for s in ("日系赛璐璐", "清透水彩", "厚涂", "电影感"):
            self._style.addItem(s, s)
        self._style.addItem("沿用原图风格（图生图推荐）", "")
        self._style.setToolTip(
            "选「沿用原图风格」时提示词里完全不写画风，让参考图自己决定；\n"
            "图生图重绘或做差分时建议用它，硬塞一个画风会把原图的质感盖掉。")
        form.addRow("画风：", self._style)
        self._size_lab = QLabel("")
        form.addRow("尺寸：", self._size_lab)
        self._n = QSpinBox()
        self._n.setRange(1, 4)
        form.addRow("张数：", self._n)
        self._seed = QLineEdit()
        self._seed.setPlaceholderText("留空＝随机；固定 seed 便于复现")
        form.addRow("seed：", self._seed)
        self._transparent = QCheckBox("生成后自动抠成透明 PNG（人物/道具）")
        form.addRow("", self._transparent)
        self._matte_warn = QLabel("")
        self._matte_warn.setWordWrap(True)
        self._matte_warn.setTextFormat(Qt.TextFormat.PlainText)
        self._matte_warn.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:11px; color:#D98A6A;")
        self._matte_warn.setVisible(False)
        self._b_deps = QPushButton("一键安装抠图引擎")
        self._b_deps.setVisible(False)
        self._b_deps.clicked.connect(self._install_deps)
        warn_row = QHBoxLayout()
        warn_row.setContentsMargins(0, 0, 0, 0)
        warn_row.setSpacing(8)
        warn_row.addWidget(self._matte_warn, 1)
        warn_row.addWidget(self._b_deps)
        form.addRow("", warn_row)
        top_lay.addLayout(form)

        self._brief = QTextEdit()
        self._brief.setPlaceholderText(
            "描述这张素材：场景、角色外观、情绪、构图……\n"
            "（写长一点更有用；人物图这里放角色卡的外观，画师会照着画）")
        self._brief.setMinimumHeight(140)
        self._brief.setMaximumHeight(300)
        top_lay.addWidget(self._brief, 1)

        self._source_note = QLabel("")
        self._source_note.setWordWrap(True)
        self._source_note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._source_note.setTextFormat(Qt.TextFormat.PlainText)
        top_lay.addWidget(self._source_note)
        reference_actions = QHBoxLayout()
        self._b_refs = QPushButton("导入参考图")
        self._b_refs.clicked.connect(self._import_references)
        self._b_remove = QPushButton("移除")
        self._b_remove.clicked.connect(self._remove_reference)
        self._b_ref_up = QPushButton("前移")
        self._b_ref_up.clicked.connect(lambda: self._move_reference(-1))
        self._b_ref_down = QPushButton("后移")
        self._b_ref_down.clicked.connect(lambda: self._move_reference(1))
        for button in (self._b_refs, self._b_remove, self._b_ref_up, self._b_ref_down):
            reference_actions.addWidget(button)
        reference_actions.addStretch(1)
        top_lay.addLayout(reference_actions)
        self._reference_list = QListWidget()
        self._reference_list.setViewMode(QListWidget.ViewMode.IconMode)
        self._reference_list.setIconSize(QSize(54, 54))
        self._reference_list.setFixedHeight(88)
        self._reference_list.currentRowChanged.connect(self._update_painter_controls)
        self._reference_list.itemDoubleClicked.connect(self._preview_reference)
        top_lay.addWidget(self._reference_list)

        scroll = self._form_scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(top)
        scroll.setMinimumHeight(100)
        lay.addWidget(scroll, 3)

        ops = QHBoxLayout()
        self._b_gen = QPushButton("生成并入库")
        self._b_gen.setObjectName("btnPrimary")
        self._b_gen.clicked.connect(self._start)
        self._b_confirm = QPushButton("确认为基准立绘")
        self._b_confirm.setObjectName("btnGhost")
        self._b_confirm.setToolTip(
            "把所选成图锁定为这个角色的基准立绘；"
            "差分集只认这张图，换基准图之后要重新生成差分。")
        self._b_confirm.clicked.connect(self._confirm_base)
        self._b_diff = QPushButton("生成差分集…")
        self._b_diff.setObjectName("btnGhost")
        self._b_diff.setToolTip(
            "以确认过的基准立绘为参考图，按角色卡的表情逐个生成差分，"
            "入库名是 角色_表情。先确认基准立绘才可用。")
        self._b_diff.clicked.connect(self._open_diff_set)
        self._b_open = QPushButton("打开素材文件夹")
        self._b_open.setObjectName("btnGhost")
        self._b_open.clicked.connect(self._open_folder)
        self._b_use_result = QPushButton("用所选成图继续")
        self._b_use_result.clicked.connect(self._use_result)
        self._b_new = QPushButton("开始新图")
        self._b_new.clicked.connect(self._new_image)
        ops.addWidget(self._b_gen)
        ops.addWidget(self._b_confirm)
        ops.addWidget(self._b_diff)
        ops.addStretch(1)
        lay.addLayout(ops)

        more = QHBoxLayout()
        for button in (self._b_use_result, self._b_new, self._b_open):
            more.addWidget(button)
        more.addStretch(1)
        lay.addLayout(more)

        panes = QSplitter()
        self._conversation = QListWidget()
        self._conversation.setMinimumWidth(170)
        self._conversation.setWordWrap(True)
        panes.addWidget(self._conversation)
        self._gallery = QListWidget()
        self._gallery.setViewMode(QListWidget.ViewMode.IconMode)
        self._gallery.setIconSize(QSize(120, 120))
        self._gallery.setResizeMode(QListWidget.ResizeMode.Adjust)
        self._gallery.setMinimumHeight(96)
        panes.addWidget(self._gallery)
        panes.setStretchFactor(1, 1)
        lay.addWidget(panes, 1)
        self._selection_hint = QLabel("先在成图区选一张图，再点「确认为基准立绘」。")
        self._selection_hint.setWordWrap(True)
        self._selection_hint.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self._selection_hint)
        self._status = QLabel("")
        self._status.setWordWrap(True)
        self._status.setMaximumHeight(54)
        self._status.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:{ACCENT};")
        lay.addWidget(self._status)

        self._input_guard = InputGuard(self, self._apply_card)
        self._input_guard.watch(self._expr.lineEdit(), self._brief, self._name)
        self._cat.currentIndexChanged.connect(self._sync_preset)
        self._mode.currentIndexChanged.connect(self._sync_mode)
        self._sync_preset()
        self._reload_cards()
        if prefill:
            self._apply_prefill(prefill)
        elif self._active_turn is not None:
            self._restore_painter_fields(self._turns[self._active_turn])
        self._conversation.currentRowChanged.connect(self._show_painter_gallery)
        self._gallery.currentItemChanged.connect(self._update_painter_controls)
        self._gallery.itemDoubleClicked.connect(self._use_result)
        self._show_painter_history()
        self._show_references()
        if history_note:
            self._status.setText(history_note)

    def _save_painter_history(self):
        try:
            self._history.save({"turns": self._turns, "references": self._references,
                                "base": self._base, "base_char": self._base_char,
                                "mode": self._mode_key(),
                                "active": self._active_turn})
        except OSError as exc:
            self._status.setText(self._status.text() + f"\n对话未能保存：{exc}")

    def _show_painter_history(self):
        self._conversation.clear()
        self._conversation.addItem("全部成图")
        for index, turn in enumerate(self._turns, 1):
            item = QListWidgetItem(f"{index} · 你：{turn['request']}\n画师：{len(turn['images'])} 张")
            self._conversation.addItem(item)
        self._conversation.setCurrentRow(len(self._turns))

    def _show_painter_gallery(self, row):
        self._gallery.clear()
        turns = enumerate(self._turns)
        for index, turn in turns:
            if row > 0 and index != row - 1:
                continue
            for relative in turn["images"]:
                path = self._history.resolve(relative)
                if path is None:
                    continue
                icon = _image_icon(path, 140)
                item = QListWidgetItem(icon, path.name + ("（缺失）" if icon.isNull() else ""))
                item.setData(Qt.ItemDataRole.UserRole, (index, relative))
                self._gallery.addItem(item)
        self._update_painter_controls()

    def _show_references(self, selected=-1):
        self._reference_list.blockSignals(True)
        self._reference_list.clear()
        if self._base and self._supports_refs:
            path = self._history.resolve(self._base)
            item = QListWidgetItem(_image_icon(path, 84), f"底图 · {Path(self._base).name}")
            item.setData(Qt.ItemDataRole.UserRole, self._base)
            self._reference_list.addItem(item)
        for ref in self._references:
            path = self._history.resolve(ref["path"])
            item = QListWidgetItem(_image_icon(path, 84), ref["label"])
            item.setData(Qt.ItemDataRole.UserRole, ref["path"])
            self._reference_list.addItem(item)
        self._reference_list.setCurrentRow(selected)
        self._reference_list.blockSignals(False)
        self._reference_list.setVisible(self._reference_list.count() > 0)
        self._update_painter_controls()

    def _preview_reference(self, item):
        path = self._history.resolve(item.data(Qt.ItemDataRole.UserRole))
        icon = _image_icon(path, 720)
        if icon.isNull():
            self._status.setText("这张参考图无法预览。")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(item.text())
        layout = QVBoxLayout(dialog)
        label = QLabel()
        label.setPixmap(icon.pixmap(QSize(720, 540)))
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(label)
        close = QPushButton("关闭")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec()

    def _update_painter_controls(self, *_):
        idle = self._thread is None
        has_base = bool(self._base and self._supports_refs)
        count = len(self._references) + int(has_base)
        row = self._reference_list.currentRow()
        self._b_refs.setEnabled(idle and self._supports_refs and count < REFERENCE_LIMIT)
        self._b_remove.setEnabled(idle and 0 <= row < count)
        self._b_ref_up.setEnabled(idle and row > int(has_base))
        self._b_ref_down.setEnabled(idle and int(has_base) <= row < count - 1)
        self._b_use_result.setEnabled(idle and self._gallery.currentItem() is not None)
        self._b_use_result.setText("用所选成图继续" if self._supports_refs else "按所选成图的描述继续")
        self._b_new.setEnabled(idle)
        self._b_gen.setEnabled(idle)
        # 有底图（或正在接着改上一轮）时，这句话是「改」，不是「从零生成」
        self._b_gen.setText(
            "发送修改要求" if (self._active_turn is not None or self._base) else "生成并入库")
        char = self._is_char_cat()
        selected = self._gallery.currentItem() is not None
        valid_image = False
        if selected:
            _, relative = self._gallery.currentItem().data(Qt.ItemDataRole.UserRole)
            path = self._history.resolve(relative)
            valid_image = path is not None and path.is_file()
        self._b_confirm.setEnabled(idle and self._supports_refs and char and valid_image)
        if not idle:
            reason = "画师正在出图，完成后可确认基准立绘。"
        elif not char:
            reason = "选择人物全身或半身类别后，可以确认基准立绘。"
        elif not self._supports_refs:
            reason = "当前通道不支持参考图，不能以基准立绘生成差分。"
        elif not selected:
            reason = "先在成图区选一张图，再点「确认为基准立绘」。"
        elif not valid_image:
            reason = "所选图片文件已缺失，请重新选图。"
        else:
            reason = "已选中成图，点「确认为基准立绘」后可生成差分集。"
        self._selection_hint.setText(reason)
        self._b_confirm.setToolTip(reason)
        self._b_diff.setEnabled(idle and char and bool(self._base) and bool(self._base_char))
        if self._active_turn is None and char and not self._base:
            self._b_gen.setText("生成基准立绘")
        if self._supports_refs:
            note = f"参考图 {count}/{REFERENCE_LIMIT}"
            if has_base:
                note += f" · 底图：{Path(self._base).name}"
            elif self._active_turn is not None:
                note += " · 当前按描述继续。可以从成图中选底图。"
        else:
            note = "当前画师通道或模型只支持按描述继续，无法使用参考图。"
        self._source_note.setText(note)

    def _import_references(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "导入参考图", "", "图片 (*.png *.jpg *.jpeg *.webp)")
        messages = []
        for source in paths:
            if len(self._references) + int(bool(self._base)) >= REFERENCE_LIMIT:
                messages.append(f"一轮最多使用 {REFERENCE_LIMIT} 张图，其余未导入。")
                break
            try:
                ref = self._history.import_reference(source)
            except (OSError, ValueError) as exc:
                messages.append(str(exc))
                continue
            if not any(existing["path"] == ref["path"] for existing in self._references):
                self._references.append(ref)
        if self._references:
            self._set_mode("image")          # 有参考图就默认走图生图
        self._show_references()
        if paths:
            self._status.setText("；".join(messages) if messages else "参考图已加入。")
            self._save_painter_history()

    def _remove_reference(self):
        row = self._reference_list.currentRow()
        if row < 0:
            return
        if self._base and self._supports_refs:
            if row == 0:
                self._base = ""
                self._show_references()
                self._save_painter_history()
                return
            row -= 1
        self._references.pop(row)
        self._show_references()
        self._save_painter_history()

    def _move_reference(self, offset):
        first = int(bool(self._base and self._supports_refs))
        row = self._reference_list.currentRow() - first
        dest = row + offset
        if 0 <= row < len(self._references) and 0 <= dest < len(self._references):
            self._references[row], self._references[dest] = self._references[dest], self._references[row]
            self._show_references(dest + first)
            self._save_painter_history()

    def _restore_painter_fields(self, turn):
        index = self._cat.findData(turn.get("category"))
        if index >= 0:
            self._cat.setCurrentIndex(index)
        style = self._style.findData(turn.get("style"))
        if style >= 0:
            self._style.setCurrentIndex(style)
        name = turn.get("name")
        if isinstance(name, str):
            self._name.setText(name)

    def _use_result(self, *_):
        current = self._gallery.currentItem()
        if self._thread is not None or current is None:
            return
        index, relative = current.data(Qt.ItemDataRole.UserRole)
        path = self._history.resolve(relative)
        if self._supports_refs:
            if path is None or not path.is_file():
                self._status.setText("这张成图已不在素材库，请选择其他底图。")
                return
            if len(self._references) >= REFERENCE_LIMIT:
                self._status.setText("参考图已经有三张。先移除一张再选底图。")
                return
        self._base = relative if self._supports_refs else ""
        if self._base:
            self._set_mode("image")          # 选了底图就按图生图继续
        self._active_turn = index
        self._restore_painter_fields(self._turns[index])
        self._show_references()
        self._status.setText("已选好，输入接下来的修改要求。")
        self._save_painter_history()

    def _new_image(self):
        self._active_turn = None
        self._base = ""
        self._references.clear()
        self._name.clear()
        self._brief.clear()
        self._show_references()
        self._status.setText("可以输入新描述，或导入参考图。")
        self._save_painter_history()

    # -- 角色卡 -------------------------------------------------------------
    def _reload_cards(self):
        self._card.blockSignals(True)
        self._card.clear()
        self._cards = {}
        chars = list(getattr(getattr(self.editor, "model", None), "characters", []) or [])
        for entry in chars:
            card = card_from_entry(entry)
            if not card.get("name"):
                continue
            self._cards[card["name"]] = card
            self._card.addItem(card["name"], card["name"])
        if not self._cards:
            self._card.addItem("（工程里还没有人物）", "")
        self._card.blockSignals(False)
        self._card_changed()

    def _current_card(self):
        return self._cards.get(self._card.currentData() or "")

    def _card_changed(self, *_args):
        card = self._current_card()
        exprs = list(card.get("expressions") or []) if card else []
        self._expr.blockSignals(True)
        self._expr.clear()
        for e in exprs:
            self._expr.addItem(e, e)
        self._expr.setEditText(exprs[0] if exprs else "")
        self._expr.blockSignals(False)
        if card:
            self._card_note.setText(card_summary(card).replace("\n", "　"))
        else:
            self._card_note.setText("先点顶栏「角色卡」给人物写外观，画师才有依据。")
        if self._auto_card.isChecked():
            self._apply_card()

    def _expr_changed(self, _text=""):
        if hasattr(self, "_input_guard") and self._input_guard.editing(self._expr.lineEdit()):
            return
        if self._auto_card.isChecked():
            self._apply_card()

    def _apply_card(self, force=False):
        """把卡片拼进描述；只在描述为空、还是上次自动填的、或按下「套用」时覆盖。"""
        guard = getattr(self, "_input_guard", None)
        if guard is not None:
            if force:
                guard.commit()
            elif guard.editing():
                return
        if (self._cat.currentData() or "bg") not in ("char_full", "char_bust"):
            return                                 # 背景/道具不吃角色卡
        card = self._current_card()
        if not card:
            return
        expr = self._expr.currentText().strip()
        text = card_brief(card, expr)
        if not text:
            return
        current = (self._brief.toPlainText() or "").strip()
        if force or not current or current == self._card_text:
            self._brief.setPlainText(text)
            self._card_text = text
        stem = _safe_asset_stem(f"{card['name']}_{expr}" if expr else card["name"])
        if force or not self._name.text().strip() or self._name.text() == self._card_stem:
            self._name.setText(stem)
            self._card_stem = stem

    def _sync_preset(self):
        cat = self._cat.currentData() or "bg"
        meta = PAINTER_PRESETS[cat]
        self._size_lab.setText(meta["size"].replace("*", " × "))
        self._transparent.setChecked(bool(meta["transparent"]))
        self._transparent.setEnabled(bool(meta["transparent"]))
        self._set_card_rows_visible(cat in ("char_full", "char_bust"))
        self._refresh_matte_warn()
        self._sync_mode()

    def _refresh_matte_warn(self):
        """按依赖状态刷新那句橙字与「安装抠图依赖…」按钮。"""
        if not self._transparent.isChecked():
            self._matte_warn.setVisible(False)
            self._b_deps.setVisible(False)
            return
        ok, reason = matting_available()
        self._matte_warn.setText(reason)
        self._matte_warn.setVisible(bool(reason))
        self._b_deps.setVisible(not rembg_installed())

    def _install_deps(self):
        """就地装依赖，装完不必重启：复位探测缓存后重新判断。"""
        if not run_installer(self):
            return
        reset_probe()
        self._refresh_matte_warn()

    # -- 两种生成方式：文生图 / 图生图 --------------------------------------
    def _mode_key(self):
        return self._mode.currentData() or "text"

    def _set_mode(self, key):
        index = self._mode.findData(key)
        if index >= 0 and index != self._mode.currentIndex():
            self._mode.setCurrentIndex(index)

    def _is_char_cat(self):
        return (self._cat.currentData() or "") in ("char_full", "char_bust")

    def _sync_mode(self, *_):
        """两种方式共用同一套字段，只改提示词与是否带参考图。

        人物图不区分方式都要先出「站立·无表情」的基准立绘：
        文生图把外观写进描述，图生图只写要改的地方并就着参考图锁构图。
        """
        if self._mode_key() == "image" and not self._supports_refs:
            self._source_note.setText(
                "当前画师通道或模型不支持参考图，图生图不可用；换到千问图像 3.0 即可。")
        if self._is_char_cat() and self._thread is None:
            self._status.setText(
                "人物图流程：生成基准立绘 → 选中 → 确认为基准立绘 → 生成差分集。")
        self._update_painter_controls()
        if self._mode_key() == "image":
            QTimer.singleShot(0, self, lambda: self._form_scroll.ensureWidgetVisible(self._b_refs))

    def _confirm_base(self):
        """用户确认的那一步：锁定基准立绘，差分集只认这张图。"""
        if self._thread is not None:
            return
        if self._gallery.currentItem() is None:
            self._status.setText("先在下方成图里选一张，再确认。")
            return
        if not self._supports_refs:
            self._status.setText(
                "当前画师通道不支持参考图；差分离不开图生图，请切到千问图像 3.0。")
            return
        name = (self._card.currentData() or "").strip()
        if not name:
            name = (self._name.text().strip() or "").split("_")[0].strip()
        if not name:
            self._status.setText("先在「角色卡」里选人物，差分会按 角色_表情 入库。")
            return
        self._use_result()
        if not self._base:
            return                                   # _use_result 已经写好原因
        self._base_char = name
        self._set_mode("image")
        self._save_painter_history()
        self._status.setText(
            f"已把 {Path(self._base).name} 确认为「{name}」的基准立绘，"
            "现在可以生成差分集了。")
        self._update_painter_controls()

    def _open_diff_set(self):
        if self._thread is not None:
            return
        if not (self._base and self._base_char):
            self._status.setText("先选一张成图，点「确认为基准立绘」。")
            return
        base = self._history.resolve(self._base)
        if base is None or not base.is_file():
            self._status.setText("基准立绘已经不在素材库里，请重新确认一张。")
            return
        card = self._cards.get(self._base_char) if isinstance(self._cards, dict) else None
        category = self._cat.currentData() if self._is_char_cat() else "char_full"
        # 从包里取类：包内是懒加载，既能避免循环导入，也留着 patch 的入口
        from plastic_memory.ui import ai_dialogs

        dialog = ai_dialogs.DiffSetDialog(
            self, self.editor, self._base_char, base,
            category=category,
            style=self._style.currentData() or "",   # 空 = 沿用原图风格
            expressions=expressions_from_card(card or {}))
        dialog.generated.connect(self._on_diff_generated)
        dialog.request_painter.connect(self._adopt_in_painter)
        dialog.exec()
        self._update_painter_controls()

    def _adopt_in_painter(self, filename):
        """差分集里点「送到画师继续改」：把那张图接成画师的底图。

        差分的迭代是小改（就地覆盖同名），送进画师是为了大改：
        可以换参考图、调张数、固定 seed 多出几张再挑。
        """
        if not filename:
            return
        path = self.editor.assets.path("char", filename)
        if not path.is_file():
            self._status.setText(f"{filename} 已经不在素材库里了。")
            return
        self._base = self._history.relative(path)
        self._active_turn = None
        self._set_mode("image")
        self._name.setText(Path(filename).stem)
        self._show_references()
        self._save_painter_history()
        self._status.setText(
            f"已把 {filename} 当底图放进画师；写要求后点「发送修改要求」。")

    def _on_diff_generated(self, files):
        from plastic_memory.ui.ai_dialogs.common import refresh_ai_shelves
        if not files:
            return
        self._status.setText(f"差分集已入库 {len(files)} 张：{self._base_char}_表情。")
        refresh_ai_shelves(self.editor)
        say = getattr(self.editor, "say", None)
        if callable(say):
            say(f"AI 画师已为 {self._base_char} 生成 {len(files)} 张差分。")

    def _set_card_rows_visible(self, show):
        rows = (self._card_row, self._card_note, self._auto_card)
        try:
            for widget in rows:
                self._form.setRowVisible(widget, show)
        except (AttributeError, TypeError):     # 老 Qt 没有 setRowVisible
            for widget in rows:
                widget.setVisible(show)

    def _apply_prefill(self, item):
        char = str(item.get("char") or "").strip()
        cat = str(item.get("cat") or "")
        if not cat and char:
            cat = "char"                       # 带角色来的一律按人物图开场
        key = {"bg": "bg", "char": "char_full", "item": "item"}.get(cat, "bg")
        idx = self._cat.findData(key)
        self._cat.setCurrentIndex(idx if idx >= 0 else 0)
        if char:
            found = self._card.findData(char)
            if found >= 0:
                self._card.setCurrentIndex(found)
            expr = str(item.get("expr") or "").strip()
            if expr:
                self._expr.setEditText(expr)
        brief = str(item.get("brief") or "").strip()
        if brief:
            self._brief.setPlainText(brief)
            self._card_text = brief
        elif char:
            self._apply_card(force=True)
        if not self._name.text().strip():
            card = self._current_card()
            if card:
                expr = self._expr.currentText().strip()
                stem = _safe_asset_stem(
                    f"{card['name']}_{expr}" if expr else card["name"])
            else:
                stem = _safe_asset_stem("AI_" + (brief or char)[:12])
            self._name.setText(stem)
            self._card_stem = stem
        if brief:
            self._status.setText(f"来自导演缺件：{brief}（{item.get('for', '')}）")
        base = str(item.get("base") or "").strip()
        if base:
            path = self.editor.assets.path("char", base)
            if not path.is_file() or not self._supports_refs:
                self._status.setText(
                    f"{base} 不能当底图（文件不在了，或当前通道不支持图生图）。")
            else:
                self._base = self._history.relative(path)
                self._set_mode("image")
                self._name.setText(Path(base).stem)
                self._status.setText(
                    f"底图：{base}　改完描述点「发送修改要求」，出图会覆盖同名。")

    def _open_folder(self):
        cat = PAINTER_PRESETS[self._cat.currentData()]["cat"]
        path = self.editor.assets.dir(cat)
        try:
            os.startfile(str(path))
        except Exception:
            QMessageBox.information(self, "素材文件夹", str(path))

    def _start(self):
        brief = (self._brief.toPlainText() or "").strip()
        if not brief:
            self._status.setText("先写一句描述，画师才知道画什么。")
            return
        if self._thread is not None and self._thread.isRunning():
            return
        if self._references and not self._supports_refs:
            self._status.setText("当前通道不支持参考图。请先移除参考图，或切回支持参考图的模型。")
            return
        image_mode = self._mode_key() == "image"
        if image_mode and not self._supports_refs:
            self._status.setText("图生图需要支持参考图的通道，请切到千问图像 3.0 或 2.1。")
            return
        if image_mode and not (self._references or self._base):
            self._status.setText("图生图要先导入参考图，或从成图里选一张底图。")
            return
        source_paths = (([self._base] if self._base else []) + [
            ref["path"] for ref in self._references]) if image_mode else []
        references = [self._history.resolve(path) for path in source_paths]
        if any(path is None or not path.is_file() for path in references):
            self._status.setText("有参考图已找不到。请移除后重新导入。")
            return
        name = self._name.text().strip() or ("AI_" + brief[:12])
        seed_text = self._seed.text().strip()
        seed = None
        if seed_text:
            try:
                seed = int(seed_text)
            except ValueError:
                self._status.setText("seed 只能是数字，或者留空。")
                return
        cat = self._cat.currentData() or "bg"
        meta = PAINTER_PRESETS[cat]
        prior = self._turns[self._active_turn]["instructions"] if self._active_turn is not None else []
        instructions = [text for text in prior if isinstance(text, str)] + [brief]
        if len(instructions) == 1:
            request = brief
        else:
            previous = "；".join(instructions[-5:-1])
            request = f"先前描述与修改：{previous}。本轮修改（优先执行）：{brief}。"
            if self._base and image_mode:
                request += "以第一张参考图为底图，保留本轮未要求更改的细节。"
        style = self._style.currentData()
        # 人物图走「基准立绘」提示词：文生图写全外观，图生图只写要改的地方，
        # 两种方式都钉住站立与中性表情，免得刚出的底图已经带着表情进差分。
        prompt = None
        if self._is_char_cat():
            prompt = diff_base_prompt(cat, request, style,
                                      "image" if image_mode else "text")
        self._submission = {"request": brief, "instructions": instructions,
                            "references": source_paths, "category": cat, "style": style,
                            "name": name}
        self._status.setText("画师正在出图……（云端任务可能要十几秒）")
        thread = QThread(self)
        worker = PainterWorker(self.settings, self.editor.assets, cat, name,
                               request, style,
                               meta["size"], self._n.value(), seed,
                               self._transparent.isChecked() and meta["transparent"],
                               references=references, prompt=prompt)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._status.setText)
        worker.done.connect(self._on_done)
        worker.failed.connect(self._on_fail)
        worker.done.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.done.connect(worker.deleteLater)
        worker.failed.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._thread_done)
        self._thread, self._worker = thread, worker
        self._set_painter_fields_enabled(False)
        self._update_painter_controls()
        PainterWorker._alive.append(worker)
        thread.start()

    def _set_painter_fields_enabled(self, enabled):
        for widget in (self._brief, self._name, self._style, self._cat, self._n, self._seed,
                       self._card_row, self._auto_card, self._mode):
            widget.setEnabled(enabled)
        self._transparent.setEnabled(enabled and PAINTER_PRESETS[self._cat.currentData()]["transparent"])

    def _thread_done(self):
        self._thread = None
        self._worker = None
        self._submission = None
        self._set_painter_fields_enabled(True)
        self._update_painter_controls()

    def _on_done(self, paths, notes):
        from plastic_memory.ui.ai_dialogs.common import refresh_ai_shelves
        if paths and self._submission is not None:
            images = [self._history.relative(path) for path in paths]
            self._turns.append(dict(self._submission, images=images))
            self._active_turn = len(self._turns) - 1
            self._name.setText(self._submission["name"])
            if self._supports_refs:
                self._base = images[0] if len(images) == 1 and len(self._references) < REFERENCE_LIMIT else ""
            self._brief.clear()
            self._show_painter_history()
            if len(images) == 1 and self._gallery.count() == 1:
                self._gallery.setCurrentRow(0)
            self._show_references()
        self._status.setText(
            f"已入库 {len(paths)} 张。" + ("；".join(notes) if notes else ""))
        if paths:
            refresh_ai_shelves(self.editor)
            self._save_painter_history()
            self.editor.say(f"AI 画师已入库 {len(paths)} 张素材。")

    def _on_fail(self, msg):
        self._status.setText("这次没画成：" + msg)

    def _go_back(self):
        """返回编辑器"""
        if self._thread is not None and self._thread.isRunning():
            self._status.setText("画师还在出图，等它结束再关。")
            return
        if self._on_back:
            self._on_back()


# 保留旧的 Dialog 类作为向后兼容包装
class PainterDialog(QDialog):
    """向后兼容的弹窗包装"""

    def __init__(self, parent, editor, prefill=None):
        super().__init__(parent)
        self.setWindowTitle("AI 画师")
        self.setMinimumSize(600, 420)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        def _wrap_back():
            if self._page._thread is None or not self._page._thread.isRunning():
                self.accept()

        self._page = PainterPage(self, editor, prefill, _wrap_back)
        lay.addWidget(self._page)
        available = self.screen().availableGeometry()
        self.resize(min(1050, available.width() - 40), min(820, available.height() - 60))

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
        if self._page._thread is not None and self._page._thread.isRunning():
            self._page._status.setText("画师还在出图，等它结束再关。")
            return
        super().reject()

    def closeEvent(self, e):
        if self._page._thread is not None and self._page._thread.isRunning():
            self._page._status.setText("画师还在出图，等它结束再关。")
            e.ignore()
            return
        super().closeEvent(e)
