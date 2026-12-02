"""认人：同一个人的不同写法要并到同一张卡，图也要跟着认出来。

重修剧情时最容易出的事：剧情里写惯了简称「旧AI」，工程里那张画好立绘的卡
叫「大肥鱼（旧AI）」。以前按名字精确匹配，于是同一个人被复制成两张卡，
旧卡连同一整组差分变成孤儿，右边栏也看不出多出来的是谁。
"""

import unittest
from types import SimpleNamespace

from plastic_memory.ai.cards import (
    card_aliases,
    card_from_entry,
    card_summary,
    card_to_entry,
    dedupe_characters,
    match_character_name,
    merge_cast_into_model,
    name_variants,
    parse_cast_md,
)
from plastic_memory.core.graph import GraphModel
from plastic_memory.qt import QApplication

_app = QApplication.instance() or QApplication([])

OLD_MD = """# 故事线

## 人物
- 大肥鱼（旧AI）｜身份：困在旧服务器的实例
  - 外观：蓝发双马尾，白女仆头饰，蓝瞳
  - 表情：乖巧 / 茫然 / 倔强
"""

REVISED_MD = """# 故事线（重修）

## 人物
- 旧AI｜身份：困在旧服务器的旧实例
  - 外观：蓝发双马尾，白女仆头饰，蓝瞳，袖口磨损
"""


def _model_with(md):
    model = GraphModel()
    merge_cast_into_model(model, parse_cast_md(md))
    return model


class NameMatchTests(unittest.TestCase):
    def test_bracket_alias_is_same_person(self):
        chars = [{"name": "大肥鱼（旧AI）"}, {"name": "大肥鱼（新AI）"}]
        self.assertEqual(match_character_name("旧AI", chars), "大肥鱼（旧AI）")
        self.assertEqual(match_character_name("新AI", chars), "大肥鱼（新AI）")

    def test_exact_name_wins(self):
        chars = [{"name": "大肥鱼（旧AI）"}, {"name": "大肥鱼", "aliases": ["旧AI"]}]
        self.assertEqual(match_character_name("大肥鱼", chars), "大肥鱼")

    def test_substring_is_not_a_match(self):
        chars = [{"name": "大大肥鱼"}]
        self.assertEqual(match_character_name("大肥鱼", chars), "")

    def test_ambiguous_alias_refuses_to_guess(self):
        chars = [{"name": "大肥鱼（旧AI）"}, {"name": "大肥鱼（新AI）"}]
        self.assertEqual(match_character_name("大肥鱼", chars), "")

    def test_stranger_matches_nothing(self):
        self.assertEqual(match_character_name("路人甲", [{"name": "橘爷"}]), "")

    def test_variants_split_brackets(self):
        self.assertEqual(name_variants("大肥鱼（旧AI）"),
                         ["大肥鱼（旧AI）", "旧AI", "大肥鱼"])


class ReviseKeepsSameCardTests(unittest.TestCase):
    def test_revised_script_merges_instead_of_duplicating(self):
        model = _model_with(OLD_MD)
        self.assertEqual([c["name"] for c in model.characters], ["大肥鱼（旧AI）"])
        old_color = model.characters[0]["color"]

        added, updated, merged = merge_cast_into_model(model, parse_cast_md(REVISED_MD))

        self.assertEqual(added, [])                       # 没有多出「旧AI」这张卡
        self.assertEqual([c["name"] for c in model.characters], ["大肥鱼（旧AI）"])
        self.assertEqual(merged, {"旧AI": "大肥鱼（旧AI）"})
        self.assertEqual(updated, ["大肥鱼（旧AI）"])
        entry = model.characters[0]
        self.assertEqual(entry["color"], old_color)       # 颜色、立绘命名都对得上
        self.assertIn("袖口磨损", entry["appearance"])     # 新设定写进去了
        self.assertIn("旧AI", card_aliases(entry))        # 简称记成别名

    def test_existing_expressions_survive_when_script_omits_them(self):
        model = _model_with(OLD_MD)
        merge_cast_into_model(model, parse_cast_md(REVISED_MD))
        self.assertEqual(model.characters[0]["expressions"], ["乖巧", "茫然", "倔强"])

    def test_name_only_line_does_not_wipe_settings(self):
        model = _model_with(OLD_MD)
        cards = parse_cast_md("## 人物\n- 大肥鱼（旧AI）\n")
        merge_cast_into_model(model, cards)
        entry = model.characters[0]
        self.assertIn("蓝发双马尾", entry["appearance"])
        self.assertEqual(entry["role"], "困在旧服务器的实例")

    def test_alias_shows_up_in_summary(self):
        model = _model_with(OLD_MD)
        merge_cast_into_model(model, parse_cast_md(REVISED_MD))
        text = card_summary(card_from_entry(model.characters[0]))
        self.assertIn("别名：旧AI", text)

    def test_leftover_empty_card_does_not_steal_the_content(self):
        """旧版本留下的「旧AI」空卡不能让重修后的设定落错地方。"""
        model = _model_with(OLD_MD)
        model.add_character("旧AI")                    # 上一次重修留下的空卡
        added, updated, merged = merge_cast_into_model(model, parse_cast_md(REVISED_MD))
        names = [c["name"] for c in model.characters]
        self.assertEqual(names, ["大肥鱼（旧AI）"])
        self.assertEqual(added, [])
        self.assertEqual(merged, {"旧AI": "大肥鱼（旧AI）"})
        entry = model.characters[0]
        self.assertIn("袖口磨损", entry["appearance"])
        self.assertIn("蓝发双马尾", entry["appearance"])

    def test_aliases_round_trip_through_card(self):
        entry = {"name": "橘爷", "aliases": ["橘爷猫", "老橘"]}
        card = card_from_entry(entry)
        self.assertEqual(card_aliases(card), ["橘爷猫", "老橘"])
        self.assertEqual(card_to_entry(card, entry)["aliases"], ["橘爷猫", "老橘"])


class DedupeTests(unittest.TestCase):
    def test_empty_duplicate_is_merged_and_dropped(self):
        model = GraphModel()
        model.add_character("大肥鱼（旧AI）")
        model.characters[0]["appearance"] = "蓝发双马尾"
        model.add_character("旧AI")                       # 旧版本留下的空卡
        pairs = dedupe_characters(model)
        self.assertEqual(pairs, [("旧AI", "大肥鱼（旧AI）")])
        self.assertEqual([c["name"] for c in model.characters], ["大肥鱼（旧AI）"])
        self.assertIn("旧AI", card_aliases(model.characters[0]))

    def test_dry_run_changes_nothing(self):
        model = GraphModel()
        model.add_character("大肥鱼（旧AI）")
        model.characters[0]["appearance"] = "蓝发"
        model.add_character("旧AI")
        pairs = dedupe_characters(model, dry_run=True)
        self.assertEqual(pairs, [("旧AI", "大肥鱼（旧AI）")])
        self.assertEqual(len(model.characters), 2)

    def test_card_with_settings_is_never_dropped(self):
        model = GraphModel()
        model.add_character("大肥鱼（旧AI）")
        model.characters[0]["appearance"] = "蓝发"
        model.add_character("旧AI")
        model.characters[1]["role"] = "另一个角色，只是名字像"
        self.assertEqual(dedupe_characters(model), [])
        self.assertEqual(len(model.characters), 2)

    def test_referenced_name_is_kept(self):
        model = GraphModel()
        model.add_character("大肥鱼（旧AI）")
        model.characters[0]["appearance"] = "蓝发"
        model.add_character("旧AI")
        nid = model.add_node("事件", 0, 0)
        model.nodes[nid]["segments"] = [{"char": "旧AI", "text": "我是旧的那个。"}]
        self.assertEqual(dedupe_characters(model), [])
        self.assertEqual(len(model.characters), 2)


class PreviewHelpersTests(unittest.TestCase):
    def test_images_include_alias_groups(self):
        from plastic_memory.ui.char_preview import images_for, suspect_names

        groups = {
            "大肥鱼（旧AI）": {"full": "a.png", "bust": "", "exprs": {"乖巧": "b.png"},
                           "bust_exprs": {}},
            "旧AI": {"full": "", "bust": "", "exprs": {"破防": "c.png"}, "bust_exprs": {}},
            "大肥鱼": {"full": "d.png", "bust": "", "exprs": {}, "bust_exprs": {}},
        }
        found = images_for("大肥鱼（旧AI）", ["旧AI"], groups)
        self.assertEqual([fn for _l, fn, _k in found], ["a.png", "b.png", "c.png"])
        self.assertEqual(found[-1][0], "全身·破防（别名）")

    def test_name_only_mismatch_is_reported_not_merged(self):
        from plastic_memory.ui.char_preview import suspect_names

        groups = {"大肥鱼": {"full": "d.png"}, "橘爷": {"full": "e.png"}}
        suspects = suspect_names("大肥鱼（旧AI）", [], groups)
        self.assertEqual(suspects, ["大肥鱼"])
        self.assertNotIn("橘爷", suspects)

    def test_settings_only_duplicate_is_reported(self):
        # 没有图但写了设定的同名变体，是「同一张卡的另一份」，也要提示出来
        from plastic_memory.ui.char_preview import suspect_names

        groups = {"大肥鱼（旧AI）": {"exprs": {"乖巧": "a.png"}},
                  "大肥鱼": {"full": "", "exprs": {}}}
        cards = {"大肥鱼": {"name": "大肥鱼", "role": "同一台服务器上的 AI 女友"}}
        self.assertEqual(suspect_names("大肥鱼（旧AI）", [], groups, cards), ["大肥鱼"])
        # 既没图也没设定的空壳交给 dedupe，不要在这里刷屏
        self.assertEqual(suspect_names("大肥鱼（旧AI）", [], groups, {}), [])


if __name__ == "__main__":
    unittest.main()
