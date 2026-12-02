"""AI 导演对话框"""

from plastic_memory.ai.client import ai_outline_md_path
from plastic_memory.ai.config import PAINTER_PRESETS
from plastic_memory.ai.director import (
    build_asset_catalog,
    catalog_has,
    compile_director_plan,
    director_system_prompt,
    insert_director_plan,
    prepare_director_assets,
    validate_director_plan,
)
from plastic_memory.ai.workers import DirectorPaintWorker, DirectorWorker
from plastic_memory.constants import ACCENT, FONT_UI, TEXT_MAIN
from plastic_memory.qt import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTextEdit,
    QThread,
    QVBoxLayout,
    QWidget,
    Qt,
)
from plastic_memory.services.storage import save_settings


class DirectorPage(QWidget):
    """AI导演页面：把故事线排成一场戏，预览并派发缺失素材。"""

    def __init__(self, parent, editor, on_back=None):
        super().__init__(parent)
        self.editor = editor
        self.settings = editor.shell.settings
        self._on_back = on_back
        self._plan = None
        self._compiled = None
        self._inserted = False
        self._catalog = None
        self._needs_items = []
        self._pending = []
        self._bindings = {}
        self._paint_notes = {}
        self._paint_descriptions = {}
        self._allow_generated = False
        self._thread = None
        self._worker = None
        self.setMinimumSize(900, 750)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(48, 32, 48, 24)
        lay.setSpacing(14)

        # 顶部返回按钮
        top_bar = QHBoxLayout()
        b_back = QPushButton("← 返回")
        b_back.setObjectName("btnGhost")
        b_back.clicked.connect(self._go_back)
        top_bar.addWidget(b_back)
        top_bar.addStretch(1)
        lay.addLayout(top_bar)

        head = QHBoxLayout()
        t = QLabel("AI 导演")
        t.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:20px; font-weight:700; color:{TEXT_MAIN};")
        sub = QLabel("把故事线排成一场戏 · 分场分镜选素材")
        sub.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4;")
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
        self._txt.setMinimumHeight(200)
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
        b_close.clicked.connect(self._go_back)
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
        self._b_insert.setEnabled(not on and (self._compiled is not None or self._inserted))
        self._b_paint.setEnabled(not on and self._compiled is not None and self._allow_generated
                                 and self._mode.currentData() == "generate"
                                 and bool(self._needs_items))
        if text:
            self._status.setText(text)

    def _start(self):
        if self._inserted:
            self._status.setText("方案已插入画布但尚未保存，请先重试保存。")
            return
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
        worker = DirectorWorker(self.settings, text, system, self._catalog)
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
        thread.start()

    def _thread_done(self):
        self._thread = None
        self._worker = None
        self._busy(False)

    def _on_fail(self, msg):
        self._status.setText("这次没成：" + msg)
        self._tree.clear()
        for line in msg.splitlines():
            self._tree.addItem(line)

    def _on_plan(self, plan, reasoning):
        self._plan = plan
        self._render_plan()

    def _render_plan(self):
        self._catalog = build_asset_catalog(self.editor.model, self.editor.assets)
        prepared, jobs, binding_warnings = prepare_director_assets(self._plan, self._catalog,
                                                                   self._bindings)
        source = self._txt.toPlainText()
        fixed, errors, warnings, needs = validate_director_plan(prepared, self._catalog, source)
        compiled = compile_director_plan(prepared, self._catalog, source_text=source)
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
            for error in dict.fromkeys(errors + compiled.get("errors", [])):
                self._tree.addItem("✕ " + error)
            self._status.setText("方案还不能插入：" + "；".join(errors[:2]) + "（完整问题见上方列表）")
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
        from plastic_memory.ui.ai_dialogs.common import refresh_ai_shelves
        self._thread_done()
        refresh_ai_shelves(self.editor)
        self._render_plan()

    def _insert(self):
        if self._thread is not None:
            return
        if self._inserted:
            self._save_inserted()
            return
        if not self._compiled:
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
        scene = self.editor.scene
        res = self.editor.apply_canvas_change(lambda: insert_director_plan(
            self.editor.model, self._compiled, layout_width=scene.layout_width()))
        scene.reveal_layout_start(res["id_map"].values())
        self._inserted = True
        self._insert_result = res
        self._b_gen.setEnabled(False)
        self._b_md.setEnabled(False)
        self._b_paint.setEnabled(False)
        self._mode.setEnabled(False)
        self._txt.setReadOnly(True)
        self._b_insert.setText("重试保存（已插入）")
        self._save_inserted()

    def _save_inserted(self):
        if not self.editor.save_project(silent=True):
            self._status.setText("节点已在画布中，保存未完成。请处理保存问题后点「重试保存」；不会重复插入。")
            return
        res = self._insert_result
        warn = res.get("warnings") or []
        message = f"AI 导演已插入并保存 {len(res.get('id_map') or {})} 个节点。"
        if warn:
            message += f"（{len(warn)} 条提醒）"
        self.editor.say(message, warn=bool(warn))
        self._status.setText(message)
        self._b_insert.setEnabled(False)
        if self._on_back:
            self._on_back()

    def _go_back(self):
        """返回编辑器"""
        if self._thread is not None and self._thread.isRunning():
            self._status.setText("导演还在跑，等它结束再关。")
            return
        if self._on_back:
            self._on_back()


# 保留旧的 Dialog 类作为向后兼容包装
class DirectorDialog(QDialog):
    """向后兼容的弹窗包装"""

    def __init__(self, parent, editor):
        super().__init__(parent)
        self.setWindowTitle("AI 导演")
        self.setMinimumSize(900, 750)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        def _wrap_back():
            if self._page._thread is None or not self._page._thread.isRunning():
                self.accept()

        self._page = DirectorPage(self, editor, _wrap_back)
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
        if self._page._thread is not None and self._page._thread.isRunning():
            self._page._status.setText("导演还在跑，等它结束再关。")
            return
        super().reject()

    def closeEvent(self, e):
        if self._page._thread is not None and self._page._thread.isRunning():
            self._page._status.setText("导演还在跑，等它结束再关。")
            e.ignore()
            return
        super().closeEvent(e)
