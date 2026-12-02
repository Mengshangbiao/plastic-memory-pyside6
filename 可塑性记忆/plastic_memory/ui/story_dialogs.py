"""Story text, segment properties, choices, and conditions."""

from plastic_memory.constants import (
    FLOAT,
    FONT_UI,
    HAIRLINE,
    NARRATOR,
    PANEL,
    TEXT_DIM,
    TEXT_MAIN,
)
from plastic_memory.core.graph import choice_tag_index, node_tag, sibling_options
from plastic_memory.core.stage import default_event_props
from plastic_memory.qt import (
    QCheckBox,
    QColor,
    QComboBox,
    QDialog,
    QEvent,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    Qt,
)


def _no_default(btn):
    """摘掉对话框按钮的 autoDefault：QLineEdit 会把回车 ignore 后传回对话框，
    若存在默认按钮会被点击→accept()→误关窗口（回车应只完成本段）。"""
    btn.setAutoDefault(False)
    btn.setDefault(False)
    return btn


class TextEditorDialog(QDialog):
    """剧情文本编辑器（设计文档 4.4）：人物:文本 逐段编写。

    流程：先选人物（旁白或已建人物）→ 行首出现「所选人物：」→ 冒号后
    编写该段文本 → 回车完成本段 → 继续选下一位人物重复，或完成编辑退出。
    左侧段落列表支持右键再编辑/插入/删除/上移下移；双击段落可直接载入修改。
    """

    def __init__(self, parent, editor, nid):
        super().__init__(parent)
        self.editor = editor
        self.model = editor.model
        self.nid = nid
        node = self.model.nodes[nid]
        self.setWindowTitle(f"剧情编辑 · {node['label']}")
        self.setMinimumSize(720, 480)
        self.segments = [dict(s) for s in node.get("segments", [])]
        self._editing = None            # 正在修改的段落下标（None＝新段）

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 16)
        lay.setSpacing(12)

        head = QHBoxLayout()
        t = QLabel(node["label"])
        t.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:17px; font-weight:700; color:{TEXT_MAIN};")
        tag = QLabel("逐段编写 · 回车完成本段")
        tag.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:11px; color:#5C636B;")
        head.addWidget(t)
        head.addStretch(1)
        head.addWidget(tag)
        lay.addLayout(head)

        mid = QSplitter(Qt.Orientation.Horizontal)
        mid.setHandleWidth(10)

        # 左：已写段落列表
        lv = QVBoxLayout()
        lv.setSpacing(6)
        lt = QLabel("已写段落（右键管理 · 双击再编辑）")
        lt.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4;")
        self._list = QListWidget()
        self._list.setMinimumWidth(230)
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._para_menu)
        self._list.itemDoubleClicked.connect(self._load_for_edit)
        self._list.setStyleSheet(
            f"QListWidget {{ background:{PANEL}; border:1px solid {HAIRLINE};"
            " border-radius:4px; outline:none; font-family:'Microsoft YaHei UI';"
            f" font-size:13px; color:{TEXT_MAIN}; }}"
            f"QListWidget::item {{ height:42px; padding-left:10px; border-radius:4px; }}"
            f"QListWidget::item:hover {{ background:{FLOAT}; }}"
            f"QListWidget::item:selected {{ background:{HAIRLINE}; }}")
        lv.addWidget(lt)
        lv.addWidget(self._list, 1)
        left_w = QWidget()
        left_w.setLayout(lv)
        mid.addWidget(left_w)

        # 右：编写区
        rv = QVBoxLayout()
        rv.setSpacing(10)
        pick = QHBoxLayout()
        pick.setSpacing(8)
        lab = QLabel("这一段由谁来讲：")
        lab.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:13px; color:{TEXT_MAIN};")
        self._combo = QComboBox()
        self._btn_newc = QPushButton("＋ 新建人物")
        self._btn_newc.setObjectName("btnGhost")
        _no_default(self._btn_newc)
        pick.addWidget(lab)
        pick.addWidget(self._combo, 1)
        pick.addWidget(self._btn_newc)
        self._who = QLabel("所选人物：旁白")
        self._who.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:14px; font-weight:700; color:#969CA4;")
        self._input = QLineEdit()
        self._input.setPlaceholderText("在冒号后面写下这一段……（回车完成本段）")
        tip = QLabel("回车＝完成本段（窗口不会关闭，可继续写下一段）；想换人就回上方重选。\n全部写完后点「完成编辑」进入演出编辑。旁白无需建人物，随时可用。")
        tip.setWordWrap(True)
        tip.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:11px; color:#5C636B;")
        rv.addLayout(pick)
        rv.addWidget(self._who)
        rv.addWidget(self._input)
        rv.addWidget(tip)
        rv.addStretch(1)
        right_w = QWidget()
        right_w.setLayout(rv)
        mid.addWidget(right_w)
        mid.setStretchFactor(1, 1)
        mid.setSizes([300, 430])
        lay.addWidget(mid, 1)

        btns = QHBoxLayout()
        b_drop = QPushButton("放弃更改")
        b_drop.setObjectName("btnGhost")
        b_drop.clicked.connect(self.reject)
        b_done = QPushButton("完成编辑，进入演出 →")
        b_done.setObjectName("btnPrimary")
        b_done.clicked.connect(self.accept)
        _no_default(b_drop)
        _no_default(b_done)
        btns.addStretch(1)
        btns.addWidget(b_drop)
        btns.addWidget(b_done)
        lay.addLayout(btns)

        self._combo.currentIndexChanged.connect(self._sync_who)
        self._input.returnPressed.connect(self._commit)
        self._btn_newc.clicked.connect(self._new_character)
        # 回车保险丝：过滤器吞掉输入框上的 Return/Enter，防止传回对话框触发关窗
        self._input.installEventFilter(self)
        self._rebuild_combo()
        self._refresh_list()
        self._input.setFocus()

    def eventFilter(self, obj, ev):
        if obj is self._input and ev.type() == QEvent.Type.KeyPress \
                and ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._commit()
            return True          # 吞下回车，不让对话框把它当成「关窗」
        return super().eventFilter(obj, ev)

    # -- 控件联动 ---------------------------------------------------------
    def _rebuild_combo(self, keep=None):
        self._combo.blockSignals(True)
        self._combo.clear()
        self._combo.addItem(NARRATOR)
        for c in self.model.characters:
            self._combo.addItem(c["name"])
        self._combo.blockSignals(False)
        if keep:
            i = self._combo.findText(keep)
            if i >= 0:
                self._combo.setCurrentIndex(i)
        self._sync_who()

    def _sync_who(self, *_):
        name = self._combo.currentText() or NARRATOR
        color = self.model.character_color(name)
        suffix = f"　（正在修改第 {self._editing + 1} 段）" if self._editing is not None else ""
        self._who.setText(f"所选人物：{name}{suffix}")
        self._who.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:14px; font-weight:700; color:{color};")

    def _refresh_list(self):
        self._list.clear()
        for seg in self.segments:
            txt = seg["text"]
            show = txt if len(txt) <= 20 else txt[:20] + "…"
            it = QListWidgetItem(f"{seg['char']}：{show}")
            it.setForeground(QColor(self.model.character_color(seg["char"])))
            self._list.addItem(it)
        if not self.segments:
            it = QListWidgetItem("（还没有段落，从右侧开始第一段）")
            it.setForeground(QColor(TEXT_DIM))
            self._list.addItem(it)

    # -- 编写动作 ---------------------------------------------------------
    def _commit(self):
        text = self._input.text().strip()
        if not text:
            return
        char = self._combo.currentText() or NARRATOR
        if self._editing is not None:
            # 再编辑：只改人物与文本，保留这段已有的演出/背景音/字号等设置
            self.segments[self._editing].update({"char": char, "text": text})
            self._editing = None
        else:
            self.segments.append({"char": char, "text": text})
        self._input.clear()
        self._refresh_list()
        self._sync_who()
        self._input.setFocus()

    def _load_for_edit(self, item):
        i = self._list.row(item)
        if not (0 <= i < len(self.segments)):
            return
        seg = self.segments[i]
        self._editing = i
        self._rebuild_combo(keep=seg["char"])
        self._input.setText(seg["text"])
        self._sync_who()
        self._input.setFocus()

    def _para_menu(self, pos):
        item = self._list.itemAt(pos)
        if item is None:
            return
        i = self._list.row(item)
        if not (0 <= i < len(self.segments)):
            return
        menu = QMenu(self)
        menu.addAction("再编辑这一段").triggered.connect(
            lambda: self._load_for_edit(self._list.item(i)))
        menu.addAction("在上方插入新段").triggered.connect(lambda: self._insert_above(i))
        menu.addAction("删除这一段").triggered.connect(lambda: self._remove_seg(i))
        menu.addAction("上移").triggered.connect(lambda: self._move(i, -1))
        menu.addAction("下移").triggered.connect(lambda: self._move(i, 1))
        menu.exec(self._list.mapToGlobal(pos))

    def _insert_above(self, i):
        self.segments.insert(i, {"char": NARRATOR, "text": ""})
        self._refresh_list()
        self._load_for_edit(self._list.item(i))

    def _remove_seg(self, i):
        del self.segments[i]
        if self._editing == i:
            self._editing = None
        elif self._editing is not None and self._editing > i:
            self._editing -= 1
        self._refresh_list()
        self._sync_who()

    def _move(self, i, d):
        j = i + d
        if not (0 <= j < len(self.segments)):
            return
        self.segments[i], self.segments[j] = self.segments[j], self.segments[i]
        self._refresh_list()
        self._list.setCurrentRow(j)

    def _new_character(self):
        name, ok = QInputDialog.getText(self, "新建人物", "给人物起个名字：")
        name = (name or "").strip()
        if not ok or not name:
            return
        if name == NARRATOR or any(c["name"] == name for c in self.model.characters):
            QMessageBox.warning(self, "新建人物", "这个名字已经存在（或与旁白冲突）。")
            return
        self.model.add_character(name)
        self.editor.refresh_characters()
        self._rebuild_combo(keep=name)
        self.editor.mark_dirty()

    def accept(self):
        node = self.model.nodes[self.nid]
        node["segments"] = self.segments
        self.editor.mark_dirty()
        self.editor.say(f"剧情已保存到 {node['label']}（{len(self.segments)} 段）")
        super().accept()


class SegTextEditDialog(QDialog):
    """总览里右键「再编辑这段文本」：人物 + 文本。"""

    def __init__(self, parent, model, seg):
        super().__init__(parent)
        self.setWindowTitle("再编辑这段文本")
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 14)
        lay.setSpacing(10)
        h = QHBoxLayout()
        h.addWidget(QLabel("人物："))
        self._who = QComboBox()
        self._who.addItem(NARRATOR)
        for c in model.characters:
            self._who.addItem(c["name"])
        i = self._who.findText(seg.get("char", NARRATOR))
        if i >= 0:
            self._who.setCurrentIndex(i)
        h.addWidget(self._who, 1)
        lay.addLayout(h)
        self._text = QTextEdit()
        self._text.setPlainText(seg.get("text", ""))
        self._text.setMinimumHeight(120)
        lay.addWidget(self._text)
        box = QHBoxLayout()
        b_cancel = QPushButton("取消")
        b_cancel.setObjectName("btnGhost")
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("确定")
        b_ok.setObjectName("btnPrimary")
        b_ok.clicked.connect(self.accept)
        box.addStretch(1)
        box.addWidget(b_cancel)
        box.addWidget(b_ok)
        lay.addLayout(box)

    def values(self):
        return self._who.currentText() or NARRATOR, self._text.toPlainText().strip()


class SegPropsDialog(QDialog):
    """段落属性（文本右键）：背景音乐 / 文字出现速度与大小 / 人物音。"""

    def __init__(self, parent, editor, node, seg):
        super().__init__(parent)
        self.setWindowTitle(f"段落属性 · {node['label']}")
        self.setMinimumWidth(360)
        assets = editor.assets
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 14)
        lay.setSpacing(10)
        form = QFormLayout()
        form.setSpacing(10)

        self._bgm = QComboBox()
        self._bgm.addItem("延续上一段")           # userData "continue"
        self._bgm.addItem("无音乐")               # "none"
        for name in assets.list("bgm"):
            self._bgm.addItem(name)
        cur = seg.get("bgm", "continue")
        if cur == "continue":
            self._bgm.setCurrentIndex(0)
        elif cur == "none":
            self._bgm.setCurrentIndex(1)
        else:
            i = self._bgm.findText(cur)
            self._bgm.setCurrentIndex(max(0, i))
        form.addRow("背景音乐：", self._bgm)

        self._speed = QComboBox()
        self._speed.addItem("默认（跟随设置）")
        for label, v in (("很慢", 10), ("慢", 30), ("中", 50), ("快", 75), ("飞快", 95)):
            self._speed.addItem(label, v)
        sp = seg.get("text_speed")
        if sp is None:
            self._speed.setCurrentIndex(0)
        else:
            best, bi = 1e9, 0
            for i in range(1, self._speed.count()):
                d = abs(self._speed.itemData(i) - sp)
                if d < best:
                    best, bi = d, i
            self._speed.setCurrentIndex(bi)
        form.addRow("文字速度：", self._speed)

        self._size = QSpinBox()
        self._size.setRange(20, 72)
        self._size.setValue(int(seg.get("font_size") or 34))
        form.addRow("文字大小：", self._size)

        self._voice = QComboBox()
        self._voice.addItem("（无）")
        for name in assets.list("voice"):
            self._voice.addItem(name)
        i = self._voice.findText(seg.get("voice") or "")
        self._voice.setCurrentIndex(max(0, i))
        form.addRow("人物音：", self._voice)
        lay.addLayout(form)

        note = QLabel("背景音乐默认延续上一段；上一段没有音乐则也无音乐。\n"
                      "段落背景音优先级高于整个事件的背景音。")
        note.setWordWrap(True)
        note.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#969CA4;")
        lay.addWidget(note)

        box = QHBoxLayout()
        b_cancel = QPushButton("取消")
        b_cancel.setObjectName("btnGhost")
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("确定")
        b_ok.setObjectName("btnPrimary")
        b_ok.clicked.connect(self.accept)
        box.addStretch(1)
        box.addWidget(b_cancel)
        box.addWidget(b_ok)
        lay.addLayout(box)

    def apply_to(self, seg):
        i = self._bgm.currentIndex()
        seg["bgm"] = "continue" if i == 0 else ("none" if i == 1 else self._bgm.currentText())
        seg["text_speed"] = None if self._speed.currentIndex() == 0 else self._speed.itemData(
            self._speed.currentIndex())
        seg["font_size"] = self._size.value()
        seg["voice"] = "" if self._voice.currentIndex() == 0 else self._voice.currentText()


class EventPropsDialog(QDialog):
    """事件/结局右键属性：背景图（可模糊化）、转场与整段音效。"""

    def __init__(self, parent, editor, node):
        super().__init__(parent)
        self.setWindowTitle(f"{node['label']} · 背景、转场与音效")
        self.setMinimumWidth(360)
        assets = editor.assets
        ep = node.get("event_props") or default_event_props()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 14)
        lay.setSpacing(10)
        form = QFormLayout()
        form.setSpacing(10)

        self._bg = QComboBox()
        self._bg.addItem("（无）")
        for name in assets.list("bg"):
            self._bg.addItem(name)
        self._bg.setCurrentIndex(max(0, self._bg.findText(ep.get("bg") or "")))
        form.addRow("背景图：", self._bg)

        self._blur = QCheckBox("对背景图片进行模糊化处理")
        self._blur.setChecked(bool(ep.get("blur")))
        form.addRow("", self._blur)

        self._blackout = QCheckBox("黑屏后切换场景（遮住人物退场）")
        self._blackout.setChecked(bool(ep.get("blackout")))
        self._blackout.setToolTip(
            "进入这个节点时先压黑，再换背景/人物，最后淡入新场景。\n"
            "适合节点之间人物要大换位、或退场比较生硬的地方。")
        form.addRow("", self._blackout)

        self._click = QComboBox()
        self._click.addItem("（无）")
        for name in assets.list("click"):
            self._click.addItem(name)
        self._click.setCurrentIndex(max(0, self._click.findText(ep.get("click") or "")))
        form.addRow("点击音：", self._click)

        self._bgm = QComboBox()
        self._bgm.addItem("（无）")
        for name in assets.list("bgm"):
            self._bgm.addItem(name)
        self._bgm.setCurrentIndex(max(0, self._bgm.findText(ep.get("bgm") or "")))
        form.addRow("背景音：", self._bgm)
        lay.addLayout(form)

        note = QLabel("背景音对这一整段文本生效；单段文本自己设置的背景音优先级更高。"
                      "黑屏转场作用在每次进入这个节点时。")
        note.setWordWrap(True)
        note.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#969CA4;")
        lay.addWidget(note)

        box = QHBoxLayout()
        b_cancel = QPushButton("取消")
        b_cancel.setObjectName("btnGhost")
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("确定")
        b_ok.setObjectName("btnPrimary")
        b_ok.clicked.connect(self.accept)
        box.addStretch(1)
        box.addWidget(b_cancel)
        box.addWidget(b_ok)
        lay.addLayout(box)

    def apply_to(self, node):
        ep = node.get("event_props")
        if not isinstance(ep, dict):
            ep = default_event_props()
            node["event_props"] = ep
        ep["bg"] = "" if self._bg.currentIndex() == 0 else self._bg.currentText()
        ep["blur"] = self._blur.isChecked()
        ep["click"] = "" if self._click.currentIndex() == 0 else self._click.currentText()
        ep["bgm"] = "" if self._bgm.currentIndex() == 0 else self._bgm.currentText()
        ep["blackout"] = self._blackout.isChecked()


class ChoiceEditDialog(QDialog):
    """选项编辑（双击选项）：提问文本（同步整组）+ 按钮文字（仅本选项）。

    ① 提问文本（choice_text）：选项出现时显示在对话框里的问题；
       由同一事件连出的全部选项共用，保存后自动同步整组——改一处即可。
    ② 按钮文字（btn_text）：只属于这个选项，显示在选项按钮上；
       留空则显示选项编号（如 O01）。
    """

    def __init__(self, parent, model, nid):
        super().__init__(parent)
        node = model.nodes[nid]
        self.setWindowTitle(f"选项编辑 · {node['label']}")
        self.setMinimumWidth(470)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 24, 14)
        lay.setSpacing(8)

        # ① 提问文本（整组共用）
        h1 = QLabel("① 提问文本 —— 选项出现时，对话框里显示的问题")
        h1.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:13px; font-weight:700; color:{TEXT_MAIN};")
        lay.addWidget(h1)
        self._q = QTextEdit()
        self._q.setPlainText(node.get("choice_text", ""))
        self._q.setPlaceholderText("例：要跟上去吗？")
        self._q.setMinimumHeight(96)
        lay.addWidget(self._q)
        sibs = sibling_options(model, nid)
        names = [model.nodes[s]["label"] for s in sibs]
        if len(sibs) > 1:
            show = "、".join(names[:4]) + ("…" if len(names) > 4 else "")
            sync_text = (f"这段提问整组共用（本组 {len(sibs)} 个选项：{show}）。\n"
                         "保存后自动同步到全部同级选项——在这里改一次，整组一起变。")
        else:
            sync_text = "这段提问会显示在选项出现时的对话框顶部。"
        note1 = QLabel(sync_text)
        note1.setWordWrap(True)
        note1.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#969CA4;")
        lay.addWidget(note1)

        lay.addSpacing(6)
        # ② 按钮文字（仅本选项）
        h2 = QLabel("② 按钮文字 —— 只属于这个选项，显示在选项按钮上")
        h2.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:13px; font-weight:700; color:{TEXT_MAIN};")
        lay.addWidget(h2)
        self._btn = QLineEdit()
        self._btn.setText(node.get("btn_text", ""))
        self._btn.setPlaceholderText(f"留空则显示选项编号（如 {node['label']}）")
        lay.addWidget(self._btn)

        note = QLabel("出现条件（需先选过哪些编号才出现）请右键选项 →「出现条件…」。")
        note.setWordWrap(True)
        note.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#5C636B;")
        lay.addWidget(note)

        box = QHBoxLayout()
        b_cancel = QPushButton("取消")
        b_cancel.setObjectName("btnGhost")
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("确定" if len(sibs) == 1 else "确定 · 同步整组提问")
        b_ok.setObjectName("btnPrimary")
        b_ok.clicked.connect(self.accept)
        _no_default(b_cancel)
        _no_default(b_ok)
        box.addStretch(1)
        box.addWidget(b_cancel)
        box.addWidget(b_ok)
        lay.addLayout(box)

    def question_text(self):
        return self._q.toPlainText().strip()

    def button_text(self):
        return self._btn.text().strip()


class ChoiceCondDialog(QDialog):
    """选项右键：出现条件（需要先被选过的选项编号，全部满足才出现）。"""

    def __init__(self, parent, editor, node):
        super().__init__(parent)
        self.setWindowTitle(f"出现条件 · {node['label']}")
        self.setMinimumSize(380, 340)
        self.model = editor.model
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 14)
        lay.setSpacing(10)

        tip = QLabel("勾选的编号对应选项先前都被选过后，这个选项才会出现；\n"
                     "不勾任何编号则始终出现。\n"
                     "提问与按钮文字请双击选项编辑（提问会同步整组）。")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4;")
        lay.addWidget(tip)

        self._list = QListWidget()
        req = set(node.get("require") or [])
        tags = choice_tag_index(self.model)
        selected = {nid for tag in req for nid in tags.get(tag, ())
                    if len(tags[tag]) == 1}
        for nid, n in sorted(self.model.nodes.items(), key=lambda kv: kv[1]["label"]):
            if n["type"] != "选项":
                continue
            tag = node_tag(self.model, nid)
            btn = (n.get("btn_text") or "").strip()
            # 显示选项自己的按钮文字：勾选时看得清勾的是哪个选项
            label = f"{n['label']}（编号 {tag}）"
            if btn:
                label += f" ·「{btn}」"
            it = QListWidgetItem(label)
            it.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            it.setCheckState(Qt.CheckState.Checked if nid in selected else Qt.CheckState.Unchecked)
            it.setData(Qt.ItemDataRole.UserRole, tag)
            self._list.addItem(it)
        # 不可解析的旧条件保留为勾选行，避免仅打开对话框就把限制清空。
        for tag in sorted(req):
            if len(tags.get(tag, ())) == 1:
                continue
            it = QListWidgetItem(f"旧编号 {tag}（不存在或有歧义，请重新选择）")
            it.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            it.setCheckState(Qt.CheckState.Checked)
            it.setData(Qt.ItemDataRole.UserRole, tag)
            self._list.addItem(it)
        # 红色醒目：勾选行红字+左侧红条（需求：勾选框太暗看不清）
        self._list.setStyleSheet(
            f"QListWidget {{ background:{PANEL}; border:1px solid {HAIRLINE};"
            " border-radius:4px; outline:none; font-family:'Microsoft YaHei UI';"
            f" font-size:13px; color:{TEXT_MAIN}; }}"
            "QListWidget::item { height:44px; padding-left:12px; border-radius:4px;"
            " border-left:3px solid rgba(255,92,92,0.28); }"
            "QListWidget::item:hover { background:rgba(255,92,92,0.06); }"
            "QListWidget::item:checked { color:#FF8A8A; font-weight:600;"
            " border-left-color:#FF5C5C; background:rgba(255,92,92,0.10); }"
            "QListWidget::indicator:unchecked { border:1px solid #FF5C5C;"
            " border-radius:3px; background:rgba(255,92,92,0.10); }"
            "QListWidget::indicator:checked { border:1px solid #FF5C5C;"
            " border-radius:3px; background:#FF5C5C; }")
        lay.addWidget(self._list, 1)

        box = QHBoxLayout()
        b_cancel = QPushButton("取消")
        b_cancel.setObjectName("btnGhost")
        b_cancel.clicked.connect(self.reject)
        b_ok = QPushButton("确定")
        b_ok.setObjectName("btnPrimary")
        b_ok.clicked.connect(self.accept)
        box.addStretch(1)
        box.addWidget(b_cancel)
        box.addWidget(b_ok)
        lay.addLayout(box)

    def selected_tags(self):
        tags = []
        for i in range(self._list.count()):
            it = self._list.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                tags.append(it.data(Qt.ItemDataRole.UserRole))
        return tags
