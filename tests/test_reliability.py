"""Regression cases for ambiguous choices, export rollback, and HTTP polling."""

import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import urllib.error

from plastic_memory import paths
from plastic_memory.ai.client import generate_images
from plastic_memory.core.graph import (
    GraphModel, choice_visible, node_tag, node_tag_aliases, validate_game,
)
from plastic_memory.services import project_io, storage


def old_tag(nid):
    return "O" + hashlib.blake2b(nid.encode("utf-8"), digest_size=2).hexdigest()


class ChoiceIdentityTests(unittest.TestCase):
    def setUp(self):
        self.model = GraphModel()
        for nid in ("a", "b", "gated"):
            self.model.add_node("选项", 0, 0, node_id=nid)

    def visible(self, requirement, history):
        self.model.nodes["gated"]["require"] = [requirement]
        return choice_visible(self.model, "gated", set(history))

    def test_real_legacy_history_does_not_unlock_another_same_named_choice(self):
        self.model.nodes["a"]["label"] = self.model.nodes["b"]["label"] = "选项 第一回合"
        history = node_tag_aliases(self.model, "b")
        self.assertFalse(self.visible(node_tag(self.model, "a"), history))
        self.assertTrue(self.visible(node_tag(self.model, "b"), history))
        self.assertFalse(self.visible("第一回合", history))

    def test_unambiguous_old_hash_and_name_work_in_both_directions(self):
        current = node_tag(self.model, "a")
        name = self.model.nodes["a"]["label"].replace("选项", "").strip()
        for requirement in (current, old_tag("a"), name):
            for history in ({current}, {old_tag("a")}, {name}):
                with self.subTest(requirement=requirement, history=history):
                    self.assertTrue(self.visible(requirement, history))
                    self.assertFalse(self.visible(requirement, {node_tag(self.model, "b")}))

    def test_known_hash_collision_has_distinct_current_ids_and_no_ambiguous_fallback(self):
        for nid in ("n106", "n486"):
            self.model.add_node("选项", 0, 0, node_id=nid)
        self.assertEqual(old_tag("n106"), old_tag("n486"))
        first, second = (node_tag(self.model, nid) for nid in ("n106", "n486"))
        self.assertNotEqual(first, second)
        self.assertTrue(self.visible(first, {first}))
        self.assertFalse(self.visible(first, {second}))
        self.assertFalse(self.visible(first, {old_tag("n106")}))
        self.assertFalse(self.visible(old_tag("n106"), {first}))

    def test_renaming_and_roundtrip_preserve_current_choice_identity(self):
        before = node_tag(self.model, "a")
        self.model.nodes["a"]["label"] = "完全不同的名称"
        clone = GraphModel()
        clone.load_dict(self.model.to_dict())
        self.assertEqual(node_tag(clone, "a"), before)

    def test_publish_validation_recognizes_old_conditions_and_reports_ambiguity(self):
        m = self.model
        for nid, kind in (("start", "开幕"), ("event", "事件"), ("end", "结局")):
            m.add_node(kind, 0, 0, node_id=nid)
        for source, target in (("start", "event"), ("event", "a"),
                               ("event", "b"), ("event", "gated"),
                               ("a", "end"), ("b", "end"), ("gated", "end")):
            m.connect(source, target)
        m.nodes["gated"]["require"] = [old_tag("a")]
        _, warnings = validate_game(m)
        self.assertFalse(any("不存在的编号" in warning for warning in warnings))
        m.nodes["a"]["label"] = m.nodes["b"]["label"] = "选项 shared"
        m.nodes["gated"]["require"] = ["shared"]
        _, warnings = validate_game(m)
        self.assertTrue(any("有歧义" in warning for warning in warnings))


class ExportRollbackTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory(prefix="plastic_memory_export_test_")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.project = self.root / "source" / "story" / "project.json"
        self.project.parent.mkdir(parents=True)
        self.project.write_text("{}", "utf-8")
        self.assets = self.project.parent / "assets"
        self.assets.mkdir()
        (self.assets / "asset.txt").write_text("source asset", "utf-8")
        self.dest = self.root / "exports"
        self.final = self.dest / "story_可玩包"
        self.final.mkdir(parents=True)
        self.marker = self.final / "previous.txt"
        self.marker.write_text("previous release", "utf-8")
        self.model = GraphModel()
        recycle = patch.object(project_io, "send_folder_to_recycle", return_value=False)
        self.recycle = recycle.start()
        self.addCleanup(recycle.stop)

    def export(self, **kwargs):
        return project_io.export_playable_package(
            self.project, self.model, self.dest, overwrite=True, **kwargs)

    def test_copy_failure_keeps_old_package_and_removes_only_current_build(self):
        other = self.dest / "another.building"
        other.mkdir()
        with patch.object(project_io.shutil, "copytree", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(OSError, "disk full"):
                self.export()
        self.assertEqual(self.marker.read_text("utf-8"), "previous release")
        self.assertEqual(list(self.dest.glob("*.building")), [other])
        self.recycle.assert_not_called()

    def test_final_rename_failure_restores_old_package(self):
        replace = project_io.os.replace

        def fail_publish(source, target):
            if Path(source).suffix == ".building" and Path(target) == self.final:
                raise PermissionError("package is busy")
            return replace(source, target)

        with patch.object(project_io.os, "replace", side_effect=fail_publish):
            with self.assertRaisesRegex(PermissionError, "package is busy"):
                self.export()
        self.assertTrue(self.marker.exists())
        self.assertFalse(list(self.dest.glob("*.previous")))
        self.assertFalse(list(self.dest.glob("*.building")))

    def test_recycle_failure_keeps_old_package_as_backup_after_success(self):
        updates = []
        out = self.export(progress=lambda percent, text: updates.append((percent, text)))
        self.assertEqual(out, self.final)
        self.assertTrue((out / "game" / "project.json").is_file())
        self.assertEqual((out / "game" / "assets" / "asset.txt").read_text("utf-8"),
                         "source asset")
        backups = list(self.dest.glob("*.previous"))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / "previous.txt").read_text("utf-8"), "previous release")
        self.assertEqual(updates[-1][0], 100)
        self.assertIn(str(backups[0]), updates[-1][1])
        self.assertEqual([p for p, _ in updates], sorted(p for p, _ in updates))

    def test_failed_rollback_preserves_backup_and_reports_its_path(self):
        replace = project_io.os.replace

        def fail_both(source, target):
            if Path(target) == self.final:
                raise PermissionError("target busy")
            return replace(source, target)

        with patch.object(project_io.os, "replace", side_effect=fail_both):
            with self.assertRaises(RuntimeError) as failure:
                self.export()
        backups = list(self.dest.glob("*.previous"))
        self.assertEqual(len(backups), 1)
        self.assertTrue((backups[0] / "previous.txt").is_file())
        self.assertIn(str(backups[0]), str(failure.exception))

    def test_source_inside_existing_package_is_never_overwritten(self):
        # The source directory name determines the export package name.
        nested_final = self.dest / "game_可玩包"
        nested_source = nested_final / "game" / "project.json"
        nested_source.parent.mkdir(parents=True)
        nested_source.write_text("{}", "utf-8")
        with self.assertRaises(ValueError):
            project_io.export_playable_package(nested_source, self.model, self.dest,
                                               overwrite=True)
        self.assertTrue(nested_source.exists())

    def test_export_into_asset_tree_is_rejected(self):
        with self.assertRaises(ValueError):
            project_io.export_playable_package(self.project, self.model,
                                               self.assets / "exports")
        self.assertFalse((self.assets / "exports").exists())

    def test_existing_package_requires_explicit_overwrite(self):
        with self.assertRaises(FileExistsError):
            project_io.export_playable_package(self.project, self.model, self.dest)
        self.assertTrue(self.marker.exists())


class PainterPollingTests(unittest.TestCase):
    def test_each_poll_is_authenticated_and_image_download_has_no_api_key(self):
        settings = {"ai_roles": {"painter": {
            "provider": "custom_image", "base": "https://paint.invalid/v1",
            "model": "test", "key": "fake-test-key"}}}
        calls = []
        polls = 0

        def response(request, timeout=None):
            nonlocal polls
            url = request.full_url if hasattr(request, "full_url") else str(request)
            headers = dict(request.header_items()) if hasattr(request, "header_items") else {}
            authorization = next((v for k, v in headers.items() if k.lower() == "authorization"), None)
            calls.append((url, authorization))
            if url.endswith("/images/generations"):
                payload = {"output": {"task_id": "task-1"}}
            elif "/tasks/" in url:
                if authorization != "Bearer fake-test-key":
                    raise urllib.error.HTTPError(url, 401, "key required", {}, None)
                polls += 1
                payload = {"output": {"task_status": "RUNNING"}} if polls == 1 else {
                    "output": {"task_status": "SUCCEEDED",
                               "results": [{"url": "https://cdn.invalid/image.png"}]}}
            else:
                return io.BytesIO(b"downloaded-image")
            return io.BytesIO(json.dumps(payload).encode())

        with patch("urllib.request.urlopen", side_effect=response), patch("time.sleep"):
            self.assertEqual(generate_images(settings, "test prompt"), [b"downloaded-image"])
        self.assertEqual([authorization for _, authorization in calls],
                         ["Bearer fake-test-key"] * 3 + [None])


class SettingsPersistenceTests(unittest.TestCase):
    def test_disk_failure_is_reported_and_previous_settings_are_preserved(self):
        with TemporaryDirectory() as directory, paths.use_data_root(directory):
            storage.save_settings({"vol_game": 42})
            original = paths.settings_file().read_bytes()
            with patch.object(storage.os, "replace", side_effect=PermissionError("denied")):
                with self.assertRaises(PermissionError):
                    storage.save_settings({"vol_game": 10})
            self.assertEqual(paths.settings_file().read_bytes(), original)
            self.assertFalse(paths.settings_file().with_suffix(".json.tmp").exists())


if __name__ == "__main__":
    unittest.main()
