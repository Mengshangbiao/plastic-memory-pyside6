"""Image actions retain their appearance and own the complete mouse click."""

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtTest import QTest
from plastic_memory.core.graph import GraphModel, validate_game
from plastic_memory.core.stage import _stage_image, stage_button_action
from plastic_memory.qt import QColor, QImage, QPainter, QPixmap, QPointF, Qt
from plastic_memory.runtime.player import PlayerPage
from plastic_memory.services.assets import AssetManager
from plastic_memory.services.storage import DEFAULT_SETTINGS, save_json
from plastic_memory.ui.stage_editor import StageEditor
from test_runtime_repairs import AudioStub, QtRuntimeTests


class ImageActionTests(QtRuntimeTests):
    def setUp(self):
        super().setUp()
        self.project = self.root / '中文 游戏' / 'project.json'
        self.assets = AssetManager(self.project)
        asset = self.assets.path('char', '图片按钮.png')
        asset.parent.mkdir(parents=True, exist_ok=True)
        pm = QPixmap(100, 50)
        pm.fill(QColor('#36C895'))
        self.assertTrue(pm.save(str(asset)))
        self.img = _stage_image('char', asset.name, 960, 450, 320, 120)
        self.model = GraphModel()
        self.model.add_node('开幕', 0, 0, node_id='start')
        self.model.add_node('事件', 150, 0, node_id='story')
        self.model.add_node('结局', 300, 0, node_id='end')
        self.model.nodes['story']['segments'] = [dict(char='旁白', text='测试正文', stage={'images': []})]
        self.model.nodes['end']['segments'] = [dict(char='旁白', text='测试结局', stage={'images': []})]
        self.model.connect('start', 'story')
        self.model.connect('story', 'end')
        self.assertEqual(validate_game(self.model)[0], [])

    def player(self, **behavior):
        self.model.nodes['start']['open_stage'] = {'images': [dict(self.img, **behavior)]}
        save_json(self.project, self.model.to_dict(), backup=False)
        player = PlayerPage(SimpleNamespace(
            settings=deepcopy(DEFAULT_SETTINGS), audio=AudioStub(), to_menu=lambda: None))
        player.resize(1280, 720)
        player.show()
        player.load(self.project)
        QTest.qWait(20)

        def close():
            player._stop_auto()
            player._stop_skip()
            player._typer.stop()
            player.animator.clear()
            player.close()
            player.deleteLater()
            self.app.processEvents()
        self.addCleanup(close)
        return player

    def click(self, player, item, on_press=None, release_outside=False):
        point = player.view.mapFromScene(item.sceneBoundingRect().center())
        QTest.mousePress(player.view.viewport(), Qt.MouseButton.LeftButton, pos=point)
        QTest.qWait(10)
        self.assertEqual(player._phase, 'opening', 'Button press advanced the story')
        if on_press:
            on_press()
        if release_outside:
            point = player.view.mapFromScene(QPointF(200, 200))
        QTest.mouseRelease(player.view.viewport(), Qt.MouseButton.LeftButton, pos=point)
        QTest.qWait(40)

    def test_all_image_actions_dispatch_after_release_without_background_advance(self):
        for action in ('load', 'settings', 'exit'):
            with self.subTest(action=action):
                # No start button: scene background would immediately begin the story.
                player = self.player(action=action)
                self.assertFalse(player._has_start)
                item = next(iter(player.animator._items.values()))
                calls = []

                def called(name):
                    self.assertIsNone(player.scene.mouseGrabberItem())
                    calls.append(name)

                with patch.object(player, '_open_load_dialog', side_effect=lambda: called('load')), \
                        patch.object(player, '_quit_play', side_effect=lambda: called('exit')), \
                        patch('plastic_memory.runtime.player.PlayerSettingsDialog') as dialog:
                    dialog.return_value.exec.side_effect = lambda: called('settings')
                    self.click(player, item, lambda: self.assertEqual(calls, []))
                    self.assertEqual(calls, [action])
                    self.assertEqual(player._phase, 'opening')
                    self.assertEqual(player._node, 'start')
                player.hide()

    def test_new_and_legacy_image_start_buttons_start_after_release(self):
        for behavior in ({'action': 'start'}, {'start_button': True}):
            with self.subTest(behavior=behavior):
                player = self.player(**behavior)
                self.assertTrue(player._has_start)
                self.click(player, next(iter(player.animator._items.values())))
                self.assertEqual(player._node, 'story')
                player.hide()

    def test_explicit_action_overrides_legacy_start_flag(self):
        player = self.player(start_button=True, action='load')
        self.assertFalse(player._has_start)
        with patch.object(player, '_open_load_dialog') as load:
            self.click(player, next(iter(player.animator._items.values())))
            load.assert_called_once()
        self.assertEqual(player._phase, 'opening')

    def test_release_outside_image_does_not_trigger_action(self):
        player = self.player(action='load')
        with patch.object(player, '_open_load_dialog') as load:
            self.click(player, next(iter(player.animator._items.values())), release_outside=True)
            load.assert_not_called()

    def test_image_button_renders_original_pixels_for_all_actions(self):
        for action in ('start', 'load', 'settings', 'exit'):
            with self.subTest(action=action):
                player = self.player(action=action)
                item = next(iter(player.animator._items.values()))
                self.assertFalse(item._is_button)
                self.assertEqual(item.cursor().shape(), Qt.CursorShape.PointingHandCursor)
                image = QImage(1920, 1080, QImage.Format.Format_ARGB32)
                image.fill(Qt.GlobalColor.transparent)
                painter = QPainter(image)
                item.paint(painter)
                painter.end()
                self.assertEqual(image.pixelColor(960, 450), QColor('#36C895'))
                self.assertEqual(image.pixelColor(100, 100).alpha(), 0)
                player.hide()

    def test_removing_legacy_image_action_preserves_geometry_and_motions_on_reopen(self):
        self.img['motions'] = [{'kind': '变化', 'dur': 800, 'to': {'x': 750, 'rot': 15}}]
        self.model.nodes['start']['open_stage'] = {'images': [dict(self.img, start_button=True)]}
        editor = SimpleNamespace(model=self.model, assets=self.assets, mark_dirty=lambda: None,
                                 say=lambda *_: None)
        stage = StageEditor(None, editor, {'kind': 'opening', 'nid': 'start'})
        self.addCleanup(stage.deleteLater)
        item = stage._items[0]
        stage.select_image(item)
        stage._set_image_button_action(0, 'none')
        self.assertIs(stage._items[0], item)
        self.assertIs(stage._sel, item)
        self.assertEqual(stage.stage['images'][0], self.img)
        stage._save_exit()
        restored = GraphModel()
        restored.load_dict(self.model.to_dict())
        self.assertEqual(restored.nodes['start']['open_stage']['images'], [self.img])
        self.assertEqual(stage_button_action(self.img), 'none')
        player = self.player()
        self.assertFalse(next(iter(player.animator._items.values()))._clickable)


if __name__ == '__main__':
    import unittest
    unittest.main()
