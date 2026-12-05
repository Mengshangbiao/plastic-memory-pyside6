"""Browser export contents, legacy choice compatibility and transactional publishing."""

from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from plastic_memory.core.graph import GraphModel, node_tag_aliases
from plastic_memory.services import web_export


class WebExportTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.project = self.root / "中文 # 游戏" / "project.json"
        self.project.parent.mkdir()
        self.project.write_text("{}", "utf-8")
        assets = self.project.parent / "assets" / "char"
        assets.mkdir(parents=True)
        (assets / "人物 #1.png").write_bytes(b"image data")
        (self.project.parent / "settings.json").write_text('{"key":"private"}', "utf-8")
        self.dest = self.root / "exports"
        self.model = GraphModel()
        for nid, kind in (("start", "开幕"), ("scene", "事件"),
                          ("option", "选项"), ("end", "结局")):
            self.model.add_node(kind, 0, 0, node_id=nid)
        for a, b in (("start", "scene"), ("scene", "option"), ("option", "end")):
            self.model.connect(a, b)
        self.model.nodes["scene"]["segments"] = [{"text": "</script><script>alert(1)</script>\u2028", "char": "旁白"}]
        self.model.nodes["end"]["segments"] = [{"text": "结局"}]

    def export(self, **kwargs):
        return web_export.export_web_package(self.project, self.model, self.dest, **kwargs)

    def payload(self, out):
        text = (out / "game-data.js").read_text("utf-8")
        return json.loads(text.removeprefix("window.PLASTIC_GAME = ").removesuffix(";\n"))

    def test_offline_bundle_preserves_story_and_has_no_settings_or_desktop_runtime(self):
        before = deepcopy(self.model.to_dict())
        updates = []
        out = self.export(progress=lambda value, text: updates.append(value))
        payload = self.payload(out)
        for name in ("index.html", "core.js", "player.js", "player.css", "fonts/SmileySans-Oblique.ttf"):
            self.assertTrue((out / name).is_file(), name)
        self.assertEqual(payload["nodes"][1]["segments"], before["nodes"][1]["segments"])
        self.assertEqual(self.model.to_dict(), before)
        self.assertEqual((out / "assets/char/人物 #1.png").read_bytes(), b"image data")
        self.assertEqual(payload["web"]["assets"]["char/人物 #1.png"], "assets/char/人物 #1.png")
        self.assertNotIn("fetch(", (out / "player.js").read_text("utf-8"))
        self.assertFalse((out / "settings.json").exists())
        self.assertFalse(list(out.rglob("*.exe")))
        self.assertEqual(updates, sorted(updates))
        self.assertEqual(updates[-1], 100)

    def test_legacy_conditions_are_compiled_and_unknown_conditions_cannot_unlock(self):
        alias = next(a for a in node_tag_aliases(self.model, "option") if a != "O:option")
        self.model.nodes["option"]["require"] = [alias, "missing"]
        requirements = self.payload(self.export())["web"]["requirements"]
        self.assertEqual(requirements["option"], ["option", None])

    def test_existing_export_requires_overwrite_and_game_identity_survives_edits(self):
        out = self.export()
        original = self.payload(out)["web"]["id"]
        with self.assertRaises(FileExistsError):
            self.export()
        self.model.nodes["scene"]["segments"][0]["text"] = "修订"
        with patch.object(web_export, "send_folder_to_recycle", return_value=False):
            self.export(overwrite=True)
        self.assertEqual(self.payload(out)["web"]["id"], original)
        self.assertEqual(len(list(self.dest.glob("*.previous"))), 1)

    def test_copy_failure_preserves_previous_export(self):
        out = self.export()
        original = (out / "game-data.js").read_bytes()
        with patch.object(web_export.shutil, "copy2", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                self.export(overwrite=True)
        self.assertEqual((out / "game-data.js").read_bytes(), original)
        self.assertFalse(list(self.dest.glob("*.building")))

    def test_publish_failure_rolls_back_the_previous_export(self):
        out = self.export()
        original = (out / "game-data.js").read_bytes()
        replace = web_export.os.replace

        def fail_publish(source, target):
            if Path(source).suffix == ".building" and Path(target) == out:
                raise PermissionError("busy")
            return replace(source, target)

        with patch.object(web_export.os, "replace", side_effect=fail_publish):
            with self.assertRaisesRegex(PermissionError, "busy"):
                self.export(overwrite=True)
        self.assertEqual((out / "game-data.js").read_bytes(), original)
        self.assertFalse(list(self.dest.glob("*.previous")))

    def test_export_into_assets_or_over_its_source_is_rejected(self):
        with self.assertRaises(ValueError):
            web_export.export_web_package(self.project, self.model, self.project.parent / "assets" / "output")
        out = web_export.web_package_path(self.project, self.dest)
        source = out / self.project.parent.name / "project.json"
        with self.assertRaises(ValueError):
            web_export.export_web_package(source, self.model, self.dest, overwrite=True)
        self.assertTrue(self.project.exists())

    def test_invalid_story_does_not_create_a_partial_package(self):
        self.model.edges.clear()
        with self.assertRaisesRegex(ValueError, "工程还不能游玩"):
            self.export()
        self.assertFalse(self.dest.exists())


if __name__ == "__main__":
    unittest.main()
