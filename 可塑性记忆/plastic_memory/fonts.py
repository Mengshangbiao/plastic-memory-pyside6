"""Bundled fonts: register the stage title face once per process.

得意黑（Smiley Sans）以 SIL OFL 1.1 授权随程序分发，
授权原文见 plastic_memory/resources/fonts/LICENSE-SmileySans.txt。
字体文件固定内置，不做“用户自选字体目录”——当前作品只用得意黑。
"""

from pathlib import Path

from plastic_memory.constants import FONT_UI

FONT_TITLE_FAMILY = "Smiley Sans"          # 字体内部族名（QFontDatabase 返回值）
FONT_TITLE_FILE = "SmileySans-Oblique.ttf"

_state = {"checked": False, "family": FONT_UI}


def _candidates():
    """字体文件的候选位置：源码运行与 PyInstaller onedir 打包后都能找到。"""
    here = Path(__file__).resolve().parent
    yield here / "resources" / "fonts" / FONT_TITLE_FILE
    try:
        from plastic_memory import paths
        yield paths.resource_root() / "plastic_memory" / "resources" / "fonts" / FONT_TITLE_FILE
    except Exception:
        return


def ensure_title_font():
    """注册内置标题字体，返回实际可用的族名（找不到时回落 FONT_UI）。"""
    if _state["checked"]:
        return _state["family"]
    _state["checked"] = True
    try:
        from plastic_memory.qt import QFontDatabase
    except Exception:
        return _state["family"]
    for path in _candidates():
        try:
            if not path.exists():
                continue
            font_id = QFontDatabase.addApplicationFont(str(path))
            families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
        except Exception:
            families = []
        if families:
            _state["family"] = families[0]
            break
    return _state["family"]


def title_font_family():
    """标题字体族名（未注册时也返回确定值，用于 QFont 构造）。"""
    return ensure_title_font() or FONT_TITLE_FAMILY
