"""AI 剧情助手对话框"""

from hashlib import sha256
import json
import os

from plastic_memory.ai.cards import (
    merge_cast_into_model,
    parse_cast_md,
)
from plastic_memory.ai.client import (
    ai_beats_md_path,
    ai_outline_md_path,
    beats_expand_prompt,
    beats_revision_prompt,
    story_revision_prompt,
)
from plastic_memory.ai.history import ProjectAIHistory
from plastic_memory.ai.workers import _start_ai_worker
from plastic_memory.constants import (
    ACCENT,
    ACCENT_BRIGHT,
    EMOTION,
    FLOAT,
    FONT_UI,
    HAIRLINE,
    NARRATOR,
    PANEL,
    TEXT_MAIN,
    TEXT_SUB,
)
from plastic_memory.core.flow_layout import appended_flow_positions
from plastic_memory.qt import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from plastic_memory.services.storage import atomic_write_text


class AiStoryPage(QWidget):
    """AI剧情助手页面：在对话中修订草稿，采用后预览并插入节点。"""

    def __init__(self, parent, editor, on_back=None, on_preview_nodes=None):
        super().__init__(parent)
        self.editor = editor
        self.shell = editor.shell
        self._on_back = on_back
        self._on_preview_nodes = on_preview_nodes
        self.setMinimumSize(900, 700)
        self._plan = None                    # 待插入的节点方案
        self._id_map = None                  # AI 短id → 实际 nid
        self._running = False
        self._request_text = ""
        self._history = ProjectAIHistory(self._md_path().parent, "story")
        history, history_note = self._history.load()
        turns = history.get("turns")
        self._turns = [turn for turn in turns if isinstance(turn, dict)
                       and isinstance(turn.get("request"), str)
                       and isinstance(turn.get("draft"), str)] if isinstance(turns, list) else []
        self._disk_text, self._disk_hash, disk_note = self._read_md()
        self._draft = self._disk_text
        self._conflicting_draft = False
        if isinstance(history.get("draft"), str) and history["draft"].strip():
            self._draft = history["draft"]
            if history.get("base_hash") != self._disk_hash:
                self._conflicting_draft = True

        lay = QVBoxLayout(self)
        lay.setContentsMargins(48, 32, 48, 24)
        lay.setSpacing(14)

        # 顶部返回按钮和标题
        top_bar = QHBoxLayout()
        b_back = QPushButton("← 返回")
        b_back.setObjectName("btnGhost")
        b_back.clicked.connect(self._go_back)
        top_bar.addWidget(b_back)
        top_bar.addStretch(1)
        lay.addLayout(top_bar)

        title_bar = QHBoxLayout()
        title = QLabel("AI 剧情助手")
        title.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:20px; font-weight:700; color:{TEXT_MAIN};")
        t = QLabel("与 AI 修订故事线，采用满意的版本后生成节点。")
        t.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4;")
        title_bar.addWidget(title)
        title_bar.addStretch(1)
        title_bar.addWidget(t)
        lay.addLayout(title_bar)

        # -- ① 节拍表 -------------------------------------------------------
        g0 = QFrame()
        g0.setObjectName("panel")
        g0.setStyleSheet(f"""
            QFrame#panel {{
                background:{PANEL};
                border:1px solid {HAIRLINE};
                border-radius:6px;
            }}
        """)
        v0 = QVBoxLayout(g0)
        v0.setContentsMargins(20, 14, 20, 14)
        v0.setSpacing(8)
        head0 = QHBoxLayout()
        h0 = QLabel("① 节拍表")
        h0.setStyleSheet(f"""
            font-family:'{FONT_UI}';
            font-size:16px;
            font-weight:700;
            color:{EMOTION['静']};
        """)
        tip0 = QLabel("先定好每一拍的「因为所以」，改到满意再展开成故事线（灵感写在下方的输入框里）")
        tip0.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:{TEXT_SUB};")
        self._b_beats = QPushButton("🧭 生成节拍表")
        self._b_beats.setObjectName("btnGhost")
        self._b_beats.setToolTip("把输入框里的灵感排成 6–9 拍；已有节拍表时，按输入框里的要求改这几拍")
        self._b_beats.clicked.connect(self._do_beats)
        self._b_expand = QPushButton("展开成故事线 ↓")
        self._b_expand.setObjectName("btnPrimary")
        self._b_expand.setToolTip("把节拍表（含你手改的部分）展开成完整故事线草稿")
        self._b_expand.clicked.connect(self._do_expand)
        head0.addWidget(h0)
        head0.addWidget(tip0, 1)
        head0.addWidget(self._b_beats)
        head0.addWidget(self._b_expand)
        v0.addLayout(head0)
        self._beats = QTextEdit()
        self._beats.setPlaceholderText(
            "节拍表会显示在这里。可以直接手改：改拍序、加代价、写清「往下走的原因」。")
        self._beats.setFixedHeight(140)
        self._beats.setStyleSheet(f"""
            QTextEdit {{
                background:{PANEL};
                border:1px solid {HAIRLINE};
                border-radius:4px;
                font-family:'{FONT_UI}';
                font-size:13px;
                color:{TEXT_MAIN};
                padding:8px;
            }}
            QTextEdit:focus {{
                border:1px solid {ACCENT};
            }}
        """)
        v0.addWidget(self._beats)
        self._beats.textChanged.connect(self._sync_beats_buttons)
        lay.addWidget(g0)

        # -- ② 梳理 ---------------------------------------------------------
        g1 = QFrame()
        g1.setObjectName("panel")
        g1.setStyleSheet(f"""
            QFrame#panel {{
                background:{PANEL};
                border:1px solid {HAIRLINE};
                border-radius:6px;
            }}
        """)
        v1 = QVBoxLayout(g1)
        v1.setContentsMargins(20, 16, 20, 16)
        v1.setSpacing(10)
        h1 = QLabel("② 故事线对话")
        h1.setStyleSheet(f"""
            font-family:'{FONT_UI}';
            font-size:16px;
            font-weight:700;
            color:{EMOTION['静']};
        """)
        v1.addWidget(h1)
        panes = QSplitter()
        self._conversation = QListWidget()
        self._conversation.setMinimumWidth(240)
        self._conversation.setWordWrap(True)
        self._conversation.setStyleSheet(f"""
            QListWidget {{
                background:{PANEL};
                border:1px solid {HAIRLINE};
                border-radius:4px;
                outline:none;
                font-family:'{FONT_UI}';
                font-size:13px;
                color:{TEXT_MAIN};
                padding:4px;
            }}
            QListWidget::item {{
                height:52px;
                padding:8px 12px;
                border-radius:4px;
                margin:2px 0;
            }}
            QListWidget::item:hover {{
                background:{FLOAT};
            }}
            QListWidget::item:selected {{
                background:rgba(79,209,197,0.15);
                color:{EMOTION['静']};
            }}
        """)
        self._conversation.currentRowChanged.connect(self._show_story_turn)
        self._draft_view = QTextEdit()
        self._draft_view.setReadOnly(True)
        self._draft_view.setMinimumHeight(240)
        self._draft_view.setStyleSheet(f"""
            QTextEdit {{
                background:{PANEL};
                border:1px solid {HAIRLINE};
                border-radius:4px;
                font-family:'{FONT_UI}';
                font-size:13px;
                color:{TEXT_MAIN};
                padding:8px;
            }}
        """)
        panes.addWidget(self._conversation)
        panes.addWidget(self._draft_view)
        panes.setStretchFactor(1, 1)
        panes.setSizes([280, 520])
        v1.addWidget(panes, 1)
        self._input = QTextEdit()
        self._input.setPlaceholderText(
            "输入故事灵感；也可以写对节拍表或当前故事线的不满，AI 会照你的要求改。")
        self._input.setFixedHeight(80)
        self._input.setStyleSheet(f"""
            QTextEdit {{
                background:{PANEL};
                border:1px solid {HAIRLINE};
                border-radius:4px;
                font-family:'{FONT_UI}';
                font-size:13px;
                color:{TEXT_MAIN};
                padding:8px;
            }}
            QTextEdit:focus {{
                border:1px solid {ACCENT};
            }}
        """)
        v1.addWidget(self._input)
        row1 = QHBoxLayout()
        self._b_outline = QPushButton("🧠 梳理成故事线")
        self._b_outline.setObjectName("btnPrimary")
        self._b_outline.clicked.connect(self._do_outline)
        self._b_folder = QPushButton("打开工程文件夹")
        self._b_folder.setObjectName("btnGhost")
        self._b_folder.setToolTip("故事线.md 就在工程文件夹里，用记事本打开改")
        self._b_folder.clicked.connect(self._open_folder)
        row1.addWidget(self._b_outline)
        row1.addWidget(self._b_folder)
        self._b_cards = QPushButton("🎭 角色卡")
        self._b_cards.setObjectName("btnGhost")
        self._b_cards.setToolTip("看/改人物的外观、想要、怕、底线、表情；画师出图会读这里")
        self._b_cards.clicked.connect(self._open_cards)
        row1.addWidget(self._b_cards)
        self._b_reload = QPushButton("读取文件")
        self._b_reload.clicked.connect(self._reload_md)
        self._b_adopt = QPushButton("采用并保存")
        self._b_adopt.clicked.connect(self._adopt_draft)
        row1.addWidget(self._b_reload)
        row1.addWidget(self._b_adopt)
        row1.addStretch(1)
        v1.addLayout(row1)
        lay.addWidget(g1, 1)

        # -- ② 生成节点按钮 ------------------------------------------------
        gen_frame = QFrame()
        gen_frame.setStyleSheet(f"""
            QFrame {{
                background:{PANEL};
                border:1px solid {HAIRLINE};
                border-radius:6px;
                padding:16px 20px;
            }}
        """)
        gen_box = QVBoxLayout(gen_frame)
        gen_box.setSpacing(10)
        gen_lay = QHBoxLayout()
        gen_lay.setSpacing(12)

        gen_label = QLabel("③ 准备好了？")
        gen_label.setStyleSheet(f"""
            font-family:'{FONT_UI}';
            font-size:16px;
            font-weight:700;
            color:{EMOTION['惧']};
        """)
        gen_tip = QLabel("故事线采用并保存后，可以一键生成节点结构")
        gen_tip.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:{TEXT_SUB};")

        self._b_nodes = QPushButton("生成节点并预览 →")
        self._b_nodes.setObjectName("btnPrimary")
        self._b_nodes.clicked.connect(self._do_nodes)

        self._b_insert = QPushButton("插入到画布")
        self._b_insert.setEnabled(False)
        self._b_insert.clicked.connect(self._insert_plan)

        gen_lay.addWidget(gen_label)
        gen_lay.addWidget(gen_tip, 1)
        gen_lay.addStretch(1)
        gen_lay.addWidget(self._b_insert)
        gen_lay.addWidget(self._b_nodes)
        gen_box.addLayout(gen_lay)

        self._tree = QListWidget()
        self._tree.setMinimumHeight(90)
        self._tree.setVisible(False)
        gen_box.addWidget(self._tree, 1)

        lay.addWidget(gen_frame)

        self._status = QLabel("")
        self._status.setWordWrap(True)
        self._status.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:13px; color:{ACCENT};")
        lay.addWidget(self._status)

        self._show_story_history()
        self._beats.setPlainText(self._read_beats())
        self._refresh_md_status()
        notes = [note for note in (history_note, disk_note) if note]
        if self._conflicting_draft:
            notes.append("故事线文件在外部有变化。请点「读取文件」后继续。")
        if notes:
            self._status.setText(" ".join(notes))

    def _go_back(self):
        """返回编辑器"""
        if self._running:
            return
        if self._on_back:
            self._on_back()

    # -- 状态与工具 ---------------------------------------------------------
    def _md_path(self):
        return ai_outline_md_path(self.editor.project_path)

    def _beats_path(self):
        return ai_beats_md_path(self.editor.project_path)

    def _read_beats(self):
        try:
            raw = self._beats_path().read_bytes()
            return raw.decode("utf-8-sig").replace("\r\n", "\n")
        except FileNotFoundError:
            return ""
        except (OSError, UnicodeError) as exc:
            self._status.setText(f"节拍表读取失败：{exc}")
            return ""

    def _save_beats(self, text):
        if not text.strip():
            return
        try:
            atomic_write_text(self._beats_path(), text, backup=True)
        except OSError as exc:
            self._status.setText(self._status.text() + f"\n节拍表未能保存：{exc}")

    def _sync_beats_buttons(self):
        """节拍表有内容才允许展开；AI 跑的时候一律禁用。"""
        self._b_expand.setEnabled(not self._running
                                  and bool(self._beats.toPlainText().strip()))

    def _refresh_md_status(self):
        self._busy(False)
        if self._draft.strip() and self._draft != self._disk_text:
            self._status.setText("当前草稿待采用。你可以继续修订，或采用后生成节点。")
        elif self._disk_text.strip():
            self._status.setText("已读取故事线。可以直接修订或生成节点。")
        else:
            self._status.setText("输入初稿或灵感，开始梳理故事线。")

    def _read_md(self):
        try:
            raw = self._md_path().read_bytes()
            return raw.decode("utf-8-sig").replace("\r\n", "\n"), sha256(raw).hexdigest(), ""
        except FileNotFoundError:
            return "", None, ""
        except (OSError, UnicodeError) as exc:
            return "", None, f"故事线读取失败：{exc}"

    def _show_story_history(self):
        self._conversation.clear()
        for index, turn in enumerate(self._turns, 1):
            item = QListWidgetItem(f"{index} · 你：{turn['request']}\nAI：故事线草稿")
            self._conversation.addItem(item)
        self._conversation.addItem("当前草稿")
        self._conversation.setCurrentRow(len(self._turns))
        self._b_outline.setText("发送修改要求" if self._draft.strip() else "梳理成故事线")

    def _show_story_turn(self, row):
        text = self._turns[row]["draft"] if 0 <= row < len(self._turns) else self._draft
        self._draft_view.setPlainText(text)
        self._draft_view.setPlaceholderText("故事线草稿会显示在这里")
        self._b_adopt.setEnabled(not self._running and row == len(self._turns)
                                 and bool(self._draft.strip()) and self._draft != self._disk_text)

    def _save_story_history(self):
        try:
            self._history.save({"turns": self._turns, "base_hash": self._disk_hash,
                                "draft": self._draft if self._draft != self._disk_text else ""})
        except OSError as exc:
            self._status.setText(self._status.text() + f"\n对话未能保存：{exc}")

    def _invalidate_nodes(self):
        self._plan = None

    def _ensure_current_md(self):
        _, digest, error = self._read_md()
        if error or self._conflicting_draft or digest != self._disk_hash:
            self._invalidate_nodes()
            self._status.setText(error or "故事线文件在外部有变化。请点「读取文件」后继续。")
            return False
        return True

    def _reload_md(self):
        text, digest, error = self._read_md()
        if error:
            self._status.setText(error)
            return
        if (self._draft != self._disk_text
                and QMessageBox.question(self, "读取故事线",
                    "以磁盘上的故事线替换当前草稿？已有对话仍可查看。")
                != QMessageBox.StandardButton.Yes):
            return
        self._disk_text, self._disk_hash, self._draft = text, digest, text
        self._conflicting_draft = False
        self._invalidate_nodes()
        self._show_story_history()
        self._refresh_md_status()
        self._save_story_history()

    def _adopt_draft(self):
        if not self._draft.strip() or not self._ensure_current_md():
            return
        try:
            atomic_write_text(self._md_path(), self._draft, backup=True)
        except OSError as exc:
            self._status.setText(f"故事线保存失败：{exc}")
            return
        self._disk_text, self._disk_hash, _ = self._read_md()
        self._draft = self._disk_text
        self._invalidate_nodes()
        self._refresh_md_status()
        self._status.setText("已采用并保存。现在可以生成节点。")
        cards = parse_cast_md(self._disk_text)
        added, updated, merged = merge_cast_into_model(self.editor.model, cards)
        if added or updated:
            self.editor.mark_dirty()
            self._status.setText(self._status.text()
                                 + f"\n人物卡：新增 {len(added)} 人、更新 {len(updated)} 人。")
        elif cards:
            self._status.setText(self._status.text() + "\n人物卡没有变化。")
        if merged:
            pairs = "、".join(f"「{k}」→「{v}」" for k, v in list(merged.items())[:4])
            self._status.setText(
                self._status.text()
                + f"\n认出是同一个人，已并回原有卡片：{pairs}"
                + ("…" if len(merged) > 4 else ""))
        refresh = getattr(self.editor, "refresh_characters", None)
        if callable(refresh):
            refresh()          # 新卡要立刻出现在右边栏，不然会以为没生成
        self._save_story_history()

    def _open_folder(self):
        d = self._md_path().parent
        try:
            os.startfile(str(d))            # Windows：资源管理器打开工程文件夹
        except Exception:
            QMessageBox.information(self, "工程文件夹", str(d))

    def _open_cards(self):
        """角色卡：和画师共用同一份人物外观。"""
        from plastic_memory.ui.character_cards import CharacterCardDialog
        CharacterCardDialog(self, self.editor).exec()

    def _busy(self, on, text="AI 正在思考……"):
        self._running = on
        self._b_outline.setEnabled(not on)
        self._b_cards.setEnabled(not on)
        self._input.setEnabled(not on)
        self._b_reload.setEnabled(not on)
        self._b_beats.setEnabled(not on)
        self._b_expand.setEnabled(not on and bool(self._beats.toPlainText().strip()))
        self._b_adopt.setEnabled(not on and self._conversation.currentRow() == len(self._turns)
                                 and bool(self._draft.strip()) and self._draft != self._disk_text)
        self._b_nodes.setEnabled(not on and bool(self._disk_text.strip())
                                 and self._draft == self._disk_text)
        if on:
            self._status.setText(text + "（窗口不要关）")

    # -- AI 思考过程（保留空实现以兼容 worker 调用）--------------------------
    def _ai_thought(self, text):
        """收到 reasoning_content，但不再展示（已移除展示区）。"""
        pass

    def _toggle_think(self):
        """已移除思考过程展示区。"""
        pass

    # -- ① 节拍表 -----------------------------------------------------------
    def _do_beats(self):
        """把灵感排成节拍表；已有节拍表时，输入框里的文字当作修改要求。"""
        txt = self._input.toPlainText().strip()
        beats = self._beats.toPlainText().strip()
        if not txt and not beats:
            QMessageBox.information(
                self, "先写点东西",
                "在下面的输入框里写一句灵感（哪怕两行），AI 才排得出节拍。")
            return
        if beats and txt:
            self._busy(True, "AI 正在改节拍表……")
            _start_ai_worker(self, "beats_revise", beats_revision_prompt(beats, txt),
                             on_outline=self._ai_beats)
            return
        if beats:
            self._status.setText("节拍表已经在下面：想改就在输入框写要求，想继续就点「展开成故事线」。")
            return
        self._busy(True, "AI 正在排节拍……")
        _start_ai_worker(self, "beats", txt, on_outline=self._ai_beats)

    def _ai_beats(self, md):
        self._busy(False)
        self._beats.setPlainText(md.replace("\r\n", "\n"))
        self._save_beats(self._beats.toPlainText())
        self._input.clear()
        self._b_expand.setEnabled(True)
        self._status.setText("节拍表已生成。可以直接手改，改完点「展开成故事线」。")

    def _do_expand(self):
        """节拍表 → 故事线草稿（走 adopt 才落盘）。"""
        beats = self._beats.toPlainText().strip()
        if not beats:
            QMessageBox.information(
                self, "还没有节拍表",
                "先生成节拍表，或者直接把你想好的几拍手写进框里。")
            return
        idea = self._input.toPlainText().strip()
        self._save_beats(beats)
        self._request_text = "按节拍表展开" + (f"：{idea}" if idea else "")
        self._busy(True, "AI 正在按节拍表展开故事线……")
        _start_ai_worker(self, "expand", beats_expand_prompt(beats, idea))

    # -- ② 梳理 -------------------------------------------------------------
    def _do_outline(self):
        txt = self._input.toPlainText().strip()
        if not txt or (not self._draft.strip() and len(txt) < 20):
            QMessageBox.information(
                self, "文本太短",
                "再写几句吧——至少两三行文字，AI 才有东西可以梳理。")
            return
        if not self._ensure_current_md():
            return
        self._request_text = txt
        revising = bool(self._draft.strip())
        context = (story_revision_prompt(self._draft, [turn["request"] for turn in self._turns[-4:]], txt)
                   if revising else txt)
        self._busy(True, "AI 正在修订故事线……")
        _start_ai_worker(self, "revise" if revising else "outline", context)

    def _ai_done(self, md):
        self._draft = md.replace("\r\n", "\n")
        self._turns.append({"request": self._request_text, "draft": self._draft})
        self._input.clear()
        self._invalidate_nodes()
        self._show_story_history()
        self._refresh_md_status()
        self._ensure_current_md()
        self._save_story_history()

    def _ai_nodes(self, plan, errs):
        self._busy(False)
        if not self._ensure_current_md():
            return
        self._plan = plan
        self._tree.setVisible(True)
        self._tree.clear()
        n_ev = sum(1 for n in plan["nodes"] if n["type"] == "事件")
        n_ch = sum(1 for n in plan["nodes"] if n["type"] == "选项")
        n_en = sum(1 for n in plan["nodes"] if n["type"] == "结局")
        self._tree.addItem(f"《{plan['title'] or '未命名'}》"
                           f" · 事件×{n_ev} · 选项×{n_ch} · 结局×{n_en} · 连线×{len(plan['edges'])}")
        for n in plan["nodes"]:
            if n["type"] == "选项":
                self._tree.addItem(f"  ◇ {n['id']} 选项 ·「{n['btn_text']}」")
                continue
            first = n["segments"][0]["text"][:18]
            self._tree.addItem(f"  ● {n['id']} {n['type']}「{n['label']}」 · {len(n['segments'])}段")
            self._tree.addItem(f"      首段：{first}…")
        for a, b in plan["edges"]:
            self._tree.addItem(f"  ─ {a} → {b}")
        tip = f"预览完成，共 {len(plan['nodes'])} 个节点。确认无误就点「插入到画布」。"
        if errs:
            tip += "\n注意：" + "；".join(errs[:3])
        self._status.setText(tip)
        self._b_insert.setEnabled(True)

    def _ai_fail(self, msg):
        self._busy(False)
        self._status.setText("出错了：" + msg)

    # -- ③ 生成节点 ---------------------------------------------------------
    def _do_nodes(self):
        if not self._ensure_current_md() or self._draft != self._disk_text:
            return
        if not self._disk_text.strip():
            return
        self._invalidate_nodes()
        self._busy(True, "AI 正在把故事线转成节点……")
        _start_ai_worker(self, "nodes", self._disk_text)

    def _insert_plan(self):
        """把方案插入画布：人物入表 → 节点分层排版 → 连线 → 刷新画布。"""
        if not self._plan or not self._ensure_current_md():
            return
        model = self.editor.model
        plan = self._plan
        id_map = {}
        chars = []
        for n in plan["nodes"]:
            for s in n.get("segments", []):
                c = s["char"]
                if c != NARRATOR and c not in chars:
                    chars.append(c)

        scene = self.editor.scene
        positions = appended_flow_positions(
            model.nodes, (n["id"] for n in plan["nodes"]), plan["edges"],
            width=scene.layout_width())
        for n in plan["nodes"]:
            x, y = positions[n["id"]]
            nid = model.add_node(n["type"], x, y, label=n["label"])
            rec = model.nodes[nid]
            if n["segments"]:
                rec["segments"] = json.loads(json.dumps(n["segments"]))
            if n["type"] in ("事件", "结局") and n.get("event_props"):
                rec["event_props"] = dict(n["event_props"])
            if n["type"] == "选项":
                if n.get("choice_text"):
                    rec["choice_text"] = n["choice_text"]
                if n.get("btn_text"):
                    rec["btn_text"] = n["btn_text"]
            id_map[n["id"]] = nid

        skipped = []
        for a, b in plan["edges"]:
            ok, msg = model.connect(id_map[a], id_map[b])
            if not ok:
                skipped.append(f"{a}→{b}（{msg}）")

        for c in chars:
            model.add_character(c)

        scene._sync_all()
        scene.reveal_layout_start(id_map.values())
        self.editor.mark_dirty()
        self.editor.say(
            f"AI 已插入 {len(id_map)} 个节点、{len(plan['edges']) - len(skipped)} 条连线。"
            + ("演出与细节请继续用编辑器完善。" if not skipped else
               f"有 {len(skipped)} 条连线被规则拦下：{'；'.join(skipped[:3])}"))
        self._plan = None
        self._id_map = id_map
        self._b_insert.setEnabled(False)
        self._tree.clear()
        self._tree.addItem("已插入画布 ✓（双击节点继续编辑文本与演出）")
        self._status.setText("插入完成。记得 Ctrl+S 保存工程。")


# 保留旧的 Dialog 类作为向后兼容包装
class AiStoryDialog(QDialog):
    """向后兼容的弹窗包装"""

    def __init__(self, parent, editor):
        super().__init__(parent)
        self.setWindowTitle("AI 剧情助手")
        self.setMinimumSize(920, 700)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        def _wrap_back():
            if not self._page._running:
                self.accept()

        def _wrap_preview_nodes(plan, errs):
            """打开节点预览页面"""
            if hasattr(editor, 'shell') and hasattr(editor.shell, 'open_node_preview'):
                # 通过主窗口打开节点预览页面
                self.accept()  # 先关闭当前对话框
                editor.shell.open_node_preview(plan, errs)
            else:
                # 降级：显示简单提示
                from plastic_memory.qt import QMessageBox
                n_nodes = len(plan.get("nodes", []))
                QMessageBox.information(
                    self, "节点已生成",
                    f"生成了 {n_nodes} 个节点，但无法打开预览页面。")

        self._page = AiStoryPage(self, editor, _wrap_back, _wrap_preview_nodes)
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
        if not self._page._running:
            super().reject()

    def closeEvent(self, event):
        if self._page._running:
            event.ignore()
        else:
            super().closeEvent(event)
