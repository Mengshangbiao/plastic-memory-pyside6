"""Real mouse drags followed by shelf drops; isolate native crashes in a child."""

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
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from plastic_memory.qt import QApplication, QColor, QPixmap
from plastic_memory.core.graph import GraphModel
from plastic_memory.core.stage import _stage_image
from plastic_memory.services.assets import AssetManager
from plastic_memory.services.storage import save_json
from plastic_memory.testing.fixtures import isolated_data
from plastic_memory.ui.stage_editor import StageEditor

faulthandler.enable()
faulthandler.dump_traceback_later(20, exit=True)
errors = []
def report_error(kind, value, tb):
    errors.append(str(value))
    sys.__excepthook__(kind, value, tb)
sys.excepthook = report_error
app = QApplication([])

def send_mouse(widget, kind, local, button, buttons, global_pos=None):
    global_pos = global_pos or widget.mapToGlobal(local)
    event = QMouseEvent(kind, QPointF(local), QPointF(global_pos), button, buttons,
                        Qt.KeyboardModifier.NoModifier)
    app.sendEvent(widget, event)

def drag_image(stage, x, y, resize=False):
    # Keep references local: retaining replaced items across a drop masks the crash.
    item = stage._items[0]
    start = item._rect().bottomRight() if resize else QPointF(item._vis['x'], item._vis['y'])
    a = stage.view.mapFromScene(start)
    b = stage.view.mapFromScene(start + QPointF(35, 20) if resize else QPointF(x, y))
    viewport = stage.view.viewport()
    before = dict(item._vis)
    send_mouse(viewport, QEvent.Type.MouseMove, a, Qt.MouseButton.NoButton, Qt.MouseButton.NoButton)
    send_mouse(viewport, QEvent.Type.MouseButtonPress, a, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
    for step in range(1, 5):
        point = a + (b - a) * (step / 4)
        send_mouse(viewport, QEvent.Type.MouseMove, point, Qt.MouseButton.NoButton,
                   Qt.MouseButton.LeftButton)
        app.processEvents()
    send_mouse(viewport, QEvent.Type.MouseButtonRelease, b, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton)
    QTest.qWait(10)
    assert item._mode is None and stage.scene.mouseGrabberItem() is None, (
        item._mode, stage.scene.mouseGrabberItem())
    if resize:
        assert item._vis['w'] > before['w'] and item._vis['h'] > before['h']
    else:
        assert abs(item._vis['x'] - x) < 4 and abs(item._vis['y'] - y) < 4, item._vis
    assert item in stage.scene.items(QPointF(item._vis['x'], item._vis['y']))

def drop_asset(stage, cat, name):
    shelf = stage._shelf_bg if cat == 'bg' else stage._shelf_char
    shelf.show()
    QTest.qWait(10)
    viewport = shelf._list.viewport()
    row = next(i for i in range(shelf._list.count()) if shelf._list.item(i).text() == name)
    start = shelf._list.visualItemRect(shelf._list.item(row)).center()
    target = stage.view.viewport().mapToGlobal(stage.view.mapFromScene(QPointF(1400, 780)))
    local = viewport.mapFromGlobal(target)
    before = len(stage.stage['images'])
    send_mouse(viewport, QEvent.Type.MouseButtonPress, start,
               Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton)
    send_mouse(viewport, QEvent.Type.MouseMove, start + (local - start) * 0.5,
               Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton)
    assert shelf._placing == name
    send_mouse(viewport, QEvent.Type.MouseButtonRelease, local,
               Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, target)
    QTest.qWait(15)  # Old code aborts here while Qt updates the scene's index.
    assert len(stage.stage['images']) == before + 1
    assert stage.stage['images'][-1]['asset'] == name
    assert stage._sel is stage._items[-1]
    assert shelf._placing is None and shelf._press is None
    stage.view.viewport().repaint()
    app.processEvents()

with isolated_data() as root:
    assets = AssetManager(root / 'project.json')
    for cat, name, color in [('char', '按钮.png', '#77ccaa'),
                              ('char', '差分.png', '#ffd955'),
                              ('char', '新图.png', '#ccaaff'),
                              ('bg', '背景.png', '#eeeeff')]:
        path = assets.path(cat, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        pixmap = QPixmap(160, 80)
        pixmap.fill(QColor(color))
        assert pixmap.save(str(path))
    image = _stage_image('char', '按钮.png', 500, 300, 160, 80)
    if MOTION:
        image['motions'] = [{'kind': '差分', 'replace': '差分.png', 'dur': 80},
                             {'kind': '变化', 'dur': 100, 'to': {'x': 600, 'y': 400}}]
    model = GraphModel()
    model.add_node('开幕', 0, 0, node_id='start')
    model.nodes['start']['open_stage'] = {'images': [image]}
    editor = SimpleNamespace(model=model, assets=assets, mark_dirty=lambda: None, say=lambda *_: None)
    stage = StageEditor(None, editor, {'kind': 'opening', 'nid': 'start'})
    stage.show()
    QTest.qWait(40)
    assert stage.scene.itemIndexMethod() == stage.scene.ItemIndexMethod.BspTreeIndex
    for i in range(12):
        action = ('start', 'load', 'settings', 'exit')[i % 4]
        stage._set_image_button_action(0, action)
        if MOTION:
            stage._items[0].set_visual_upto(0)
            stage._items[0].sync_vis()
            if i % 3 == 0:
                drag_image(stage, 0, 0, resize=True)
        drag_image(stage, 250 + (i % 4) * 300, 200 + (i % 3) * 200)
        expected = dict(stage._items[0]._vis)
        print('moved', i, action, flush=True)
        drop_asset(stage, 'bg' if i % 4 == 3 else 'char',
                   '背景.png' if i % 4 == 3 else '新图.png')
        assert stage._items[0]._vis == expected
        assert stage.stage['images'][0]['action'] == action
        if MOTION:
            assert stage._items[0]._diff_pm is not None
            assert stage.stage['images'][0]['x'] == 500, 'Motion editing changed the initial anchor'
        else:
            assert stage.stage['images'][0]['x'] == expected['x']
        assert not errors, errors
    stage._save_exit()
    save_json(root / 'project.json', model.to_dict(), backup=False)
    restored = GraphModel()
    restored.load_dict(json.loads((root / 'project.json').read_text('utf-8')))
    editor.model = restored
    reopened = StageEditor(None, editor, {'kind': 'opening', 'nid': 'start'})
    reopened.show()
    QTest.qWait(30)
    assert reopened.stage == stage.stage
    assert reopened._items[0]._vis == expected
    # Removing the moved object must also leave no stale scene-index entries.
    reopened._remove_image(0)
    reopened.view.viewport().repaint()
    QTest.qWait(30)
    assert len(reopened.stage['images']) == 12
    reopened.reject()
    stage.deleteLater()
    reopened.deleteLater()
    QTest.qWait(20)
    assert not errors, errors
faulthandler.cancel_dump_traceback_later()
print('Drag/drop/save/reopen passed:', 'motion/resize/diff' if MOTION else 'image buttons',
      'platform:', app.platformName(), flush=True)
'''


class StageDragDropTests(unittest.TestCase):
    def run_scenario(self, motion):
        code = ('import sys; sys.path.insert(0, ' + repr(str(ROOT)) + ');\n'
                + 'MOTION = ' + repr(motion) + '\n' + SCENARIO)
        with TemporaryDirectory(prefix='plastic_memory_drag_') as directory:
            result = subprocess.run(
                [sys.executable, '-X', 'utf8', '-c', code], cwd=directory,
                env=dict(os.environ, QT_QPA_PLATFORM='offscreen', PYTHONIOENCODING='utf-8'),
                capture_output=True, text=True, encoding='utf-8', timeout=25)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_move_image_buttons_then_drop_new_characters_and_backgrounds(self):
        self.run_scenario(False)

    def test_resize_and_move_animated_buttons_then_drop_save_reopen_and_remove(self):
        self.run_scenario(True)


if __name__ == '__main__':
    unittest.main()
