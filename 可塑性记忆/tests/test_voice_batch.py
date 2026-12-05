# -*- coding: utf-8 -*-
"""批量配音：缓存键、文件名、逐句合成，以及「扫描 → 写回段落」这条链。"""

import importlib.machinery
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import unittest

from plastic_memory import paths
from plastic_memory.core.graph import GraphModel
from plastic_memory.qt import QApplication
from plastic_memory.services import tts
from plastic_memory.ui.voice_batch import VoiceBatchDialog


def _fake_edge_tts():
    """假引擎：只在 sys.modules 里放一个会写文件的 edge_tts。"""
    module = ModuleType("edge_tts")

    class Communicate:
        def __init__(self, text, voice, rate=None, pitch=None):
            self.text = text
            self.voice = voice

        async def save(self, path):
            Path(path).write_bytes(b"ID3" + self.text.encode("utf-8"))

    module.Communicate = Communicate
    # find_spec 见到没有 __spec__ 的模块会抛 ValueError，构造一个假的让它认
    module.__spec__ = importlib.machinery.ModuleSpec("edge_tts", loader=None)
    return module


class ClipNameTests(unittest.TestCase):
    def test_same_line_same_name(self):
        a = tts.clip_filename("橘爷", "yunxi", "欢迎来到工坊。")
        b = tts.clip_filename("橘爷", "yunxi", "欢迎来到工坊。")
        self.assertEqual(a, b)
        self.assertTrue(a.startswith("橘爷_"))
        self.assertTrue(a.endswith(".mp3"))

    def test_any_change_makes_new_name(self):
        base = tts.clip_filename("橘爷", "yunxi", "欢迎来到工坊。")
        self.assertNotEqual(base, tts.clip_filename("橘爷", "yunxi", "欢迎来到工坊！"))
        self.assertNotEqual(base, tts.clip_filename("橘爷", "xiaoxiao", "欢迎来到工坊。"))
        self.assertNotEqual(
            base, tts.clip_filename("橘爷", "yunxi", "欢迎来到工坊。", rate=10))
        self.assertNotEqual(
            base, tts.clip_filename("橘爷", "yunxi", "欢迎来到工坊。", pitch=-5))

    def test_brackets_ignored_by_hash(self):
        """括号里的动作描写不进朗读，也不该让缓存失配。"""
        a = tts.clip_filename("橘爷", "yunxi", "（清了清嗓子）欢迎来到工坊。")
        b = tts.clip_filename("橘爷", "yunxi", "欢迎来到工坊。")
        self.assertEqual(a, b)

    def test_unsafe_chars_dropped(self):
        name = tts.clip_filename("橘/爷：A", "yunxi", "你好。")
        self.assertNotIn("/", name)
        self.assertNotIn("：", name)
        self.assertTrue(name.startswith("橘爷A_"))

    def test_empty_char_is_narrator(self):
        self.assertTrue(tts.clip_filename("", "xiaoxiao", "你好。").startswith("旁白_"))


class BatchWorkerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "voice"
        self._old = sys.modules.get("edge_tts")
        sys.modules["edge_tts"] = _fake_edge_tts()
        self.addCleanup(self._restore)

    def _restore(self):
        if self._old is None:
            sys.modules.pop("edge_tts", None)
        else:
            sys.modules["edge_tts"] = self._old

    def _run(self, jobs):
        worker = tts.BatchWorker(jobs, self.out)
        items, progress, done = [], [], []
        worker.item.connect(lambda *a: items.append(a))
        worker.progressed.connect(lambda *a: progress.append(a))
        worker.done.connect(lambda *a: done.append(a))
        worker.run()                       # 直接跑，不开线程
        return worker, items, progress, done

    def test_synthesizes_each_line(self):
        jobs = [
            {"index": 0, "name": "橘爷_aaa.mp3", "text": "第一句。",
             "voice_id": "yunxi"},
            {"index": 1, "name": "小樱_bbb.mp3", "text": "第二句。",
             "voice_id": "xiaoxiao", "rate": 10, "pitch": -2},
        ]
        _, items, progress, done = self._run(jobs)
        self.assertEqual([i[1] for i in items], ["橘爷_aaa.mp3", "小樱_bbb.mp3"])
        self.assertEqual(progress[-1], (2, 2))
        self.assertEqual(done[-1], (2, 0, 0))
        self.assertTrue((self.out / "橘爷_aaa.mp3").exists())
        self.assertEqual(len(list(self.out.iterdir())), 2)

    def test_existing_file_is_reused(self):
        self.out.mkdir(parents=True, exist_ok=True)
        (self.out / "橘爷_aaa.mp3").write_bytes(b"old")
        jobs = [{"index": 0, "name": "橘爷_aaa.mp3", "text": "第一句。",
                 "voice_id": "yunxi"}]
        _, _, _, done = self._run(jobs)
        self.assertEqual(done[-1], (0, 1, 0))
        self.assertEqual((self.out / "橘爷_aaa.mp3").read_bytes(), b"old")

    def test_one_bad_line_does_not_stop_batch(self):
        jobs = [
            {"index": 0, "name": "空_0.mp3", "text": "（只是动作）", "voice_id": "yunxi"},
            {"index": 1, "name": "好_1.mp3", "text": "这句能读。", "voice_id": "yunxi"},
        ]
        _, items, _, done = self._run(jobs)
        self.assertTrue(items[0][2])          # 第一句报错
        self.assertEqual(items[1][1], "好_1.mp3")
        self.assertEqual(done[-1], (1, 0, 1))

    def test_stop_before_start_does_nothing(self):
        jobs = [{"index": 0, "name": "橘爷_aaa.mp3", "text": "第一句。",
                 "voice_id": "yunxi"}]
        worker = tts.BatchWorker(jobs, self.out)
        worker.stop()
        items = []
        worker.item.connect(lambda *a: items.append(a))
        worker.run()
        self.assertEqual(items, [])
        self.assertFalse((self.out / "橘爷_aaa.mp3").exists())


class VoiceBatchScanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = paths.use_data_root(Path(self.tmp.name))
        self.root = self.data.__enter__()
        self.addCleanup(self.data.__exit__, None, None, None)

    def make_editor(self):
        model = GraphModel()
        model.add_character("橘爷")
        model.characters[0].update({"voice_id": "yunxi", "voice_rate": 8,
                                    "voice_pitch": -4})
        model.add_character("小樱")          # 还没选音色

        n1 = model.add_node("事件", 0, 0)
        model.nodes[n1]["segments"] = [
            {"char": "橘爷", "text": "欢迎来到工坊。"},
            {"char": "橘爷", "text": "（拍了拍工牌）这是你的。"},
            {"char": "小樱", "text": "谢谢橘爷。"},
            {"char": "旁白", "text": "夜里的灯还亮着。"},
            {"char": "橘爷", "text": ""},          # 空段，不算
            {"char": "橘爷", "text": "老台词。", "voice": "manual.mp3"},
        ]
        n2 = model.add_node("结局", 0, 200)
        model.nodes[n2]["segments"] = [
            {"char": "橘爷", "text": "欢迎来到工坊。"},   # 同一句，复用同一文件
        ]
        project = Path(str(self.root)) / "story" / "project.json"
        project.parent.mkdir(parents=True, exist_ok=True)
        touched = []
        return SimpleNamespace(
            model=model, project_path=project, assets=None,
            mark_dirty=lambda: touched.append(1), touched=touched,
            shell=SimpleNamespace(settings={}),
            say=lambda *_a, **_k: None)

    def test_scan_counts_and_skips(self):
        dlg = VoiceBatchDialog(None, self.make_editor())
        self.addCleanup(dlg.deleteLater)
        jobs, stats = dlg._collect()
        self.assertEqual(stats["total"], 6)          # 空段不算
        self.assertEqual(stats["have_voice"], 1)
        self.assertEqual(stats["no_voice"], 1)       # 小樱没音色
        self.assertEqual(len(jobs), 3)               # 橘爷 2 句 + 重复的 1 句
        names = [j["name"] for j in jobs]
        self.assertEqual(len(set(names)), 2)         # 重复的那句并到一个文件
        self.assertEqual(sum(1 for j in jobs if j["text"] == "欢迎来到工坊。"), 2)

    def test_narrator_voice_is_opt_in(self):
        editor = self.make_editor()
        dlg = VoiceBatchDialog(None, editor)
        self.addCleanup(dlg.deleteLater)
        idx = dlg._narrator.findData("xiaoxiao")
        dlg._narrator.setCurrentIndex(idx)
        jobs, stats = dlg._collect()
        self.assertTrue(any(j["text"] == "夜里的灯还亮着。" for j in jobs))
        self.assertEqual(stats["narrator"], 1)

    def test_skip_ready_off_includes_manual_line(self):
        editor = self.make_editor()
        dlg = VoiceBatchDialog(None, editor)
        self.addCleanup(dlg.deleteLater)
        dlg._skip_ready.setChecked(False)
        jobs, stats = dlg._collect()
        self.assertTrue(any(j["text"] == "老台词。" for j in jobs))

    def test_writes_voice_back_to_segments(self):
        editor = self.make_editor()
        dlg = VoiceBatchDialog(None, editor)
        self.addCleanup(dlg.deleteLater)
        jobs, _ = dlg._collect()
        dlg._on_item(0, jobs[0]["name"], "")
        node_id, seg_i = dlg._slots[0]
        self.assertEqual(editor.model.nodes[node_id]["segments"][seg_i]["voice"],
                         jobs[0]["name"])
        self.assertEqual(len(editor.touched), 1)

    def test_failed_line_reports_first_error(self):
        editor = self.make_editor()
        dlg = VoiceBatchDialog(None, editor)
        self.addCleanup(dlg.deleteLater)
        dlg._collect()
        dlg._on_item(0, "", "网络断了")
        dlg._on_item(1, "", "又断了")
        self.assertEqual(dlg._failures, 2)
        self.assertEqual(dlg._first_error, "网络断了")


if __name__ == "__main__":
    unittest.main()
