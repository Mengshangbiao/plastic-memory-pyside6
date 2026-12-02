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
from plastic_memory.core.graph import GraphModel, choice_visible, node_tag, node_tag_aliases
from plastic_memory.core.stage import _merge_prev_image, _stage_image
from plastic_memory.qt import QApplication, QColor, QDialog, QPixmap, QThread, QTimer
from plastic_memory.runtime.player import PlayerPage
from plastic_memory.services.assets import AssetManager
from plastic_memory.services import project_io, storage
from plastic_memory.services.storage import DEFAULT_SETTINGS, save_json
from plastic_memory.testing.fixtures import isolated_data
from plastic_memory.ui.ai_dialogs import PainterDialog
from plastic_memory.ui.publishing import GameBuildDialog
from plastic_memory.ui.settings import SettingsDialog
from plastic_memory.ui.story_dialogs import ChoiceCondDialog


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

    def test_same_named_choices_remain_distinct_through_real_selection_and_save_load(self):
        m = self.player.model
        m.nodes["choice"]["label"] = "选项 第一回合"
        m.add_node("选项", 0, 0, node_id="other", label="选项 第一回合")
        m.connect("a", "other")
        m.connect("other", "b")
        m.nodes["choice"]["require"] = [node_tag(m, "choice")]
        self.player._choose("other")
        self.assertEqual(self.player._history, {node_tag(m, "other")})
        self.assertFalse(choice_visible(m, "choice", self.player._history))
        self.player._write_save(1)
        self.player._history.clear()
        self.player._do_load_slot(1)
        self.assertFalse(choice_visible(m, "choice", self.player._history))


class ChoiceConditionDialogTests(QtRuntimeTests):
    def test_unique_legacy_condition_stays_checked_and_saves_as_current_id(self):
        m = GraphModel()
        nid = m.add_node("选项", 0, 0, node_id="a", label="选项 first")
        legacy = next(tag for tag in node_tag_aliases(m, nid)
                      if tag != node_tag(m, nid) and tag != "first")
        target = m.add_node("选项", 0, 0, node_id="target")
        m.nodes[target]["require"] = [legacy]
        dialog = ChoiceCondDialog(None, SimpleNamespace(model=m), m.nodes[target])
        try:
            self.assertEqual(dialog.selected_tags(), [node_tag(m, nid)])
        finally:
            dialog.close()
            dialog.deleteLater()

    def test_ambiguous_legacy_condition_is_preserved_until_explicitly_edited(self):
        m = GraphModel()
        for nid in ("a", "b"):
            m.add_node("选项", 0, 0, node_id=nid, label="选项 shared")
        m.nodes["a"]["require"] = ["shared"]
        dialog = ChoiceCondDialog(None, SimpleNamespace(model=m), m.nodes["a"])
        try:
            self.assertEqual(dialog.selected_tags(), ["shared"])
        finally:
            dialog.close()
            dialog.deleteLater()


class SettingsDialogTests(QtRuntimeTests):
    def test_save_failure_keeps_input_and_shared_settings_then_retry_succeeds(self):
        settings = dict(DEFAULT_SETTINGS)
        storage.save_settings(settings)
        original = deepcopy(settings)
        original_file = storage.paths.settings_file().read_bytes()
        dialog = SettingsDialog(None, settings)
        dialog.show()
        dialog._vol_game.setValue(17)
        dialog._role_ui["writer"]["key"].setText("fake-test-key")
        try:
            with patch.object(storage.os, "replace", side_effect=PermissionError("denied")), \
                    patch("plastic_memory.ui.settings.QMessageBox.warning") as warning:
                dialog._save()
            warning.assert_called_once()
            self.assertTrue(dialog.isVisible())
            self.assertEqual(dialog._role_ui["writer"]["key"].text(), "fake-test-key")
            self.assertEqual(settings, original)
            self.assertEqual(storage.paths.settings_file().read_bytes(), original_file)
            dialog._save()
            self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
            self.assertEqual(settings["vol_game"], 17)
            self.assertEqual(storage.load_settings()["ai_roles"]["writer"]["key"], "fake-test-key")
        finally:
            dialog.close()
            dialog.deleteLater()


class ExportDialogTests(QtRuntimeTests):
    def make_dialog(self):
        m = GraphModel()
        for nid, kind in (("start", "开幕"), ("a", "事件"), ("end", "结局")):
            m.add_node(kind, 0, 0, node_id=nid)
        m.nodes["a"]["segments"] = [{"char": "旁白", "text": "captured text"}]
        m.nodes["end"]["segments"] = [{"char": "旁白", "text": "ending"}]
        m.connect("start", "a")
        m.connect("a", "end")
        project = self.root / "story" / "project.json"
        assets = AssetManager(project)
        assets.dir("bg").mkdir(parents=True)
        assets.path("bg", "asset.txt").write_text("source asset", "utf-8")

        def save_project(**_kwargs):
            save_json(project, m.to_dict(), backup=False)
            return True

        editor = SimpleNamespace(model=m, assets=assets, project_path=project,
                                 save_project=save_project)
        dialog = GameBuildDialog(None, editor)
        dialog.show()
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_export_copies_in_background_keeps_gui_responsive_and_uses_snapshot(self):
        dialog = self.make_dialog()
        entered, release = threading.Event(), threading.Event()
        observations, pulses = [], []
        copy = project_io.shutil.copy2

        def slow_copy(source, destination):
            observations.append(QThread.currentThread() == self.app.thread())
            entered.set()
            release.wait(3)
            return copy(source, destination)

        timer = QTimer()
        timer.setInterval(10)
        timer.timeout.connect(lambda: pulses.append(1) if entered.is_set() and not release.is_set() else None)
        timer.start()
        try:
            with patch.object(project_io.shutil, "copy2", side_effect=slow_copy), \
                    patch("plastic_memory.ui.publishing.QFileDialog.getExistingDirectory",
                          return_value=str(self.root / "out")), \
                    patch.object(dialog, "_show_export_complete") as complete:
                dialog._export()
                self.wait_until(entered.is_set)
                self.wait_until(lambda: bool(pulses))
                self.assertEqual(observations, [False])
                self.assertFalse(dialog._b_export.isEnabled())
                dialog.close()
                dialog.reject()
                self.assertTrue(dialog.isVisible())
                dialog.editor.model.nodes["a"]["segments"][0]["text"] = "later edit"
                release.set()
                self.wait_until(lambda: dialog._export_thread is None)
                complete.assert_called_once()
            self.assertTrue(dialog._b_export.isEnabled())
            package = self.root / "out" / "story_可玩包"
            data = json.loads((package / "game" / "project.json").read_text("utf-8"))
            event = next(n for n in data["nodes"] if n["id"] == "a")
            self.assertEqual(event["segments"][0]["text"], "captured text")
        finally:
            release.set()
            timer.stop()
            self.wait_until(lambda: dialog._export_thread is None)
            dialog.close()

    def test_failed_export_cleans_up_and_allows_successful_retry(self):
        dialog = self.make_dialog()
        try:
            with patch.object(project_io.shutil, "copytree", side_effect=OSError("disk full")), \
                    patch("plastic_memory.ui.publishing.QMessageBox.critical") as error:
                dialog._begin_export(self.root / "out", False)
                self.wait_until(lambda: dialog._export_thread is None)
                error.assert_called_once()
            self.assertTrue(dialog._b_export.isEnabled())
            self.assertIsNone(dialog._export_worker)
            self.assertIn("disk full", dialog._export_error)
            with patch.object(dialog, "_show_export_complete") as complete:
                dialog._begin_export(self.root / "out", False)
                self.wait_until(lambda: dialog._export_thread is None)
                complete.assert_called_once()
            self.assertEqual(dialog._export_error, "")
        finally:
            self.wait_until(lambda: dialog._export_thread is None)
            dialog.close()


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
