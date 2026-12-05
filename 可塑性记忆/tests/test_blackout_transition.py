"""节点级黑屏转场：数据、编辑器属性与播放器切场。

黑屏转场的目的不是“炫技”，而是把节点之间人物的退场/大换位藏到纯黑里；
进入带 ``event_props.blackout`` 的节点时先压黑，再换场，最后淡入。
"""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest

from plastic_memory.core.graph import GraphModel
from plastic_memory.core.stage import _stage_image, default_event_props
from plastic_memory.qt import QApplication, QColor, QPixmap
from plastic_memory.runtime.player import PlayerPage
from plastic_memory.services.assets import AssetManager
from plastic_memory.services.storage import DEFAULT_SETTINGS, save_json
from plastic_memory.ui.publishing import set_all_nodes_blackout
from plastic_memory.ui.story_dialogs import EventPropsDialog
from plastic_memory.ui.publishing import GameBuildDialog


class BlackoutPropsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_default_is_off(self):
        self.assertIs(default_event_props()["blackout"], False)

    def test_new_nodes_serialize_and_reload_the_flag(self):
        model = GraphModel()
        event = model.add_node("事件", 0, 0, node_id="e1")
        self.assertIs(model.nodes[event]["event_props"]["blackout"], False)
        model.nodes[event]["event_props"]["blackout"] = True

        data = model.to_dict()
        self.assertIs(data["nodes"][0]["event_props"]["blackout"], True)

        loaded = GraphModel()
        loaded.load_dict(data)
        self.assertIs(loaded.nodes[event]["event_props"]["blackout"], True)

    def test_one_click_sets_only_event_and_ending_nodes(self):
        model = GraphModel()
        event = model.add_node("事件", 0, 0, node_id="e1")
        ending = model.add_node("结局", 0, 0, node_id="end1")
        option = model.add_node("选项", 0, 0, node_id="o1")

        self.assertEqual(set_all_nodes_blackout(model, True), 2)
        self.assertIs(model.nodes[event]["event_props"]["blackout"], True)
        self.assertIs(model.nodes[ending]["event_props"]["blackout"], True)
        self.assertNotIn("blackout", model.nodes[option].get("event_props", {}))

        self.assertEqual(set_all_nodes_blackout(model, False), 2)
        self.assertIs(model.nodes[event]["event_props"]["blackout"], False)
        self.assertIs(model.nodes[ending]["event_props"]["blackout"], False)

    def test_event_props_dialog_writes_the_flag(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        assets = AssetManager(Path(directory.name) / "project.json")
        node = {"label": "事件 E01", "event_props": default_event_props()}
        dialog = EventPropsDialog(None, SimpleNamespace(assets=assets), node)
        self.addCleanup(dialog.deleteLater)

        self.assertIs(dialog._blackout.isChecked(), False)
        dialog._blackout.setChecked(True)
        dialog.apply_to(node)

        self.assertIs(node["event_props"]["blackout"], True)

    def test_game_build_dialog_can_set_all_nodes_at_once(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        assets = AssetManager(root / "project.json")
        asset_dir = root / "assets"
        asset_dir.mkdir()

        model = GraphModel()
        model.add_node("开幕", 0, 0, node_id="start")
        event = model.add_node("事件", 0, 0, node_id="e1")
        ending = model.add_node("结局", 0, 0, node_id="end")
        model.connect("start", event)
        model.connect(event, ending)
        editor = SimpleNamespace(model=model, assets=assets,
                                 project_path=root / "project.json",
                                 mark_dirty=lambda: None)

        dialog = GameBuildDialog(None, editor)
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog._ck_blackout.isChecked())

        dialog._ck_blackout.setChecked(True)
        self.assertIs(model.nodes[event]["event_props"]["blackout"], True)
        self.assertIs(model.nodes[ending]["event_props"]["blackout"], True)
        self.assertIn("已开启 2 个节点", dialog._blackout_note.text())

        dialog._ck_blackout.setChecked(False)
        self.assertIs(model.nodes[event]["event_props"]["blackout"], False)
        self.assertIs(model.nodes[ending]["event_props"]["blackout"], False)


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


class PlayerBlackoutTests(unittest.TestCase):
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
        self.model.nodes["b"]["event_props"]["blackout"] = True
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
        self.player._cancel_blackout()
        self.player._stop_auto()
        self.player._stop_skip()
        self.player._typer._timer.stop()
        self.player._hide_dialog()
        self.player.animator.clear()
        self.player.close()
        self.player.deleteLater()
        self.app.processEvents()

    def test_plain_node_does_not_black_out(self):
        self.assertFalse(self.player._blackout_active)
        self.assertFalse(self.player._blackout.isVisible())
        self.assertEqual(self.player.animator._identity["char/actor.png"].state()["x"], 700.0)

    def test_blackout_removes_exiting_character_instantly(self):
        other = self.player.animator._identity["char/extra.png"]
        self.player._goto("b")
        QTest.qWait(200)
        self.assertEqual(self.player.animator._exits, [])
        self.assertIsNone(other.scene())

    def test_blackout_switches_under_black_then_reveals_complete_scene(self):
        actor = self.player.animator._identity["char/actor.png"]

        self.player._goto("b")

        self.assertTrue(self.player._blackout_active)
        self.assertTrue(self.player._blackout.isVisible())
        self.assertGreaterEqual(self.player._blackout.zValue(), 220)
        self.player._click()                # 黑幕期间点击不应推进
        self.assertEqual(self.player._seg_i, 0)

        # 160ms 压黑结束：切场完成，首段出现动画被跳过，角色直接落位。
        QTest.qWait(200)
        self.assertEqual(actor.state()["x"], 1100.0)
        self.assertEqual(actor.opacity(), 1.0)
        self.assertEqual(self.player.animator._anims, [],
                         "黑屏切场不应让角色从 opacity=0 再淡入")
        self.assertTrue(self.player._blackout_active,
                        "220ms 时黑幕还应在停留/淡出阶段")

        # 160 + 90 + 240 后完全揭开。这里等「揭开」这个条件，别等死时间：
        # offscreen / 慢机器上 QTimer 抖动会让固定 320ms 偶发不够。
        for _ in range(100):                # 上限 2 秒，真揭不开仍然会失败
            if not self.player._blackout_active:
                break
            QTest.qWait(20)
        self.assertFalse(self.player._blackout_active)
        self.assertFalse(self.player._blackout.isVisible())


if __name__ == "__main__":
    unittest.main()
