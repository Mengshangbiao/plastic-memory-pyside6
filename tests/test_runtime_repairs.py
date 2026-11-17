"""Runtime regressions using disposable projects and real offscreen Qt threads."""

from copy import deepcopy
import json
import os
from pathlib import Path
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from plastic_memory.ai import client
from plastic_memory.core.graph import GraphModel, choice_visible, node_tag
from plastic_memory.core.stage import _merge_prev_image, _stage_image
from plastic_memory.qt import QApplication, QColor, QPixmap, QThread, QTimer
from plastic_memory.runtime.player import PlayerPage
from plastic_memory.services.assets import AssetManager
from plastic_memory.services.storage import DEFAULT_SETTINGS, save_json
from plastic_memory.testing.fixtures import isolated_data
from plastic_memory.ui.ai_dialogs import PainterDialog


class AudioStub:
    def __init__(self):
        self.bgm = None
        self.voices = []
        self.effects = []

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


class QtRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.data = isolated_data()
        self.root = self.data.__enter__()
        self.addCleanup(self.data.__exit__, None, None, None)

    def wait_until(self, predicate, timeout=3):
        deadline = time.monotonic() + timeout
        while not predicate() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertTrue(predicate(), "Qt operation timed out")


class PlayerRepairTests(QtRuntimeTests):
    def setUp(self):
        super().setUp()
        self.model = GraphModel()
        for nid, kind in (("start", "开幕"), ("a", "事件"), ("b", "事件"),
                          ("end", "结局"), ("choice", "选项")):
            self.model.add_node(kind, 0, 0, node_id=nid)
        for nid in ("a", "b", "end"):
            self.model.nodes[nid]["segments"] = [
                {"char": "旁白", "text": nid + " first", "stage": {"images": []}},
                {"char": "旁白", "text": nid + " second", "stage": {"images": []}},
                {"char": "旁白", "text": nid + " third", "stage": {"images": []}}]
        for source, target in (("start", "a"), ("a", "b"), ("b", "end"),
                               ("a", "choice"), ("choice", "b")):
            self.model.connect(source, target)
        self.project = self.root / "game" / "project.json"
        save_json(self.project, self.model.to_dict(), backup=False)
        self.audio = AudioStub()
        self.player = PlayerPage(SimpleNamespace(
            settings=dict(DEFAULT_SETTINGS), audio=self.audio, to_menu=lambda: None))
        self.player.load(self.project)
        self.player._start_game()
        self.addCleanup(self.dispose_player)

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

    def write_slot(self, data):
        save_json(self.project.parent / "saves" / "slot1.json", data, backup=False)

    def image(self, cat, name, color):
        path = self.player.assets.path(cat, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        pixmap = QPixmap(12, 12)
        pixmap.fill(QColor(color))
        self.assertTrue(pixmap.save(str(path), "PNG"))

    def test_load_switches_node_paragraph_and_choice_history(self):
        self.player._seg_i = 1
        self.player._enter_seg()
        self.player._history = {"saved choice"}
        self.player._write_save(1)
        self.player._goto("b")
        self.player._history = {"later choice"}
        self.player._do_load_slot(1)
        self.player._typer.finish()
        self.assertEqual((self.player._node, self.player._seg_i), ("a", 1))
        self.assertEqual(self.player._dlg_text.toPlainText(), "a second")
        self.assertEqual(self.player._history, {"saved choice"})

    def test_legacy_save_loads_ending_and_clears_choice_buttons(self):
        self.player._show_choices()
        self.assertTrue(self.player._choice_items)
        self.write_slot({"node": "end", "seg_index": 1})
        self.player._do_load_slot(1)
        self.player._typer.finish()
        self.assertEqual((self.player._node, self.player._seg_i), ("end", 1))
        self.assertEqual(self.player._dlg_text.toPlainText(), "end second")
        self.assertFalse(self.player._choice_items)

    def test_invalid_saves_leave_playback_unchanged(self):
        self.player._history = {"keep choice"}
        invalid = [[], {"node": []}, {"node": "missing"}, {"node": "start"},
                   {"node": "choice"}, {"node": "b", "seg_index": -1},
                   {"node": "b", "seg_index": 3}, {"node": "b", "seg_index": "oops"},
                   {"node": "b", "seg_index": 0.5}, {"node": "b", "seg_index": True},
                   {"node": "b", "history": [{}]}, {"node": "b", "history": "oops"},
                   {"node": "b", "bgm": None}]
        for data in invalid:
            with self.subTest(data=data):
                self.write_slot(data)
                self.player._do_load_slot(1)
                self.assertEqual((self.player._node, self.player._seg_i), ("a", 0))
                self.assertEqual(self.player._history, {"keep choice"})

    def test_load_restores_inherited_images_and_final_motion_state_silently(self):
        self.image("char", "actor.png", "red")
        self.image("char", "smile.png", "blue")
        self.image("item", "prop.png", "green")
        self.image("bg", "scene.png", "black")
        first = self.player.model.nodes["a"]["segments"][0]
        first["voice"] = "previous.wav"
        first["stage"]["images"] = [
            dict(_stage_image("char", "actor.png", 100, 200, 50, 80), appear="fade",
                 motions=[{"kind": "变化", "to": {"x": 300, "w": 90, "rot": 35},
                           "sfx": "move.wav", "dur": 5000},
                          {"kind": "差分", "cat": "char", "replace": "smile.png"},
                          {"kind": "隐藏", "to_op": 0.4}]),
            dict(_stage_image("item", "prop.png", 20, 30, 10, 10),
                 motions=[{"kind": "隐藏", "to_op": 0}])]
        self.player.model.nodes["a"]["event_props"].update(
            bg="scene.png", blur=True, click="event.wav", bgm="event.mp3")
        first["bgm"] = "saved.mp3"
        before = deepcopy(self.player.model.to_dict())
        self.write_slot({"node": "a", "seg_index": 2, "history": []})
        self.player._goto("b")
        self.audio.stop_all()
        self.player._do_load_slot(1)
        actor = self.player.animator._identity.get("char/actor.png")
        self.assertIsNotNone(actor)
        self.assertEqual(actor.state(), dict(x=300, y=200, w=90, h=80, rot=35, opacity=0.4))
        self.assertTrue(actor.diff_on())
        self.assertFalse(self.player.animator._identity["item/prop.png"].isVisible())
        self.assertEqual(self.player.animator._base_name, "scene.png")
        self.assertEqual(self.audio.bgm, "saved.mp3")
        self.assertEqual(self.audio.effects, [])
        self.assertEqual(self.audio.voices, [])
        self.assertFalse(self.player.animator._anims)
        self.assertEqual(self.player.model.to_dict(), before)

    def test_load_preserves_bgm_inherited_from_another_event(self):
        self.player.model.nodes["a"]["event_props"]["bgm"] = "inherited.mp3"
        self.player._goto("a")
        self.player._goto("b")
        self.player._write_save(1)
        self.assertEqual(json.loads((self.project.parent / "saves" / "slot1.json").read_text("utf-8"))["bgm"],
                         "inherited.mp3")
        self.player.model.nodes["end"]["event_props"]["bgm"] = "later.mp3"
        self.player._goto("end")
        self.assertEqual(self.audio.bgm, "later.mp3")
        self.player._do_load_slot(1)
        self.assertEqual(self.audio.bgm, "inherited.mp3")

    def test_legacy_save_without_known_bgm_does_not_keep_later_music(self):
        self.player.model.nodes["b"]["event_props"]["bgm"] = "later.mp3"
        self.player._goto("b")
        self.write_slot({"node": "a", "seg_index": 0})
        self.player._do_load_slot(1)
        self.assertIsNone(self.audio.bgm)

    def test_loading_same_paragraph_invalidates_pending_auto_and_skip_callbacks(self):
        self.player._write_save(1)
        for mode in ("auto", "skip"):
            with self.subTest(mode=mode), patch.object(QTimer, "singleShot") as schedule:
                if mode == "auto":
                    self.player._auto = True
                    self.player._schedule_auto()
                else:
                    self.player._skipping = True
                    self.player._schedule_skip()
                callback = schedule.call_args.args[1]
                self.player._do_load_slot(1)
                # Re-enabling the same mode must not revive an earlier schedule.
                self.player._auto = mode == "auto"
                self.player._skipping = mode == "skip"
                with patch.object(self.player, "_advance") as advance:
                    callback()
                advance.assert_not_called()

    def test_load_rebuilds_prior_images_then_plays_current_motion(self):
        self.image("char", "actor.png", "red")
        self.image("char", "smile.png", "blue")
        segments = self.player.model.nodes["a"]["segments"]
        segments[0]["stage"]["images"] = [
            dict(_stage_image("char", "actor.png", 100, 200, 50, 80),
                 motions=[{"kind": "差分", "replace": "smile.png", "cat": "char"}])]
        segments[1]["stage"]["images"] = [
            dict(_merge_prev_image(segments[0]["stage"]["images"][0]),
                 motions=[{"kind": "变化", "dur": 5000, "to": {"x": 600}}])]
        self.write_slot({"node": "a", "seg_index": 1})
        self.player._do_load_slot(1)
        actor = self.player.animator._identity["char/actor.png"]
        self.assertEqual(len(self.player.animator._items), 1)
        self.assertEqual(actor.state()["x"], 100)
        self.assertTrue(actor.diff_on())
        self.assertTrue(self.player.animator._anims)
        self.player.animator.skip()
        self.assertEqual(actor.state()["x"], 600)
        self.assertTrue(actor.diff_on())

    def test_new_game_clears_choice_requirements(self):
        self.player.model.nodes["choice"]["require"] = [node_tag(self.player.model, "choice")]
        self.player._history = {node_tag(self.player.model, "choice")}
        self.assertTrue(choice_visible(self.player.model, "choice", self.player._history))
        self.player._goto("start")
        self.player._start_game()
        self.assertEqual(self.player._history, set())
        self.assertFalse(choice_visible(self.player.model, "choice", self.player._history))


class PainterThreadTests(QtRuntimeTests):
    def test_dialog_generation_runs_in_background_and_gui_keeps_processing(self):
        editor = SimpleNamespace(shell=SimpleNamespace(settings={}),
                                 assets=AssetManager(self.root / "project.json"), say=lambda *_: None)
        dialog = PainterDialog(None, editor)
        dialog._brief.setPlainText("test background")
        entered = threading.Event()
        release = threading.Event()
        observations = []

        def generate(*_args, **_kwargs):
            observations.append(QThread.currentThread() == self.app.thread())
            entered.set()
            release.wait(0.5)
            return []

        pulses = []
        timer = QTimer()
        timer.setInterval(10)
        timer.timeout.connect(lambda: pulses.append(1) if entered.is_set() and not release.is_set() else None)
        timer.start()
        try:
            with patch.object(client, "generate_images", side_effect=generate):
                dialog._start()
                self.wait_until(entered.is_set)
                self.wait_until(lambda: bool(pulses))
                self.assertEqual(observations, [False])
                self.assertFalse(dialog._b_gen.isEnabled())
                release.set()
                self.wait_until(lambda: dialog._thread is None)
                self.assertTrue(dialog._b_gen.isEnabled())
                self.assertIn("已入库 0 张", dialog._status.text())
        finally:
            release.set()
            timer.stop()
            self.wait_until(lambda: dialog._thread is None)
            dialog.close()
            dialog.deleteLater()

    def test_generation_failure_cleans_up_thread_and_allows_retry(self):
        editor = SimpleNamespace(shell=SimpleNamespace(settings={}),
                                 assets=AssetManager(self.root / "project.json"), say=lambda *_: None)
        dialog = PainterDialog(None, editor)
        dialog._brief.setPlainText("test failure")
        try:
            with patch.object(client, "generate_images", side_effect=RuntimeError("test network failure")):
                dialog._start()
                self.wait_until(lambda: dialog._thread is None)
            self.assertIn("test network failure", dialog._status.text())
            self.assertTrue(dialog._b_gen.isEnabled())
            self.assertIsNone(dialog._worker)
            with patch.object(client, "generate_images", return_value=[]):
                dialog._start()
                self.wait_until(lambda: dialog._thread is None)
            self.assertIn("已入库 0 张", dialog._status.text())
        finally:
            self.wait_until(lambda: dialog._thread is None)
            dialog.close()
            dialog.deleteLater()


class StageStateTests(unittest.TestCase):
    def test_merging_multiple_inherited_paragraphs_preserves_diff(self):
        image = dict(_stage_image("char", "actor.png", 0, 0, 20, 30),
                     motions=[{"kind": "差分", "replace": "smile.png", "cat": "char"}])
        inherited = _merge_prev_image(_merge_prev_image(image))
        self.assertEqual(inherited["diff_replace"], "smile.png")
        self.assertEqual(inherited["asset"], "actor.png")


if __name__ == "__main__":
    unittest.main()
