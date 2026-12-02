"""Preset actions: entrance, exit and one-click looped simple actions."""

from pathlib import Path
from tempfile import TemporaryDirectory
import os
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from plastic_memory.core.stage import _stage_image
from plastic_memory.qt import QApplication, QColor, QGraphicsScene, QPixmap
from plastic_memory.runtime.appearance import (
    EXIT_LABELS,
    EXIT_MODES,
    SIMPLE_ACTIONS,
    SIMPLE_LABELS,
    simple_action_motion,
)
from plastic_memory.runtime.stage import StageAnimator
from plastic_memory.services.assets import AssetManager


def _wait(app, ms):
    deadline = time.monotonic() + ms / 1000.0
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)


class AppearancePresetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.assets = AssetManager(Path(self.directory.name) / "project.json")
        self.assets.dir("char").mkdir(parents=True)
        pixmap = QPixmap(80, 80)
        pixmap.fill(QColor("red"))
        self.assertTrue(pixmap.save(str(self.assets.path("char", "actor.png"))))
        self.scene = QGraphicsScene(0, 0, 200, 200)
        self.animator = StageAnimator(self.scene, self.assets)
        self.addCleanup(self.animator.clear)

    def image(self, **fields):
        image = _stage_image("char", "actor.png", 100, 100, 80, 80)
        image.update(fields)
        return image

    def test_every_preset_has_a_label(self):
        for label, value in EXIT_MODES:
            self.assertEqual(EXIT_LABELS[value], label)
        for label, value in SIMPLE_ACTIONS:
            self.assertEqual(SIMPLE_LABELS[value], label)

    def test_simple_action_compiles_to_a_looped_motion(self):
        float_motion = simple_action_motion(
            "float", {"x": 100, "y": 200, "w": 80, "h": 90, "rot": 0})
        self.assertEqual(float_motion["kind"], "变化")
        self.assertTrue(float_motion["loop"])
        self.assertEqual(float_motion["preset"], "float")
        self.assertEqual(float_motion["rel"]["y"], -24.0)

        blink = simple_action_motion(
            "blink", {"x": 100, "y": 200, "w": 80, "h": 90, "rot": 0})
        self.assertEqual(blink["kind"], "隐藏")
        self.assertEqual(blink["to_op"], 0.55)
        self.assertTrue(blink["loop"])

    def test_exit_action_plays_before_the_item_is_removed(self):
        self.animator.play({"images": [self.image(exit="fade_out")]})
        self.animator.skip()
        item = next(iter(self.animator._items.values()))

        self.animator.retain_images([])

        self.assertEqual(self.animator._items, {})
        self.assertEqual(len(self.animator._exits), 1)
        self.assertIs(item.scene(), self.scene)

        _wait(self.app, 500)
        self.assertEqual(self.animator._exits, [])
        self.assertIsNone(item.scene())

    def test_instant_exit_removes_the_item_immediately(self):
        self.animator.play({"images": [self.image(exit="fly_left_out")]})
        self.animator.skip()
        item = next(iter(self.animator._items.values()))

        self.animator.retain_images([], instant_exit=True)

        self.assertEqual(self.animator._exits, [])
        self.assertIsNone(item.scene())

    def test_clear_cancels_a_running_exit(self):
        self.animator.play({"images": [self.image(exit="fade_out")]})
        self.animator.skip()
        item = next(iter(self.animator._items.values()))
        self.animator.retain_images([])
        self.assertEqual(len(self.animator._exits), 1)

        self.animator.clear()

        self.assertEqual(self.animator._exits, [])
        self.assertIsNone(item.scene())


if __name__ == "__main__":
    unittest.main()
