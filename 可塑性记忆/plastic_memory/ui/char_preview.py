"""人物预览：这张卡写了什么，以及它的立绘和差分到底是哪几张。

舞台和导演都是按文件名找图的（``角色_表情.png`` / ``角色_半身_表情.png``），
所以「这个名字到底有没有图」直接决定演出能不能成立。这里把三件事摆在一起：

* 卡片设定（身份、外观、想要、怕、底线、表情、画风、别名）；
* 能找到的立绘（全身 / 半身）与差分，按表情列出来；
* 名字对不上、但明显是同一个人的那些图——它们是舞台认不出来的孤儿。

支持自动抠图和手动修补素材；要改设定走「编辑角色卡…」。
"""

import os

from plastic_memory.ai.cards import (card_aliases, card_from_entry,
                                     card_has_settings, dedupe_characters,
                                     normalize_name, name_variants)
from plastic_memory.ai.director import build_asset_catalog
from plastic_memory.services.matting import MattingWorker, matting_available
from plastic_memory.constants import (ACCENT, FLOAT, FONT_UI, HAIRLINE,
                                      TEXT_MAIN, TEXT_SUB)
from plastic_memory.qt import (
    QAbstractItemView,
    QColor,
    QDialog,
    QFrame,
    QHBoxLayout,
    QIcon,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QSize,
    Qt,
    QPixmap,
    QPushButton,
    QScrollArea,
    QThread,
    QVBoxLayout,
    QWidget,
)

_THUMB = QSize(84, 112)
_CELL = QSize(104, 154)
_FIELD_LABELS = (
    ("role", "身份"),
    ("appearance", "外观"),
    ("want", "想要"),
    ("fear", "怕"),
    ("bottom_line", "底线"),
    ("style", "画风"),
)


def character_groups(model, assets):
    """``{角色名: 立绘/差分组}``；没有素材库时给空表。"""
    try:
        catalog = build_asset_catalog(model, assets)
    except Exception:
        return {}
    return {c["name"]: c for c in catalog.get("chars", [])}


def collect_images(group):
    """把一个组摊平成 ``[(标签, 文件名)]``，立绘在前、差分在后。"""
    out = []
    if not group:
        return out
    if group.get("full"):
        out.append(("全身立绘", group["full"]))
    if group.get("bust"):
        out.append(("半身立绘", group["bust"]))
    for expr, fn in (group.get("exprs") or {}).items():
        out.append((f"全身·{expr}", fn))
    for expr, fn in (group.get("bust_exprs") or {}).items():
        out.append((f"半身·{expr}", fn))
    return out


def images_for(name, aliases, groups):
    """这个名字的（含别名）全部图片，别名来的会标注出来。"""
    found = []
    for key in [name] + [a for a in aliases if a and a != name]:
        group = groups.get(key)
        if not group:
            continue
        tag = "别名" if key != name else ""
        for label, fn in collect_images(group):
            found.append((f"{label}（{tag}）" if tag else label, fn, key))
    return found


def suspect_names(name, aliases, groups, cards=None):
    """名字对不上、但看着就是同一个人的图组（或没有图的同名卡）。

    只做「互相包含 / 括号变体」的弱判断，宁可漏报也不误认——这里只提示，不动文件。
    ``cards`` 是工程师的人物表（名字 → 卡片）：没有图但有设定的，说明是同一张
    卡的另一份，也该提示出来让人自己合并。
    """
    me = normalize_name(name)
    known = {normalize_name(name)} | {normalize_name(a) for a in aliases}
    mine = {normalize_name(v) for v in name_variants(name)}
    cards = cards or {}
    out = []
    for other in groups:
        other_norm = normalize_name(other)
        if not other_norm or other_norm in known:
            continue
        if not collect_images(groups.get(other)) \
                and not card_has_settings(cards.get(other) or {}):
            continue          # 既没图也没设定的空壳，交给 dedupe，不值得提示
        theirs = {normalize_name(v) for v in name_variants(other)}
        if other_norm in me or me in other_norm or (mine & theirs):
            out.append(other)
    return out


class _ThumbList(QListWidget):
    """一排缩略图；双击看大图。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setMovement(QListWidget.Movement.Static)
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setIconSize(_THUMB)
        self.setGridSize(_CELL)
        self.setSpacing(2)
        self.setWordWrap(True)
        self.setMaximumHeight(340)
        self.setStyleSheet(
            "QListWidget { background:transparent; border:none; outline:none;"
            f" font-family:'{FONT_UI}'; font-size:11px; color:{TEXT_SUB}; }}"
            f"QListWidget::item {{ border-radius:6px; }}"
            f"QListWidget::item:hover {{ background:{FLOAT}; }}"
            f"QListWidget::item:selected {{ background:{HAIRLINE}; color:{TEXT_MAIN}; }}")


class CharacterPreviewDialog(QDialog):
    """一个角色的设定 + 立绘 + 差分。"""

    def __init__(self, parent, editor, name):
        super().__init__(parent)
        self.editor = editor
        self.name = str(name or "").strip()
        self.setWindowTitle(f"人物预览 · {self.name or '未命名'}")
        self.setMinimumSize(860, 620)
        self.groups = character_groups(getattr(editor, "model", None),
                                       getattr(editor, "assets", None))
        self._thumbs = []            # 所有缩略图，刷新时清空
        self._asset_list = None      # 当前那一排缩略图（对单张图操作要用）
        self._matte_thread = None
        self._matte_file = ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 16, 22, 12)
        lay.setSpacing(10)
        lay.addLayout(self._build_head())

        body = QHBoxLayout()
        body.setSpacing(14)
        body.addWidget(self._build_card_column(), 0)
        body.addWidget(self._build_assets_column(), 1)
        lay.addLayout(body, 1)

        self._status = QLabel("")
        self._status.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:12px; color:{TEXT_SUB}; background:transparent;")
        self._status.setWordWrap(True)
        lay.addWidget(self._status)

        foot = QHBoxLayout()
        b_folder = QPushButton("打开素材文件夹")
        b_folder.setObjectName("btnGhost")
        b_folder.clicked.connect(self._open_folder)
        b_merge = QPushButton("合并同名空卡…")
        b_merge.setObjectName("btnGhost")
        b_merge.setToolTip("把「只出现过名字、没有任何设定」的重复条目并回同一个人")
        b_merge.clicked.connect(self._merge_duplicates)
        b_edit = QPushButton("编辑角色卡…")
        b_edit.setObjectName("btnPrimary")
        b_edit.clicked.connect(self._edit_card)
        b_close = QPushButton("关闭")
        b_close.setObjectName("btnGhost")
        b_close.clicked.connect(self.accept)
        foot.addWidget(b_folder)
        foot.addWidget(b_merge)
        foot.addStretch(1)
        foot.addWidget(b_edit)
        foot.addWidget(b_close)
        lay.addLayout(foot)

        self.reload()

    # -- 布局 -------------------------------------------------------------

    def _build_head(self):
        head = QHBoxLayout()
        entry = self._entry() or {}
        color = QColor(entry.get("color") or "#969CA4")
        title = QLabel(self.name or "（没有选中人物）")
        title.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:19px; font-weight:700;"
            f" color:{color.name()}; background:transparent;")
        head.addWidget(title)
        aliases = card_aliases(entry)
        if aliases:
            lab = QLabel("别名：" + " / ".join(aliases))
            lab.setStyleSheet(
                f"font-family:'{FONT_UI}'; font-size:12px; color:{TEXT_SUB};"
                " background:transparent;")
            head.addWidget(lab)
        head.addStretch(1)
        return head

    def _build_card_column(self):
        box = QFrame()
        box.setObjectName("panel")
        box.setFixedWidth(300)
        v = QVBoxLayout(box)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(6)
        head = QLabel("设定")
        head.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:12px; color:{ACCENT}; background:transparent;")
        v.addWidget(head)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        self._card_lay = QVBoxLayout(inner)
        self._card_lay.setContentsMargins(0, 0, 4, 0)
        self._card_lay.setSpacing(8)
        self._card_lay.addStretch(1)
        scroll.setWidget(inner)
        v.addWidget(scroll, 1)
        return box

    def _build_assets_column(self):
        box = QFrame()
        box.setObjectName("panel")
        v = QVBoxLayout(box)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(8)
        self._assets_head = QLabel("立绘与差分")
        self._assets_head.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:12px; color:{ACCENT}; background:transparent;")
        v.addWidget(self._assets_head)
        row = QHBoxLayout()
        row.setSpacing(6)
        self._b_matte = QPushButton("抠成透明 PNG")
        self._b_matte.setObjectName("btnGhost")
        self._b_matte.setToolTip("只把背景去掉，不重新生成、不花钱（选中一张图再点）")
        self._b_matte.clicked.connect(self._matte_selected)
        self._b_manual = QPushButton("手动扣除…")
        self._b_manual.setObjectName("btnGhost")
        self._b_manual.setToolTip("逐点圈出残留背景，扣成透明；支持撤销，保存时保留上一版备份")
        self._b_manual.clicked.connect(self._manual_erase_selected)
        self._b_repaint = QPushButton("交给画师重画…")
        self._b_repaint.setObjectName("btnGhost")
        self._b_repaint.setToolTip(
            "把这张当底图丢进画师：可以改描述、出多张、固定 seed 再挑")
        self._b_repaint.clicked.connect(self._repaint_selected)
        row.addWidget(self._b_matte)
        row.addWidget(self._b_manual)
        row.addWidget(self._b_repaint)
        row.addStretch(1)
        v.addLayout(row)
        self._assets_scroll = QScrollArea()
        self._assets_scroll.setWidgetResizable(True)
        self._assets_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._assets_inner = QWidget()
        self._assets_lay = QVBoxLayout(self._assets_inner)
        self._assets_lay.setContentsMargins(0, 0, 4, 4)
        self._assets_lay.setSpacing(6)
        self._assets_lay.addStretch(1)
        self._assets_scroll.setWidget(self._assets_inner)
        v.addWidget(self._assets_scroll, 1)
        return box

    # -- 数据 -------------------------------------------------------------

    def _entry(self):
        model = getattr(self.editor, "model", None)
        for c in getattr(model, "characters", []) or []:
            if str(c.get("name") or "") == self.name:
                return c
        return None

    def _card(self):
        return card_from_entry(self._entry() or {"name": self.name})

    def _cards(self):
        """人物表：名字 → 条目（提示「可能是同一个人」时要用设定来判断）。"""
        model = getattr(self.editor, "model", None)
        out = {}
        for c in getattr(model, "characters", []) or []:
            if isinstance(c, dict) and c.get("name"):
                out[str(c["name"])] = c
        return out

    def _clear(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def reload(self):
        """重画设定与素材（卡片改完、重新生成图之后调用）。"""
        self.groups = character_groups(getattr(self.editor, "model", None),
                                       getattr(self.editor, "assets", None))
        self._fill_card()
        self._fill_assets()

    def _fill_card(self):
        self._clear(self._card_lay)
        card = self._card()
        for key, label in _FIELD_LABELS:
            value = str(card.get(key) or "").strip()
            if not value:
                continue
            self._card_lay.addWidget(self._field(label, value))
        exprs = [str(x).strip() for x in (card.get("expressions") or []) if str(x).strip()]
        if exprs:
            self._card_lay.addWidget(self._field("表情", " / ".join(exprs)))
        if self._card_lay.count() == 0:
            hint = QLabel("这张卡还是空的。\n补上外观、想要什么、怕什么，画师才有依据；"
                          "也可以用「编辑角色卡…」从故事线同步。")
            hint.setWordWrap(True)
            hint.setStyleSheet(
                f"font-family:'{FONT_UI}'; font-size:12px; color:{TEXT_SUB};"
                " background:transparent;")
            self._card_lay.addWidget(hint)
        self._card_lay.addStretch(1)

    def _field(self, label, value):
        wrap = QWidget()
        w = QVBoxLayout(wrap)
        w.setContentsMargins(0, 0, 0, 0)
        w.setSpacing(1)
        cap = QLabel(label)
        cap.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:11px; color:{TEXT_SUB}; background:transparent;")
        body = QLabel(value)
        body.setWordWrap(True)
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:13px; color:{TEXT_MAIN}; background:transparent;")
        w.addWidget(cap)
        w.addWidget(body)
        return wrap

    def _fill_assets(self):
        selected = self._selected_file()
        self._clear(self._assets_lay)
        self._thumbs.clear()
        self._asset_list = None
        aliases = card_aliases(self._entry() or {})
        images = images_for(self.name, aliases, self.groups)
        if images:
            listw = _ThumbList(self)
            for label, fn, _key in images:
                self._add_thumb(listw, label, fn)
            listw.itemDoubleClicked.connect(lambda it: self._show_large(it))
            listw.itemSelectionChanged.connect(self._update_asset_actions)
            self._assets_lay.addWidget(listw)
            self._asset_list = listw
            for i in range(listw.count()):
                if listw.item(i).data(Qt.ItemDataRole.UserRole) == selected:
                    listw.setCurrentRow(i)
                    break
        else:
            hint = QLabel("这个角色还没有立绘。\n把画师里的「角色卡」选成它，"
                          "先生成一张站立基准图，再点「生成差分集…」。")
            hint.setWordWrap(True)
            hint.setStyleSheet(
                f"font-family:'{FONT_UI}'; font-size:12px; color:{TEXT_SUB};"
                " background:transparent;")
            self._assets_lay.addWidget(hint)

        suspects = suspect_names(self.name, aliases, self.groups, self._cards())
        if suspects:
            box = QLabel()
            box.setWordWrap(True)
            lines = []
            for other in suspects[:6]:
                count = len(collect_images(self.groups.get(other)))
                lines.append(f"「{other}」（{count} 张）" if count
                             else f"「{other}」（没有图）")
            box.setText("名字对不上、但可能是同一个人的：\n"
                        + "、".join(lines)
                        + "\n舞台按名字找图，名字对不上的图这条卡用不到；"
                          "没有图的多半是同一张卡的另一份，合并到这条卡上就好。")
            box.setStyleSheet(
                f"font-family:'{FONT_UI}'; font-size:12px; color:#D9A441;"
                f" background:{FLOAT}; border:1px solid {HAIRLINE}; border-radius:6px;"
                " padding:8px 10px;")
            self._assets_lay.addWidget(box)

        self._assets_lay.addStretch(1)
        full = [x for x in images if "立绘" in x[0]]
        exprs = [x for x in images if "立绘" not in x[0]]
        self._assets_head.setText(f"立绘与差分 · 立绘 {len(full)} 张、差分 {len(exprs)} 张")
        self._status.setText(
            f"全身立绘：{'有' if self._has('full') else '没有'}"
            f"　半身立绘：{'有' if self._has('bust') else '没有'}"
            f"　差分：{len(exprs)} 张"
            + ("　（别名来的图也算在内）" if len(images) and not self._only_self(images) else ""))
        self._update_asset_actions()

    # -- 对单张图的操作 -----------------------------------------------------

    def _selected_file(self):
        listw = getattr(self, "_asset_list", None)
        if listw is None:
            return ""
        # 点选和键盘选择走的不是同一个状态，两边都认一下
        item = (listw.selectedItems() or [None])[0] or listw.currentItem()
        return str(item.data(Qt.ItemDataRole.UserRole) or "") if item else ""

    def _update_asset_actions(self):
        filename = self._selected_file()
        has = bool(filename)
        idle = self._matte_thread is None
        for button in (self._b_matte, self._b_repaint):
            button.setEnabled(has and idle)
        png = filename.lower().endswith(".png")
        self._b_manual.setEnabled(has and idle and png)
        self._b_manual.setToolTip(
            "逐点圈出残留背景，扣成透明；支持撤销，保存时保留上一版备份"
            if not has or png else "手动扣除支持 PNG，请先将素材转换成透明 PNG。")
        if has and idle:
            self._status.setText(
                f"选中：{self._selected_file()}　双击看大图；"
                "「手动扣除…」可圈掉残留背景")

    def _manual_erase_selected(self):
        if self._matte_thread is not None:
            return
        filename = self._selected_file()
        assets = getattr(self.editor, "assets", None)
        if not filename or assets is None:
            return
        from plastic_memory.ui.polygon_erase import PolygonEraseDialog
        try:
            dialog = PolygonEraseDialog(self, assets.path("char", filename))
        except (OSError, ValueError) as exc:
            self._status.setText(f"无法手动扣除：{exc}")
            return
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.reload()
                message = f"{filename} 已保存手动扣除结果；上一版保留为同目录 .bak 备份。"
                self._status.setText(message)
                notify = getattr(self.editor, "say", None)
                if callable(notify):
                    notify(message)
        finally:
            dialog.deleteLater()

    def _expr_of(self, filename):
        """这张图对应哪个表情（立绘就是空）。"""
        for group in self._groups_of_mine():
            for key in ("exprs", "bust_exprs"):
                for expr, fn in (group.get(key) or {}).items():
                    if fn == filename:
                        return str(expr)
            for key in ("full", "bust"):
                if group.get(key) == filename:
                    return ""
        return ""

    def _matte_selected(self):
        """就地抠成透明 PNG：不重新生成，不花钱。"""
        if self._matte_thread is not None:
            return
        filename = self._selected_file()
        if not filename:
            return
        ok, note = matting_available()
        if not ok:
            QMessageBox.information(
                self, "还没有抠图引擎",
                (note or "抠图引擎没装。")
                + "\n\n去画师窗口里点「一键安装抠图引擎」，装完这里就能用了。")
            return
        assets = getattr(self.editor, "assets", None)
        path = assets.path("char", filename) if assets is not None else None
        if path is None or not path.is_file():
            self._status.setText("这张图已经不在素材库里了。")
            return
        self._b_matte.setEnabled(False)
        self._b_manual.setEnabled(False)
        self._b_repaint.setEnabled(False)
        self._status.setText(f"正在抠 {filename}…（第一次要加载模型，稍慢）")

        thread = QThread(self)
        worker = MattingWorker([path], "isnet-anime")
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progressed.connect(self._matte_progress)
        worker.done.connect(self._matte_finished)
        worker.failed.connect(self._matte_failed)
        worker.done.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.done.connect(worker.deleteLater)
        worker.failed.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._matte_thread_done)
        self._matte_thread = thread
        self._matte_file = filename
        MattingWorker._alive.append(worker)      # 持引用，别让 Python 侧回收
        MattingWorker._active.append(thread)     # 退出应用时等待它收尾
        thread.start()

    def _matte_progress(self, _done_n, _total, name):
        self._status.setText(f"正在抠 {name or self._matte_file}…")

    def _matte_finished(self, ok_n, skip_n, fail_n):
        filename = self._matte_file
        if ok_n:
            self._status.setText(f"{filename} 已经抠成透明 PNG 了。")
            notify = getattr(self.editor, "say", None)
            if callable(notify):
                notify(f"{filename} 抠成透明 PNG 了。")
        elif skip_n:
            self._status.setText(f"{filename} 本来就是透明的，没动它。")
        else:
            self._status.setText(f"{filename} 抠图没成功，可以再试一次。")
        self.reload()

    def _matte_failed(self, message):
        self._status.setText(f"抠图失败：{message}")
        self.reload()

    def _matte_thread_done(self):
        thread = self._matte_thread
        if thread in MattingWorker._active:
            MattingWorker._active.remove(thread)
        self._matte_thread = None
        self._matte_file = ""
        self._update_asset_actions()

    def _repaint_selected(self):
        """把这张丢进画师当底图：改描述、出多张、固定 seed 都行。"""
        if self._matte_thread is not None:
            return
        filename = self._selected_file()
        if not filename:
            return
        try:
            from plastic_memory.ui.ai_dialogs import PainterDialog   # 延迟导入防循环
        except Exception:
            return
        try:
            PainterDialog(self, self.editor, prefill={
                "char": self.name, "base": filename, "expr": self._expr_of(filename),
            }).exec()
        finally:
            self.reload()

    def _has(self, key):
        for group in self._groups_of_mine():
            if group.get(key):
                return True
        return False

    def _groups_of_mine(self):
        aliases = card_aliases(self._entry() or {})
        out = []
        for key in [self.name] + aliases:
            group = self.groups.get(key)
            if group:
                out.append(group)
        return out

    def _only_self(self, images):
        return all(key == self.name for _label, _fn, key in images)

    def _add_thumb(self, listw, label, filename):
        assets = getattr(self.editor, "assets", None)
        pix = None
        if assets is not None:
            try:
                pix = assets.thumbnail("char", filename, 220) or assets.pixmap("char", filename)
            except Exception:
                pix = None
        if pix is None or pix.isNull():
            try:
                pix = QPixmap(str(assets.path("char", filename))) if assets else QPixmap()
            except Exception:
                pix = QPixmap()
        item = QListWidgetItem()
        if pix is not None and not pix.isNull():
            item.setIcon(QIcon(pix.scaled(_THUMB, Qt.AspectRatioMode.KeepAspectRatio,
                                          Qt.TransformationMode.SmoothTransformation)))
        item.setText(label)
        item.setToolTip(filename)
        item.setData(Qt.ItemDataRole.UserRole, filename)
        item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
        listw.addItem(item)
        self._thumbs.append(item)

    def _show_large(self, item):
        filename = item.data(Qt.ItemDataRole.UserRole)
        assets = getattr(self.editor, "assets", None)
        if not filename or assets is None:
            return
        try:
            pix = assets.pixmap("char", filename)
        except Exception:
            pix = None
        if pix is None or pix.isNull():
            return
        dlg = _ImageView(self, pix, filename)
        dlg.exec()

    def _open_folder(self):
        assets = getattr(self.editor, "assets", None)
        if assets is None:
            return
        try:
            os.startfile(str(assets.dir("char")))     # Windows：资源管理器
        except Exception:
            pass

    def _merge_duplicates(self):
        model = getattr(self.editor, "model", None)
        if model is None:
            return
        pairs = dedupe_characters(model, dry_run=True)
        if not pairs:
            QMessageBox.information(
                self, "合并同名空卡",
                "没有找到可以合并的空卡（只出现过名字、没有任何设定的那种）。")
            return
        listing = "\n".join(f"「{a}」→「{b}」" for a, b in pairs[:12])
        ret = QMessageBox.question(
            self, "合并同名空卡",
            f"这些条目只有名字、没有任何设定，会被并成同一个人的别名：\n\n{listing}\n\n"
            "合并后删掉空卡，立绘和差分仍然挂在主名下面。要继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if ret != QMessageBox.StandardButton.Yes:
            return
        dedupe_characters(model)
        refresh = getattr(self.editor, "refresh_characters", None)
        if callable(refresh):
            refresh()
        self.groups = character_groups(model, getattr(self.editor, "assets", None))
        if not any(str(c.get("name") or "") == self.name for c in model.characters):
            # 选中的这张就是被并掉的空卡：跟着跳到主名
            for alias, main in pairs:
                if alias == self.name:
                    self.name = main
                    self.setWindowTitle(f"人物预览 · {main}")
                    break
        self._status.setText("已合并：" + "、".join(a for a, _b in pairs))
        self.reload()

    def _edit_card(self):
        try:
            from plastic_memory.ui.character_cards import CharacterCardDialog
        except Exception:
            return
        dlg = CharacterCardDialog(self, self.editor, select=self.name)
        dlg.exec()
        self.reload()


class _ImageView(QDialog):
    """看大图：按窗口缩放，不放大小图。"""

    def __init__(self, parent, pixmap, title=""):
        super().__init__(parent)
        self._pixmap = pixmap
        self.setWindowTitle(title or "看图")
        self.resize(min(pixmap.width() + 40, 980), min(pixmap.height() + 60, 900))
        self._label = QLabel()
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 8, 8, 8)
        v.addWidget(self._label)
        self._fit()

    def _fit(self):
        area = self._label.size()
        if area.width() <= 0 or area.height() <= 0:
            return
        self._label.setPixmap(self._pixmap.scaled(
            area, Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()
