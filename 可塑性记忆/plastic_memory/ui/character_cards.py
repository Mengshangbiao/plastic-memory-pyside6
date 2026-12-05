"""角色卡：人物设定的编辑与展示，编剧、导演、画师共用的同一份数据。"""

from plastic_memory.ai.cards import (
    blank_card,
    card_brief,
    card_from_entry,
    card_summary,
    card_to_entry,
    merge_cast_into_model,
    parse_cast_md,
)
from plastic_memory.ai.client import ai_outline_md_path
from plastic_memory.constants import ACCENT, FONT_UI, HAIRLINE, NARRATOR, PANEL, TEXT_MAIN
from plastic_memory.qt import (
    QAudioOutput,
    QBrush,
    QColor,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMediaPlayer,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStyle,
    QTextEdit,
    QUrl,
    QVBoxLayout,
    QWidget,
    Qt,
    _HAS_AUDIO,
    _qt_alive,
)

from plastic_memory.services import tts

from plastic_memory.ui.input_guard import InputGuard

STYLES = ("日系赛璐璐", "清透水彩", "厚涂", "电影感")


class CharacterCardPage(QWidget):
    """角色卡页面：左列选人物，右列改设定。

    卡片直接写在工程的 ``characters`` 里（跟着 project.json 走），
    所以画师、导演、编剧读到的是同一份外观，不会各画各的。
    """

    def __init__(self, parent, editor, select=None, on_back=None):
        super().__init__(parent)
        self.editor = editor
        self._on_back = on_back
        self.setMinimumSize(800, 660)
        self._cards = {}                 # 名字 -> 卡片（界面草稿）
        self._current = None             # 当前编辑中的名字
        self._loading = False
        self._ignore_commit = False      # 重建列表时不把旧表单写回新卡片

        # 配音试听：合成在后台线程，播放在页面自己的一条音频通道上
        self._voice_worker = None
        self._install_worker = None
        self._player = None
        self._audio = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(48, 32, 48, 24)
        lay.setSpacing(14)

        # 顶部返回按钮
        head_top = QHBoxLayout()
        b_back = QPushButton("← 返回")
        b_back.setObjectName("btnGhost")
        b_back.clicked.connect(self._go_back)
        head_top.addWidget(b_back)
        head_top.addStretch(1)
        lay.addLayout(head_top)

        head = QHBoxLayout()
        t = QLabel("角色卡")
        t.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:18px; font-weight:700; color:{TEXT_MAIN};")
        sub = QLabel("外观写到能照着画，画师出图才会前后一致。")
        sub.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#5C636B;")
        head.addWidget(t)
        head.addStretch(1)
        head.addWidget(sub)
        lay.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(12)

        # -- 左：人物列表 ---------------------------------------------------
        left = QVBoxLayout()
        left.setSpacing(6)
        self._list = QListWidget()
        self._list.setFixedWidth(190)
        self._list.setStyleSheet(
            f"QListWidget {{ background:{PANEL}; border:1px solid {HAIRLINE};"
            " border-radius:4px; outline:none; font-family:'Microsoft YaHei UI';"
            f" font-size:12px; color:{TEXT_MAIN}; }}"
            "QListWidget::item { height:28px; padding-left:8px; border-radius:3px; }"
            "QListWidget::item:selected { background:#3A2B33; }")
        self._list.currentRowChanged.connect(self._on_pick)
        left.addWidget(self._list, 1)
        row = QHBoxLayout()
        self._b_new = QPushButton("＋ 新建")
        self._b_new.setObjectName("btnGhost")
        self._b_new.clicked.connect(self._new_character)
        self._b_rename = QPushButton("改名")
        self._b_rename.setObjectName("btnGhost")
        self._b_rename.setToolTip(
            "台词说话人、舞台上的立绘与差分、素材文件名一起改成新名字")
        self._b_rename.clicked.connect(self._rename_character)
        self._b_del = QPushButton("删除")
        self._b_del.setObjectName("btnGhost")
        self._b_del.clicked.connect(self._delete_character)
        row.addWidget(self._b_new)
        left.addLayout(row)
        row2 = QHBoxLayout()
        row2.addWidget(self._b_rename)
        row2.addWidget(self._b_del)
        left.addLayout(row2)
        body.addLayout(left)

        # -- 右：设定表单（滚动区：小窗口也能上下翻，不把预览框压扁） ---------
        right = QVBoxLayout()
        right.setSpacing(8)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        inner = QWidget()
        inner.setObjectName("cardScrollBody")
        inner.setStyleSheet("QWidget#cardScrollBody { background: transparent; }")
        box = QVBoxLayout(inner)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        scroll.setWidget(inner)
        panel = QFrame()
        panel.setObjectName("panel")
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(12, 10, 12, 10)
        pv.setSpacing(8)
        form = QFormLayout()
        form.setSpacing(8)
        self._role = QLineEdit()
        self._role.setPlaceholderText("一句话身份，例如：工坊首席讲解员")
        form.addRow("身份：", self._role)
        self._appearance = QTextEdit()
        self._appearance.setMinimumHeight(84)
        self._appearance.setPlaceholderText(
            "发色与发型、瞳色、体型、常服、随身标志物……写到能照着画")
        form.addRow("外观：", self._appearance)
        self._want = QLineEdit()
        form.addRow("想要：", self._want)
        self._fear = QLineEdit()
        form.addRow("怕：", self._fear)
        self._line = QLineEdit()
        form.addRow("底线：", self._line)
        self._exprs = QLineEdit()
        self._exprs.setPlaceholderText("用、或逗号分隔，例如：得意、炸毛、心虚、困")
        form.addRow("表情：", self._exprs)
        self._style = QComboBox()
        self._style.setEditable(True)
        for s in STYLES:
            self._style.addItem(s, s)
        form.addRow("画风：", self._style)
        pv.addLayout(form)

        # -- 声音：给这张卡挑一个预设音色，试听一句 ---------------------------
        rule = QFrame()
        rule.setFrameShape(QFrame.Shape.HLine)
        rule.setStyleSheet("color:#262B33;")
        pv.addWidget(rule)
        sound = QFormLayout()
        sound.setSpacing(6)
        voice_row = QHBoxLayout()
        voice_row.setSpacing(6)
        self._voice = QComboBox()
        self._voice.setToolTip("这个人物说话的声音；选「不配音」就只显示文字")
        self._voice.addItem("（不配音）", "")
        for item in tts.PRESET_VOICES:
            self._voice.addItem(tts.voice_label(item["id"]), item["id"])
        # 用系统自带的播放三角图标，不用「▶」字符：某些界面字体没有这个字形，会变成方块
        self._b_preview = QPushButton("试听")
        try:
            self._b_preview.setIcon(self._b_preview.style().standardIcon(
                QStyle.SP_MediaPlay))
        except Exception:                    # 拿不到系统图标就只留文字，不耽误事
            pass
        self._b_preview.setObjectName("btnGhost")
        self._b_preview.setToolTip("用这个音色念一句试用台词")
        self._b_preview.clicked.connect(self._preview_voice)
        voice_row.addWidget(self._voice, 1)
        voice_row.addWidget(self._b_preview)
        sound.addRow("音色：", voice_row)
        self._voice_hint = QLabel(tts.describe_hint(""))
        self._voice_hint.setWordWrap(True)
        self._voice_hint.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:11px; color:#969CA4;")
        sound.addRow("", self._voice_hint)
        self._voice_rate = QSpinBox()
        self._voice_rate.setRange(-50, 50)
        self._voice_rate.setSuffix(" %")
        self._voice_rate.setToolTip("负数更慢，正数更快")
        self._voice_pitch = QSpinBox()
        self._voice_pitch.setRange(-50, 50)
        self._voice_pitch.setSuffix(" Hz")
        self._voice_pitch.setToolTip("负数更低沉，正数更尖细")
        knobs = QHBoxLayout()
        knobs.setSpacing(6)
        knobs.addWidget(self._voice_rate)
        knobs.addWidget(self._voice_pitch)
        knobs.addStretch(1)
        sound.addRow("语速／音调：", knobs)
        pv.addLayout(sound)
        box.addWidget(panel)

        # -- 实时预览：画师会收到什么 ---------------------------------------
        preview_box = QFrame()
        preview_box.setObjectName("panel")
        preview_box.setMinimumHeight(104)      # 滚动区里被压扁就只剩一行，给个下限
        pvv = QVBoxLayout(preview_box)
        pvv.setContentsMargins(12, 8, 12, 10)
        pvv.setSpacing(6)
        pl = QLabel("画师会收到的描述（选表情后自动拼接）")
        pl.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#969CA4;")
        pvv.addWidget(pl)
        self._preview = QLabel("")
        self._preview.setWordWrap(True)
        self._preview.setMaximumHeight(90)
        self._preview.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._preview.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:12px; color:{TEXT_MAIN};"
            " background:transparent; padding:2px 0;")
        pvv.addWidget(self._preview)
        box.addWidget(preview_box)
        box.addStretch(1)
        right.addWidget(scroll, 1)

        self._status = QLabel("")
        self._status.setWordWrap(True)
        self._status.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:{ACCENT};")
        right.addWidget(self._status)

        ops = QHBoxLayout()
        self._b_paint = QPushButton("🎨 用这张卡生成立绘")
        self._b_paint.setObjectName("btnPrimary")
        self._b_paint.clicked.connect(self._paint)
        self._b_sync = QPushButton("从故事线同步")
        self._b_sync.setObjectName("btnGhost")
        self._b_sync.setToolTip("读工程里的「故事线.md」，把「## 人物」写的外观与设定同步过来")
        self._b_sync.clicked.connect(self._sync_from_md)
        self._b_save = QPushButton("保存")
        self._b_save.setObjectName("btnPrimary")
        self._b_save.clicked.connect(self._commit_all)
        ops.addWidget(self._b_paint)
        ops.addWidget(self._b_sync)
        ops.addStretch(1)
        ops.addWidget(self._b_save)
        right.addLayout(ops)
        body.addLayout(right, 1)
        lay.addLayout(body, 1)

        self._input_guard = InputGuard(self, self._refresh_preview)
        self._input_guard.watch(self._role, self._want, self._fear, self._line,
                                self._exprs, self._appearance, self._style.lineEdit())
        for widget in (self._role, self._want, self._fear, self._line, self._exprs):
            widget.textChanged.connect(self._refresh_preview)
        self._appearance.textChanged.connect(self._refresh_preview)
        self._style.currentTextChanged.connect(self._refresh_preview)
        self._voice.currentIndexChanged.connect(self._on_voice_changed)

        self._reload_list(select)

    # -- 数据 ---------------------------------------------------------------
    def _reload_list(self, select=None):
        self._loading = True
        self._cards = {c["name"]: card_from_entry(c) for c in self.editor.model.characters}
        self._list.clear()
        for entry in self.editor.model.characters:
            name = entry.get("name", "")
            item = QListWidgetItem(f"● {name}")
            item.setData(Qt.UserRole, name)
            item.setForeground(QBrush(QColor(entry.get("color") or "#969CA4")))
            self._list.addItem(item)
        self._loading = False
        if not self._cards:
            self._current = None
            self._clear_form()
            self._status.setText("还没有人物：先「＋ 新建」，或让 AI 编剧梳理一份故事线再同步。")
            self._set_enabled(False)
            return
        self._set_enabled(True)
        target = select if select in self._cards else next(iter(self._cards))
        row = [i for i in range(self._list.count())
               if self._list.item(i).data(Qt.UserRole) == target]
        self._ignore_commit = True
        self._list.setCurrentRow(row[0] if row else 0)
        self._ignore_commit = False

    def _set_enabled(self, on):
        for w in (self._role, self._appearance, self._want, self._fear,
                  self._line, self._exprs, self._style, self._voice,
                  self._voice_rate, self._voice_pitch):
            w.setEnabled(on)
        self._b_preview.setEnabled(on and bool(self._voice.currentData()))
        self._b_paint.setEnabled(on)
        self._b_del.setEnabled(on)
        self._b_rename.setEnabled(on)

    def _clear_form(self):
        self._loading = True
        self._role.clear()
        self._appearance.clear()
        self._want.clear()
        self._fear.clear()
        self._line.clear()
        self._exprs.clear()
        self._voice.setCurrentIndex(0)
        self._voice_rate.setValue(0)
        self._voice_pitch.setValue(0)
        self._loading = False
        self._preview.setText("")
        self._update_voice_hint()

    def _on_pick(self, _row):
        if self._loading:
            return
        if not self._ignore_commit:
            self._commit_current()
        item = self._list.currentItem()
        if item is None:
            return
        name = item.data(Qt.UserRole)
        card = self._cards.get(name)
        if card is None:
            return
        self._current = name
        self._loading = True
        self._role.setText(card.get("role", ""))
        self._appearance.setPlainText(card.get("appearance", ""))
        self._want.setText(card.get("want", ""))
        self._fear.setText(card.get("fear", ""))
        self._line.setText(card.get("bottom_line", ""))
        self._exprs.setText("、".join(card.get("expressions") or []))
        style = card.get("style") or STYLES[0]
        idx = self._style.findText(style)
        if idx >= 0:
            self._style.setCurrentIndex(idx)
        else:
            self._style.setEditText(style)
        vidx = self._voice.findData(str(card.get("voice_id") or ""))
        self._voice.setCurrentIndex(vidx if vidx >= 0 else 0)
        self._voice_rate.setValue(int(card.get("voice_rate") or 0))
        self._voice_pitch.setValue(int(card.get("voice_pitch") or 0))
        self._loading = False
        self._refresh_preview()
        self._update_voice_hint()
        self._status.setText(card_summary(card).replace("\n", "　"))

    def _form_card(self):
        card = dict(self._cards.get(self._current) or blank_card(self._current or ""))
        card["role"] = self._role.text().strip()
        card["appearance"] = self._appearance.toPlainText().strip()
        card["want"] = self._want.text().strip()
        card["fear"] = self._fear.text().strip()
        card["bottom_line"] = self._line.text().strip()
        card["expressions"] = _split_names(self._exprs.text())
        card["style"] = self._style.currentText().strip()
        card["voice_id"] = self._voice.currentData() or ""
        card["voice_rate"] = self._voice_rate.value()
        card["voice_pitch"] = self._voice_pitch.value()
        return card

    def _commit_current(self):
        self._input_guard.commit()
        if self._loading or not self._current:
            return
        self._cards[self._current] = self._form_card()

    def _refresh_preview(self):
        if self._loading or not self._current or self._input_guard.editing():
            return
        card = self._form_card()
        exprs = card.get("expressions") or []
        brief = card_brief(card, exprs[0] if exprs else "")
        self._preview.setText(brief or "（外观还空着，画师拿不到可用的描述）")

    # -- 配音 ---------------------------------------------------------------
    def _on_voice_changed(self, _index=0):
        """换音色：更新说明行，并立刻写回卡片。"""
        self._update_voice_hint()
        if self._loading:
            return
        self._commit_current()

    def _update_voice_hint(self):
        voice_id = self._voice.currentData() or ""
        self._voice_hint.setText(tts.describe_hint(voice_id))
        self._b_preview.setEnabled(bool(voice_id) and self._voice.isEnabled())

    def _preview_voice(self):
        """合成并播放一句试听；引擎没装就先问要不要装。"""
        card = self._form_card()
        voice_id = str(card.get("voice_id") or "")
        if not voice_id:
            self._status.setText("先给这个人物挑一个音色，再试听。")
            return
        if not tts.edge_tts_installed():
            if self._confirm_install_tts():
                self._install_tts()
            return
        out = tts.preview_path(voice_id, card.get("voice_rate", 0),
                               card.get("voice_pitch", 0))
        self._b_preview.setEnabled(False)
        self._status.setText("正在合成试听……第一次会慢一点。")
        worker = tts.VoiceWorker(tts.test_line(card.get("name")), voice_id, out,
                                 card.get("voice_rate", 0),
                                 card.get("voice_pitch", 0))
        worker.done.connect(self._on_preview_done)
        self._voice_worker = worker
        tts.start_worker(worker)

    def _on_preview_done(self, ok, payload):
        if not _qt_alive(self):          # 页面先关了：线程跑完就散，别碰已销毁的控件
            return
        self._voice_worker = None
        self._update_voice_hint()
        if not ok:
            self._status.setText(f"试听没成：{payload}")
            return
        self._status.setText(f"试听中：{tts.voice_label(self._voice.currentData())}"
                             "（文件已存到临时目录，正式配音要等段落生成）")
        self._play_file(payload)

    def _play_file(self, path):
        """用页面自己的音频通道播放试听文件，不打断舞台上的 BGM。"""
        if self._player is None:
            if not _HAS_AUDIO:
                self._status.setText(f"这台机器的 QtMultimedia 不可用，"
                                     f"试听文件已经存到：{path}")
                return
            self._player = QMediaPlayer(self)
            self._audio = QAudioOutput(self)
            self._player.setAudioOutput(self._audio)
        self._player.setSource(QUrl.fromLocalFile(str(path)))
        self._player.play()

    def _confirm_install_tts(self):
        answer = QMessageBox.question(
            self, "需要语音引擎",
            "试听要用 edge-tts：微软的免费在线语音合成，装进这个程序自己的 Python。\n\n"
            "合成时每句都要联网（读出来不花钱），装好一次就一直能用。\n"
            "现在安装？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        return answer == QMessageBox.Yes

    def _install_tts(self):
        if self._install_worker is not None:
            return
        self._status.setText("正在安装 edge-tts（后台进行，界面还能用）……")
        worker = tts.InstallerWorker()
        worker.done.connect(self._on_install_done)
        self._install_worker = worker
        tts.start_worker(worker)

    def _on_install_done(self, ok, message):
        if not _qt_alive(self):
            return
        self._install_worker = None
        if ok:
            self._status.setText("语音引擎装好了，再点「▶ 试听」。")
            return
        QMessageBox.warning(
            self, "安装失败",
            f"{message}\n\n也可以手动在命令行运行：\n{tts.manual_command()}")

    # -- 操作 ---------------------------------------------------------------
    def _new_character(self):
        name, ok = QInputDialog.getText(self, "新建人物", "给人物起个名字：")
        name = (name or "").strip()
        if not ok or not name:
            return
        if name == NARRATOR or name in self._cards:
            QMessageBox.warning(self, "新建人物", "这个名字已经存在（或与旁白冲突）。")
            return
        if self.editor.model.add_character(name) is None:
            QMessageBox.warning(self, "新建人物", "这个名字已经存在。")
            return
        self.editor.mark_dirty()
        self._reload_list(select=name)
        self._status.setText(f"已新建「{name}」，接着把外观和想要写具体。")

    def _rename_character(self):
        """改名：一次改到台词、舞台图片、差分替换和素材文件名。

        舞台是按文件名找图的，只改卡片不管文件，立绘和差分就全成了孤儿；
        反过来只改文件不管卡片，舞台又会缺图。所以两件事必须一起做。
        """
        if not self._current:
            return
        old = self._current
        new, ok = QInputDialog.getText(self, "重命名人物", f"「{old}」改叫什么？",
                                       text=old)
        new = (new or "").strip()
        if not ok or not new or new == old:
            return
        if new == NARRATOR or any(c.get("name") == new
                                  for c in self.editor.model.characters):
            QMessageBox.warning(self, "重命名人物", "这个名字已经有人用了。")
            return
        self._commit_all()                 # 先把草稿写回卡片，改名才不会丢设定
        model = self.editor.model
        counts = model.rename_character(old, new)
        if counts is None:
            QMessageBox.warning(self, "重命名人物", "改名没成功：名字为空或被占用。")
            return
        moved = []
        assets = getattr(self.editor, "assets", None)
        if assets is not None:
            try:
                moved = assets.rename_character_files(old, new)
            except OSError:
                moved = []
        self._cards.pop(old, None)
        self.editor.mark_dirty()
        self._current = new
        self._reload_list(select=new)
        refresh = getattr(self.editor, "refresh_characters", None)
        if callable(refresh):
            refresh()
        try:                               # 素材架里的缩略图跟着换名字
            from plastic_memory.ui.ai_dialogs import _refresh_ai_shelves
            _refresh_ai_shelves(self.editor)
        except Exception:
            pass
        notes = []
        if counts.get("segments"):
            notes.append(f"{counts['segments']} 处台词")
        if counts.get("images"):
            notes.append(f"{counts['images']} 张舞台图片")
        if counts.get("motions"):
            notes.append(f"{counts['motions']} 个差分替换")
        tail = ("，跟着改了 " + "、".join(notes)) if notes else ""
        tail += (f"；素材文件名改了 {len(moved)} 个" if moved
                 else "；素材库里没有以这个名字开头的图")
        self._status.setText(f"「{old}」已改名为「{new}」{tail}。旧名字记成了别名。")

    def _delete_character(self):
        if not self._current:
            return
        name = self._current
        refs = self.editor.model.character_refs(name)
        tip = f"删除「{name}」？" + (
            f"\n\n他还在 {len(refs)} 个事件里说话，删除后那些台词会变成灰色。"
            if refs else "")
        if QMessageBox.question(self, "删除人物", tip) != QMessageBox.Yes:
            return
        self.editor.model.remove_character(name)
        self.editor.mark_dirty()
        self._current = None
        self._cards.pop(name, None)
        self._reload_list()
        self._status.setText(f"已删除「{name}」。")

    def _sync_from_md(self):
        path = ai_outline_md_path(self.editor.project_path)
        try:
            md = path.read_text("utf-8")
        except Exception:
            QMessageBox.information(
                self, "没有故事线",
                "工程文件夹里还没有「故事线.md」：先用 AI 剧情助手梳理一份。")
            return
        cards = parse_cast_md(md)
        if not cards:
            self._status.setText("故事线的「## 人物」里没读到可用设定，检查一下格式。")
            return
        added, updated, merged = merge_cast_into_model(self.editor.model, cards)
        self.editor.mark_dirty()
        keep = self._current
        self._reload_list(select=keep)
        extra = ""
        if merged:
            extra = "；并回：" + "、".join(f"{k}→{v}" for k, v in list(merged.items())[:4])
        self._status.setText(
            f"已从故事线同步：新增 {len(added)} 人、更新 {len(updated)} 人{extra}。"
            + (f"（{'、'.join(added)}）" if added else ""))
        refresh = getattr(self.editor, "refresh_characters", None)
        if callable(refresh):
            refresh()

    def _paint(self):
        self._commit_current()
        card = self._cards.get(self._current or "")
        if not card:
            return
        if not str(card.get("appearance") or "").strip():
            QMessageBox.information(
                self, "先写外观",
                "画师要有外观才能画出这个人：先把发色、瞳色、服装写具体。")
            return
        exprs = card.get("expressions") or []
        from plastic_memory.ui.ai_dialogs import PainterDialog   # 延迟导入，避免循环
        PainterDialog(self, self.editor,
                      prefill={"char": card["name"],
                               "expr": exprs[0] if exprs else "",
                               "brief": card_brief(card, exprs[0] if exprs else "")}).exec()
        self._commit_current()

    def _go_back(self):
        """返回编辑器，自动保存"""
        self._commit_all()
        if self._on_back:
            self._on_back()

    # -- 收尾 ---------------------------------------------------------------
    def _commit_all(self):
        self._input_guard.commit()
        cards = dict(self._cards)
        if self._current:
            cards[self._current] = self._form_card()
        for entry in self.editor.model.characters:
            name = entry.get("name")
            card = cards.get(name)
            if card is None:
                continue
            before = dict(entry)
            entry.update(card_to_entry(card, entry))
            if entry != before:
                self.editor.mark_dirty()
        self._status.setText("已保存。")


# 保留旧的 Dialog 类作为向后兼容包装
class CharacterCardDialog(QDialog):
    """向后兼容的弹窗包装"""

    def __init__(self, parent, editor, select=None):
        super().__init__(parent)
        self.setWindowTitle("角色卡")
        self.setMinimumSize(800, 660)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        def _wrap_back():
            self.accept()

        self._page = CharacterCardPage(self, editor, select, _wrap_back)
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

    def accept(self):
        self._page._commit_all()
        super().accept()

    def closeEvent(self, event):
        self._page._commit_all()
        super().closeEvent(event)


def _split_names(text):
    out = []
    for part in str(text or "").replace("，", "、").replace(",", "、").split("、"):
        part = part.strip()
        if part and part not in out:
            out.append(part)
    return out
