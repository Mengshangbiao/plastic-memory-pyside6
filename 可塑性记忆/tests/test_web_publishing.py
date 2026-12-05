"""The new export button runs the web build in a worker and recovers after failure."""

import json
from types import SimpleNamespace
from unittest.mock import patch

from plastic_memory.core.graph import GraphModel
from plastic_memory.services.assets import AssetManager
from plastic_memory.services.storage import save_json
from plastic_memory.ui.publishing import GameBuildDialog
from test_runtime_repairs import QtRuntimeTests


class WebPublishingTests(QtRuntimeTests):
    def dialog(self):
        model = GraphModel()
        for nid, kind in (("start", "开幕"), ("scene", "事件"), ("end", "结局")):
            model.add_node(kind, 0, 0, node_id=nid)
        model.nodes["scene"]["segments"] = [{"text": "网页正文"}]
        model.nodes["end"]["segments"] = [{"text": "网页结局"}]
        model.connect("start", "scene")
        model.connect("scene", "end")
        project = self.root / "web-story" / "project.json"

        def save(**kwargs):
            save_json(project, model.to_dict(), backup=False)
            return True

        editor = SimpleNamespace(model=model, assets=AssetManager(project), project_path=project,
                                 save_project=save, mark_dirty=lambda: None)
        dialog = GameBuildDialog(None, editor)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_web_button_exports_without_player_and_restores_controls(self):
        dialog = self.dialog()
        with patch("plastic_memory.ui.publishing.QFileDialog.getExistingDirectory", return_value=str(self.root / "out")), \
                patch.object(dialog, "_show_web_export_complete") as complete:
            dialog._b_web.click()
            self.assertFalse(dialog._b_web.isEnabled())
            self.assertFalse(dialog._ck_blackout.isEnabled())
            self.wait_until(lambda: dialog._export_thread is None)
            complete.assert_called_once()
        out = self.root / "out" / "web-story_网页游戏"
        self.assertTrue((out / "index.html").is_file())
        payload = json.loads((out / "game-data.js").read_text("utf-8").removeprefix("window.PLASTIC_GAME = ").removesuffix(";\n"))
        self.assertEqual(payload["nodes"][1]["segments"][0]["text"], "网页正文")
        self.assertTrue(dialog._b_web.isEnabled())
        self.assertTrue(dialog._ck_blackout.isEnabled())

    def test_failed_web_worker_cleans_up_and_can_retry(self):
        dialog = self.dialog()
        with patch("plastic_memory.ui.publishing.export_web_package", side_effect=OSError("disk full")), \
                patch("plastic_memory.ui.publishing.QMessageBox.critical") as error:
            dialog._begin_export(self.root / "out", False, web=True)
            self.wait_until(lambda: dialog._export_thread is None)
            error.assert_called_once()
        self.assertTrue(dialog._b_web.isEnabled())
        self.assertIn("disk full", dialog._export_error)
        with patch.object(dialog, "_show_web_export_complete") as complete:
            dialog._begin_export(self.root / "out", False, web=True)
            self.wait_until(lambda: dialog._export_thread is None)
            complete.assert_called_once()

    def test_cancel_folder_selection_does_not_start_a_worker(self):
        dialog = self.dialog()
        with patch("plastic_memory.ui.publishing.QFileDialog.getExistingDirectory", return_value=""):
            dialog._b_web.click()
        self.assertIsNone(dialog._export_thread)
