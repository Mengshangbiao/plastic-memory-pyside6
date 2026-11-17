"""Story, director, and painter interfaces."""

from pathlib import Path
import json
import os

from plastic_memory.ai.client import ai_outline_md_path
from plastic_memory.ai.config import PAINTER_PRESETS
from plastic_memory.ai.director import (
    build_asset_catalog,
    compile_director_plan,
    director_system_prompt,
    insert_director_plan,
    validate_director_plan,
)
from plastic_memory.ai.workers import (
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
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QIcon,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPixmap,
    QPushButton,
    QSize,
    QSpinBox,
    QTextEdit,
    QThread,
    QVBoxLayout,
)
from plastic_memory.services.storage import save_settings


class AiStoryDialog(QDialog):
    """AI 剧情助手：三步工作流。

    ① 梳理：把自由文本（灵感/草稿）交给 AI → 生成「故事线.md」存到工程目录；
    ② 修改：用户用记事本等任意编辑器按 MD 内嵌的「修改指南」自行修改；
    ③ 生成：读修改后的 MD → AI 转节点 → 预览 → 插入画布（自动连线+排版，
       只生成节点文本，演出仍由用户自己编辑）。
    """

    def __init__(self, parent, editor):
        super().__init__(parent)
        self.editor = editor
        self.shell = editor.shell
        self.setWindowTitle("AI 剧情助手")
        self.setMinimumSize(620, 640)
        self._plan = None                    # 待插入的节点方案
        self._id_map = None                  # AI 短id → 实际 nid

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 24, 14)
        lay.setSpacing(10)
        t = QLabel("三步：贴文本梳理 → 照指南改「故事线.md」→ 回来生成节点")
        t.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4;")
        lay.addWidget(t)

        # -- ① 梳理 ---------------------------------------------------------
        g1 = QFrame()
        g1.setObjectName("panel")
        v1 = QVBoxLayout(g1)
        v1.setContentsMargins(12, 10, 12, 10)
        v1.setSpacing(6)
        h1 = QLabel("① 梳理故事线")
        h1.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:14px; font-weight:700; color:{TEXT_MAIN};")
        v1.addWidget(h1)
        self._input = QTextEdit()
        self._input.setPlaceholderText(
            "把你的故事灵感、草稿或设定贴到这里……\nAI 会梳理成一份「故事线.md」，放在工程文件夹里。")
        self._input.setMinimumHeight(150)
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
        row1.addStretch(1)
        v1.addLayout(row1)
        lay.addWidget(g1)

        # -- ② 修改提示（静态） --------------------------------------------
        c2 = QLabel("② 用记事本打开「故事线.md」，按文件顶部的「修改指南」改好保存"
                    "（改完回到这里点下面的按钮）")
        c2.setWordWrap(True)
        c2.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:#5C636B;")
        lay.addWidget(c2)

        # -- ③ 生成节点 -----------------------------------------------------
        g3 = QFrame()
        g3.setObjectName("panel")
        v3 = QVBoxLayout(g3)
        v3.setContentsMargins(12, 10, 12, 10)
        v3.setSpacing(6)
        h3 = QLabel("③ 根据故事线生成节点")
        h3.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:14px; font-weight:700; color:{TEXT_MAIN};")
        v3.addWidget(h3)
        self._b_nodes = QPushButton("🧠 生成节点并预览")
        self._b_nodes.setObjectName("btnPrimary")
        self._b_nodes.clicked.connect(self._do_nodes)
        v3.addWidget(self._b_nodes)
        self._tree = QListWidget()
        self._tree.setMinimumHeight(160)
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
        lay.addWidget(g3)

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

        lay.addStretch(1)

        box = QHBoxLayout()
        b_close = QPushButton("关闭")
        b_close.setObjectName("btnGhost")
        b_close.clicked.connect(self.reject)
        box.addStretch(1)
        box.addWidget(b_close)
        lay.addLayout(box)
        self._refresh_md_status()

    # -- 状态与工具 ---------------------------------------------------------
    def _md_path(self):
        return ai_outline_md_path(self.editor.project_path)

    def _refresh_md_status(self):
        p = self._md_path()
        if p.exists():
            self._b_nodes.setEnabled(True)
            try:
                txt = p.read_text("utf-8")
            except Exception:
                txt = ""
            self._status.setText(
                f"✓ 故事线已就绪：{p}\n（共 {len(txt.splitlines())} 行，可在外部继续修改）")
        else:
            self._b_nodes.setEnabled(False)
            self._status.setText(f"还没有故事线：先在上面贴文本点「梳理成故事线」。")

    def _open_folder(self):
        d = self._md_path().parent
        try:
            os.startfile(str(d))            # Windows：资源管理器打开工程文件夹
        except Exception:
            QMessageBox.information(self, "工程文件夹", str(d))

    def _busy(self, on, text="AI 正在思考……"):
        self._b_outline.setEnabled(not on)
        self._b_nodes.setEnabled(not on and self._md_path().exists())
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
        if len(txt) < 20:
            QMessageBox.information(
                self, "文本太短",
                "再写几句吧——至少两三行文字，AI 才有东西可以梳理。")
            return
        self._busy(True, "AI 正在梳理故事线……")
        _start_ai_worker(self, "outline", txt)

    def _ai_done(self, md):
        p = self._md_path()
        try:
            p.write_text(md, "utf-8")
        except Exception:
            self._ai_fail(f"故事线写不进工程文件夹：{p}")
            return
        self._busy(False)
        self._refresh_md_status()
        self._status.setText(
            f"✓ 故事线已生成：{p}\n"
            "下一步：用记事本打开它，按顶部的「修改指南」修改并保存，\n"
            "然后回到这里点「③ 生成节点并预览」。（「打开工程文件夹」直达）")

    def _ai_nodes(self, plan, errs):
        self._busy(False)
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
        p = self._md_path()
        if not p.exists():
            QMessageBox.information(self, "还没有故事线", "先完成第①步生成故事线。")
            return
        try:
            md = p.read_text("utf-8")
        except Exception:
            QMessageBox.warning(self, "读取失败", f"故事线文件读不出来：{p}")
            return
        self._busy(True, "AI 正在把故事线转成节点……")
        _start_ai_worker(self, "nodes", md)

    def _insert_plan(self):
        """把方案插入画布：人物入表 → 节点分层排版 → 连线 → 刷新画布。"""
        if not self._plan:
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


class DirectorDialog(QDialog):
    """AI 导演：故事线 → 分场/分镜 → 预览 → 插入画布。

    素材来源是显式选项：
      · 只用已导入素材：缺件时让导演改写剧情绕开；
      · 允许画师生成：缺件写进 needs_assets，画师接口后续接入。
    """

    def __init__(self, parent, editor):
        super().__init__(parent)
        self.editor = editor
        self.settings = editor.shell.settings
        self._plan = None
        self._compiled = None
        self._catalog = None
        self._needs_items = []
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
        self._mode.addItem("允许画师生成缺失素材（列 brief）", "generate")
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
                "缺的素材会列成 needs_assets（类别 + brief + 场景）。画师接口接上后"
                "可以一键开画；现在先把清单留好，不会偷偷引用不存在的文件。")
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
        self._b_insert.setEnabled(not on and self._compiled is not None)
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
        allow = self._mode.currentData() == "generate"
        system = director_system_prompt(self._catalog, allow_generated=allow)
        self._compiled = None
        self._needs_items = []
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

    def _on_fail(self, msg):
        self._busy(False, "这次没成：" + msg)

    def _on_plan(self, plan, reasoning):
        self._busy(False)
        fixed, errors, warnings, needs = validate_director_plan(
            plan, self._catalog)
        compiled = compile_director_plan(plan, self._catalog)
        warnings = list(warnings) + list(compiled.get("warnings") or [])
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
                shots = len(b.get("shots") or [])
                self._tree.addItem(
                    f"      {b.get('speaker')}：{(b.get('text') or '')[:22]}"
                    f"{'…' if len(b.get('text') or '') > 22 else ''}"
                    f"（{shots} 镜）")
        for e in fixed.get("endings") or []:
            if isinstance(e, dict):
                self._tree.addItem(f"  {e.get('id')} 结局「{e.get('label')}」")
        for w in warnings[:10]:
            self._tree.addItem(f"  △ {w}")
        if len(warnings) > 10:
            self._tree.addItem(f"  △ ……还有 {len(warnings) - 10} 条提醒")
        self._needs_items = list(needs)
        self._b_paint.setEnabled(bool(needs) and self._mode.currentData() == "generate")
        if needs:
            if self._mode.currentData() == "imported":
                warnings.insert(
                    0, "当前是「只用已导入素材」，导演却列了缺件；"
                       "请手动补素材，或切到「允许画师生成」。")
            briefs = "；".join(f"{n['cat']}：{n['brief']}" for n in needs[:6])
            self._needs.setText(f"缺 {len(needs)} 件素材：{briefs}")
        else:
            self._needs.setText("素材齐全。")
        if errors or compiled.get("errors"):
            errs = list(errors) + list(compiled.get("errors") or [])
            self._compiled = None
            self._status.setText("方案还不能落地：" + "；".join(errs[:4]))
            return
        self._compiled = compiled
        self._b_insert.setEnabled(True)
        beat_n = sum(len(s.get("beats") or [])
                     for s in fixed.get("scenes") or [] if isinstance(s, dict))
        self._status.setText(
            f"方案就绪：{len(fixed.get('scenes') or [])} 场 / {beat_n} beat。"
            "确认后插入画布；插入后仍可手动改。")

    def _paint_needs(self):
        items = getattr(self, "_needs_items", None) or []
        if not items:
            return
        dlg = PainterDialog(self, self.editor, items[0])
        dlg.exec()
        self._status.setText(
            "素材补完后，重新点「生成导演方案」，导演才看得见新素材。")

    def _insert(self):
        if not self._compiled:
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


class PainterDialog(QDialog):
    """AI 画师：千问出图 → 入库 →（可选）抠图；可从导演缺件清单带入。"""

    def __init__(self, parent, editor, prefill=None):
        super().__init__(parent)
        self.editor = editor
        self.settings = editor.shell.settings
        self._thread = None
        self._worker = None
        self.setWindowTitle("AI 画师")
        self.setMinimumSize(760, 700)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(26, 20, 26, 16)
        lay.setSpacing(10)

        head = QHBoxLayout()
        t = QLabel("让画师补一张素材")
        t.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:18px; font-weight:700; color:{TEXT_MAIN};")
        sub = QLabel("千问出图，自动入库；立绘/道具可选 rembg 抠图。")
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
        self._brief.setMinimumHeight(96)
        lay.addWidget(self._brief)
        note = QLabel("同一角色多表情：素材名写「角色_表情」，描述沿用同一张角色设定卡；"
                      "一致性上限取决于模型，建议先出基准图再改表情描述。")
        note.setWordWrap(True)
        note.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#5C636B;")
        lay.addWidget(note)

        ops = QHBoxLayout()
        self._b_gen = QPushButton("生成并入库")
        self._b_gen.setObjectName("btnPrimary")
        self._b_gen.clicked.connect(self._start)
        self._b_open = QPushButton("打开素材文件夹")
        self._b_open.setObjectName("btnGhost")
        self._b_open.clicked.connect(self._open_folder)
        ops.addWidget(self._b_gen)
        ops.addWidget(self._b_open)
        ops.addStretch(1)
        lay.addLayout(ops)

        self._gallery = QListWidget()
        self._gallery.setViewMode(QListWidget.ViewMode.IconMode)
        self._gallery.setIconSize(QSize(150, 150))
        self._gallery.setResizeMode(QListWidget.ResizeMode.Adjust)
        self._gallery.setMinimumHeight(210)
        lay.addWidget(self._gallery, 1)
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
        self._status.setText("画师正在出图……（云端任务可能要十几秒）")
        self._b_gen.setEnabled(False)
        self._cat.setEnabled(False)
        self._transparent.setEnabled(False)
        thread = QThread(self)
        worker = PainterWorker(self.settings, self.editor.assets, cat, name,
                               brief, self._style.currentData(),
                               meta["size"], self._n.value(), seed,
                               self._transparent.isChecked() and meta["transparent"])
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
        PainterWorker._alive.append(worker)
        thread.start()

    def _thread_done(self):
        self._thread = None
        self._worker = None
        self._b_gen.setEnabled(True)
        self._cat.setEnabled(True)
        self._sync_preset()

    def _on_done(self, paths, notes):
        valid = []
        for p in paths:
            pm = QPixmap(p)
            if pm.isNull():
                notes.append(f"{Path(p).name} 不是可识别图片，已删除")
                try:
                    Path(p).unlink()
                except Exception:
                    pass
                continue
            pm.save(str(p), "PNG")       # 统一转成真正的 PNG（云端可能回 JPEG）
            valid.append(p)
            self._gallery.addItem(QListWidgetItem(QIcon(pm), Path(p).name))
        self._status.setText(
            f"已入库 {len(valid)} 张。" + ("；".join(notes) if notes else ""))
        for attr in ("_shelf_char", "_shelf_bg"):
            shelf = getattr(self.editor, attr, None)
            if shelf is not None:
                try:
                    shelf.reload(self.editor.assets)
                except Exception:
                    pass
        if valid:
            self.editor.say(f"AI 画师已入库 {len(valid)} 张素材。")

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
