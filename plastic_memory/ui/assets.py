"""Asset import, preview, and shelf windows."""

from pathlib import Path

from plastic_memory.constants import (
    ACCENT,
    ACCENT_BRIGHT,
    ASSET_CATS,
    AUDIO_CATS,
    EMOTION,
    FLOAT,
    FONT_UI,
    HAIRLINE,
    PANEL,
    TEXT_DIM,
    TEXT_MAIN,
)
from plastic_memory.core.graph import asset_refs
from plastic_memory.qt import (
    QCheckBox,
    QColor,
    QComboBox,
    QDialog,
    QEvent,
    QFileDialog,
    QHBoxLayout,
    QIcon,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPixmap,
    QPoint,
    QPushButton,
    QSize,
    QThread,
    QVBoxLayout,
    QWidget,
    Qt,
    Signal,
)
from plastic_memory.services.assets import AssetManager
from plastic_memory.services.matting import MATTING_CATS, MattingWorker
from plastic_memory.services.project_io import send_to_recycle
from plastic_memory.ui.story_dialogs import _no_default


class _DropList(QListWidget):
    """接收系统文件拖放的素材列表（从资源管理器拖入即入库）。"""

    dropped = Signal(list)          # [Path, ...]

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        if e.mimeData().hasUrls():
            files = [Path(u.toLocalFile()) for u in e.mimeData().urls()
                     if u.isLocalFile()]
            if files:
                self.dropped.emit(files)
            e.acceptProposedAction()
            return
        super().dropEvent(e)


class ImportDialog(QDialog):
    """导入界面：7 个子界面（背景音/点击音/人物音/特殊音效/背景图/人物图/物品图）。

    拖拽常见音频/图片文件进入对应子界面，后台放入不同文件夹便于调用；
    也可用「添加文件」按钮兜底（部分环境系统拖放不可用时）。
    """

    def __init__(self, parent, assets: AssetManager, model=None):
        super().__init__(parent)
        self.setWindowTitle("导入素材")
        self.assets = assets
        # 引用检查用：编辑页传 model；单独构造（截图/测试）时退回宿主
        self.model = model if model is not None else getattr(parent, "model", None)
        self.setMinimumSize(640, 460)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 18, 24, 14)
        lay.setSpacing(10)

        head = QHBoxLayout()
        t = QLabel("把回忆的碎片收进抽屉")
        t.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:17px; font-weight:700; color:{TEXT_MAIN};")
        tip = QLabel("把文件从桌面/资源管理器拖进右侧列表即可入库")
        tip.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#5C636B;")
        head.addWidget(t)
        head.addStretch(1)
        head.addWidget(tip)
        lay.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(12)

        self._cats = QListWidget()
        self._cats.setFixedWidth(150)
        self._cats.setStyleSheet(
            f"QListWidget {{ background:{PANEL}; border:1px solid {HAIRLINE};"
            " border-radius:4px; outline:none; font-family:'Microsoft YaHei UI';"
            f" font-size:14px; color:{TEXT_MAIN}; }}"
            f"QListWidget::item {{ height:44px; padding-left:12px; border-radius:4px; }}"
            f"QListWidget::item:hover {{ background:{FLOAT}; }}"
            f"QListWidget::item:selected {{ background:rgba(92,141,255,0.18); color:{ACCENT_BRIGHT}; }}")
        for cat, label in ASSET_CATS:
            pm = QPixmap(14, 14)
            # 分类小色点用情绪色：音频=静青，图片=爱粉（提示词：图标用情绪色）
            pm.fill(QColor(EMOTION["静"] if cat in AUDIO_CATS else EMOTION["爱"]))
            it = QListWidgetItem(QIcon(pm), label)
            it.setData(Qt.ItemDataRole.UserRole, cat)
            self._cats.addItem(it)
        self._cats.setCurrentRow(0)
        self._cats.currentRowChanged.connect(self._refresh)
        body.addWidget(self._cats)

        right = QVBoxLayout()
        right.setSpacing(8)
        self._where = QLabel("")
        self._where.setWordWrap(True)
        self._where.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#969CA4;")
        self._list = _DropList()
        self._list.dropped.connect(self._import)
        self._list.setStyleSheet(
            f"QListWidget {{ background:{PANEL}; border:2px dashed rgba(255,255,255,0.18);"
            " border-radius:4px; outline:none; font-family:'Microsoft YaHei UI';"
            f" font-size:13px; color:{TEXT_MAIN}; }}"
            f"QListWidget::item {{ height:38px; padding-left:12px; border-radius:4px; }}"
            f"QListWidget::item:hover {{ background:{FLOAT}; }}"
            f"QListWidget::item:selected {{ background:rgba(92,141,255,0.18); color:{ACCENT_BRIGHT}; }}")
        btns = QHBoxLayout()
        b_add = QPushButton("＋ 添加文件…")
        b_add.clicked.connect(self._pick_files)
        b_del = QPushButton("删除选中")
        b_del.setObjectName("btnGhost")
        b_del.clicked.connect(self._remove_selected)
        b_ok = QPushButton("完成")
        b_ok.setObjectName("btnPrimary")
        b_ok.clicked.connect(self.accept)
        btns.addWidget(b_add)
        btns.addWidget(b_del)
        btns.addStretch(1)
        btns.addWidget(b_ok)
        right.addWidget(self._where)
        right.addWidget(self._list, 1)
        self._list.itemDoubleClicked.connect(self._preview_item)
        # AI 抠图选项行（人物图/物品图专用；背景图整张都是背景，不抠）
        self._mat_row = QWidget()
        mh = QHBoxLayout(self._mat_row)
        mh.setContentsMargins(0, 0, 0, 0)
        mh.setSpacing(8)
        self._ck_mat = QCheckBox("AI 抠图：导入后自动去背景")
        self._ck_mat.setChecked(True)
        self._ck_mat.setStyleSheet(
            f"font-family:'{FONT_UI}'; font-size:12px; color:{TEXT_MAIN};")
        self._cb_model = QComboBox()
        for _label, _name in MattingWorker.MODELS:
            self._cb_model.addItem(_label)
        self._cb_model.setToolTip(
            "通用：各类图片；动漫角色：立绘/插画；真人照片：实拍人像\n"
            + ("模型已随程序附带（程序目录 models 文件夹），完全离线可用"
               if MattingWorker.bundled_ready() else
               "模型首次使用会联网下载（每个约 170MB），之后离线可用"))
        mh.addWidget(self._ck_mat)
        mh.addWidget(self._cb_model)
        mh.addStretch(1)
        right.addWidget(self._mat_row)
        right.addLayout(btns)
        body.addLayout(right, 1)
        lay.addLayout(body, 1)
        # 已入库素材右键补抠
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.customContextMenuRequested.connect(self._ctx_menu)

        self._msg = QLabel("")
        self._msg.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:{ACCENT};")
        lay.addWidget(self._msg)

        self._refresh()

    def _cat(self):
        it = self._cats.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it else "bgm"

    def _refresh(self, *_):
        cat = self._cat()
        names = self.assets.list(cat)
        is_img = cat not in AUDIO_CATS
        self._list.clear()
        self._list.setIconSize(QSize(48, 48))
        # 图片类带缩略图、行高加大；双击可预览大图
        self._list.setStyleSheet(
            f"QListWidget {{ background:{PANEL}; border:2px dashed rgba(255,255,255,0.18);"
            " border-radius:4px; outline:none; font-family:'Microsoft YaHei UI';"
            f" font-size:13px; color:{TEXT_MAIN}; }}"
            f"QListWidget::item {{ height:{56 if is_img else 38}px;"
            " padding-left:10px; border-radius:4px; }}"
            f"QListWidget::item:hover {{ background:{FLOAT}; }}"
            f"QListWidget::item:selected {{ background:rgba(92,141,255,0.18); color:{ACCENT_BRIGHT}; }}")
        for name in names:
            it = QListWidgetItem(name)
            if is_img:
                pm = self.assets.pixmap(cat, name)
                if pm is not None:
                    it.setIcon(QIcon(pm.scaled(48, 48, Qt.AspectRatioMode.KeepAspectRatio,
                                               Qt.TransformationMode.SmoothTransformation)))
            self._list.addItem(it)
        if not names:
            hint = ("这里还空着——把音频文件拖进来"
                    if cat in AUDIO_CATS else "这里还空着——把图片文件拖进来（双击可预览）")
            it = QListWidgetItem(hint)
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            it.setForeground(QColor(TEXT_DIM))
            self._list.addItem(it)
        self._where.setText(
            f"存放位置：{self.assets.dir(cat)}　·　共 {len(names)} 个文件")
        # 抠图选项仅人物图/物品图可见（背景图不抠）
        self._mat_row.setVisible(cat in MATTING_CATS)

    def _import(self, files):
        cat = self._cat()
        ok, skipped, imported = self.assets.import_files(cat, files)
        self._refresh()
        msg = f"已入库 {ok} 个文件到「{self.assets.cat_label(cat)}」"
        if skipped:
            msg += "；跳过：" + "，".join(skipped[:3]) + ("…" if len(skipped) > 3 else "")
        self._msg.setText(msg)
        # 勾了自动抠图：入库后后台去背景（界面不卡）
        if imported and cat in MATTING_CATS and self._ck_mat.isChecked():
            self._start_matting(imported)

    def _preview_item(self, item):
        cat = self._cat()
        if cat in AUDIO_CATS or item is None or not item.text():
            return
        AssetPreviewDialog(self, cat, item.text(), self.assets).exec()

    def _pick_files(self):
        cat = self._cat()
        flt = ("音频文件 (*.wav *.mp3 *.ogg *.m4a *.flac *.aac)"
               if cat in AUDIO_CATS
               else "图片文件 (*.png *.jpg *.jpeg *.webp *.bmp *.gif)")
        files, _ = QFileDialog.getOpenFileNames(
            self, f"添加{self.assets.cat_label(cat)}", "", flt)
        if files:
            self._import([Path(f) for f in files])

    def _remove_selected(self):
        cat = self._cat()
        names = [it.text() for it in self._list.selectedItems()
                 if it.flags() & Qt.ItemFlag.ItemIsSelectable]
        if not names:
            return
        used = []
        for name in names:
            refs = asset_refs(self.model, cat, name)
            if refs:
                used.append((name, refs))
        if used:
            lines = []
            for name, refs in used[:5]:
                tail = "…" if len(refs) > 3 else ""
                lines.append(f"「{name}」被 {len(refs)} 处使用："
                             f"{'、'.join(refs[:3])}{tail}")
            if len(used) > 5:
                lines.append(f"……还有 {len(used) - 5} 个素材也在被使用。")
            ret = QMessageBox.warning(
                self, "这些素材还在用",
                "删掉后，用到它们的段落会变成空白：\n\n" + "\n".join(lines) +
                "\n\n文件会移入回收站，仍要删除吗？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        else:
            ret = QMessageBox.question(
                self, "删除素材",
                f"把选中的 {len(names)} 个文件移入回收站？\n"
                "（想反悔可以从回收站找回）",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ret != QMessageBox.Yes:
            return
        failed = []
        for name in names:
            if send_to_recycle(self.assets.path(cat, name)):
                continue
            if not self.assets.remove(cat, name):      # 非 Windows/回收站不可用
                failed.append(name)
        self._refresh()
        if failed:
            QMessageBox.warning(
                self, "有文件没删掉",
                "这些文件可能正被别的程序占用：\n" + "\n".join(failed[:6]))

    # -- AI 抠图 ---------------------------------------------------------
    def _ctx_menu(self, gp):
        """右键菜单：对已入库素材补抠（当初导入时没勾自动抠图的补救入口）。"""
        if self._cat() not in MATTING_CATS or not self._list.selectedItems():
            return
        menu = QMenu(self)
        menu.addAction("AI 抠图（去背景）选中项").triggered.connect(self._mat_selected)
        menu.exec(self._list.viewport().mapToGlobal(gp))

    def _mat_selected(self):
        cat = self._cat()
        paths = [self.assets.path(cat, it.text())
                 for it in self._list.selectedItems()]
        paths = [p for p in paths if p.exists()]
        if paths:
            self._start_matting(paths)

    def _start_matting(self, paths):
        """后台逐张 AI 抠图：不卡界面；中途关窗也会安全跑完不崩溃。"""
        idx = self._cb_model.currentIndex()
        model = MattingWorker.MODELS[idx][1] if 0 <= idx < len(MattingWorker.MODELS) \
            else "isnet-general-use"
        thread = QThread()
        worker = MattingWorker(paths, model)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progressed.connect(self._mat_progress)
        worker.done.connect(self._mat_done)
        worker.failed.connect(self._mat_failed)
        worker.done.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.done.connect(worker.deleteLater)
        worker.failed.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        # 持引用：局部变量出作用域后 Python 会回收 C++ 对象，
        # started→run 连接随之失效（线程空转、不抠图、退出崩溃）。
        # 列表挂在类上：worker 跑完在 finally 里自清，对话框先关也不受影响。
        MattingWorker._alive.append(worker)
        MattingWorker._active.append(thread)

        def _drop(*_a, t=thread):
            if t in MattingWorker._active:
                MattingWorker._active.remove(t)

        thread.finished.connect(_drop)
        thread.start()
        self._msg.setText(f"AI 抠图准备中（共 {len(paths)} 张）…")

    def _mat_progress(self, done_n, total, name):
        if total:
            txt = f"AI 抠图中 {done_n}/{total}"
            if name:
                txt += f"（{name}）"
            self._msg.setText(txt + "…")

    def _mat_done(self, ok, skip, bad):
        self._refresh()
        parts = [f"抠图完成：{ok} 张已去背景"]
        if skip:
            parts.append(f"{skip} 张已带透明自动跳过")
        if bad:
            parts.append(f"{bad} 张失败")
        self._msg.setText("；".join(parts))

    def _mat_failed(self, msg):
        QMessageBox.warning(self, "AI 抠图不可用", msg)


class AssetPreviewDialog(QDialog):
    """素材大图预览：双击素材条目打开，看清楚再用。"""

    def __init__(self, parent, cat, name, assets):
        super().__init__(parent)
        self.setWindowTitle(f"预览 · {name}")
        pm = assets.pixmap(cat, name)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 10)
        lay.setSpacing(10)
        if pm is None:
            tip = QLabel("这张素材读取失败，可能已被移动或删除。")
            tip.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:14px; color:#FF5C5C;")
            lay.addWidget(tip)
            w = h = 240
        else:
            cap = QLabel(f"{name}　·　{pm.width()} × {pm.height()} px　·　"
                         f"{AssetManager.cat_label(cat)}")
            cap.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            cap.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:#969CA4;")
            scaled = pm.scaled(900, 600, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
            lab = QLabel()
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lab.setPixmap(scaled)
            lay.addWidget(cap)
            lay.addWidget(lab, 1)
            w, h = scaled.width(), scaled.height()
        self.resize(min(960, w + 40), h + 110)
        box = QHBoxLayout()
        box.addStretch(1)
        b_close = QPushButton("关闭")
        b_close.setObjectName("btnPrimary")
        _no_default(b_close)
        b_close.clicked.connect(self.accept)
        box.addWidget(b_close)
        lay.addLayout(box)


class AssetShelf(QWidget):
    """演出编辑器的素材窗口（人物图 / 背景图）：独立工具小窗。

    - 独立窗口（Qt.Tool）：不压在舞台上，可拖到屏幕任意位置；
    - 网格大缩略图（150px），素材看得清；
    - 双击条目＝大图预览（AssetPreviewDialog）；
    - 按住条目拖到舞台上松手＝放置（与工具栏同款交互，不走系统 OLE 拖放）。
    """

    dropped_out = Signal(str, str, QPoint)      # 类别, 素材名, 全局坐标

    def __init__(self, cat, assets, parent_window=None):
        super().__init__(parent_window, Qt.WindowType.Tool)
        self.cat = cat
        self._assets = assets
        self._press = None
        self._placing = None
        self.setWindowTitle(f"{AssetManager.cat_label(cat)} · 素材")
        self.setMinimumSize(300, 360)
        self.resize(376, 640)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        self._list = QListWidget()
        self._list.setViewMode(QListWidget.ViewMode.IconMode)
        self._list.setIconSize(QSize(150, 150))
        self._list.setGridSize(QSize(162, 182))
        self._list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self._list.setMovement(QListWidget.Movement.Static)
        self._list.setWordWrap(True)
        self._list.setSpacing(8)
        self._list.setStyleSheet(
            f"QListWidget {{ background:{PANEL}; border:1px solid {HAIRLINE};"
            " border-radius:4px; outline:none; font-family:'Microsoft YaHei UI';"
            f" font-size:12px; color:{TEXT_MAIN}; }}"
            f"QListWidget::item {{ border-radius:4px; padding:4px; }}"
            f"QListWidget::item:hover {{ background:{FLOAT}; }}"
            f"QListWidget::item:selected {{ background:rgba(92,141,255,0.18); color:{ACCENT_BRIGHT}; }}")
        self._list.viewport().installEventFilter(self)   # 鼠标事件发生在 viewport 上
        self._list.itemDoubleClicked.connect(self._preview_item)
        lay.addWidget(self._list, 1)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        hint = QLabel("双击＝预览大图 · 按住拖到舞台＝放置")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:11px; color:#969CA4;")
        foot.addWidget(hint, 1)
        b_close = QPushButton("✕ 关闭")
        b_close.setCursor(Qt.PointingHandCursor)
        b_close.setToolTip("关闭这个素材窗口（顶部「人物图/背景图」可再打开）")
        b_close.setStyleSheet(
            f"QPushButton {{ background:{PANEL}; color:{ACCENT};"
            f" border:1.5px solid {ACCENT}; border-radius:4px; padding:6px 16px;"
            f" font-family:'{FONT_UI}'; font-size:13px; font-weight:600; }}"
            f"QPushButton:hover {{ background:{HAIRLINE}; }}")
        b_close.clicked.connect(self.close)
        foot.addWidget(b_close)
        lay.addLayout(foot)
        self._reload(assets)

    def _reload(self, assets):
        self._list.clear()
        names = assets.list(self.cat)
        for name in names:
            pm = assets.thumbnail(self.cat, name, 300)
            it = QListWidgetItem(name)
            if pm is not None:
                it.setIcon(QIcon(pm.scaled(150, 150, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation)))
            it.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self._list.addItem(it)
        if not names:
            it = QListWidgetItem("还没有素材\n用「＋ 导入素材…」添加")
            it.setFlags(Qt.ItemFlag.NoItemFlags)
            it.setForeground(QColor(TEXT_DIM))
            it.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self._list.addItem(it)

    def reload(self, assets):
        self._reload(assets)

    def place_beside(self, host):
        """首次打开时停在宿主窗口旁边（左侧放不下就靠右缘）。"""
        if host is None:
            return
        hp = host.window().frameGeometry()
        x = hp.left() - self.width() - 24
        if x < 40:
            x = hp.right() - self.width() + 1
        self.move(x, max(48, hp.top() + 110))

    def _preview_item(self, item):
        if item is None or not (item.flags() & Qt.ItemFlag.ItemIsSelectable):
            return
        AssetPreviewDialog(self, self.cat, item.text(), self._assets).exec()

    def eventFilter(self, obj, ev):
        """在素材列表的 viewport 上监听鼠标：按住拖到舞台上松手＝放置。

        QListWidget 的鼠标事件发生在 viewport 而非控件本身，
        过滤器必须装在 viewport 上才能收到（拖拽失效根因）。
        """
        if obj is self._list.viewport():
            t = ev.type()
            if t == QEvent.Type.MouseButtonPress and ev.button() == Qt.MouseButton.LeftButton:
                self._press = ev.position().toPoint()
            elif t == QEvent.Type.MouseMove:
                if (ev.buttons() & Qt.MouseButton.LeftButton) and self._press is not None:
                    d = (ev.position().toPoint() - self._press).manhattanLength()
                    if self._placing is None and d > 12:
                        it = self._list.itemAt(self._press)
                        if it is not None and (it.flags() & Qt.ItemFlag.ItemIsSelectable):
                            self._placing = it.text()
                            self.setCursor(Qt.ClosedHandCursor)
            elif t == QEvent.Type.MouseButtonRelease and ev.button() == Qt.MouseButton.LeftButton:
                if self._placing is not None:
                    name = self._placing
                    self._placing = None
                    self._press = None
                    self.unsetCursor()
                    self.dropped_out.emit(self.cat, name, ev.globalPosition().toPoint())
                    return True          # 吞掉这次释放，避免选中跳动
            elif t == QEvent.Type.Leave and self._placing is None:
                self._press = None
        return super().eventFilter(obj, ev)
