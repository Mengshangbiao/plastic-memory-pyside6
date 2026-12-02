"""Native Windows layout/input checks at an explicit effective Qt scale.

Run each case in its own process; use QT_SCALE_FACTOR to account for host DPI.
The physical target viewport is simulated by sizing a native window, without
changing the user's desktop resolution or DPI setting.
"""

import argparse
import ctypes
import json
from pathlib import Path
import sys
import traceback
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtGui import QCursor, QInputMethodEvent, QWheelEvent
from PySide6.QtTest import QTest
from plastic_memory.qt import (QApplication, QMainWindow, QPoint, QPointF, QPushButton,
                               QColor, QPixmap, QFileDialog, Qt)
from plastic_memory.services.storage import DEFAULT_SETTINGS, save_json
from plastic_memory.testing.fixtures import isolated_data
from plastic_memory.ui.ai_dialogs import PainterDialog
from plastic_memory.ui.character_cards import CharacterCardDialog
from plastic_memory.ui.editor import EditorPage
from plastic_memory.ui.library import LibraryDialog
from plastic_memory.ui.publishing import GameBuildDialog
from plastic_memory.ui.theme import QSS, _apply_dark_palette


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def native_click(widget, point):
    QCursor.setPos(widget.mapToGlobal(point))
    QTest.qWait(60)
    ctypes.windll.user32.mouse_event(0x0002, 0, 0, 0, 0)
    QTest.qWait(30)
    ctypes.windll.user32.mouse_event(0x0004, 0, 0, 0, 0)
    QTest.qWait(100)


def run(args):
    result = {"resolution": [args.width, args.height], "scale": args.scale, "status": "running"}
    app = QApplication.instance() or QApplication([])
    _apply_dark_palette(app)
    app.setStyleSheet(QSS)
    result["platform"] = app.platformName()
    result["effective_dpr"] = app.primaryScreen().devicePixelRatio()
    try:
        require(app.platformName() == "windows", "需要 Windows 原生窗口")
        require(abs(result["effective_dpr"] - args.scale) < .02, "实际 DPI 与目标不符")
        with isolated_data() as root:
            shell = QMainWindow()
            shell.settings = dict(DEFAULT_SETTINGS)
            shell.to_menu = lambda: None
            shell.on_project_renamed = lambda *_: None
            editor = EditorPage(shell)
            shell.editor = editor
            project = root / "projects" / "七秒工坊" / "project.json"
            save_json(project, json.loads((ROOT / "projects/七秒工坊/project.json").read_text("utf-8")))
            editor.reload_project(project)
            # Reserve physical pixels for taskbar, title bar and window borders.
            available_width = int((args.width - 32) / args.scale)
            available_height = int((args.height - 72) / args.scale)
            painter = PainterDialog(None, editor)
            painter.resize(min(1050, available_width), min(820, available_height))
            painter.move(8, 8)
            painter.show()
            painter._supports_refs = True  # enable file import without a live service
            painter._cat.setCurrentIndex(painter._cat.findData("char_full"))
            painter._set_mode("image")
            QTest.qWait(80)
            require(painter.width() <= available_width and painter.height() <= available_height,
                    f"窗口超出目标可用区域：{painter.size()} / {available_width}×{available_height}")
            scroll = painter._form_scroll
            bar = scroll.verticalScrollBar()
            require(bar.maximum() > 0, "长表单没有滚动范围")
            # Actual scrollbar mouse interaction, then fine wheel scrolling to references.
            old = bar.value()
            QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=QPoint(bar.width() // 2, 10))
            QTest.qWait(30)
            require(bar.value() != old, "点击滚动条无响应")
            for _ in range(100):
                pos = painter._b_refs.mapTo(scroll.viewport(), QPoint(0, 0))
                if pos.y() >= 0 and pos.y() + painter._b_refs.height() <= scroll.viewport().height():
                    break
                delta = -40 if pos.y() < 0 else 40
                event = QWheelEvent(QPointF(5, 40), QPointF(scroll.viewport().mapToGlobal(QPoint(5, 40))),
                                    QPoint(), QPoint(0, -delta), Qt.MouseButton.NoButton,
                                    Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
                QApplication.sendEvent(scroll.viewport(), event)
                app.processEvents()
            else:
                raise AssertionError("滚轮无法将参考图按钮完整滚入视野")
            reference = root / "reference.png"
            pixmap = QPixmap(64, 64)
            pixmap.fill(QColor("#EEEEDD"))
            pixmap.save(str(reference))
            with patch.object(QFileDialog, "getOpenFileNames", return_value=([str(reference)], "")) as picker:
                QTest.mouseClick(painter._b_refs, Qt.MouseButton.LeftButton)
            require(picker.call_count == 1 and len(painter._references) == 1, "鼠标导入参考图失败")
            require(painter._b_gen.isVisible() and painter._b_gen.isEnabled(), "生成按钮不可用")
            require(painter._selection_hint.isVisible() and bool(painter._selection_hint.text()), "缺少选图提示")
            painter.grab().save(str(args.output / "painter.png"))
            result["painter"] = {"size": [painter.width(), painter.height()],
                                 "scroll_max": bar.maximum(), "wheel": True,
                                 "scrollbar_mouse": True, "reference_import": True}
            back = next(b for b in painter.findChildren(QPushButton) if b.text() == "← 返回")
            QTest.mouseClick(back, Qt.MouseButton.LeftButton)
            require(not painter.isVisible(), "返回按钮无响应")

            # Synthetic preedit/commit is distinct from the separate native IME check.
            card = CharacterCardDialog(None, editor)
            card.show()
            card._exprs.clear()
            card._exprs.setFocus()
            app.processEvents()
            before = card._line.text()
            expected = "平静、微笑、惊讶、生气、害羞、失落"
            for char in expected:
                QApplication.sendEvent(card._exprs, QInputMethodEvent("pinyin", []))
                event = QInputMethodEvent()
                event.setCommitString(char)
                QApplication.sendEvent(card._exprs, event)
            require(card._exprs.text() == expected and card._line.text() == before, "组字丢字或串到相邻字段")
            card._want.setFocus()
            app.processEvents()
            card._commit_all()
            require(card._form_card()["expressions"] == expected.split("、"), "组字提交不一致")
            card.close()
            result["synthetic_ime"] = True

            build = GameBuildDialog(None, editor)
            build.show()
            build.raise_()
            build.activateWindow()
            QTest.qWait(150)
            combo = build._cb_choice
            native_click(combo, QPoint(combo.width() - 15, combo.height() // 2))
            QTest.qWait(50)
            build.grab().save(str(args.output / "skin-dropdown.png"))
            view = combo.view()
            index = combo.model().index(combo.findData("SAKURA"), 0)
            require(view.isVisible(), "皮肤下拉菜单没有展开")
            QTest.qWait(500)
            view.window().grab().save(str(args.output / "skin-popup.png"))
            point = view.visualRect(index).center()
            QCursor.setPos(view.viewport().mapToGlobal(point))
            QTest.qWait(150)
            native_click(view.viewport(), point)
            QTest.qWait(50)
            require(combo.currentData() == "SAKURA", "皮肤下拉框鼠标选择失败")
            build.close()
            result["skin_dropdown_mouse"] = True

            opened = []
            library = LibraryDialog(None, root / "projects", opened.append, lambda _: None, mode="make")
            library.show()
            app.processEvents()
            row = next(i for i in range(library._list.count()) if "七秒工坊" in library._list.item(i).text())
            rect = library._list.visualItemRect(library._list.item(row))
            QTest.mouseClick(library._list.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
            button = next(b for b in library.findChildren(QPushButton) if b.text() == "打开继续编辑")
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            QTest.qWait(30)
            require(opened == [str(project)] and not library.isVisible(), "历史项目鼠标选择失败")
            result["library_mouse"] = True
            result["status"] = "passed"
    except Exception:
        result["status"] = "failed"
        result["error"] = traceback.format_exc()
    (args.output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--width", type=int, required=True)
    parser.add_argument("--height", type=int, required=True)
    parser.add_argument("--scale", type=float, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    raise SystemExit(run(args))
