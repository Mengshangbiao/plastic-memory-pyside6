"""改名：一个名字改了，台词、舞台图片、差分替换、素材文件都得跟着改。

舞台和导演是按文件名找人的（``角色_表情.png``），所以「只改卡片不改文件」
等于把立绘和整组差分一次性变成孤儿——这正是这个功能要防的事。
"""

import tempfile
import unittest
from pathlib import Path

from plastic_memory.ai.cards import (
    card_aliases,
    card_from_entry,
    dedupe_characters,
    match_character_name,
    merge_cast_into_model,
    parse_cast_md,
    renamed_asset,
)
from plastic_memory.constants import NARRATOR
from plastic_memory.core.graph import GraphModel
from plastic_memory.services.assets import AssetManager
from plastic_memory.qt import QApplication

_app = QApplication.instance() or QApplication([])


def _stage(*images):
    return {"images": list(images)}


def _model():
    model = GraphModel()
    model.characters = [
        {"name": "橘爷", "color": "#FF8C7A",
         "appearance": "橘白猫，琥珀色眼", "aliases": []},
        {"name": "大大肥鱼", "color": "#7AC0FF"},
    ]
    model.nodes = {
        "n1": {"label": "第1段", "type": "事件", "segments": [
            {"char": "橘爷", "text": "欢迎光临。", "stage": _stage(
                {"cat": "char", "asset": "橘爷.png", "diff_replace": ""},
                {"cat": "char", "asset": "橘爷_得意.png", "motions": [
                    {"kind": "差分", "replace": "橘爷_半身_得意.png"},
                ]},
                {"cat": "char", "asset": "大大肥鱼_笑.png"},
            )},
            {"char": "大大肥鱼", "text": "嗯。"},
        ]},
        "n0": {"label": "开幕", "type": "开幕", "open_stage": _stage(
            {"cat": "char", "asset": "橘爷.png"},
        )},
    }
    return model


class RenamedAssetTest(unittest.TestCase):
    def test_whole_name_and_expression(self):
        self.assertEqual(renamed_asset("橘爷.png", "橘爷", "小橘"), "小橘.png")
        self.assertEqual(renamed_asset("橘爷_得意.png", "橘爷", "小橘"), "小橘_得意.png")
        self.assertEqual(renamed_asset("橘爷_半身_得意.PNG", "橘爷", "小橘"),
                         "小橘_半身_得意.PNG")

    def test_partial_name_is_not_renamed(self):
        # 「橘爷」不是「橘爷子」的前缀改名对象，但也不是它的图
        self.assertIsNone(renamed_asset("橘爷子.png", "橘爷", "小橘"))
        self.assertIsNone(renamed_asset("橘爷半身.png", "橘爷", "小橘"))

    def test_other_character_untouched(self):
        self.assertIsNone(renamed_asset("大大肥鱼_笑.png", "大肥鱼", "肥鱼"))

    def test_empty_inputs(self):
        self.assertIsNone(renamed_asset("", "橘爷", "小橘"))
        self.assertIsNone(renamed_asset("橘爷.png", "橘爷", "橘爷"))


class RenameCharacterTest(unittest.TestCase):
    def test_everything_follows_the_new_name(self):
        model = _model()
        counts = model.rename_character("橘爷", "小橘")
        self.assertIsNotNone(counts)
        names = [c["name"] for c in model.characters]
        self.assertIn("小橘", names)
        self.assertNotIn("橘爷", names)
        seg = model.nodes["n1"]["segments"][0]
        self.assertEqual(seg["char"], "小橘")
        assets = [i["asset"] for i in seg["stage"]["images"]]
        self.assertEqual(assets, ["小橘.png", "小橘_得意.png", "大大肥鱼_笑.png"])
        self.assertEqual(
            seg["stage"]["images"][1]["motions"][0]["replace"], "小橘_半身_得意.png")
        self.assertEqual(model.nodes["n0"]["open_stage"]["images"][0]["asset"], "小橘.png")
        self.assertEqual(counts["characters"], 1)
        self.assertEqual(counts["segments"], 1)
        self.assertEqual(counts["images"], 3)     # 台词段 2 张 + 开幕 1 张
        self.assertEqual(counts["motions"], 1)

    def test_old_name_becomes_alias(self):
        model = _model()
        model.rename_character("橘爷", "小橘")
        entry = [c for c in model.characters if c["name"] == "小橘"][0]
        self.assertIn("橘爷", card_aliases(entry))
        # 故事线里再写旧名字，仍然认得出是同一个人
        self.assertEqual(match_character_name("橘爷", model.characters), "小橘")

    def test_other_characters_untouched(self):
        model = _model()
        model.rename_character("橘爷", "小橘")
        self.assertEqual(model.nodes["n1"]["segments"][1]["char"], "大大肥鱼")
        self.assertEqual(model.characters[1]["name"], "大大肥鱼")

    def test_conflict_changes_nothing(self):
        model = _model()
        self.assertIsNone(model.rename_character("橘爷", "大大肥鱼"))
        self.assertEqual(model.characters[0]["name"], "橘爷")
        self.assertEqual(model.nodes["n1"]["segments"][0]["char"], "橘爷")

    def test_narrator_and_noop(self):
        model = _model()
        self.assertIsNone(model.rename_character("橘爷", NARRATOR))
        self.assertIsNone(model.rename_character("橘爷", "橘爷"))
        self.assertIsNone(model.rename_character("", "小橘"))

    def test_dedupe_still_works_after_rename(self):
        """改名后再从故事线同步旧名字：不会再复制一张卡。"""
        model = _model()
        model.rename_character("橘爷", "小橘")
        md = "# 故事线\n\n## 人物\n- 橘爷｜身份：店面讲解员\n"
        added, updated, merged = merge_cast_into_model(model, parse_cast_md(md))
        self.assertEqual(added, [])
        self.assertEqual(merged, {"橘爷": "小橘"})
        self.assertEqual([c["name"] for c in model.characters], ["小橘", "大大肥鱼"])
        # 新写的字段留空，不能把原有外观抹掉
        self.assertIn("橘白猫", card_from_entry(model.characters[0])["appearance"])


class RenameFilesTest(unittest.TestCase):
    def _assets(self):
        tmp = tempfile.mkdtemp()
        project = Path(tmp) / "project.json"
        assets = AssetManager(project)
        d = assets.dir("char")
        d.mkdir(parents=True)
        for name in ("橘爷.png", "橘爷_得意.png", "橘爷_半身_得意.png", "大大肥鱼_笑.png"):
            (d / name).write_bytes(b"x")
        return assets, d

    def test_renames_character_files(self):
        assets, d = self._assets()
        moved = assets.rename_character_files("橘爷", "小橘")
        self.assertEqual(len(moved), 3)
        self.assertEqual(sorted(p.name for p in d.iterdir()),
                         ["大大肥鱼_笑.png", "小橘.png", "小橘_半身_得意.png",
                          "小橘_得意.png"])

    def test_existing_target_is_not_overwritten(self):
        assets, d = self._assets()
        (d / "小橘_得意.png").write_bytes(b"already here")
        moved = assets.rename_character_files("橘爷", "小橘")
        self.assertEqual([before for before, _after in moved],
                         ["橘爷.png", "橘爷_半身_得意.png"])
        self.assertEqual((d / "小橘_得意.png").read_bytes(), b"already here")
        self.assertTrue((d / "橘爷_得意.png").exists())

    def test_missing_dir_is_harmless(self):
        assets = AssetManager(Path(tempfile.mkdtemp()) / "project.json")
        self.assertEqual(assets.rename_character_files("橘爷", "小橘"), [])


if __name__ == "__main__":
    unittest.main()
