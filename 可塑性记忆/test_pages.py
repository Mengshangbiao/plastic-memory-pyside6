"""测试页面改造后的基本功能"""

import sys
from pathlib import Path

# 添加项目路径
sys.path.insert(0, str(Path(__file__).parent))

from plastic_memory.ui.library import LibraryPage, LibraryDialog
from plastic_memory.ui.character_cards import CharacterCardPage, CharacterCardDialog
from plastic_memory.ui.diff_dialog import DiffSetPage, DiffSetDialog

def test_imports():
    """测试所有类都能正常导入"""
    print("[OK] LibraryPage 导入成功")
    print("[OK] LibraryDialog 导入成功（向后兼容）")
    print("[OK] CharacterCardPage 导入成功")
    print("[OK] CharacterCardDialog 导入成功（向后兼容）")
    print("[OK] DiffSetPage 导入成功")
    print("[OK] DiffSetDialog 导入成功（向后兼容）")

def test_class_hierarchy():
    """测试类继承关系"""
    from plastic_memory.qt import QWidget, QDialog

    assert issubclass(LibraryPage, QWidget), "LibraryPage 应该继承 QWidget"
    assert issubclass(LibraryDialog, QDialog), "LibraryDialog 应该继承 QDialog"
    assert issubclass(CharacterCardPage, QWidget), "CharacterCardPage 应该继承 QWidget"
    assert issubclass(CharacterCardDialog, QDialog), "CharacterCardDialog 应该继承 QDialog"
    assert issubclass(DiffSetPage, QWidget), "DiffSetPage 应该继承 QWidget"
    assert issubclass(DiffSetDialog, QDialog), "DiffSetDialog 应该继承 QDialog"

    print("[OK] 所有 Page 类都继承自 QWidget")
    print("[OK] 所有 Dialog 类都继承自 QDialog（向后兼容）")

def test_app_structure():
    """测试应用结构"""
    from plastic_memory.app import Shell

    # 检查 Shell 类是否有新的页面属性（通过查看 __init__ 方法签名）
    import inspect
    source = inspect.getsource(Shell.__init__)

    assert 'library_play' in source, "Shell 应该包含 library_play 属性"
    assert 'library_make' in source, "Shell 应该包含 library_make 属性"
    assert 'LibraryPage' in source, "Shell 应该使用 LibraryPage"

    print("[OK] Shell 类已更新为使用页面模式")

if __name__ == "__main__":
    print("=" * 60)
    print("测试页面改造")
    print("=" * 60)

    try:
        test_imports()
        print()
        test_class_hierarchy()
        print()
        test_app_structure()
        print()
        print("=" * 60)
        print("所有测试通过！")
        print("=" * 60)
    except Exception as e:
        print(f"\n[FAIL] 测试失败: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
