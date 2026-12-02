"""角色卡：解析、持久化，以及「剧情 → 画师」这一棒的交接口。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace

from plastic_memory import paths
from plastic_memory.ai.cards import (
    card_brief,
    card_from_entry,
    card_summary,
    card_to_entry,
    merge_cast_into_model,
    parse_cast_md,
)
from plastic_memory.core.graph import GraphModel
from plastic_memory.qt import QApplication


SAMPLE_MD = """# 故事线：测试

## 核心
- 他想要：拿回工牌
- 挡住他的是：门禁
- 失败会失去：这份工作

## 人物
- 橘爷｜身份：工坊首席讲解员
  - 外观：橘白花猫，琥珀色眼，左耳缺口，蓝灰工牌，白手套
  - 想要：保住讲解员的位置；怕：被换掉；底线：不骗学徒
  - 表情：得意 / 炸毛 / 心虚 / 困

- 柴旺：热血憨直的赤柴

## 事件：大门
1. （旁白）门关了。
→ 变化：两人被锁在外面
→ 选项：爬窗｜代价：摔伤｜得到：进去
"""


class CardParsingTests(unittest.TestCase):
    def test_parse_story_md_extracts_appearance_and_motive(self):
        cards = parse_cast_md(SAMPLE_MD)
        self.assertEqual([c["name"] for c in cards], ["橘爷", "柴旺"])
        cat = cards[0]
        self.assertEqual(cat["role"], "工坊首席讲解员")
        self.assertIn("左耳缺口", cat["appearance"])
        self.assertEqual(cat["want"], "保住讲解员的位置")
        self.assertEqual(cat["fear"], "被换掉")
        self.assertEqual(cat["bottom_line"], "不骗学徒")
        self.assertEqual(cat["expressions"], ["得意", "炸毛", "心虚", "困"])

    def test_parse_old_single_line_format_still_works(self):
        md = "# 故事线：旧\n\n## 人物\n- 橘爷：傲娇毒舌的橘白花猫。\n"
        cards = parse_cast_md(md)
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["role"], "傲娇毒舌的橘白花猫。")
        self.assertEqual(cards[0]["appearance"], "")

    def test_roundtrip_keeps_color_and_unknown_keys(self):
        entry = {"name": "橘爷", "color": "#FFB86B", "appearance": "橘白花猫",
                 "legacy_flag": 7}
        card = card_from_entry(entry)
        back = card_to_entry(card, entry)
        self.assertEqual(back["color"], "#FFB86B")
        self.assertEqual(back["legacy_flag"], 7)
        self.assertEqual(back["appearance"], "橘白花猫")

    def test_brief_and_summary_carry_the_painter_contract(self):
        card = card_from_entry({"name": "橘爷", "appearance": "橘白花猫，蓝灰工牌",
                                "role": "讲解员", "expressions": ["炸毛"]})
        brief = card_brief(card, "炸毛")
        self.assertIn("橘白花猫", brief)
        self.assertIn("炸毛", brief)
        self.assertIn("讲解员", brief)
        self.assertIn("外观", card_summary(card))


class ModelMergeTests(unittest.TestCase):
    def test_merge_adds_new_and_updates_existing_without_losing_color(self):
        model = GraphModel()
        model.add_character("橘爷")
        color = model.characters[0]["color"]
        added, updated, _merged = merge_cast_into_model(model, parse_cast_md(SAMPLE_MD))
        self.assertEqual(added, ["柴旺"])
        self.assertEqual(updated, ["橘爷"])
        by_name = {c["name"]: c for c in model.characters}
        self.assertEqual(by_name["橘爷"]["color"], color)
        self.assertIn("左耳缺口", by_name["橘爷"]["appearance"])

    def test_card_fields_survive_project_save_and_load(self):
        model = GraphModel()
        model.add_character("橘爷")
        model.characters[0].update({"appearance": "橘白花猫", "want": "保住位置",
                                    "expressions": ["得意", "困"]})
        payload = json.loads(json.dumps(model.to_dict(), ensure_ascii=False))
        fresh = GraphModel()
        fresh.load_dict(payload)
        entry = fresh.characters[0]
        self.assertEqual(entry["appearance"], "橘白花猫")
        self.assertEqual(entry["want"], "保住位置")
        self.assertEqual(entry["expressions"], ["得意", "困"])


class CardUiTests(unittest.TestCase):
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
        entry = model.characters[0]
        entry.update({"role": "工坊首席讲解员",
                      "appearance": "橘白花猫，琥珀色眼，蓝灰工牌",
                      "expressions": ["得意", "炸毛"]})
        project = Path(str(self.root)) / "story" / "project.json"
        project.parent.mkdir(parents=True, exist_ok=True)
        touched = []
        return SimpleNamespace(
            model=model, project_path=project, assets=None,
            mark_dirty=lambda: touched.append(1), touched=touched,
            shell=SimpleNamespace(settings={}),
            say=lambda *_a, **_k: None)

    def test_dialog_edits_write_back_into_project_characters(self):
        from plastic_memory.ui.character_cards import CharacterCardDialog
        editor = self.make_editor()
        dialog = CharacterCardDialog(None, editor)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog._current, "橘爷")
        dialog._appearance.setPlainText("橘白花猫，琥珀色眼，左耳缺口")
        dialog._exprs.setText("得意、炸毛、心虚")
        dialog._want.setText("保住讲解员的位置")
        self.assertIn("左耳缺口", dialog._preview.text())
        dialog.accept()
        entry = editor.model.characters[0]
        self.assertEqual(entry["appearance"], "橘白花猫，琥珀色眼，左耳缺口")
        self.assertEqual(entry["expressions"], ["得意", "炸毛", "心虚"])
        self.assertEqual(entry["want"], "保住讲解员的位置")
        self.assertTrue(editor.touched)

    def test_painter_uses_card_appearance_for_character_shots(self):
        from plastic_memory.ui.ai_dialogs import PainterDialog
        editor = self.make_editor()
        dialog = PainterDialog(None, editor)
        self.addCleanup(dialog.deleteLater)
        dialog._cat.setCurrentIndex(dialog._cat.findData("char_full"))
        dialog._reload_cards()
        brief = dialog._brief.toPlainText()
        self.assertIn("橘白花猫", brief)
        self.assertIn("表情", brief)
        self.assertTrue(dialog._name.text().startswith("橘爷"))
        dialog._expr.setEditText("心虚")
        self.assertIn("心虚", dialog._brief.toPlainText())

    def test_painter_ignores_cards_for_backgrounds(self):
        from plastic_memory.ui.ai_dialogs import PainterDialog
        editor = self.make_editor()
        dialog = PainterDialog(None, editor)
        self.addCleanup(dialog.deleteLater)
        dialog._cat.setCurrentIndex(dialog._cat.findData("bg"))
        dialog._reload_cards()
        self.assertEqual(dialog._brief.toPlainText(), "")


if __name__ == "__main__":
    unittest.main()
