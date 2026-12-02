"""Regression cases from the Seven Second Workshop v0.6 test report."""

from copy import deepcopy
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QInputMethodEvent, QWheelEvent
from PySide6.QtTest import QTest
from plastic_memory.ai import client
from plastic_memory.ai.director import compile_director_plan, insert_director_plan
from plastic_memory.ai.director_topology import parse_story_source
from plastic_memory.ai.workers import DirectorWorker
from plastic_memory.core.graph import GraphModel, advance_target, random_targets, validate_game
from plastic_memory.qt import (QApplication, QColor, QFileDialog, QMainWindow, QMessageBox,
                               QPixmap, QPoint, QPointF, QTimer, Qt)
from plastic_memory.runtime.player import PlayerPage
from plastic_memory.services.storage import DEFAULT_SETTINGS, save_json
from plastic_memory.testing.fixtures import isolated_data
from plastic_memory.ui.ai_dialogs import DirectorDialog, PainterDialog
from plastic_memory.ui.character_cards import CharacterCardDialog
from plastic_memory.ui.editor import EditorPage
from test_runtime_repairs import AudioStub


def branch_plan():
    def scene(sid, **kwargs):
        return dict(id=sid, label=sid, beats=[{"text": sid + " 的正文"}], **kwargs)
    return {"scenes": [
        scene("S", choice={"prompt": "听谁的？", "options": [
            {"text": "阿橘", "goto": "A"}, {"text": "小柴", "goto": "B"}]}),
        scene("A", next="J"), scene("B", next="J"),
        scene("J", random_targets=["E1", "E2", "E3"]),
        scene("E1", ending=True), scene("E2", ending=True), scene("E3", ending=True)]}


class DirectorRoutingTests(unittest.TestCase):
    def test_branches_merge_without_playing_other_branch_and_random_reaches_endings(self):
        compiled = compile_director_plan(branch_plan(), {})
        self.assertFalse(compiled["errors"])
        edges = set(compiled["edges"])
        self.assertTrue({("D2", "D4"), ("D3", "D4"), ("D4", "R4"),
                         ("R4", "END5"), ("R4", "END6"), ("R4", "END7")} <= edges)
        self.assertNotIn(("D2", "D3"), edges)
        model = GraphModel(); GraphModel.ensure_opening(model)
        inserted = insert_director_plan(model, compiled)
        self.assertFalse(inserted["skipped_edges"])
        fresh = GraphModel()
        self.assertEqual(fresh.load_dict(model.to_dict()), [])
        self.assertEqual(fresh.edges, model.edges)
        self.assertEqual(validate_game(fresh), ([], []))
        random_id = inserted["id_map"]["R4"]
        for target in random_targets(fresh, random_id):
            rng = SimpleNamespace(choice=lambda values, target=target: target)
            self.assertEqual(advance_target(fresh, random_id, rng)[0], target)

    def test_legacy_linear_plan_still_compiles(self):
        plan = {"scenes": [{"id": "a", "beats": [{"text": "开场"}]},
                           {"id": "b", "ending": True, "beats": [{"text": "完"}]}]}
        self.assertEqual(compile_director_plan(plan, {})["edges"], [("D1", "END2")])

    def test_bad_target_is_not_silently_deleted_or_linearized(self):
        plan = branch_plan(); plan["scenes"][0]["choice"]["options"][1]["goto"] = "missing"
        compiled = compile_director_plan(plan, {})
        self.assertIn("goto=missing", "\n".join(compiled["errors"]))
        self.assertEqual(compiled["nodes"], [])
        self.assertEqual(len(plan["scenes"][0]["choice"]["options"]), 2)

    def test_branched_plan_requires_explicit_merge_and_malformed_options_report_errors(self):
        plan = branch_plan()
        del plan["scenes"][1]["next"]
        self.assertIn("缺少后续走向", "\n".join(compile_director_plan(plan, {})["errors"]))
        for value in (None, "wrong", 42, {}):
            plan = branch_plan()
            plan["scenes"][0]["choice"]["options"] = value
            errors = compile_director_plan(plan, {}, source_text="## 事件：S\n→ 选项：阿橘")["errors"]
            self.assertIn("choice.options 必须是选项列表", "\n".join(errors))
            self.assertIn("原文第 2 行", "\n".join(errors))

    def test_unreachable_empty_duplicate_endings_and_conflicting_routes_block(self):
        for change, expected in (
            (lambda p: p["scenes"][3].update(random_targets=["E1", "E2"]), "无法到达"),
            (lambda p: p.update(endings=[{"id": "E4", "label": "空", "text": ""}]), "text 为空"),
            (lambda p: p.update(endings=[{"id": "E1", "text": "重复"}]), "编号 E1 重复"),
            (lambda p: p["scenes"][0].update(next="A"), "只能选择一种"),
            (lambda p: p["scenes"][2].update(next="B"), "走不到任何结局"),
        ):
            with self.subTest(expected=expected):
                plan = branch_plan(); change(plan)
                self.assertIn(expected, "\n".join(compile_director_plan(plan, {})["errors"]))

    def test_source_reports_missing_option_line_and_change_is_nonblocking(self):
        source = "## 事件：S\n→ 选项：阿橘｜代价：等\n→ 选项：小柴｜代价：跑\n"
        self.assertEqual(parse_story_source(source)[0]["line"], 1)
        plan = branch_plan(); plan["scenes"][0]["choice"]["options"][1]["text"] = "别的选项"
        compiled = compile_director_plan(plan, {}, source_text=source)
        self.assertIn("原文第 3 行", "\n".join(compiled["errors"]))
        compiled = compile_director_plan(branch_plan(), {}, source_text=source)
        self.assertFalse(compiled["errors"])
        self.assertIn("→ 变化", "\n".join(compiled["warnings"]))

    def test_worker_repairs_only_once_and_keeps_original_source_in_request(self):
        bad = branch_plan(); bad["scenes"][0]["choice"] = None
        source = "## 事件：S\n→ 选项：阿橘｜代价：等\n→ 选项：小柴｜代价：跑\n"
        worker = DirectorWorker({}, source, "system", {})
        successes, failures = [], []
        worker.ok.connect(lambda plan, _: successes.append(plan)); worker.fail.connect(failures.append)
        with patch.object(client, "ai_chat", side_effect=[(json.dumps(bad), ""),
                                                         (json.dumps(branch_plan()), "")]) as chat:
            worker.run()
        self.assertEqual(chat.call_count, 2)
        self.assertIn(source, chat.call_args.args[1])
        self.assertIn("遗漏选项", chat.call_args.args[1])
        self.assertEqual(len(successes), 1); self.assertFalse(failures)
        worker2 = DirectorWorker({}, source, "system", {})
        worker2.fail.connect(failures.append)
        with patch.object(client, "ai_chat", return_value=(json.dumps(bad), "")) as chat:
            worker2.run()
        self.assertEqual(chat.call_count, 2)
        self.assertIn("自动修正后", failures[0])


class ReportUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.data = isolated_data(); self.root = self.data.__enter__()
        self.addCleanup(self.data.__exit__, None, None, None)
        self.shell = QMainWindow()
        self.shell.settings = dict(DEFAULT_SETTINGS)
        self.shell.audio = AudioStub()
        self.shell.to_menu = lambda: None
        self.shell.on_project_renamed = lambda *_: None
        self.editor = EditorPage(self.shell); self.shell.editor = self.editor
        self.shell.setCentralWidget(self.editor); self.shell.resize(1280, 720)
        self.addCleanup(self.shell.deleteLater)
        self.editor.save_project(silent=True)

    def make_player(self):
        compiled = compile_director_plan(branch_plan(), {})
        insert_director_plan(self.editor.model, compiled)
        self.editor.mark_dirty(); self.editor.save_project(silent=True)
        player = PlayerPage(self.shell); player.load(self.editor.project_path)
        self.addCleanup(player.deleteLater)
        return player

    def test_director_insertion_is_saved_once_and_can_undo_redo(self):
        dlg = DirectorDialog(None, self.editor); self.addCleanup(dlg.deleteLater)
        dlg._plan = branch_plan(); dlg._render_plan(); dlg._insert()
        saved = json.loads(self.editor.project_path.read_text("utf-8"))
        self.assertEqual(len(saved["nodes"]), len(self.editor.model.nodes))
        self.assertFalse(self.editor.dirty)
        count = len(saved["nodes"]); dlg._insert()
        self.assertEqual(len(self.editor.model.nodes), count)
        self.editor.undo(); self.assertEqual(len(self.editor.model.nodes), 1)
        self.editor.redo(); self.assertEqual(len(self.editor.model.nodes), count)

    def test_failed_insert_save_retries_without_duplicating_nodes(self):
        dlg = DirectorDialog(None, self.editor); self.addCleanup(dlg.deleteLater)
        dlg._plan = branch_plan(); dlg._render_plan()
        with patch("plastic_memory.ui.editor.save_json", side_effect=PermissionError("disk")), \
                patch.object(QMessageBox, "critical"):
            dlg._insert()
        count = len(self.editor.model.nodes)
        self.assertTrue(self.editor.dirty)
        self.assertEqual(len(json.loads(self.editor.project_path.read_text("utf-8"))["nodes"]), 1)
        dlg._insert()
        self.assertEqual(len(self.editor.model.nodes), count)
        self.assertFalse(self.editor.dirty)
        self.editor.reload_project(); self.assertEqual(len(self.editor.model.nodes), count)

    def test_autosave_never_overwrites_external_changes_and_recovery_keeps_both(self):
        self.editor.model.add_node("事件", 0, 0); self.editor.mark_dirty()
        external = GraphModel(); GraphModel.ensure_opening(external)
        external.add_character("外部新增")
        save_json(self.editor.project_path, external.to_dict())
        disk = self.editor.project_path.read_bytes()
        self.editor._autosave_tick()
        self.assertEqual(self.editor.project_path.read_bytes(), disk)
        self.assertTrue(self.editor._save_conflict); self.assertTrue(self.editor.dirty)
        self.editor._reload_external()
        copies = list(self.editor.project_path.parent.glob("project.unsaved-*.json"))
        self.assertEqual(len(copies), 1)
        self.assertEqual(len(json.loads(copies[0].read_text("utf-8"))["nodes"]), 2)
        self.assertEqual(self.editor.model.characters[0]["name"], "外部新增")

    def test_switch_clears_message_and_initial_fit_reveals_distant_nodes(self):
        self.shell.show(); self.app.processEvents()
        m = GraphModel(); m.add_node("开幕", 9000, -5000)
        m.add_node("事件", 13000, 18000)
        other = self.root / "other" / "project.json"; save_json(other, m.to_dict())
        self.editor.say("旧连线警告", warn=True)
        self.editor.reload_project(other)
        self.app.processEvents(); self.app.processEvents()
        self.assertEqual(self.editor._msg.text(), "")
        visible = self.editor.view.mapToScene(self.editor.view.viewport().rect()).boundingRect()
        for item in self.editor.scene.node_items.values():
            self.assertTrue(visible.contains(item.sceneBoundingRect()))
        before = self.editor.view.transform().m11()
        self.assertLess(before, 0.35)
        wheel = QWheelEvent(QPointF(50, 50), QPointF(50, 50), QPoint(), QPoint(0, 120),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                            Qt.ScrollPhase.NoScrollPhase, False)
        self.editor.view.wheelEvent(wheel)
        self.assertGreater(self.editor.view.transform().m11(), before)

    def test_save_copy_keeps_external_file_and_stops_old_project_toast(self):
        original = self.editor.project_path
        self.editor.model.add_node("事件", 30, 40)
        self.editor.mark_dirty()
        external = GraphModel(); GraphModel.ensure_opening(external)
        save_json(original, external.to_dict())
        external_bytes = original.read_bytes()
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(self.root / "copies")):
            self.assertTrue(self.editor._save_copy())
        self.assertEqual(original.read_bytes(), external_bytes)
        self.assertNotEqual(self.editor.project_path, original)
        self.assertEqual(len(json.loads(self.editor.project_path.read_text("utf-8"))["nodes"]), 2)
        self.editor._toast_toast("旧工程")
        old_animation = self.editor._toast_animation
        self.editor.reload_project(original)
        self.assertEqual(old_animation.state(), old_animation.State.Stopped)
        self.assertIsNone(self.editor._toast_animation)
        self.assertFalse(self.editor._message_timer.isActive())

    def test_ime_preedit_does_not_rebuild_preview_or_change_neighbor_fields(self):
        self.editor.model.add_character("阿橘")
        dlg = CharacterCardDialog(None, self.editor); self.addCleanup(dlg.deleteLater)
        dlg.show(); dlg._exprs.setFocus(); self.app.processEvents()
        before = dlg._preview.text()
        expected = "平静、微笑、惊讶、生气、害羞、失落"
        for char in expected:
            QApplication.sendEvent(dlg._exprs, QInputMethodEvent("pinyin", []))
            ev = QInputMethodEvent(); ev.setCommitString(char)
            QApplication.sendEvent(dlg._exprs, ev)
        self.assertEqual(dlg._preview.text(), before)
        self.assertEqual(dlg._exprs.text(), expected)
        self.assertEqual(dlg._line.text(), "")
        dlg._want.setFocus(); self.app.processEvents(); dlg._commit_all()
        self.assertEqual(self.editor.model.characters[0]["expressions"], expected.split("、"))

    def test_painter_reference_button_can_scroll_fully_into_view(self):
        dlg = PainterDialog(None, self.editor); self.addCleanup(dlg.deleteLater)
        dlg.resize(1000, 620); dlg.show(); self.app.processEvents()
        dlg._cat.setCurrentIndex(dlg._cat.findData("char_full")); dlg._set_mode("image")
        self.app.processEvents(); self.app.processEvents()
        scroll = dlg._form_scroll
        scroll.ensureWidgetVisible(dlg._b_refs); self.app.processEvents()
        top = dlg._b_refs.mapTo(scroll.viewport(), QPoint(0, 0))
        self.assertLessEqual(dlg.height(), 620)
        self.assertGreaterEqual(top.y(), 0)
        self.assertLessEqual(top.y() + dlg._b_refs.height(), scroll.viewport().height())
        self.assertTrue(dlg._selection_hint.text())

    def test_single_generated_image_is_selected_and_manual_description_is_preserved(self):
        self.editor.model.add_character("阿橘")
        dlg = PainterDialog(None, self.editor); self.addCleanup(dlg.deleteLater)
        dlg._supports_refs = True
        dlg._cat.setCurrentIndex(dlg._cat.findData("char_full"))
        path = self.editor.project_path.parent / "assets" / "char" / "阿橘.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        pixmap = QPixmap(16, 16); pixmap.fill(QColor("#EEEEEE")); pixmap.save(str(path))
        dlg._submission = {"name": "阿橘", "cat": "char", "request": "原描述", "kind": "char_full"}
        dlg._on_done([path], [])
        self.assertEqual(dlg._gallery.currentRow(), 0)
        self.assertTrue(dlg._b_confirm.isEnabled())
        dlg._brief.setPlainText("用户亲自写的长描述，保留服装和姿态。")
        dlg._apply_card()
        self.assertEqual(dlg._brief.toPlainText(), "用户亲自写的长描述，保留服装和姿态。")

    def test_empty_event_advances_and_returning_to_title_cancels_typing_and_auto(self):
        player = self.make_player()
        events = [n for n, data in player.model.nodes.items() if data["type"] == "事件"]
        first = events[0]
        player.model.nodes[first]["segments"] = []
        player._goto(first)
        self.assertEqual(player._phase, "choices")
        other = events[1]
        player._goto(other)
        player._auto = True
        self.assertTrue(player._typer._timer.isActive())
        player._goto(player._start_nid)
        self.assertFalse(player._auto)
        self.assertFalse(player._typer._timer.isActive())

    def test_all_three_endings_stop_auto_and_skip_and_roundtrip_save(self):
        player = self.make_player()
        ends = [nid for nid, n in player.model.nodes.items() if n["type"] == "结局"]
        for nid in ends:
            with self.subTest(nid=nid):
                player._goto(nid); player._auto = True; player._skipping = True
                player._typer.finish()
                self.assertEqual(player._phase, "ending")
                self.assertFalse(player._auto); self.assertFalse(player._skipping)
                self.assertTrue(player._ending_btn.isVisible())
                player._click(); player._advance()
                self.assertEqual(player._node, nid)
                player._write_save(1); player._goto(player._start_nid); player._do_load_slot(1)
                self.assertEqual(player._phase, "ending"); self.assertEqual(player._node, nid)
                with patch.object(player, "_fade_then", side_effect=lambda fn: fn()):
                    player._return_to_title()
                self.assertEqual(player._phase, "opening")
                self.assertFalse(player._ending_btn.isVisible())

    def test_real_mouse_quit_dialog_accepts_no_and_does_not_advance_story(self):
        player = self.make_player(); player.resize(1280, 720); player.show(); self.app.processEvents()
        player._start_game(); player._typer.finish()
        start = (player._node, player._seg_i, player._phase)
        player._quit.show(); player._quit.setOpacity(1)
        responses = []
        def answer():
            for widget in QApplication.topLevelWidgets():
                if isinstance(widget, QMessageBox) and widget.isVisible():
                    responses.append(player.scene.mouseGrabberItem() is None)
                    QTest.mouseClick(widget.button(QMessageBox.StandardButton.No), Qt.MouseButton.LeftButton)
                    return
        timer = QTimer(); timer.timeout.connect(answer); timer.start(30)
        QTimer.singleShot(2000, timer, lambda: [w.reject() for w in QApplication.topLevelWidgets()
                                              if isinstance(w, QMessageBox)])
        point = player.view.mapFromScene(player._quit.sceneBoundingRect().center())
        QTest.mouseClick(player.view.viewport(), Qt.MouseButton.LeftButton, pos=point)
        QTest.qWait(150); timer.stop()
        self.assertEqual(responses, [True])
        self.assertEqual((player._node, player._seg_i, player._phase), start)
        player._quit.show(); player._quit.setOpacity(1)
        def answer_yes():
            for widget in QApplication.topLevelWidgets():
                if isinstance(widget, QMessageBox) and widget.isVisible():
                    responses.append(player.scene.mouseGrabberItem() is None)
                    QTest.mouseClick(widget.button(QMessageBox.StandardButton.Yes), Qt.MouseButton.LeftButton)
                    return
        timer.timeout.disconnect(answer)
        timer.timeout.connect(answer_yes); timer.start(30)
        with patch.object(self.shell, "to_menu") as to_menu:
            QTest.mouseClick(player.view.viewport(), Qt.MouseButton.LeftButton, pos=point)
            QTest.qWait(150); timer.stop()
            to_menu.assert_called_once()
        self.assertEqual(responses, [True, True])
        self.assertEqual(player._phase, "idle")


if __name__ == "__main__":
    unittest.main()
