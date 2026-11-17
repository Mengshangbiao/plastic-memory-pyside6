"""Game-content skins shared by previews and playback."""

from plastic_memory.constants import TEXT_MAIN
from plastic_memory.qt import QColor


SKIN_DEFS = {
    # 游戏内容皮肤（玩家在设置里选），与编辑器主题无关，色值独立硬编码
    "SAKURA": {"dlg_bg": QColor(251, 243, 245, 244), "dlg_border": QColor("#E8899E"),
               "text": "#3E2F35", "btn_bg": QColor(255, 255, 255, 248),
               "btn_border": QColor("#E8899E"), "btn_text": "#8E3F55",
               "btn_hover": QColor(246, 198, 211, 255)},
    "night": {"dlg_bg": QColor(10, 12, 16, 184), "dlg_border": QColor("#C09A5E"),
              "text": "#FFFFFF", "btn_bg": QColor(30, 32, 42, 235),
              "btn_border": QColor("#C09A5E"), "btn_text": "#E8D8B8",
              "btn_hover": QColor(70, 66, 84, 255)},
    "paper": {"dlg_bg": QColor(250, 246, 238, 232), "dlg_border": QColor("#C9B38C"),
              "text": "#4A3A30", "btn_bg": QColor(252, 250, 244, 240),
              "btn_border": QColor("#C9B38C"), "btn_text": "#7A5C3A",
              "btn_hover": QColor(243, 234, 214, 255)},
}


def _skin_of(key, assets):
    """解析皮肤：预设名 → SKIN_DEFS；img:文件名 → 用物品图自定义。"""
    if key in SKIN_DEFS:
        return dict(SKIN_DEFS[key])
    if key.startswith("img:") and assets is not None:
        pm = assets.pixmap("item", key[4:])
        if pm is not None:
            base = dict(SKIN_DEFS["SAKURA"])
            base["dlg_img"] = pm
            base["btn_img"] = pm
            base["text"] = TEXT_MAIN
            return base
    return dict(SKIN_DEFS["SAKURA"])
