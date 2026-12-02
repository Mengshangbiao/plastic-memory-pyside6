"""Pure stage data and visual-state calculations shared by editor and runtime."""

import uuid

from plastic_memory.constants import STAGE_H, STAGE_W, TEXT_MAIN


def default_event_props():
    # blackout：进入事件/结局前先压黑再换场，遮住人物退场；
    # 旧工程没有这个键时按 False 处理。
    return {"bg": "", "blur": False, "click": "", "bgm": "", "blackout": False}


def blank_stage():
    return {"images": []}


BUTTON_ACTIONS = [
    ("start", "开始游戏（新建游戏：进入开幕连出的事件）"),
    ("load", "读取存档（选择存档槽继续游玩）"),
    ("settings", "游戏设置（音量/文字速度/全屏，即时生效）"),
    ("exit", "退出游戏（回到主菜单）"),
]


def stage_button_action(img):
    """文字与图片按钮共用行为；兼容旧工程只有 start_button 的图片。"""
    action = img.get("action")
    if action is None:
        action = "start" if img.get("start_button") else "none"
    return action if action in dict(BUTTON_ACTIONS) else "none"


def _stage_button(text, action, x, y, w=320, h=84):
    """开幕登录界面的可点击按钮：文字+行为，可拖动/缩放/做运动（同图片）。"""
    return {"cat": "button", "asset": "", "is_button": True,
            "text": text, "action": action,
            "x": float(x), "y": float(y), "w": float(w), "h": float(h),
            "rot": 0.0, "opacity": 1.0, "layer": "char", "motions": []}


def _stage_image(cat, asset, x, y, w, h, opacity=1.0, layer=None, rot=0.0):
    return {"cat": cat, "asset": asset, "x": float(x), "y": float(y),
            "w": float(w), "h": float(h), "rot": float(rot),
            "opacity": float(opacity),
            "layer": layer or ("bg" if cat == "bg" else cat), "motions": []}


# 文字元素默认效果：描边关、渐变关、阴影开（最通用的“贴纸感”起手式）
TEXT_DEFAULTS = {
    "size": 96.0,
    "color": TEXT_MAIN,
    "stroke_w": 0.0, "stroke_color": "#0B0D10",
    "grad_on": False, "grad_from": "#FFFFFF", "grad_to": "#8FB4FF",
    "shadow_on": True, "shadow_dx": 5.0, "shadow_dy": 7.0,
    "shadow_color": "#000000", "shadow_alpha": 0.55,
}


def _stage_text(text, x, y, size=96.0, ref=None):
    """舞台文字元素（标题/其它文字）：真字体 + 描边/渐变/阴影绘制参数。

    w/h 由文字实测尺寸算出来（排版器负责），这里留 0 占位；
    ref 是文字的身份键——运行端靠它区分“同一段文字”，与图片的 asset 同义。
    """
    img = {"cat": "text", "asset": "", "is_text": True,
           "text": str(text or ""), "ref": ref or f"t{uuid.uuid4().hex[:8]}",
           "x": float(x), "y": float(y), "w": 0.0, "h": 0.0,
           "rot": 0.0, "opacity": 1.0, "layer": "char", "motions": []}
    img.update(TEXT_DEFAULTS)
    img["size"] = float(size)
    return img


def is_stage_text(img):
    return bool(img and img.get("is_text"))


def _diff_reached(img):
    """本段数据内该图「已应用过」的最后一段差分（就位附图用）；无则 None。

    附图语义下差分是单向开关：到达过即保持 2 号实（1 号透明），
    由 play() 就位与 _apply_motion 播放共同维护。
    """
    last = None
    for m in img.get("motions") or []:
        if m.get("kind") == "差分" and m.get("replace"):
            last = m
    return last


def _visual_state(img, upto=None):
    """计算图片的视觉末状态（编辑器显示用）。

    算法说明：
    舞台数据模型采用"初始锚点 + 运动序列"的设计：
    1. img 的 x/y/w/h/rot/opacity 永远是【初始锚点】（不可变）
    2. motions 数组按时序记录每段运动的【末状态】
    3. 播放时：先就位到锚点 → 依次播放运动到各末状态 → 最终停在视觉末状态
    4. 编辑器显示：直接计算末状态 = 锚点 + 叠加所有运动

    运动类型处理：
    - "变化"运动：更新 x/y/w/h/rot（位置/尺寸/旋转）
    - "隐藏"运动：更新 opacity（透明度）
    - "差分"运动：不影响视觉状态（只改素材，见 _visual_asset）

    Args:
        img: 图片数据字典 {x, y, w, h, rot, opacity, motions}
        upto: 只叠加前 N 段运动（用于回跳到某段的初始状态，传 N-1）

    Returns:
        视觉状态字典 {x, y, w, h, rot, opacity}

    示例：
        初始：x=100, motions=[{kind:"变化", to:{x:200}}, {kind:"变化", to:{x:300}}]
        结果：x=300（叠加了两段运动）
        若 upto=0：x=200（只叠加第一段）
    """
    st = {"x": float(img["x"]), "y": float(img["y"]), "w": float(img["w"]),
          "h": float(img["h"]), "rot": float(img.get("rot", 0.0)),
          "opacity": float(img.get("opacity", 1.0))}
    ms = img.get("motions") or []
    if upto is not None:
        ms = ms[:max(0, upto)]
    for m in ms:
        if m.get("kind") == "变化":
            to = m.get("to") or {}
            for k in ("x", "y", "w", "h"):
                if k in to:
                    st[k] = float(to[k])
            if "rot" in to:
                st["rot"] = float(to["rot"])
        elif m.get("kind") == "隐藏":
            st["opacity"] = float(m.get("to_op", 0.0))
    return st


def _visual_asset(img, upto=None):
    """计算当前应显示的素材文件名（处理差分替换）。

    算法说明：
    差分运动采用"附图替换"语义：
    1. 图片的身份（asset）不变，动画系统通过 asset 识别同一张图
    2. 差分运动记录在 motions 中，包含 replace（替换素材文件名）
    3. 按时序扫描所有差分运动，最后一个生效
    4. 结果用于渲染：加载 replace 指定的文件，而不是原 asset

    为什么这样设计：
    - 保持图片身份不变：舞台继承时能识别"同一个角色"
    - 支持差分回跳：upto 可以回退到某段之前的素材状态
    - 附图语义：差分是"附加"到原图上的，不是"替换"图片对象

    Args:
        img: 图片数据字典 {asset, motions}
        upto: 只扫描前 N 段运动（用于回跳）

    Returns:
        应显示的素材文件名（原 asset 或被差分替换后的文件名）

    示例：
        asset="角色.png", motions=[{kind:"差分", replace:"角色_笑.png"}]
        结果："角色_笑.png"
        若 upto=0 且差分在第 1 段：结果仍是 "角色.png"（差分未到达）
    """
    name = img.get("asset", "")
    ms = img.get("motions") or []
    if upto is not None:
        ms = ms[:max(0, upto)]
    for m in ms:
        if m.get("kind") == "差分" and m.get("replace"):
            name = m["replace"]
    return name


def _merge_prev_image(img):
    """计算图片在前一段落播完后的末状态（用于舞台继承）。

    算法说明：
    舞台继承的核心逻辑 - 下一段的初始状态 = 上一段的末状态：

    步骤 1：计算视觉末状态
        调用 _visual_state(img) 获取所有运动播完后的位置/尺寸/旋转/透明度

    步骤 2：重置运动数组
        前段的运动已播完，新段从干净状态开始
        motions = [] 表示"这是新的初始锚点，没有历史运动"

    步骤 3：处理差分继承（附图语义）
        - 差分不改变 asset（身份），保持图片身份一致
        - 用 diff_replace 记录"该图带差分进场"
        - 运行时会检查 diff_replace，直接显示替换素材（2 号附图已实）
        - 新段可以继续添加新的差分运动

    步骤 4：清理废弃字段
        移除 asset_diff（旧版实现）

    为什么这样设计：
    - 视觉连续性：下一段从上一段停留的位置继续，不会"跳回原位"
    - 差分持久化：表情/服装变化能保持到下一段
    - 运动独立性：每段有独立的运动序列，互不干扰
    - 身份一致性：animator 能识别"同一张图"，处理进场/退场逻辑

    Args:
        img: 上一段的图片数据 {x, y, w, h, rot, opacity, motions, asset, diff_replace}

    Returns:
        继承后的图片数据（新段的初始状态）

    示例：
        上一段末：x=200, motions=[{kind:"差分", replace:"角色_笑.png"}]
        继承结果：x=200, motions=[], diff_replace="角色_笑.png"
        含义：新段从 x=200 开始，图片已经是笑脸状态
    """
    st = _visual_state(img)
    out = dict(img)
    # 步骤 1：应用视觉末状态
    for k in ("x", "y", "w", "h"):
        out[k] = st[k]
    out["rot"] = st.get("rot", 0.0)
    out["opacity"] = st.get("opacity", 1.0)

    # 步骤 2：重置运动数组
    out["motions"] = []

    # 步骤 3：处理差分继承
    out.pop("asset_diff", None)  # 清理废弃旧键
    dm = _diff_reached(img)
    # 缺省表示沿用场上表情，不能为旧工程凭空补一个“重置基础图”的空值。
    if dm or "diff_replace" in img:
        out["diff_replace"] = (dm or {}).get("replace") or img.get("diff_replace", "")
    out["diff_cat"] = ((dm or {}).get("cat") or img.get("diff_cat")
                       or img.get("cat", "char"))
    return out


DLG_PRESET = {"x": 70, "y": STAGE_H - 236, "w": STAGE_W - 140, "h": 196}


def default_dlg_spec():
    """自定义对话框默认值：与默认皮肤框同位置同大小，出现=浮现。"""
    return {"use": True, "asset": None, "fill": "#141820", "border": "#5C8DFF",
            "text_color": TEXT_MAIN, "appear": "fade", "disappear": "next",
            **DLG_PRESET}
