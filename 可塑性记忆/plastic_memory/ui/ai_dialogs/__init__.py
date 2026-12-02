"""AI 工作台对话框模块

原有的导入路径仍然有效：
    from plastic_memory.ui.ai_dialogs import AiStoryDialog, DirectorDialog, PainterDialog

新的导入路径（推荐）：
    from plastic_memory.ui.ai_dialogs.story_dialog import AiStoryDialog
    from plastic_memory.ui.ai_dialogs.director_dialog import DirectorDialog
    from plastic_memory.ui.ai_dialogs.painter_dialog import PainterDialog
"""

from PySide6.QtWidgets import QFileDialog

from plastic_memory.ui.ai_dialogs.story_dialog import AiStoryDialog
from plastic_memory.ui.ai_dialogs.director_dialog import DirectorDialog
from plastic_memory.ui.ai_dialogs.painter_dialog import PainterDialog

__all__ = ['AiStoryDialog', 'DirectorDialog', 'PainterDialog', 'DiffSetDialog', 'QFileDialog']


def __getattr__(name):
    """差分集页面在相邻模块，按需导入（避免包内循环导入）。"""
    if name == "DiffSetDialog":
        from plastic_memory.ui.diff_dialog import DiffSetDialog
        return DiffSetDialog
    raise AttributeError(name)
