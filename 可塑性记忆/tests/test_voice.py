"""配音：预设音色表、文本清洗、角色卡上的声音字段，以及试听前的手感。"""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from plastic_memory import paths
from plastic_memory.ai.cards import (
    blank_card,
    card_from_entry,
    card_to_entry,
    parse_cast_md,
)
from plastic_memory.core.graph import GraphModel
from plastic_memory.qt import QApplication
from plastic_memory.services import tts


class PresetTests(unittest.TestCase):
    def test_ids_are_unique_and_voice_names_are_chinese(self):
        ids = [v["id"] for v in tts.PRESET_VOICES]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 6)
        for v in tts.PRESET_VOICES:
            self.assertTrue(v["voice"].startswith("zh-CN"), v["voice"])
            self.assertTrue(v["label"] and v["desc"])
            self.assertIn(v["gender"], ("男", "女"))

    def test_lookup_and_labels(self):
        self.assertEqual(tts.preset("xiaoxiao")["label"], "晓晓")
        self.assertIsNone(tts.preset("没这个音色"))
        self.assertIn("温柔", tts.voice_label("xiaoxiao"))
        self.assertIn("不配音", tts.describe_hint(""))
        self.assertIn("低沉", tts.describe_hint("yunjian"))

    def test_text_cleaning_drops_actions_and_speakers(self):
        self.assertEqual(tts.clean_text("（叹气）我没事。"), "我没事。")
        self.assertEqual(tts.clean_text("橘爷：你好呀"), "你好呀")
        self.assertEqual(tts.clean_text("  [回头]  两行\n\n空白  "), "两行 空白")
        self.assertEqual(tts.clean_text(""), "")

    def test_knobs_are_clamped_and_formatted(self):
        self.assertEqual(tts.rate_str(999), "+50%")
        self.assertEqual(tts.pitch_str(-999), "-50Hz")
        self.assertEqual(tts.pitch_str("12"), "+12Hz")
        self.assertEqual(tts.rate_str("x"), "+0%")

    def test_preview_path_is_stable_per_setting(self):
        a = tts.preview_path("xiaoxiao", 0, 0)
        b = tts.preview_path("xiaoxiao", 0, 0)
        self.assertEqual(a, b)
        self.assertEqual(a.suffix, ".mp3")
        self.assertNotEqual(a, tts.preview_path("xiaoxiao", 10, 0))


class CardVoiceTests(unittest.TestCase):
    def test_voice_fields_roundtrip(self):
        entry = {"name": "橘爷", "voice_id": "yunxi",
                 "voice_rate": 12, "voice_pitch": -5}
        card = card_from_entry(entry)
        self.assertEqual(card["voice_id"], "yunxi")
        self.assertEqual(card["voice_rate"], 12)
        self.assertEqual(card["voice_pitch"], -5)
        back = card_to_entry(card, entry)
        self.assertEqual(back["voice_id"], "yunxi")
        self.assertEqual(back["voice_rate"], 12)

    def test_clearing_voice_drops_the_keys(self):
        card = blank_card("橘爷")
        card["voice_id"] = ""
        card["voice_rate"] = 0
        back = card_to_entry(card, {"voice_id": "yunxi", "voice_rate": 10})
        self.assertNotIn("voice_id", back)
        self.assertNotIn("voice_rate", back)

    def test_story_sync_does_not_touch_voice(self):
        card = parse_cast_md("## 人物\n- 橘爷：讲解员\n")[0]
        self.assertNotIn("voice_id", card)      # 故事线不管声音
        entry = card_to_entry(card, {"voice_id": "yunxi"})
        self.assertEqual(entry["voice_id"], "yunxi")


class CardVoiceUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = paths.use_data_root(Path(self.tmp.name))
        self.root = self.data.__enter__()
        self.addCleanup(self.data.__exit__, None, None, None)

    def make_editor(self, voice_id=""):
        model = GraphModel()
        model.add_character("橘爷")
        entry = model.characters[0]
        entry["role"] = "工坊首席讲解员"
        if voice_id:
            entry["voice_id"] = voice_id
        project = Path(str(self.root)) / "story" / "project.json"
        project.parent.mkdir(parents=True, exist_ok=True)
        return SimpleNamespace(
            model=model, project_path=project, assets=None,
            mark_dirty=lambda: None,
            shell=SimpleNamespace(settings={}),
            say=lambda *_a, **_k: None)

    def test_page_shows_and_saves_voice(self):
        from plastic_memory.ui.character_cards import CharacterCardDialog
        editor = self.make_editor("yunxi")
        dialog = CharacterCardDialog(None, editor)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog._voice.currentData(), "yunxi")
        self.assertIn("云希", dialog._voice_hint.text())
        dialog._voice.setCurrentIndex(dialog._voice.findData("xiaoxiao"))
        dialog._voice_rate.setValue(15)
        dialog.accept()
        entry = editor.model.characters[0]
        self.assertEqual(entry["voice_id"], "xiaoxiao")
        self.assertEqual(entry["voice_rate"], 15)

    def test_preview_without_voice_tells_user_to_pick_one(self):
        from plastic_memory.ui.character_cards import CharacterCardDialog
        dialog = CharacterCardDialog(None, self.make_editor())
        self.addCleanup(dialog.deleteLater)
        dialog._preview_voice()
        self.assertIn("先给这个人物挑一个音色", dialog._status.text())


class SynthesizeTests(unittest.TestCase):
    """不用联网：塞一个假的 edge_tts 进 sys.modules，看参数有没有传对、文件有没有写出来。"""

    def _fake_engine(self):
        import types
        from importlib.machinery import ModuleSpec
        calls = {}

        class Communicate:
            def __init__(self, text, voice, rate="+0%", pitch="+0Hz"):
                calls["args"] = (text, voice, rate, pitch)

            async def save(self, path):
                calls["path"] = path
                with open(path, "wb") as handle:
                    handle.write(b"ID3-fake-mp3")

        fake = types.ModuleType("edge_tts")
        fake.Communicate = Communicate
        fake.__spec__ = ModuleSpec("edge_tts", loader=None)
        old = sys.modules.get("edge_tts")
        sys.modules["edge_tts"] = fake

        def restore():
            if old is None:
                sys.modules.pop("edge_tts", None)
            else:
                sys.modules["edge_tts"] = old

        self.addCleanup(restore)
        return calls

    def test_synthesize_passes_voice_and_knobs(self):
        calls = self._fake_engine()
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "deep" / "试听.mp3"      # 父目录不存在也要能自己建
            tts.synthesize("橘爷：你好（清了清嗓子）", "yunxi", out, rate=10, pitch=-5)
            self.assertTrue(out.exists())
            self.assertEqual(out.stat().st_size, len(b"ID3-fake-mp3"))
        self.assertEqual(calls["args"], ("你好", "zh-CN-YunxiNeural", "+10%", "-5Hz"))

    def test_synthesize_rejects_empty_line(self):
        self._fake_engine()
        with TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                tts.synthesize("（笑）", "yunxi", Path(tmp) / "a.mp3")


if __name__ == "__main__":
    unittest.main()
