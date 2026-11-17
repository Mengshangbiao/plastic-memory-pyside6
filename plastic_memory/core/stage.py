"""Pure stage data and visual-state calculations shared by editor and runtime."""

from plastic_memory.constants import STAGE_H, STAGE_W, TEXT_MAIN


def default_event_props():
    return {"bg": "", "blur": False, "click": "", "bgm": ""}


def blank_stage():
    return {"images": []}


BUTTON_ACTIONS = [
    ("start", "开始游戏（新建游戏：进入开幕连出的事件）"),
    ("load", "读取存档（选择存档槽继续游玩）"),
    ("settings", "游戏设置（音量/文字速度/全屏，即时生效）"),
    ("exit", "退出游戏（回到主菜单）"),
]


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
    """编辑器里显示的视觉状态 = 初始锚点，依次叠加各运动的末状态。

    数据模型（对齐用户要求「以初始状态为锚点，保存后为末状态」）：
      img 的 x/y/w/h/rot/opacity 永远是【初始锚点】；
      motions 按顺序记录每段运动的末状态；
      播放时先就位到锚点，再依次链式动画到各末状态。
    upto：只叠加前 upto 段运动（含）——回跳某段初始状态时用 upto-1。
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
    """当前应显示的素材名：被差分运动替换后取替换图。

    upto：只叠加前 upto 段运动（含）——选段回跳时差分也一并还原
    到该段开始前的样子（回跳到差分段之前＝原图，之后＝替换图）。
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
    """计算一张图在前面段落演出播完后的末状态（含已应用的差分附图）。

    用于舞台继承：后一段的初始锚点＝这个末状态。
    差分走附图语义：不改变 asset（身份不变，animator 身份表认得同一张图），
    用 diff_replace 记录"该图带差分进场"（2 号附图已实）。
    """
    st = _visual_state(img)
    out = dict(img)
    for k in ("x", "y", "w", "h"):
        out[k] = st[k]
    out["rot"] = st.get("rot", 0.0)
    out["opacity"] = st.get("opacity", 1.0)
    out["motions"] = []                          # 前段运动已播完，只留末状态
    out.pop("asset_diff", None)                  # 废弃旧键：不再改 asset
    dm = _diff_reached(img)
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
