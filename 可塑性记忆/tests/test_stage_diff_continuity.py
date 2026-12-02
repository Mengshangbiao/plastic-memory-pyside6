"""Render consecutive paragraphs to catch even a single frame of the base sprite."""

from copy import deepcopy
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from plastic_memory.core.stage import _stage_image
from plastic_memory.qt import QApplication, QColor, QGraphicsScene, QImage, QPainter, QPixmap
from plastic_memory.runtime.stage import StageAnimator
from plastic_memory.services.assets import AssetManager


class StageDiffContinuityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.assets = AssetManager(Path(self.directory.name) / "project.json")
        self.assets.dir("char").mkdir(parents=True)
        for name, color in (("base.png", "red"), ("smile.png", "blue"), ("angry.png", "lime")):
            pixmap = QPixmap(40, 40)
            pixmap.fill(QColor(color))
            self.assertTrue(pixmap.save(str(self.assets.path("char", name))))
        self.scene = QGraphicsScene()
        self.scene.setSceneRect(0, 0, 40, 40)
        self.animator = StageAnimator(self.scene, self.assets)
        self.addCleanup(self.animator.clear)

    def stage(self, target=None, **fields):
        image = _stage_image("char", "base.png", 20, 20, 40, 40)
        if target:
            image["motions"] = [{"kind": "差分", "replace": target, "dur": 1000}]
        image.update(fields)
        return {"images": [image]}

    def pixel(self):
        image = QImage(40, 40, QImage.Format_ARGB32)
        image.fill(QColor("black"))
        painter = QPainter(image)
        self.scene.render(painter)
        painter.end()
        return image.pixelColor(20, 20)

    def show_smile(self):
        stage = self.stage("smile.png")
        self.animator.play(stage)
        self.animator.skip()
        self.assertEqual(self.pixel(), QColor("blue"))
        return stage

    def test_repeating_the_same_diff_never_renders_the_base_or_dims_the_sprite(self):
        for inherited in (False, True):
            with self.subTest(inherited=inherited):
                self.animator.clear()
                self.show_smile()
                stage = self.stage("smile.png", **({"diff_replace": "smile.png"} if inherited else {}))
                original = deepcopy(stage)
                self.animator.play(stage)
                for elapsed in (0, 250, 500, 1000):
                    for animation in list(self.animator._anims):
                        animation.setCurrentTime(elapsed)
                    self.assertEqual(self.pixel(), QColor("blue"), f"frame at {elapsed} ms")
                self.assertEqual(stage, original)

    def test_plain_paragraph_keeps_the_current_expression(self):
        self.show_smile()
        self.animator.play(self.stage())
        self.assertEqual(self.pixel(), QColor("blue"))

    def test_new_diff_blends_from_the_previous_expression(self):
        self.show_smile()
        self.animator.play(self.stage("angry.png", diff_replace="smile.png"))
        self.assertEqual(self.pixel(), QColor("blue"))
        self.animator._anims[-1].setCurrentTime(500)
        color = self.pixel()
        self.assertEqual(color.red(), 0, "Base sprite leaked into the transition")
        self.assertGreater(color.blue(), 0)
        self.assertGreater(color.green(), 0)
        self.animator.skip()
        self.assertEqual(self.pixel(), QColor("lime"))

    def test_two_diffs_in_one_paragraph_use_the_previous_expression(self):
        stage = self.stage("smile.png")
        stage["images"][0]["motions"].append({"kind": "差分", "replace": "angry.png", "dur": 1000})
        self.animator.play(stage)
        self.animator._anims[0].setCurrentTime(1000)
        self.assertEqual(self.pixel(), QColor("blue"))
        self.animator._anims[-1].setCurrentTime(500)
        self.assertEqual(self.pixel().red(), 0)
        self.animator.skip()
        self.assertEqual(self.pixel(), QColor("lime"))

    def test_fast_advance_finishes_the_current_diff(self):
        self.animator.play(self.stage("smile.png"))
        self.animator._anims[-1].setCurrentTime(250)
        self.animator.play({"images": []})
        self.assertEqual(self.pixel(), QColor("blue"))

    def test_restore_keeps_expression_through_a_paragraph_without_diff_metadata(self):
        stages = [self.stage("smile.png"), self.stage()]
        self.animator.restore(stages)
        self.assertEqual(self.pixel(), QColor("blue"))
        self.animator.play(self.stage("smile.png"))
        self.assertEqual(self.pixel(), QColor("blue"))

    def test_reset_and_new_scene_can_show_the_base_sprite(self):
        self.show_smile()
        self.animator.play(self.stage(diff_replace=""))
        self.assertEqual(self.pixel(), QColor("red"))
        self.show_smile()
        self.animator.clear_images()
        self.animator.play(self.stage())
        self.assertEqual(self.pixel(), QColor("red"))

    def test_first_diff_waits_for_earlier_motion_and_missing_asset_keeps_current_image(self):
        stage = self.stage("smile.png")
        stage["images"][0]["motions"].insert(0, {"kind": "变化", "to": {"x": 20}, "dur": 1000})
        self.animator.play(stage)
        self.assertEqual(self.pixel(), QColor("red"))
        self.animator._anims[0].setCurrentTime(500)
        self.assertEqual(self.pixel(), QColor("red"))
        self.animator.skip()
        self.assertEqual(self.pixel(), QColor("blue"))
        self.animator.play(self.stage("missing.png"))
        self.animator._anims[-1].setCurrentTime(500)
        self.assertEqual(self.pixel(), QColor("blue"))


if __name__ == "__main__":
    unittest.main()
