"""节拍表：提示词契约、落盘位置、生成 → 展开的完整链路。"""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from plastic_memory.ai import client, workers
from plastic_memory.ai.client import (
    BEATS_EXPAND_SYSTEM,
    BEATS_REVISION_SYSTEM,
    BEATS_SYSTEM,
    OUTLINE_SYSTEM,
    ai_beats_md_path,
    beats_expand_prompt,
    beats_revision_prompt,
)
from plastic_memory.core.graph import GraphModel
from plastic_memory.qt import QApplication
from plastic_memory.services.assets import AssetManager
from plastic_memory.ui.ai_dialogs import AiStoryDialog

BEATS_MD = """# 节拍表：鲨鱼缸

## 核心
- 他想要：在闭馆前把讲解词背熟
- 挡住他的是：阿柴抢了他的场次
- 失败会失去：实习评分
- 为什么必须现在：明天考核
- 他以为…其实…：他以为背得细就行，其实观众要的是有意思

## 人物
- 橘爷｜身份：水族馆实习生｜想要：留下来｜怕：被当成没用的｜这一场里会从躲变成争

## 节拍
1. 【开场】鲨鱼缸前｜橘爷在背讲解词｜被阿柴当场抢走场次
   - 变化：一开始有把握，结束时没了场次
   - 往下走的原因：因为场次被抢，他要么认，要么去争下一次
2. 【岔：认／争】员工通道｜阿柴在数时间｜橘爷被逼着决定
   - 变化：…
   - 往下走的原因：…
""".rstrip("\n")


class BeatsPromptTests(unittest.TestCase):
    def test_beats_prompt_asks_for_causality_not_dialogue(self):
        system = BEATS_SYSTEM
        for marker in ("## 核心", "## 节拍", "变化：", "往下走的原因：", "（岔：A／B）",
                       "他以为…其实…", "6–9 拍"):
            self.assertIn(marker, system)
        self.assertIn("不要写台词", system)
        # 节拍表阶段不该混进节点协议或选项语法
        self.assertNotIn("btn_text", system)
        self.assertNotIn("→ 选项：", system)

    def test_beats_md_path_sits_next_to_outline(self):
        project = Path("D:/somewhere/project.json")
        self.assertEqual(ai_beats_md_path(project), Path("D:/somewhere/节拍表.md"))
        self.assertEqual(ai_beats_md_path(project).parent,
                         client.ai_outline_md_path(project).parent)

    def test_expand_prompt_carries_confirmed_beats(self):
        payload = json.loads(beats_expand_prompt(BEATS_MD, "实习生抢场次"))
        self.assertEqual(payload["节拍表"], BEATS_MD)
        self.assertEqual(payload["原始灵感"], "实习生抢场次")
        self.assertIn("每一拍对应一个「## 事件」", payload["要求"])
        self.assertTrue(BEATS_EXPAND_SYSTEM.startswith(OUTLINE_SYSTEM))
        self.assertIn("已经确认过的节拍表", BEATS_EXPAND_SYSTEM)

    def test_revision_prompt_keeps_existing_beats(self):
        payload = json.loads(beats_revision_prompt(BEATS_MD, "第二拍改成打架"))
        self.assertEqual(payload["当前节拍表"], BEATS_MD)
        self.assertEqual(payload["本轮要求"], "第二拍改成打架")
        self.assertTrue(BEATS_REVISION_SYSTEM.startswith(BEATS_SYSTEM))

    def test_worker_picks_system_per_task(self):
        self.assertIs(workers.ai_system_for_task("beats"), BEATS_SYSTEM)
        self.assertIs(workers.ai_system_for_task("beats_revise"), BEATS_REVISION_SYSTEM)
        self.assertIs(workers.ai_system_for_task("expand"), BEATS_EXPAND_SYSTEM)
        self.assertIs(workers.ai_system_for_task("outline"), OUTLINE_SYSTEM)
        self.assertIs(workers.ai_system_for_task("revise"), client.OUTLINE_REVISION_SYSTEM)


class BeatsWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.workspace = TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.root = Path(self.workspace.name)
        self.project = self.root / "work" / "project.json"
        self.project.parent.mkdir()
        self.settings = {"ai_roles": {"writer": {"provider": "zhihu", "key": "fake"}}}
        self.editor = SimpleNamespace(
            project_path=self.project, assets=AssetManager(self.project),
            model=GraphModel(), shell=SimpleNamespace(settings=self.settings),
            say=lambda *a, **k: None, mark_dirty=lambda: None,
            scene=SimpleNamespace(_sync_all=lambda: None))

    def wait(self, done):
        end = time.monotonic() + 5
        while not done() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertTrue(done(), "Background job did not finish")

    def test_generate_then_expand_keeps_beats_on_disk(self):
        dialog = AiStoryDialog(None, self.editor)
        outline = "# 故事线：鲨鱼缸\n## 事件：抢场次\n1. （橘爷）「我还没说完。」"
        with patch.object(client, "ai_chat",
                          side_effect=[(BEATS_MD, ""), (outline, "")]) as chat:
            dialog._input.setPlainText("水族馆实习生抢讲解场次")
            dialog._b_beats.click()
            self.wait(lambda: not dialog._running)
            self.assertEqual(dialog._beats.toPlainText(), BEATS_MD)
            self.assertTrue(dialog._b_expand.isEnabled())
            beats_used = chat.call_args_list[0].args[1]
            self.assertEqual(beats_used, "水族馆实习生抢讲解场次")
            self.assertIs(chat.call_args_list[0].args[2], BEATS_SYSTEM)

            dialog._b_expand.click()
            self.wait(lambda: not dialog._running)

        expand_payload = json.loads(chat.call_args_list[1].args[1])
        self.assertEqual(expand_payload["节拍表"], BEATS_MD)
        self.assertIs(chat.call_args_list[1].args[2], BEATS_EXPAND_SYSTEM)
        # 节拍表落盘，但故事线要等「采用并保存」
        self.assertEqual(ai_beats_md_path(self.project).read_text("utf-8"), BEATS_MD)
        self.assertFalse(client.ai_outline_md_path(self.project).exists())
        self.assertEqual(dialog._draft, outline)
        self.assertIn("按节拍表展开", dialog._turns[-1]["request"])
        dialog.close()

    def test_editing_beats_before_expanding_uses_edited_text(self):
        dialog = AiStoryDialog(None, self.editor)
        edited = BEATS_MD.replace("他要么认，要么去争下一次", "他当场跟阿柴比谁讲得细")
        with patch.object(client, "ai_chat", return_value=("# 故事线：x", "")) as chat:
            dialog._beats.setPlainText(edited)
            self.assertTrue(dialog._b_expand.isEnabled())
            dialog._b_expand.click()
            self.wait(lambda: not dialog._running)
        self.assertEqual(json.loads(chat.call_args.args[1])["节拍表"], edited)
        self.assertEqual(ai_beats_md_path(self.project).read_text("utf-8"), edited)
        dialog.close()

    def test_reopen_loads_saved_beats(self):
        ai_beats_md_path(self.project).write_text(BEATS_MD, "utf-8")
        dialog = AiStoryDialog(None, self.editor)
        self.assertEqual(dialog._beats.toPlainText(), BEATS_MD)
        self.assertTrue(dialog._b_expand.isEnabled())
        dialog.close()

    def test_second_generate_asks_to_revise_existing_beats(self):
        dialog = AiStoryDialog(None, self.editor)
        dialog._beats.setPlainText(BEATS_MD)
        with patch.object(client, "ai_chat", return_value=(BEATS_MD, "")) as chat:
            dialog._input.setPlainText("第三拍加一个停电")
            dialog._b_beats.click()
            self.wait(lambda: not dialog._running)
        payload = json.loads(chat.call_args.args[1])
        self.assertEqual(payload["当前节拍表"], BEATS_MD)
        self.assertEqual(payload["本轮要求"], "第三拍加一个停电")
        self.assertIs(chat.call_args.args[2], BEATS_REVISION_SYSTEM)
        dialog.close()


if __name__ == "__main__":
    unittest.main()
