"""Exercise opening button editing in subprocesses to detect native Qt crashes."""

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]

SCENARIO = r'''
import faulthandler
import json
from types import SimpleNamespace
from PySide6.QtCore import QTimer, Qt, QPointF
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from plastic_memory.core.graph import GraphModel
from plastic_memory.core.stage import _stage_image, stage_button_action
from plastic_memory.qt import QApplication, QColor, QMenu, QPixmap, QPushButton, _qt_alive
from plastic_memory.services.assets import AssetManager
from plastic_memory.services.storage import save_json
from plastic_memory.testing.fixtures import isolated_data
from plastic_memory.ui.stage_dialogs import ButtonEditDialog
from plastic_memory.ui.stage_editor import StageEditor

faulthandler.enable()
errors = []
def report_error(kind, value, tb):
    errors.append(str(value))
    sys.__excepthook__(kind, value, tb)
sys.excepthook = report_error
app = QApplication([])

with isolated_data() as root:
    model = GraphModel()
    model.add_node('开幕', 0, 0, node_id='start')
    editor = SimpleNamespace(model=model, assets=AssetManager(root / 'project.json'),
                             mark_dirty=lambda: None, say=lambda *_: None)
    stage = StageEditor(None, editor, {'kind': 'opening', 'nid': 'start'})
    stage.show()
    QTest.qWait(30)
    if IMAGE:
        asset = editor.assets.path('char', '自定义按钮.png')
        asset.parent.mkdir(parents=True, exist_ok=True)
        pixmap = QPixmap(100, 50)
        pixmap.fill(QColor('#36C895'))
        assert pixmap.save(str(asset))
        image = _stage_image('char', asset.name, 960, 350, 320, 120)
        if ENTRY == 'double_click':
            image['start_button'] = True  # Existing projects must remain editable.
        stage.stage['images'].append(image)
        stage._rebuild()
    stage._add_button()
    stage._add_button()
    index = 0
    img = stage.stage['images'][index]
    img['motions'] = [{'kind': '变化', 'dur': 800, 'to': {'x': 650, 'rot': 15}}]
    stage._items[index].sync_vis()
    stage.select_image(stage._items[index])
    expected_geometry = dict(stage._items[index]._vis)
    pending = None
    finished = []
    servicing = True

    def service_dialogs():
        if not servicing:
            return
        # Schedule before clicking: a menu action starts another modal loop.
        QTimer.singleShot(10, service_dialogs)
        dialog = app.activeModalWidget()
        if isinstance(dialog, ButtonEditDialog) and pending is not None:
            text, action, accept = pending
            assert dialog._action.currentData() == stage_button_action(img)
            assert dialog._text.isHidden() == IMAGE
            dialog._text.setText(text)
            dialog._action.setCurrentIndex(dialog._action.findData(action))
            label = '确定' if accept else '取消'
            button = next(b for b in dialog.findChildren(QPushButton) if b.text() == label)
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            finished.append(text)
        menu = app.activePopupWidget()
        if isinstance(menu, QMenu):
            label = (('编辑图片按钮行为…' if stage_button_action(img) != 'none' else '设为按钮…')
                     if IMAGE else '编辑按钮文字与行为…')
            action = next(a for a in menu.actions() if a.text() == label)
            QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center())

    QTimer.singleShot(0, service_dialogs)
    for text, action, accept in [('开始新的旅程', 'start', True),
                                  ('修改后取消', 'exit', False),
                                  ('继续回忆', 'load', True),
                                  ('设置', 'settings', True),
                                  ('退出', 'exit', True),
                                  ('开启回忆', 'start', True)]:
        before = dict(img)
        item_ids = tuple(id(item) for item in stage._items)
        previous_finished = len(finished)
        pending = (text, action, accept)
        point = stage.view.mapFromScene(QPointF(expected_geometry['x'], expected_geometry['y']))
        viewport = stage.view.viewport()
        if ENTRY == 'double_click':
            QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=point)
            QTest.mouseDClick(viewport, Qt.MouseButton.LeftButton, pos=point)
        else:
            event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, point,
                                      viewport.mapToGlobal(point))
            app.sendEvent(viewport, event)
        QTest.qWait(80)
        QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=point)
        QTest.mouseMove(viewport, point)
        QTest.qWait(30)
        assert len(finished) == previous_finished + 1, (ENTRY, finished, errors)
        assert not errors, errors
        assert tuple(id(item) for item in stage._items) == item_ids, 'Text editing replaced live scene items'
        assert stage._sel is stage._items[index]
        assert stage._items[index]._vis == expected_geometry
        assert all(_qt_alive(item) and item.scene() is stage.scene for item in stage._items)
        if accept:
            if IMAGE:
                assert img['action'] == action and not img.get('is_button')
                assert 'start_button' not in img and 'text' not in img
                assert {k: v for k, v in before.items() if k not in ('start_button', 'action')} == {
                    k: v for k, v in img.items() if k != 'action'}
                assert stage._items[index]._pm.toImage().pixelColor(50, 25) == QColor('#36C895')
            else:
                assert (img['text'], img['action']) == (text, action)
        else:
            assert img == before
        stage.view.viewport().repaint()

    servicing = False
    pending = None
    stage._save_exit()
    save_json(root / 'project.json', model.to_dict(), backup=False)
    restored = GraphModel()
    restored.load_dict(json.loads((root / 'project.json').read_text('utf-8')))
    editor.model = restored
    reopened = StageEditor(None, editor, {'kind': 'opening', 'nid': 'start'})
    reopened.show()
    QTest.qWait(40)
    assert reopened.stage == stage.stage
    if IMAGE:
        assert reopened.stage['images'][0]['asset'] == '自定义按钮.png'
        assert not reopened.stage['images'][0].get('is_button')
    else:
        assert reopened.stage['images'][0]['text'] == '开启回忆'
    assert reopened.stage['images'][0]['action'] == 'start'
    reopened.reject()
    stage.deleteLater()
    reopened.deleteLater()
    QTest.qWait(20)
    assert not errors, errors
print('Opening button editing passed:', ENTRY)
'''


class OpeningButtonTests(unittest.TestCase):
    def run_scenario(self, entry, image=False):
        code = ('import sys; sys.path.insert(0, ' + repr(str(ROOT)) + ');\n'
                + 'ENTRY = ' + repr(entry) + '\nIMAGE = ' + repr(image) + '\n' + SCENARIO)
        with TemporaryDirectory(prefix="plastic_memory_button_") as directory:
            result = subprocess.run(
                [sys.executable, "-X", "utf8", "-c", code], cwd=directory,
                env=dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONIOENCODING="utf-8"),
                capture_output=True, text=True, encoding="utf-8", timeout=25)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_double_click_edit_cancel_repeat_and_save(self):
        self.run_scenario("double_click")

    def test_context_menu_edit_cancel_repeat_and_save(self):
        self.run_scenario("context_menu")

    def test_image_context_menu_all_actions_cancel_and_save(self):
        self.run_scenario("context_menu", image=True)

    def test_legacy_image_double_click_all_actions_cancel_and_save(self):
        self.run_scenario("double_click", image=True)


if __name__ == "__main__":
    unittest.main()
