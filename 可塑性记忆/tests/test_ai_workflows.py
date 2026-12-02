"""Exercise the AI conversations and director queue with fake cloud responses."""

import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QImage

from plastic_memory.ai import client
from plastic_memory.core.graph import GraphModel
from plastic_memory.qt import QApplication, QMessageBox
from plastic_memory.services.assets import AssetManager
from plastic_memory.ui.ai_dialogs import AiStoryDialog, DirectorDialog, PainterDialog


class AiWorkflowsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.workspace = TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.root = Path(self.workspace.name)
        self.project = self.root / "work" / "project.json"
        self.project.parent.mkdir()
        self.settings = {"director_asset_mode": "generate", "ai_roles": {
            "painter": {"provider": "qwen", "key": "fake-painter"}}}
        self.model = GraphModel()
        self.editor = SimpleNamespace(
            project_path=self.project, assets=AssetManager(self.project),
            model=self.model, shell=SimpleNamespace(settings=self.settings),
            say=lambda *args, **kwargs: None, mark_dirty=lambda: None,
            scene=SimpleNamespace(_sync_all=lambda: None))

    def wait(self, done):
        end = time.monotonic() + 5
        while not done() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertTrue(done(), "Background job did not finish")

    def image(self, name, color):
        path = self.root / name
        image = QImage(480, 480, QImage.Format.Format_RGB32)
        image.fill(color)
        self.assertTrue(image.save(str(path)))
        return path

    def test_story_revises_working_draft_and_adopts_only_when_confirmed(self):
        md = client.ai_outline_md_path(self.project)
        md.write_text("# 故事线：原版\n## 结局：雨", "utf-8")
        dialog = AiStoryDialog(None, self.editor)
        first = "# 故事线：原版\n## 结局：晴"
        second = "# 故事线：原版\n## 结局：晴后下雪"
        with patch.object(client, "ai_chat", side_effect=[(first, ""), (second, "")]) as chat:
            dialog._input.setPlainText("改成晴天")
            dialog._b_outline.click()
            self.wait(lambda: not dialog._running)
            dialog._input.setPlainText("再下雪")
            dialog._b_outline.click()
            self.wait(lambda: not dialog._running)
        payload = json.loads(chat.call_args.args[1])
        self.assertEqual(payload["当前故事线"], first)
        self.assertEqual(payload["之前的要求"], ["改成晴天"])
        self.assertTrue(md.read_text("utf-8").endswith("雨"))
        self.assertFalse(dialog._b_nodes.isEnabled())
        dialog.close()

        reopened = AiStoryDialog(None, self.editor)
        self.assertEqual(reopened._draft_view.toPlainText(), second)
        self.assertEqual(reopened._conversation.count(), 3)
        reopened._b_adopt.click()
        self.assertEqual(md.read_text("utf-8"), second)
        self.assertTrue(reopened._b_nodes.isEnabled())
        with patch.object(client, "ai_chat", return_value=(json.dumps({
            "title": "样例", "nodes": [{"id": "E1", "type": "结局", "label": "雪",
                                       "segments": [{"char": "旁白", "text": "下雪。"}]}],
            "edges": []}, ensure_ascii=False), "")):
            reopened._b_nodes.click()
            self.wait(lambda: not reopened._running)
        self.assertIsNotNone(reopened._plan)
        external = "# 故事线：外部修改"
        md.write_text(external, "utf-8")
        reopened._b_insert.click()
        self.assertIsNone(reopened._plan)
        self.assertFalse(self.model.nodes)
        with patch.object(QMessageBox, "question",
                          return_value=QMessageBox.StandardButton.Yes):
            reopened._b_reload.click()
        self.assertEqual(reopened._draft_view.toPlainText(), external)
        reopened.close()

    def test_painter_uses_ordered_local_references_and_can_resume_older_result(self):
        first_ref = self.image("blue.png", 0xff0000ff)
        second_ref = self.image("red.jpg", 0xffff0000)
        painter = PainterDialog(None, self.editor)
        with patch("plastic_memory.ui.ai_dialogs.QFileDialog.getOpenFileNames",
                   return_value=([str(first_ref), str(second_ref)], "")):
            painter._b_refs.click()
        painter._reference_list.setCurrentRow(1)
        painter._b_ref_up.click()
        with patch.object(client, "generate_images", return_value=[second_ref.read_bytes()]) as generate:
            painter._name.setText("风景")
            painter._brief.setPlainText("阴天街道")
            painter._b_gen.click()
            self.wait(lambda: painter._thread is None)
            self.assertEqual([path.suffix for path in generate.call_args.kwargs["references"]],
                             [".jpeg", ".png"])
            self.assertTrue(self.editor.assets.path("bg", "风景.png").read_bytes().startswith(b"\x89PNG"))
        painter.close()

        reopened = PainterDialog(None, self.editor)
        self.assertEqual(reopened._gallery.count(), 1)
        reopened._gallery.setCurrentRow(0)
        reopened._b_use_result.click()
        self.assertEqual(reopened._reference_list.count(), 3)
        with patch.object(client, "generate_images", return_value=[first_ref.read_bytes()]) as generate:
            reopened._brief.setPlainText("换成傍晚")
            reopened._b_gen.click()
            self.wait(lambda: reopened._thread is None)
        self.assertEqual(generate.call_args.kwargs["references"][0].name, "风景.png")
        self.assertIn("阴天街道", generate.call_args.args[1])
        self.assertIn("换成傍晚", generate.call_args.args[1])
        self.assertEqual(len(self.editor.assets.list("bg")), 2)
        self.assertIn("assets/bg/风景.png", reopened._history.load()[0]["turns"][0]["images"])
        reopened.close()

    def test_reference_request_uses_qwen_image_field_and_keeps_plain_text_compatible(self):
        ref = self.image("reference.png", 0xffffffff)
        response = {"data": [{"url": "https://result.invalid/example.png"}]}
        for references in ((), (ref,), (ref, ref)):
            with patch("urllib.request.urlopen", side_effect=[
                    io.BytesIO(json.dumps(response).encode()), io.BytesIO(b"result")]) as send:
                self.assertEqual(client.generate_images(self.settings, "背景", references=references),
                                 [b"result"])
            payload = json.loads(send.call_args_list[0].args[0].data)
            if not references:
                self.assertNotIn("image", payload)
            elif len(references) == 1:
                self.assertTrue(payload["image"].startswith("data:image/png;base64,"))
            else:
                self.assertEqual(len(payload["image"]), 2)

    def test_director_batch_retries_missing_only_and_binds_original_locations(self):
        blob = self.image("test.png", 0xffffffff).read_bytes()
        dialog = DirectorDialog(None, self.editor)
        plan = {"title": "雨夜", "scenes": [
            {"id": "S1", "label": "小巷", "bg": "need:A1", "beats": [
                {"text": "有人留下了一把钥匙。", "shots": [
                    {"asset": "need:A2", "frame": "item_center", "enter": "fade"}]}]},
            {"id": "S2", "label": "结局", "bg": "need:A1", "ending": True,
             "beats": [{"text": "天亮了。"}]},
        ], "needs_assets": [
            {"id": "A1", "kind": "bg", "name": "雨夜", "brief": "狭窄的巷子"},
            {"id": "A2", "kind": "item", "name": "钥匙", "brief": "生锈的钥匙"}]}
        dialog._txt.setPlainText("一位旅人在雨夜小巷发现了一把生锈的钥匙，清晨离开。")
        with patch.object(client, "ai_chat", return_value=(json.dumps(plan), "")) as director:
            dialog._b_gen.click()
            self.wait(lambda: dialog._thread is None)
            self.assertTrue(dialog._b_paint.isEnabled())
            with patch.object(dialog, "_confirm_paint_jobs", side_effect=lambda: dialog._needs_items), \
                    patch.object(client, "generate_images", side_effect=[
                        [blob], RuntimeError("画师繁忙"), [blob]]) as painter, \
                    patch("plastic_memory.ai.workers.matte_image_file"):
                dialog._b_paint.click()
                self.assertFalse(dialog._b_insert.isEnabled())
                self.wait(lambda: dialog._thread is None)
                self.assertEqual(list(dialog._bindings), ["A1"])
                self.assertEqual([job["id"] for job in dialog._needs_items], ["A2"])
                self.assertIn("画师繁忙", dialog._paint_notes["A2"])
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as ask:
                    dialog._b_insert.click()
                self.assertIn("第 1 段第 1 镜", ask.call_args.args[2])
                self.assertFalse(self.model.nodes)
                dialog._b_paint.click()
                self.wait(lambda: dialog._thread is None)
            self.assertEqual(painter.call_count, 3)
        director.assert_called_once()
        self.assertFalse(dialog._pending)
        self.assertEqual([node["event_props"]["bg"] for node in dialog._compiled["nodes"]],
                         ["雨夜.png", "雨夜.png"])
        first = dialog._compiled["nodes"][0]["segments"][0]
        self.assertEqual(first["text"], "有人留下了一把钥匙。")
        self.assertIn(("item", "钥匙.png", "fade"),
                      {(entry["cat"], entry["asset"], entry["appear"])
                       for entry in first["stage"]["images"]})
        self.assertEqual(dialog._plan["scenes"][0]["bg"], "need:A1")
        dialog.close()
