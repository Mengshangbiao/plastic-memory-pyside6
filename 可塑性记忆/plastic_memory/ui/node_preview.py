"""节点预览页面：展示AI生成的节点方案，可插入到画布。"""

from plastic_memory.constants import (
    ACCENT,
    ACCENT_BRIGHT,
    EMOTION,
    FLOAT,
    FONT_UI,
    HAIRLINE,
    IRIDESCENT,
    PANEL,
    TEXT_DIM,
    TEXT_MAIN,
    TEXT_SUB,
)
from plastic_memory.qt import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
    Qt,
)


class NodePreviewPage(QWidget):
    """节点预览页面：展示故事线转换后的节点结构。"""

    def __init__(self, parent, editor, plan, on_back=None, on_insert=None):
        super().__init__(parent)
        self.editor = editor
        self._plan = plan
        self._on_back = on_back
        self._on_insert = on_insert
        self.setMinimumSize(900, 700)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(48, 32, 48, 24)
        lay.setSpacing(16)

        # 顶部返回按钮
        top_bar = QHBoxLayout()
        b_back = QPushButton("← 返回剧情助手")
        b_back.setObjectName("btnGhost")
        b_back.clicked.connect(self._go_back)
        top_bar.addWidget(b_back)
        top_bar.addStretch(1)
        lay.addLayout(top_bar)

        # 标题区：使用虹彩效果
        title_frame = QFrame()
        title_frame.setStyleSheet(f"""
            QFrame {{
                background:{PANEL};
                border:1px solid {HAIRLINE};
                border-radius:6px;
                padding:20px 24px;
            }}
        """)
        title_lay = QVBoxLayout(title_frame)
        title_lay.setSpacing(8)

        # 主标题
        title = QLabel(f"《{plan.get('title') or '未命名'}》")
        title.setStyleSheet(f"""
            font-family:'{FONT_UI}';
            font-size:24px;
            font-weight:700;
            color:{TEXT_MAIN};
        """)
        title_lay.addWidget(title)

        # 统计信息
        n_ev = sum(1 for n in plan["nodes"] if n["type"] == "事件")
        n_ch = sum(1 for n in plan["nodes"] if n["type"] == "选项")
        n_en = sum(1 for n in plan["nodes"] if n["type"] == "结局")

        stats_bar = QHBoxLayout()
        stats_bar.setSpacing(16)

        # 使用情绪色标记不同类型
        self._add_stat_chip(stats_bar, "事件", n_ev, EMOTION["静"])
        self._add_stat_chip(stats_bar, "选项", n_ch, EMOTION["爱"])
        self._add_stat_chip(stats_bar, "结局", n_en, EMOTION["惧"])
        self._add_stat_chip(stats_bar, "连线", len(plan["edges"]), ACCENT)
        stats_bar.addStretch(1)
        title_lay.addLayout(stats_bar)

        lay.addWidget(title_frame)

        # 节点列表区
        list_label = QLabel("节点结构预览")
        list_label.setStyleSheet(f"""
            font-family:'{FONT_UI}';
            font-size:16px;
            font-weight:700;
            color:{TEXT_MAIN};
            margin-top:8px;
        """)
        lay.addWidget(list_label)

        self._tree = QListWidget()
        self._tree.setStyleSheet(f"""
            QListWidget {{
                background:{PANEL};
                border:1px solid {HAIRLINE};
                border-radius:6px;
                outline:none;
                font-family:'{FONT_UI}';
                font-size:13px;
                color:{TEXT_MAIN};
                padding:8px;
            }}
            QListWidget::item {{
                height:36px;
                padding:8px 12px;
                border-radius:4px;
                margin:2px 0;
            }}
            QListWidget::item:hover {{
                background:{FLOAT};
            }}
        """)
        self._populate_tree()
        lay.addWidget(self._tree, 1)

        # 底部操作栏
        bottom = QHBoxLayout()
        bottom.setSpacing(12)

        tip = QLabel("确认无误后点击插入按钮，节点将自动连线排版到画布")
        tip.setStyleSheet(f"font-family:'{FONT_UI}'; font-size:12px; color:{TEXT_SUB};")
        bottom.addWidget(tip)
        bottom.addStretch(1)

        b_insert = QPushButton("✓ 插入到画布")
        b_insert.setObjectName("btnPrimary")
        b_insert.clicked.connect(self._do_insert)
        bottom.addWidget(b_insert)

        lay.addLayout(bottom)

    def _add_stat_chip(self, layout, label, count, color):
        """添加统计芯片"""
        chip = QLabel(f"{label} × {count}")
        chip.setStyleSheet(f"""
            font-family:'{FONT_UI}';
            font-size:13px;
            font-weight:600;
            color:{color};
            background:rgba({self._hex_to_rgb(color)}, 0.12);
            padding:6px 12px;
            border-radius:4px;
        """)
        layout.addWidget(chip)

    def _hex_to_rgb(self, hex_color):
        """将十六进制颜色转为RGB字符串"""
        hex_color = hex_color.lstrip('#')
        r, g, b = int(hex_color[0:2], 16), int(hex_color[2:4], 16), int(hex_color[4:6], 16)
        return f"{r},{g},{b}"

    def _populate_tree(self):
        """填充节点树"""
        plan = self._plan

        # 添加节点
        for n in plan["nodes"]:
            # 根据类型使用不同颜色
            type_colors = {
                "事件": EMOTION["静"],
                "选项": EMOTION["爱"],
                "结局": EMOTION["惧"],
                "开幕": EMOTION["喜"],
            }
            color = type_colors.get(n["type"], TEXT_MAIN)

            if n["type"] == "选项":
                item = QListWidgetItem(f"  ◇ {n['id']} 选项 ·「{n.get('btn_text', '')}」")
            else:
                first = n["segments"][0]["text"][:18] if n.get("segments") else ""
                item = QListWidgetItem(f"  ● {n['id']} {n['type']}「{n['label']}」 · {len(n.get('segments', []))}段")
                if first:
                    # 添加首段预览
                    preview_item = QListWidgetItem(f"      {first}…")
                    preview_item.setForeground(Qt.GlobalColor.gray)
                    self._tree.addItem(preview_item)

            item.setForeground(Qt.GlobalColor.white)
            self._tree.addItem(item)

        # 添加连线预览
        if plan["edges"]:
            divider = QListWidgetItem("─" * 40)
            divider.setForeground(Qt.GlobalColor.darkGray)
            self._tree.addItem(divider)
            for a, b in plan["edges"]:
                edge_item = QListWidgetItem(f"  → {a} → {b}")
                edge_item.setForeground(Qt.GlobalColor.gray)
                self._tree.addItem(edge_item)

    def _go_back(self):
        """返回剧情助手"""
        if self._on_back:
            self._on_back()

    def _do_insert(self):
        """插入节点到画布"""
        if self._on_insert:
            # 调用插入回调
            self._on_insert(self._plan)
            # 返回剧情助手或编辑器
            if self._on_back:
                self._on_back()


def insert_plan_to_canvas(editor, plan):
    """把AI生成的节点方案插入画布。

    这是一个便利函数，从node_insert_helper导入。
    """
    from plastic_memory.ui.node_insert_helper import insert_plan_to_canvas as _insert
    return _insert(editor, plan)

