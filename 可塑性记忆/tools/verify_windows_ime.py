"""Drive the installed Windows IME through physical key events, in a test form.

Records actual Qt preedit/commit events; never substitutes clipboard text or
synthetic QInputMethodEvent for the native input-method check.
"""

import ctypes
import json
from pathlib import Path
import sys
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtTest import QTest
from plastic_memory.qt import QApplication, QEvent, QMainWindow, QObject
from plastic_memory.services.storage import DEFAULT_SETTINGS
from plastic_memory.testing.fixtures import isolated_data
from plastic_memory.ui.ai_dialogs import PainterDialog
from plastic_memory.ui.character_cards import CharacterCardDialog
from plastic_memory.ui.editor import EditorPage
from plastic_memory.ui.theme import QSS, _apply_dark_palette


class Recorder(QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self.events = []

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.InputMethod:
            self.events.append({"preedit": event.preeditString(), "commit": event.commitString()})
        return False


def key(vk):
    ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
    QTest.qWait(30)
    ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
    QTest.qWait(45)


def enter(window, field, output, name):
    window.show()
    window.raise_()
    window.activateWindow()
    ctypes.windll.user32.SetForegroundWindow(int(window.winId()))
    field.clear()
    field.setFocus()
    QTest.qWait(400)
    recorder = Recorder(field)
    field.installEventFilter(recorder)
    imm = ctypes.windll.imm32
    imm.ImmGetContext.argtypes = [ctypes.c_void_p]
    imm.ImmGetContext.restype = ctypes.c_void_p
    imm.ImmSetOpenStatus.argtypes = [ctypes.c_void_p, ctypes.c_int]
    imm.ImmSetConversionStatus.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint]
    imm.ImmReleaseContext.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    context = imm.ImmGetContext(int(window.winId()))
    if context:
        imm.ImmSetOpenStatus(context, 1)
        imm.ImmSetConversionStatus(context, 1, 0)
        imm.ImmReleaseContext(int(window.winId()), context)
    for word in ("pingjing", "weixiao", "jingya", "shengqi", "haixiu", "shiluo"):
        for char in word:
            key(ord(char.upper()))
        QTest.qWait(220)
        key(0x20)
    QTest.qWait(200)
    QApplication.inputMethod().commit()
    actual = field.toPlainText() if hasattr(field, "toPlainText") else field.text()
    commits = "".join(e["commit"] for e in recorder.events)
    window.grab().save(str(output / f"{name}.png"))
    result = {"text": actual, "commits": commits, "events": recorder.events,
              "preedit_seen": any(e["preedit"] for e in recorder.events),
              "chinese_characters": sum("\u4e00" <= c <= "\u9fff" for c in actual)}
    result["passed"] = bool(result["preedit_seen"] and result["chinese_characters"] >= 9 and actual == commits)
    return result


def main():
    output = ROOT / ".temp/repair-native-ime"
    output.mkdir(parents=True, exist_ok=True)
    result = {"status": "running", "method": "Windows keybd_event -> installed IME -> Qt InputMethod"}
    app = QApplication([])
    _apply_dark_palette(app)
    app.setStyleSheet(QSS)
    try:
        with isolated_data():
            shell = QMainWindow()
            shell.settings = dict(DEFAULT_SETTINGS)
            editor = EditorPage(shell)
            shell.editor = editor
            editor.model.add_character("测试人物")
            cards = CharacterCardDialog(None, editor)
            neighbor = cards._line.text()
            result["character_card"] = enter(cards, cards._exprs, output, "character-card")
            result["character_card"]["neighbor_unchanged"] = cards._line.text() == neighbor
            cards.close()
            painter = PainterDialog(None, editor)
            painter._cat.setCurrentIndex(painter._cat.findData("char_full"))
            neighbor = painter._name.text()
            result["painter"] = enter(painter, painter._brief, output, "painter")
            result["painter"]["neighbor_unchanged"] = painter._name.text() == neighbor
            painter.close()
            result["status"] = ("passed" if all(result[k]["passed"] and result[k]["neighbor_unchanged"]
                                                for k in ("character_card", "painter")) else "not_verified")
    except Exception:
        result["status"] = "failed"
        result["error"] = traceback.format_exc()
    (output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps({k: v for k, v in result.items() if k not in ("character_card", "painter")}, ensure_ascii=False))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
