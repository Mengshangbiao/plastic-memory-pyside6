"""Regression coverage for module boundaries and verification isolation."""

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from plastic_memory import paths


ROOT = Path(__file__).resolve().parents[1]


class ModuleBoundaryTests(unittest.TestCase):
    def run_python(self, code, cwd):
        env = dict(os.environ, PYTHONIOENCODING="utf-8", QT_QPA_PLATFORM="offscreen")
        result = subprocess.run(
            [sys.executable, "-X", "utf8", "-c",
             "import sys; sys.path.insert(0, " + repr(str(ROOT)) + ");\n" + code],
            cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", timeout=30)
        crash_log = Path(cwd) / "crash.log"
        diagnostic = crash_log.read_text("utf-8") if result.returncode and crash_log.exists() else ""
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr + diagnostic)
        return result

    def test_core_and_entrypoint_import_without_qt_or_disk_writes(self):
        with TemporaryDirectory() as directory:
            self.run_python("""
import importlib.abc
from pathlib import Path
class BlockQt(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'PySide6' or fullname.startswith('PySide6.'):
            raise AssertionError('Pure imports must not load Qt')
sys.meta_path.insert(0, BlockQt())
from plastic_memory.core.graph import GraphModel
from plastic_memory.core.stage import blank_stage
from plastic_memory.entrypoint import main
assert GraphModel().nodes == {}
assert blank_stage() == {'images': []}
assert not list(Path.cwd().iterdir())
assert 'plastic_memory.app' not in sys.modules
""", directory)

    def test_all_modules_import_without_starting_application(self):
        with TemporaryDirectory() as directory:
            self.run_python("""
import builtins
import importlib
import pkgutil
import plastic_memory
attempts = []
original_open = builtins.open
def guard(file, mode='r', *args, **kwargs):
    if any(flag in mode for flag in ('a', 'w', 'x', '+')):
        attempts.append(str(file))
        raise AssertionError('Import attempted a file write')
    return original_open(file, mode, *args, **kwargs)
builtins.open = guard
for module in pkgutil.walk_packages(plastic_memory.__path__, 'plastic_memory.'):
    importlib.import_module(module.name)
from plastic_memory import diagnostics
from plastic_memory.qt import QApplication
assert attempts == [], attempts
assert diagnostics._CRASH_STREAM is None
assert QApplication.instance() is None
""", directory)

    def test_legacy_and_package_launchers_from_another_working_directory(self):
        cases = [
            ("legacy", []),
            ("package", []),
            ("legacy", ["--play", "DIRECTORY"]),
            ("package", ["PROJECT_JSON"]),
        ]
        for launcher, arguments in cases:
            with self.subTest(launcher=launcher, arguments=arguments), TemporaryDirectory() as directory:
                self.run_python("""
import json
from pathlib import Path
import runpy
from unittest.mock import patch
from plastic_memory import paths
from plastic_memory.core.graph import GraphModel
from plastic_memory.qt import QApplication, QTimer

root = Path.cwd()
project = root / 'game' / 'project.json'
project.parent.mkdir()
model = GraphModel()
model.add_node('开幕', 0, 0, node_id='start')
event = model.add_node('事件', 0, 0)
ending = model.add_node('结局', 0, 0)
model.nodes[event]['segments'] = [{'text': 'test', 'char': '旁白'}]
model.nodes[ending]['segments'] = [{'text': 'end', 'char': '旁白'}]
model.connect('start', event)
model.connect(event, ending)
project.write_text(json.dumps(model.to_dict(), ensure_ascii=False), 'utf-8')
arguments = [str(project.parent) if a == 'DIRECTORY' else str(project) if a == 'PROJECT_JSON' else a
             for a in ARGUMENTS]
sys.argv = ['可塑性记忆.py'] + arguments
opened = []
def short_event_loop(*_args):
    app = QApplication.instance()
    opened.extend(app.topLevelWidgets())
    QTimer.singleShot(30, app.quit)
    return original_exec()
original_exec = QApplication.exec
with paths.use_data_root(root), patch.object(QApplication, 'exec', short_event_loop):
    try:
        if LAUNCHER == 'legacy':
            runpy.run_path(str(Path(PACKAGE_ROOT) / '可塑性记忆.py'), run_name='__main__')
        else:
            runpy.run_module('plastic_memory', run_name='__main__')
    except SystemExit as exc:
        assert exc.code == 0, exc.code
if arguments:
    hosts = [w for w in opened if getattr(w, 'player_only', False)]
    assert hosts and hosts[0].player.model is not None
else:
    assert any(hasattr(w, 'editor') for w in opened)
""".replace("ARGUMENTS", repr(arguments)).replace("LAUNCHER", repr(launcher)).replace("PACKAGE_ROOT", repr(str(ROOT))), directory)


class PathTests(unittest.TestCase):
    def test_data_override_nests_and_restores_after_failure(self):
        original = paths.data_root()
        resources = paths.resource_root()
        with TemporaryDirectory() as first, TemporaryDirectory() as second:
            with paths.use_data_root(first):
                self.assertEqual(paths.settings_file(), Path(first).resolve() / "settings.json")
                with self.assertRaisesRegex(ValueError, "test failure"):
                    with paths.use_data_root(second):
                        self.assertEqual(paths.data_root(), Path(second).resolve())
                        raise ValueError("test failure")
                self.assertEqual(paths.data_root(), Path(first).resolve())
                self.assertEqual(paths.resource_root(), resources)
            self.assertEqual(paths.data_root(), original)

    def test_resource_root_preserves_launcher_and_frozen_paths(self):
        self.assertEqual(paths.resource_root(), ROOT)
        with TemporaryDirectory() as directory:
            exe = Path(directory) / "game.exe"
            with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(exe)):
                self.assertEqual(paths.resource_root(), Path(directory).resolve())

    def test_check_fixture_preserves_existing_settings_on_failure(self):
        from plastic_memory.services.storage import load_settings, save_settings
        from plastic_memory.testing.fixtures import isolated_data
        import urllib.request

        with TemporaryDirectory() as directory, paths.use_data_root(directory):
            sentinel = '{"ai_api_key": "sentinel-key", "vol_game": 42}'
            settings = paths.settings_file()
            settings.write_text(sentinel, "utf-8")
            with self.assertRaisesRegex(ValueError, "test failure"):
                with isolated_data() as temporary:
                    self.assertNotEqual(temporary, Path(directory).resolve())
                    self.assertNotIn("ai_api_key", load_settings())
                    save_settings({"vol_game": 12})
                    with self.assertRaisesRegex(RuntimeError, "live network"):
                        urllib.request.urlopen("https://example.invalid/")
                    raise ValueError("test failure")
            self.assertEqual(settings.read_text("utf-8"), sentinel)
            self.assertFalse(temporary.exists())


class AiMockTests(unittest.TestCase):
    def test_story_worker_uses_client_definition(self):
        from plastic_memory.ai import client
        from plastic_memory.ai.workers import AiStoryWorker

        result = []
        worker = AiStoryWorker("outline", {}, "test story")
        worker.outlined.connect(result.append)
        with patch.object(client, "ai_chat", return_value=("outline", "reasoning")) as request:
            worker.run()
        self.assertEqual(result, ["outline"])
        request.assert_called_once()

    def test_painter_worker_uses_client_definition(self):
        from plastic_memory.ai import client
        from plastic_memory.ai.workers import PainterWorker

        result = []
        worker = PainterWorker({}, None, "bg", "test", "test scene", "anime", "1664x928", 1, None, False)
        worker.done.connect(lambda files, notes: result.append((files, notes)))
        with patch.object(client, "generate_images", return_value=[]) as request:
            worker.run()
        self.assertEqual(result, [([], [])])
        request.assert_called_once()


if __name__ == "__main__":
    unittest.main()
