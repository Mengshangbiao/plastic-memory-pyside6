"""Application constants and data-only metadata."""

SHELL      = "#07080A"   # 底 —— 近黑带一丝蓝，不是纯黑；"什么都还没记住"

PANEL      = "#101215"   # 面 —— 节点与面板面

FLOAT      = "#16191D"   # 浮层 —— 弹窗、tooltip、下拉

HAIRLINE   = "rgba(255,255,255,0.07)"   # 描边 —— 1px 发丝线取代阴影（仅限 QSS）

TEXT_MAIN  = "#E6E8EB"   # 主文字

TEXT_SUB   = "#969CA4"   # 次文字

TEXT_DIM   = "#5C636B"   # 弱文字（仅小标签 / 状态栏）

ACCENT     = "#5C8DFF"   # 主强调·哀 —— 连线、锚点、焦点、选中（记忆残留的光）

ACCENT_BRIGHT = "#8FB4FF"  # 强调亮阶 —— hover 提升

ACCENT_DEEP = "#3D5FA8"  # 深强调 —— 滑块轨道、临时线淡出（不再用于常规连线）

EMOTION = {
    "喜": "#FFB86B", "怒": "#FF5C5C", "哀": "#5C8DFF", "惧": "#B08CFF",
    "爱": "#FF7AC6", "静": "#4FD1C5", "思": "#A6E36B", "惘": "#E0C46C",
}


def emotion(name):
    """情绪色查询：未知名回落主强调。"""
    return EMOTION.get(name, ACCENT)


IRIDESCENT = ("qlineargradient(x1:0,y1:0,x2:1,y2:0,"
              "stop:0 rgba(255,184,107,0), stop:0.16 rgba(255,184,107,0.55),"
              "stop:0.36 rgba(92,141,255,0.55), stop:0.54 rgba(176,140,255,0.55),"
              "stop:0.72 rgba(255,122,198,0.55), stop:0.88 rgba(79,209,197,0.4),"
              "stop:1 rgba(79,209,197,0))")

CHAMPAGNE = "#E0C46C"   # 惘金 —— 乱数选择专用（记忆中闪光的偶然，恰合情绪「惘」）

CANVAS_BG = "#07080A"   # 画布底（与全局底一致，深面节点自然浮起）

FONT_UI   = "Microsoft YaHei UI"

FONT_MONO = "Consolas"

NODE_META = {
    "开幕":     {"bar": "#FFB86B", "line": "#BF8A50", "prefix": "START", "note": "流程起点"},
    "事件":     {"bar": "#4FD1C5", "line": "#3B9D94", "prefix": "E",     "note": "剧情推进"},
    "选项":     {"bar": "#FF7AC6", "line": "#BF5C95", "prefix": "O",     "note": "分支选择"},
    "结局":     {"bar": "#B08CFF", "line": "#8469BF", "prefix": "END",   "note": "回环之末"},
    "乱数选择": {"bar": "#E0C46C", "line": "#A89351", "prefix": "R",     "note": "随机分流"},
}

NARRATOR = "旁白"          # 内建虚拟人物：无立绘、灰色星示，永远是选择列表第一位

SPEAKER_COLORS = [        # 说话人名字高亮色轮换 = 情绪色谱（惘除外：金近文字色，不作人名）
    "#FFB86B", "#FF5C5C", "#5C8DFF", "#B08CFF", "#FF7AC6", "#4FD1C5", "#A6E36B",
]

NODE_W, NODE_H = 176, 66

ANCHOR_R = 5.5

SNAP_PAD = 56        # 连线吸附：目标方块四边外扩判定像素（拖近即吸）

SNAP_RING_PAD = 10   # 吸附指示环相对方块的外扩

UNDO_LIMIT = 40      # 撤销栈深度（快照式，一份快照≈整份工程 JSON）

STAGE_W, STAGE_H = 1600, 900        # 舞台逻辑分辨率（16:9，编辑/游玩/导出同坐标系）

ASSET_CATS = [
    ("bgm",   "背景音"), ("click", "点击音"), ("voice", "人物音"),
    ("sfx",   "特殊音效"), ("bg", "背景图"), ("char", "人物图"), ("item", "物品图"),
]

AUDIO_CATS = {"bgm", "click", "voice", "sfx"}

AUDIO_EXTS = {".wav", ".mp3", ".ogg", ".m4a", ".flac", ".aac"}

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}

SKIN_PRESETS = {"SAKURA": "樱色", "night": "夜色", "paper": "纸语"}

MIME_NODE = "application/x-plastic-node"

APP_VERSION = "0.6"      # 工程文件 meta.version 与界面页脚共用，别再各写各的
