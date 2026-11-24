"""AI 工作台对话框模块

原有的导入路径仍然有效：
    from plastic_memory.ui.ai_dialogs import AiStoryDialog, DirectorDialog, PainterDialog

新的导入路径（推荐）：
    from plastic_memory.ui.ai_dialogs.story_dialog import AiStoryDialog
    from plastic_memory.ui.ai_dialogs.director_dialog import DirectorDialog
    from plastic_memory.ui.ai_dialogs.painter_dialog import PainterDialog
"""

from plastic_memory.ui.ai_dialogs.story_dialog import AiStoryDialog
from plastic_memory.ui.ai_dialogs.director_dialog import DirectorDialog
from plastic_memory.ui.ai_dialogs.painter_dialog import PainterDialog

__all__ = ['AiStoryDialog', 'DirectorDialog', 'PainterDialog']
