"""Story, director, and painter interfaces."""

from hashlib import sha256
from pathlib import Path
import json
import os

from plastic_memory.ai.client import ai_outline_md_path, painter_supports_references, story_revision_prompt
from plastic_memory.ai.config import PAINTER_PRESETS
from plastic_memory.ai.history import ProjectAIHistory, REFERENCE_LIMIT
from plastic_memory.ai.director import (
    build_asset_catalog,
    catalog_has,
    compile_director_plan,
    director_system_prompt,
    insert_director_plan,
    prepare_director_assets,
    validate_director_plan,
)
from plastic_memory.ai.workers import (
    DirectorPaintWorker,
    DirectorWorker,
    PainterWorker,
    _safe_asset_stem,
    _start_ai_worker,
)
from plastic_memory.constants import ACCENT, FONT_UI, HAIRLINE, NARRATOR, PANEL, TEXT_MAIN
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
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPixmap,
    QPushButton,
    QScrollArea,
    QSize,
    QSplitter,
    QSpinBox,
    QTextEdit,
    QThread,
    QVBoxLayout,
    QWidget,
    Qt,
)
from plastic_memory.services.storage import atomic_write_text, save_settings


class AiStoryDialog(QDialog):
    """Revise a draft in conversation, adopt it, then preview and insert nodes."""

    def __init__(self, parent, editor):
        super().__init__(parent)
        self.editor = editor
        self.shell = editor.shell
        self.setWindowTitle("AI 剧情助手")
        self.setMinimumSize(620, 640)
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
        lay.setContentsMargins(24, 18, 24, 14)
        lay.setSpacing(10)
        t = QLabel("与 AI 修订故事线，采用满意的版本后生成节点。")
        t.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4;")
        lay.addWidget(t)

        # -- ① 梳理 ---------------------------------------------------------
        g1 = QFrame()
        g1.setObjectName("panel")
        v1 = QVBoxLayout(g1)
        v1.setContentsMargins(12, 10, 12, 10)
        v1.setSpacing(6)
        h1 = QLabel("故事线对话")
        h1.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:14px; font-weight:700; color:{TEXT_MAIN};")
        v1.addWidget(h1)
        panes = QSplitter()
        self._conversation = QListWidget()
        self._conversation.setMinimumWidth(180)
        self._conversation.setWordWrap(True)
        self._conversation.currentRowChanged.connect(self._show_story_turn)
        self._draft_view = QTextEdit()
        self._draft_view.setReadOnly(True)
        self._draft_view.setMinimumHeight(180)
        panes.addWidget(self._conversation)
        panes.addWidget(self._draft_view)
        panes.setStretchFactor(1, 1)
        v1.addWidget(panes, 1)
        self._input = QTextEdit()
        self._input.setPlaceholderText(
            "输入故事灵感，或告诉 AI 要怎么修改当前草稿。")
        self._input.setFixedHeight(68)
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
        self._b_reload = QPushButton("读取文件")
        self._b_reload.clicked.connect(self._reload_md)
        self._b_adopt = QPushButton("采用并保存")
        self._b_adopt.clicked.connect(self._adopt_draft)
        row1.addWidget(self._b_reload)
        row1.addWidget(self._b_adopt)
        row1.addStretch(1)
        v1.addLayout(row1)
        lay.addWidget(g1, 2)

        # -- ③ 生成节点 -----------------------------------------------------
        g3 = QFrame()
        g3.setObjectName("panel")
        v3 = QVBoxLayout(g3)
        v3.setContentsMargins(12, 10, 12, 10)
        v3.setSpacing(6)
        h3 = QLabel("节点预览")
        h3.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:14px; font-weight:700; color:{TEXT_MAIN};")
        v3.addWidget(h3)
        self._b_nodes = QPushButton("🧠 生成节点并预览")
        self._b_nodes.setObjectName("btnPrimary")
        self._b_nodes.clicked.connect(self._do_nodes)
        v3.addWidget(self._b_nodes)
        self._tree = QListWidget()
        self._tree.setMinimumHeight(100)
        self._tree.setStyleSheet(
            f"QListWidget {{ background:{PANEL}; border:1px solid {HAIRLINE};"
            " border-radius:4px; outline:none; font-family:'Microsoft YaHei UI';"
            f" font-size:12px; color:{TEXT_MAIN}; }}"
            f"QListWidget::item {{ height:24px; padding-left:10px; border-radius:3px; }}")
        v3.addWidget(self._tree)
        row3 = QHBoxLayout()
        self._b_insert = QPushButton("插入到画布（自动连线排版）")
        self._b_insert.setObjectName("btnPrimary")
        self._b_insert.setEnabled(False)
        self._b_insert.clicked.connect(self._insert_plan)
        row3.addStretch(1)
        row3.addWidget(self._b_insert)
        v3.addLayout(row3)
        lay.addWidget(g3, 1)

        self._status = QLabel("")
        self._status.setWordWrap(True)
        self._status.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:{ACCENT};")
        lay.addWidget(self._status)

        # -- AI 思考过程（仅在返回 reasoning_content 时出现） ------------------
        self._think_box = QFrame()
        self._think_box.setObjectName("panel")
        vt = QVBoxLayout(self._think_box)
        vt.setContentsMargins(12, 8, 12, 10)
        vt.setSpacing(6)
        self._b_think = QPushButton("▸ AI 思考过程")
        self._b_think.setObjectName("btnGhost")
        self._b_think.setToolTip("深度思考模型会把推理过程一并返回，点开可以看它怎么想的")
        self._b_think.clicked.connect(self._toggle_think)
        vt.addWidget(self._b_think)
        self._think = QTextEdit()
        self._think.setReadOnly(True)
        self._think.setMinimumHeight(120)
        self._think.setVisible(False)
        vt.addWidget(self._think)
        self._think_box.setVisible(False)        # 无思考过程时整区隐藏，不留空白
        lay.addWidget(self._think_box)

        box = QHBoxLayout()
        b_close = QPushButton("关闭")
        b_close.setObjectName("btnGhost")
        b_close.clicked.connect(self.reject)
        box.addStretch(1)
        box.addWidget(b_close)
        lay.addLayout(box)
        self._show_story_history()
        self._refresh_md_status()
        notes = [note for note in (history_note, disk_note) if note]
        if self._conflicting_draft:
            notes.append("故事线文件在外部有变化。请点「读取文件」后继续。")
        if notes:
            self._status.setText(" ".join(notes))

    # -- 状态与工具 ---------------------------------------------------------
    def _md_path(self):
        return ai_outline_md_path(self.editor.project_path)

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
        self._tree.clear()
        self._b_insert.setEnabled(False)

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
        self._save_story_history()

    def _open_folder(self):
        d = self._md_path().parent
        try:
            os.startfile(str(d))            # Windows：资源管理器打开工程文件夹
        except Exception:
            QMessageBox.information(self, "工程文件夹", str(d))

    def _busy(self, on, text="AI 正在思考……"):
        self._running = on
        self._b_outline.setEnabled(not on)
        self._input.setEnabled(not on)
        self._b_reload.setEnabled(not on)
        self._b_adopt.setEnabled(not on and self._conversation.currentRow() == len(self._turns)
                                 and bool(self._draft.strip()) and self._draft != self._disk_text)
        self._b_nodes.setEnabled(not on and bool(self._disk_text.strip())
                                 and self._draft == self._disk_text)
        self._b_insert.setEnabled(not on and self._plan is not None)
        if on:
            self._think_box.setVisible(False)   # 新一轮开始，先收起上一轮的思考
            self._think.clear()
            self._status.setText(text + "（窗口不要关）")

    # -- AI 思考过程 ---------------------------------------------------------
    def _ai_thought(self, text):
        """收到 reasoning_content 就展示；为空（如 zhida-fast-1p5）则整区隐藏。"""
        text = (text or "").strip()
        self._think.setPlainText(text)
        self._think_box.setVisible(bool(text))
        if not text:
            self._think.setVisible(False)
            self._b_think.setText("▸ AI 思考过程")

    def _toggle_think(self):
        show = not self._think.isVisible()
        self._think.setVisible(show)
        self._b_think.setText(("▾ " if show else "▸ ") + "AI 思考过程")

    # -- ① 梳理 -------------------------------------------------------------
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

        # 排版：从现有节点右侧空区起，按 BFS 层次横向展开
        xs = [n["x"] for n in model.nodes.values()] or [0]
        x0 = max(xs) + 380
        outs = {a for a, b in plan["edges"]}
        indeg = {n["id"]: 0 for n in plan["nodes"]}
        for a, b in plan["edges"]:
            indeg[b] += 1
        level = {n["id"]: 0 for n in plan["nodes"]}
        frontier = [i for i in indeg if indeg[i] == 0]
        seen = set(frontier)
        while frontier:
            nxt = []
            for i in frontier:
                for a, b in plan["edges"]:
                    if a == i and b not in seen:
                        level[b] = level[a] + 1
                        seen.add(b)
                        nxt.append(b)
            frontier = nxt
        by_level = {}
        for n in plan["nodes"]:
            by_level.setdefault(level[n["id"]], []).append(n)

        for lv in sorted(by_level):
            group = by_level[lv]
            for i, n in enumerate(group):
                x = x0 + lv * 340
                y = 450 + (i - (len(group) - 1) / 2) * (260 if len(group) > 1 else 0)
                y = max(80.0, min(900.0, y))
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

        self.editor.scene._sync_all()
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

    def reject(self):
        if not self._running:
            super().reject()

    def closeEvent(self, event):
        if self._running:
            event.ignore()
        else:
            super().closeEvent(event)


def _refresh_ai_shelves(editor):
    for name in ("_shelf_char", "_shelf_bg", "_shelf_item"):
        shelf = getattr(editor, name, None)
        if shelf is not None:
            shelf.reload(editor.assets)


class DirectorDialog(QDialog):
    """Preview a shot plan and dispatch its missing images to the painter."""

    def __init__(self, parent, editor):
        super().__init__(parent)
        self.editor = editor
        self.settings = editor.shell.settings
        self._plan = None
        self._compiled = None
        self._catalog = None
        self._needs_items = []
        self._pending = []
        self._bindings = {}
        self._paint_notes = {}
        self._paint_descriptions = {}
        self._allow_generated = False
        self._thread = None
        self._worker = None
        self.setWindowTitle("AI 导演")
        self.setMinimumSize(780, 720)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 20, 26, 16)
        lay.setSpacing(10)

        head = QHBoxLayout()
        t = QLabel("把故事线排成一场戏")
        t.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:18px; font-weight:700; color:{TEXT_MAIN};")
        sub = QLabel("导演只负责分场、分镜、选素材；坐标与动画由工具翻译。")
        sub.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#5C636B;")
        head.addWidget(t)
        head.addStretch(1)
        head.addWidget(sub)
        lay.addLayout(head)

        src = QHBoxLayout()
        lab = QLabel("故事线文本")
        lab.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4;")
        self._b_md = QPushButton("读取 故事线.md")
        self._b_md.setObjectName("btnGhost")
        self._b_md.clicked.connect(self._load_md)
        src.addWidget(lab)
        src.addStretch(1)
        src.addWidget(self._b_md)
        lay.addLayout(src)

        self._txt = QTextEdit()
        self._txt.setPlaceholderText(
            "贴故事线、大纲或一段灵感。导演会把它拆成场、beat 与镜头；")
        self._txt.setMinimumHeight(170)
        lay.addWidget(self._txt)

        mode_row = QHBoxLayout()
        mode_lab = QLabel("缺失素材")
        mode_lab.setFixedWidth(72)
        mode_lab.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:{TEXT_MAIN};")
        self._mode = QComboBox()
        self._mode.addItem("只用已导入素材（缺件改写剧情）", "imported")
        self._mode.addItem("允许画师生成缺失素材", "generate")
        cur = str(self.settings.get("director_asset_mode") or "imported")
        idx = self._mode.findData(cur)
        self._mode.setCurrentIndex(idx if idx >= 0 else 0)
        self._mode.currentIndexChanged.connect(self._mode_changed)
        mode_row.addWidget(mode_lab)
        mode_row.addWidget(self._mode, 1)
        lay.addLayout(mode_row)
        self._mode_note = QLabel("")
        self._mode_note.setWordWrap(True)
        self._mode_note.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#5C636B;")
        lay.addWidget(self._mode_note)
        self._sync_mode_note()

        ops = QHBoxLayout()
        self._b_gen = QPushButton("生成导演方案")
        self._b_gen.setObjectName("btnPrimary")
        self._b_gen.clicked.connect(self._start)
        self._b_insert = QPushButton("插入到画布")
        self._b_insert.setObjectName("btnGhost")
        self._b_insert.setEnabled(False)
        self._b_insert.clicked.connect(self._insert)
        self._b_paint = QPushButton("让画师补素材")
        self._b_paint.setObjectName("btnGhost")
        self._b_paint.setEnabled(False)
        self._b_paint.clicked.connect(self._paint_needs)
        ops.addWidget(self._b_gen)
        ops.addWidget(self._b_paint)
        ops.addWidget(self._b_insert)
        ops.addStretch(1)
        lay.addLayout(ops)

        self._tree = QListWidget()
        self._tree.setMinimumHeight(220)
        lay.addWidget(self._tree, 1)
        self._needs = QLabel("")
        self._needs.setWordWrap(True)
        self._needs.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#E0C46C;")
        lay.addWidget(self._needs)
        self._status = QLabel("")
        self._status.setWordWrap(True)
        self._status.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:{ACCENT};")
        lay.addWidget(self._status)

        bottom = QHBoxLayout()
        b_close = QPushButton("关闭")
        b_close.setObjectName("btnGhost")
        b_close.clicked.connect(self.reject)
        bottom.addStretch(1)
        bottom.addWidget(b_close)
        lay.addLayout(bottom)

        self._load_md(silent=True)

    # -- 素材来源 -----------------------------------------------------------
    def _sync_mode_note(self):
        if self._mode.currentData() == "generate":
            self._mode_note.setText(
                "确认缺件清单后，由画师出图并回填到原分镜。")
        else:
            self._mode_note.setText(
                "只用已导入素材：导演会改写剧情避开缺件，needs_assets 必须为空。"
                "适合先用现有素材排一版能玩的。")

    def _mode_changed(self, _idx):
        pending = dict(self.settings, director_asset_mode=self._mode.currentData())
        try:
            save_settings(pending)
        except Exception as exc:
            self._mode.blockSignals(True)
            try:
                self._mode.setCurrentIndex(max(
                    0, self._mode.findData(self.settings.get("director_asset_mode", "imported"))))
            finally:
                self._mode.blockSignals(False)
            QMessageBox.warning(self, "设置没有保存", f"素材来源设置没有写进去：{exc}")
        else:
            self.settings.update(pending)
        self._sync_mode_note()
        self._busy(self._thread is not None)

    # -- 载入 / 生成 --------------------------------------------------------
    def _load_md(self, silent=False):
        p = ai_outline_md_path(self.editor.project_path)
        try:
            if p.exists():
                self._txt.setPlainText(p.read_text("utf-8"))
                if not silent:
                    self._status.setText(f"已读取 {p.name}（{len(self._txt.toPlainText())} 字）")
            elif not silent:
                QMessageBox.information(self, "没有故事线", f"还没有 {p.name}。")
        except Exception as exc:
            if not silent:
                QMessageBox.warning(self, "读取失败", f"故事线读不出来：{exc}")

    def _busy(self, on, text=""):
        self._b_gen.setEnabled(not on)
        self._b_md.setEnabled(not on)
        self._mode.setEnabled(not on)
        self._txt.setReadOnly(on)
        self._b_insert.setEnabled(not on and self._compiled is not None)
        self._b_paint.setEnabled(not on and self._compiled is not None and self._allow_generated
                                 and self._mode.currentData() == "generate"
                                 and bool(self._needs_items))
        if text:
            self._status.setText(text)

    def _start(self):
        text = (self._txt.toPlainText() or "").strip()
        if len(text) < 20:
            self._status.setText("先贴至少 20 个字的故事线，导演才有东西可分。")
            return
        if self._thread is not None and self._thread.isRunning():
            return
        self._catalog = build_asset_catalog(self.editor.model, self.editor.assets)
        self._allow_generated = self._mode.currentData() == "generate"
        system = director_system_prompt(self._catalog, allow_generated=self._allow_generated)
        self._plan = None
        self._compiled = None
        self._needs_items = []
        self._pending = []
        self._bindings.clear()
        self._paint_notes.clear()
        self._paint_descriptions.clear()
        self._b_insert.setEnabled(False)
        self._b_paint.setEnabled(False)
        self._tree.clear()
        self._needs.setText("")
        self._busy(True, "导演正在分场、分镜……（DeepSeek JSON 模式，可能要十几秒）")

        thread = QThread(self)
        worker = DirectorWorker(self.settings, text, system)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.ok.connect(self._on_plan)
        worker.fail.connect(self._on_fail)
        worker.ok.connect(thread.quit)
        worker.fail.connect(thread.quit)
        worker.ok.connect(worker.deleteLater)
        worker.fail.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._thread_done)
        self._thread, self._worker = thread, worker
        DirectorWorker._alive.append(worker)
        thread.start()

    def _thread_done(self):
        self._thread = None
        self._worker = None
        self._busy(False)

    def _on_fail(self, msg):
        self._status.setText("这次没成：" + msg)

    def _on_plan(self, plan, reasoning):
        self._plan = plan
        self._render_plan()

    def _render_plan(self):
        self._catalog = build_asset_catalog(self.editor.model, self.editor.assets)
        prepared, jobs, binding_warnings = prepare_director_assets(self._plan, self._catalog,
                                                                   self._bindings)
        fixed, errors, warnings, needs = validate_director_plan(prepared, self._catalog)
        compiled = compile_director_plan(prepared, self._catalog)
        warnings = binding_warnings + warnings
        self._tree.clear()
        title = compiled.get("title") or fixed.get("title") or "未命名"
        self._tree.addItem(f"《{title}》 · 导演方案")
        for sc in fixed.get("scenes") or []:
            if not isinstance(sc, dict):
                continue
            tag = "结局" if sc.get("ending") else "事件"
            ch = " · 有选项" if sc.get("choice") else ""
            self._tree.addItem(
                f"  {sc.get('id')} {tag}「{sc.get('label')}」 · "
                f"{len(sc.get('beats') or [])} beat{ch}")
            for b in sc.get("beats") or []:
                shots = "、".join(shot["asset"] for shot in b.get("shots") or [] if shot.get("asset"))
                self._tree.addItem(
                    f"      {b.get('speaker')}：{(b.get('text') or '')[:22]}"
                    f"{'…' if len(b.get('text') or '') > 22 else ''}"
                    + (f"（{shots}）" if shots else ""))
            if sc.get("bg"):
                self._tree.addItem(f"      背景：{sc['bg']}")
        for e in fixed.get("endings") or []:
            if isinstance(e, dict):
                self._tree.addItem(f"  {e.get('id')} 结局「{e.get('label')}」")
        for w in warnings[:10]:
            self._tree.addItem(f"  △ {w}")
        if len(warnings) > 10:
            self._tree.addItem(f"  △ ……还有 {len(warnings) - 10} 条提醒")
        self._needs_items = []
        self._pending = list(binding_warnings) + [
            f"{need['brief']}（{need['for']}）" for need in needs]
        for job in jobs:
            need_id = job["id"]
            name = self._bindings.get(need_id, "")
            cat = PAINTER_PRESETS[job["kind"]]["cat"]
            if not catalog_has(self._catalog, cat, name):
                self._bindings.pop(need_id, None)
                self._needs_items.append(job)
                self._pending.append(f"{job['name']} · {'、'.join(job['uses'])}")
            note = self._paint_notes.get(need_id, "")
            self._tree.addItem(f"  素材 {need_id} · {name or job['name']}"
                               + (f" · {note}" if note else (" · 待补" if not name else "")))
        if self._pending:
            self._needs.setText(f"有 {len(self._pending)} 项素材待处理："
                                + "；".join(self._pending[:3]))
        else:
            self._needs.setText("素材齐全。")
        if errors or compiled.get("errors"):
            self._compiled = None
            self._status.setText("方案还不能落地：" + "；".join(errors[:4]))
            self._busy(self._thread is not None)
            return
        self._compiled = compiled
        self._busy(self._thread is not None)
        beat_n = sum(len(s.get("beats") or [])
                     for s in fixed.get("scenes") or [] if isinstance(s, dict))
        self._status.setText(
            f"方案就绪：{len(fixed.get('scenes') or [])} 场 / {beat_n} beat。"
            "确认后插入画布；插入后仍可手动改。")

    def _paint_needs(self):
        if (self._thread is not None or not self._allow_generated
                or self._mode.currentData() != "generate" or not self._needs_items):
            return
        jobs = self._confirm_paint_jobs()
        if not jobs:
            return
        self._paint_descriptions.update({job["id"]: job["brief"] for job in jobs})
        self._busy(True, f"画师正在补 {len(jobs)} 项素材……")
        thread = QThread(self)
        worker = DirectorPaintWorker(self.settings, self.editor.assets, jobs)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._status.setText)
        worker.result.connect(self._paint_result)
        worker.done.connect(thread.quit)
        worker.done.connect(worker.deleteLater)
        thread.finished.connect(self._paint_finished)
        thread.finished.connect(thread.deleteLater)
        self._thread, self._worker = thread, worker
        thread.start()

    def _confirm_paint_jobs(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("确认画师清单")
        dialog.resize(620, 540)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("勾选要生成的素材，可编辑描述。每项生成 1 张。"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        contents = QWidget()
        form = QVBoxLayout(contents)
        rows = []
        for job in self._needs_items:
            label = PAINTER_PRESETS[job["kind"]]["label"]
            check = QCheckBox(f"{job['id']} · {label} · {job['name']}")
            check.setChecked(True)
            uses = QLabel("、".join(job["uses"]))
            uses.setWordWrap(True)
            uses.setTextFormat(Qt.TextFormat.PlainText)
            brief = QTextEdit()
            brief.setPlainText(self._paint_descriptions.get(job["id"], job["brief"]))
            brief.setFixedHeight(65)
            form.addWidget(check)
            form.addWidget(uses)
            form.addWidget(brief)
            rows.append((job, check, brief))
        form.addStretch(1)
        scroll.setWidget(contents)
        layout.addWidget(scroll)
        buttons = QHBoxLayout()
        start = QPushButton("生成所选素材")
        cancel = QPushButton("取消")
        buttons.addWidget(start)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)

        def sync():
            selected = [box.toPlainText().strip() for _, check, box in rows if check.isChecked()]
            start.setEnabled(bool(selected) and all(selected))

        for _, check, brief in rows:
            check.toggled.connect(sync)
            brief.textChanged.connect(sync)
        sync()
        start.clicked.connect(dialog.accept)
        cancel.clicked.connect(dialog.reject)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return []
        return [dict(job, brief=brief.toPlainText().strip())
                for job, check, brief in rows if check.isChecked()]

    def _paint_result(self, need_id, filename, note):
        if filename:
            self._bindings[need_id] = filename
        self._paint_notes[need_id] = note

    def _paint_finished(self):
        self._thread_done()
        _refresh_ai_shelves(self.editor)
        self._render_plan()

    def _insert(self):
        if self._thread is not None or not self._compiled:
            return
        self._render_plan()
        if not self._compiled:
            return
        if self._pending and QMessageBox.question(
                self, "部分位置缺图", "以下素材或位置未完成：\n"
                + "\n".join(self._pending) + "\n\n仍要插入当前方案吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        res = insert_director_plan(self.editor.model, self._compiled)
        self.editor.scene._sync_all()
        self.editor.mark_dirty()
        n = len(res.get("id_map") or {})
        warn = res.get("warnings") or []
        self.editor.say(
            f"AI 导演已插入 {n} 个节点。"
            + (f"（{len(warn)} 条提醒）" if warn else ""),
            warn=bool(warn))
        self.accept()

    def reject(self):
        if self._thread is not None and self._thread.isRunning():
            self._status.setText("导演还在跑，等它结束再关。")
            return
        super().reject()

    def closeEvent(self, e):
        if self._thread is not None and self._thread.isRunning():
            self._status.setText("导演还在跑，等它结束再关。")
            e.ignore()
            return
        super().closeEvent(e)


def _image_icon(path, side):
    if path is None or not path.is_file():
        return QIcon()
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and max(size.width(), size.height()) > side:
        reader.setScaledSize(size.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    return QIcon() if image.isNull() else QIcon(QPixmap.fromImage(image))


class PainterDialog(QDialog):
    """Create or revise assets and retain the conversation with the project."""

    def __init__(self, parent, editor, prefill=None):
        super().__init__(parent)
        self.editor = editor
        self.settings = editor.shell.settings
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
        self.setWindowTitle("AI 画师")
        self.setMinimumSize(760, 700)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 20, 26, 16)
        lay.setSpacing(10)

        head = QHBoxLayout()
        t = QLabel("画师对话")
        t.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:18px; font-weight:700; color:{TEXT_MAIN};")
        sub = QLabel("成图自动入库，立绘和道具可选抠图。")
        sub.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#5C636B;")
        head.addWidget(t)
        head.addStretch(1)
        head.addWidget(sub)
        lay.addLayout(head)

        form = QFormLayout()
        form.setSpacing(8)
        self._cat = QComboBox()
        for key, meta in PAINTER_PRESETS.items():
            self._cat.addItem(meta["label"], key)
        form.addRow("类别：", self._cat)
        self._name = QLineEdit()
        self._name.setPlaceholderText("入库文件名，例如 小樱_笑 / 雨夜便利店")
        form.addRow("素材名：", self._name)
        self._style = QComboBox()
        for s in ("日系赛璐璐", "清透水彩", "厚涂", "电影感"):
            self._style.addItem(s, s)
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
        lay.addLayout(form)

        self._brief = QTextEdit()
        self._brief.setPlaceholderText("描述这张素材：场景、角色外观、情绪、构图……")
        self._brief.setFixedHeight(72)
        lay.addWidget(self._brief)

        self._source_note = QLabel("")
        self._source_note.setWordWrap(True)
        self._source_note.setTextFormat(Qt.TextFormat.PlainText)
        lay.addWidget(self._source_note)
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
        lay.addLayout(reference_actions)
        self._reference_list = QListWidget()
        self._reference_list.setViewMode(QListWidget.ViewMode.IconMode)
        self._reference_list.setIconSize(QSize(54, 54))
        self._reference_list.setFixedHeight(88)
        self._reference_list.currentRowChanged.connect(self._update_painter_controls)
        self._reference_list.itemDoubleClicked.connect(self._preview_reference)
        lay.addWidget(self._reference_list)

        ops = QHBoxLayout()
        self._b_gen = QPushButton("生成并入库")
        self._b_gen.setObjectName("btnPrimary")
        self._b_gen.clicked.connect(self._start)
        self._b_open = QPushButton("打开素材文件夹")
        self._b_open.setObjectName("btnGhost")
        self._b_open.clicked.connect(self._open_folder)
        self._b_use_result = QPushButton("用所选成图继续")
        self._b_use_result.clicked.connect(self._use_result)
        self._b_new = QPushButton("开始新图")
        self._b_new.clicked.connect(self._new_image)
        ops.addWidget(self._b_gen)
        ops.addWidget(self._b_use_result)
        ops.addWidget(self._b_new)
        ops.addWidget(self._b_open)
        ops.addStretch(1)
        lay.addLayout(ops)

        panes = QSplitter()
        self._conversation = QListWidget()
        self._conversation.setMinimumWidth(170)
        self._conversation.setWordWrap(True)
        panes.addWidget(self._conversation)
        self._gallery = QListWidget()
        self._gallery.setViewMode(QListWidget.ViewMode.IconMode)
        self._gallery.setIconSize(QSize(120, 120))
        self._gallery.setResizeMode(QListWidget.ResizeMode.Adjust)
        self._gallery.setMinimumHeight(175)
        panes.addWidget(self._gallery)
        panes.setStretchFactor(1, 1)
        lay.addWidget(panes, 1)
        self._status = QLabel("")
        self._status.setWordWrap(True)
        self._status.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:{ACCENT};")
        lay.addWidget(self._status)

        bottom = QHBoxLayout()
        b_close = QPushButton("关闭")
        b_close.setObjectName("btnGhost")
        b_close.clicked.connect(self.reject)
        bottom.addStretch(1)
        bottom.addWidget(b_close)
        lay.addLayout(bottom)

        self._cat.currentIndexChanged.connect(self._sync_preset)
        self._sync_preset()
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
                                "base": self._base, "active": self._active_turn})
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
        self._b_gen.setText("发送修改要求" if self._active_turn is not None else "生成并入库")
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

    def _sync_preset(self):
        cat = self._cat.currentData() or "bg"
        meta = PAINTER_PRESETS[cat]
        self._size_lab.setText(meta["size"].replace("*", " × "))
        self._transparent.setChecked(bool(meta["transparent"]))
        self._transparent.setEnabled(bool(meta["transparent"]))

    def _apply_prefill(self, item):
        cat = str(item.get("cat") or "")
        key = {"bg": "bg", "char": "char_full", "item": "item"}.get(cat, "bg")
        idx = self._cat.findData(key)
        self._cat.setCurrentIndex(idx if idx >= 0 else 0)
        brief = str(item.get("brief") or "").strip()
        self._brief.setPlainText(brief)
        if not self._name.text().strip():
            stem = _safe_asset_stem("AI_" + brief[:12])
            self._name.setText(stem)
        self._status.setText(f"来自导演缺件：{brief}（{item.get('for', '')}）")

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
        source_paths = ([self._base] if self._base and self._supports_refs else []) + [
            ref["path"] for ref in self._references]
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
            if self._base and self._supports_refs:
                request += "以第一张参考图为底图，保留本轮未要求更改的细节。"
        style = self._style.currentData()
        self._submission = {"request": brief, "instructions": instructions,
                            "references": source_paths, "category": cat, "style": style,
                            "name": name}
        self._status.setText("画师正在出图……（云端任务可能要十几秒）")
        thread = QThread(self)
        worker = PainterWorker(self.settings, self.editor.assets, cat, name,
                               request, style,
                               meta["size"], self._n.value(), seed,
                               self._transparent.isChecked() and meta["transparent"],
                               references=references)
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
        for widget in (self._brief, self._name, self._style, self._cat, self._n, self._seed):
            widget.setEnabled(enabled)
        self._transparent.setEnabled(enabled and PAINTER_PRESETS[self._cat.currentData()]["transparent"])

    def _thread_done(self):
        self._thread = None
        self._worker = None
        self._submission = None
        self._set_painter_fields_enabled(True)
        self._update_painter_controls()

    def _on_done(self, paths, notes):
        if paths and self._submission is not None:
            images = [self._history.relative(path) for path in paths]
            self._turns.append(dict(self._submission, images=images))
            self._active_turn = len(self._turns) - 1
            self._name.setText(self._submission["name"])
            if self._supports_refs:
                self._base = images[0] if len(images) == 1 and len(self._references) < REFERENCE_LIMIT else ""
            self._brief.clear()
            self._show_painter_history()
            self._show_references()
        self._status.setText(
            f"已入库 {len(paths)} 张。" + ("；".join(notes) if notes else ""))
        if paths:
            _refresh_ai_shelves(self.editor)
            self._save_painter_history()
            self.editor.say(f"AI 画师已入库 {len(paths)} 张素材。")

    def _on_fail(self, msg):
        self._status.setText("这次没画成：" + msg)

    def reject(self):
        if self._thread is not None and self._thread.isRunning():
            self._status.setText("画师还在出图，等它结束再关。")
            return
        super().reject()

    def closeEvent(self, e):
        if self._thread is not None and self._thread.isRunning():
            self._status.setText("画师还在出图，等它结束再关。")
            e.ignore()
            return
        super().closeEvent(e)
