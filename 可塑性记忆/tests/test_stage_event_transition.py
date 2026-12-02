"""Event transitions must not rebuild characters that stay on stage.

Before this fix the player cleared every stage image when entering a new
event.  The editor writes ``appear="fade"`` on the images of every segment,
so a character shared by two events was destroyed and faded in from opacity
zero at each node switch -- the visible "character flicker".
"""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest

from plastic_memory.core.graph import GraphModel
from plastic_memory.core.stage import _stage_image
from plastic_memory.qt import QApplication, QColor, QGraphicsScene, QImage, QPainter, QPixmap
from plastic_memory.runtime.player import PlayerPage
from plastic_memory.runtime.stage import StageAnimator
from plastic_memory.services.assets import AssetManager
from plastic_memory.services.storage import DEFAULT_SETTINGS, save_json


class StageEventTransitionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.assets = AssetManager(Path(self.directory.name) / "project.json")
        self.assets.dir("char").mkdir(parents=True)
        for name, color in (("base.png", "red"), ("smile.png", "blue"),
                            ("other.png", "lime")):
            pixmap = QPixmap(80, 80)
            pixmap.fill(QColor(color))
            self.assertTrue(pixmap.save(str(self.assets.path("char", name))))
        self.scene = QGraphicsScene(0, 0, 200, 200)
        self.animator = StageAnimator(self.scene, self.assets)
        self.addCleanup(self.animator.clear)

    def image(self, asset="base.png", x=100, **fields):
        image = _stage_image("char", asset, x, 100, 80, 80)
        image["appear"] = "fade"
        image.update(fields)
        return image

    def stage(self, *images):
        return {"images": list(images)}

    def only_item(self):
        self.assertEqual(len(self.animator._items), 1)
        return next(iter(self.animator._items.values()))

    def pixel(self):
        image = QImage(200, 200, QImage.Format_ARGB32)
        image.fill(QColor("black"))
        painter = QPainter(image)
        self.scene.render(painter)
        painter.end()
        return image.pixelColor(100, 100)

    def test_shared_character_keeps_identity_and_does_not_fade_again(self):
        self.animator.play(self.stage(self.image()))
        self.animator.skip()
        item = self.only_item()

        self.animator.retain_images([self.image(x=140)])
        self.animator.play(self.stage(self.image(x=140)))

        self.assertIs(self.only_item(), item)
        self.assertEqual(self.animator._anims, [], "shared character replayed appear")
        self.assertEqual(item.opacity(), 1.0)
        self.assertEqual(item.state()["x"], 140.0)

    def test_character_missing_from_the_new_event_leaves_the_stage(self):
        self.animator.play(self.stage(self.image(), self.image("other.png", x=160)))
        self.animator.skip()

        self.animator.retain_images([self.image()])

        keys = {uid.split("#")[0] for uid in self.animator._items}
        self.assertEqual(keys, {"char/base.png"})

    def test_new_character_still_plays_its_appearance(self):
        self.animator.play(self.stage(self.image()))
        self.animator.skip()
        self.animator.retain_images([self.image()])

        self.animator.play(self.stage(self.image(),
                                      self.image("other.png", x=160)))

        self.assertEqual(len(self.animator._anims), 1,
                         "the newly entering character should still fade in")

    def test_retained_character_starts_from_the_base_expression(self):
        self.animator.play(self.stage(self.image(diff_replace="smile.png")))
        self.assertEqual(self.pixel(), QColor("blue"))

        self.animator.retain_images([self.image()])
        self.animator.play(self.stage(self.image()))

        self.assertEqual(self.pixel(), QColor("red"),
                         "an event boundary should not carry the old expression")

    def test_faded_out_character_is_rebuilt_for_a_real_reappearance(self):
        hidden = self.image(motions=[{"kind": "隐藏", "to_op": 0.0, "dur": 100}])
        self.animator.play(self.stage(hidden))
        self.animator.skip()

        self.animator.retain_images([self.image()])

        self.assertEqual(self.animator._items, {})
        self.animator.play(self.stage(self.image()))
        self.assertEqual(len(self.animator._anims), 1)


class _Audio:
    def __init__(self):
        self.bgm = None
        self.effects = []
        self.voices = []

    def stop_bgm(self):
        self.bgm = None

    def play_bgm(self, path):
        self.bgm = Path(path).name

    def play_voice(self, path):
        self.voices.append(Path(path).name)

    def play_sfx(self, path):
        self.effects.append(Path(path).name)

    def stop_all(self):
        self.stop_bgm()
        self.voices.clear()
        self.effects.clear()


class PlayerEventTransitionTests(unittest.TestCase):
    """End-to-end check that _enter_event reuses the shared character."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / "assets" / "char").mkdir(parents=True)
        pixmap = QPixmap(80, 80)
        pixmap.fill(QColor("red"))
        self.assertTrue(pixmap.save(str(self.root / "assets" / "char" / "actor.png")))
        extra = QPixmap(80, 80)
        extra.fill(QColor("lime"))
        self.assertTrue(extra.save(str(self.root / "assets" / "char" / "extra.png")))

        self.model = GraphModel()
        for nid, kind in (("start", "开幕"), ("a", "事件"),
                          ("b", "事件"), ("end", "结局")):
            self.model.add_node(kind, 0, 0, node_id=nid)
        for nid, x in (("a", 700), ("b", 1100)):
            image = _stage_image("char", "actor.png", x, 480, 400, 700)
            image["appear"] = "fade"
            images = [image]
            if nid == "a":
                leaving = _stage_image("char", "extra.png", 320, 300, 80, 80)
                leaving["exit"] = "fade_out"
                images.append(leaving)
            self.model.nodes[nid]["segments"] = [
                {"char": "旁白", "text": nid, "stage": {"images": images}}]
        self.model.nodes["end"]["segments"] = [
            {"char": "旁白", "text": "end", "stage": {"images": []}}]
        for source, target in (("start", "a"), ("a", "b"), ("b", "end")):
            self.model.connect(source, target)

        self.project = self.root / "project.json"
        save_json(self.project, self.model.to_dict(), backup=False)
        self.audio = _Audio()
        self.player = PlayerPage(SimpleNamespace(
            settings=dict(DEFAULT_SETTINGS), audio=self.audio,
            to_menu=lambda: None))
        self.addCleanup(self.dispose_player)
        self.player.load(self.project)
        self.player._start_game()
        self.player.animator.skip()

    def dispose_player(self):
        self.player._phase = "idle"
        self.player._stop_auto()
        self.player._stop_skip()
        self.player._typer._timer.stop()
        self.player._hide_dialog()
        self.player.animator.clear()
        self.player.close()
        self.player.deleteLater()
        self.app.processEvents()

    def test_exit_preset_plays_before_the_leaving_character_is_removed(self):
        extra = self.player.animator._identity["char/extra.png"]

        self.player._goto("b")

        self.assertEqual(len(self.player.animator._exits), 1)
        self.assertIs(extra.scene(), self.player.scene)

        QTest.qWait(500)
        self.assertEqual(self.player.animator._exits, [])
        self.assertIsNone(extra.scene())

    def test_shared_character_survives_a_node_switch(self):
        actor = self.player.animator._identity["char/actor.png"]
        self.assertEqual(actor.state()["x"], 700.0)

        self.player._goto("b")

        self.assertIs(self.player.animator._identity["char/actor.png"], actor)
        self.assertEqual(actor.state()["x"], 1100.0)
        self.assertEqual(actor.opacity(), 1.0)
        self.assertEqual(self.player.animator._anims, [],
                         "node switch replayed the shared character's fade")


if __name__ == "__main__":
    unittest.main()
