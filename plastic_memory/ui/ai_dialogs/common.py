"""AI 对话框共享组件和工具函数"""


def refresh_ai_shelves(editor):
    """刷新编辑器中的 AI 素材架"""
    for name in ("_shelf_char", "_shelf_bg", "_shelf_item"):
        shelf = getattr(editor, name, None)
        if shelf is not None:
            shelf.reload(editor.assets)
