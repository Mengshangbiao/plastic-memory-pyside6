"""台词长度口径：提示词与解析校验必须说同一件事。"""

import json
import unittest

from plastic_memory.ai.client import (
    DIALOGUE_MAX_CHARS,
    DIALOGUE_MIN_CHARS,
    DIALOGUE_TARGET_CHARS,
    OUTLINE_SYSTEM,
    parse_ai_nodes,
)


def plan_with(*segments):
    return json.dumps({"title": "测试", "nodes": [
        {"id": "E1", "type": "事件", "label": "开场",
         "segments": [{"char": "橘爷", "text": t} for t in segments]},
        {"id": "END1", "type": "结局", "label": "收尾",
         "segments": [{"char": "旁白", "text": "结束。"}]},
    ], "edges": [["E1", "END1"]]}, ensure_ascii=False)


class DialogueLengthTests(unittest.TestCase):
    def test_prompt_and_constants_agree(self):
        self.assertEqual((DIALOGUE_TARGET_CHARS, DIALOGUE_MAX_CHARS, DIALOGUE_MIN_CHARS),
                         (30, 55, 1))
        self.assertIn(str(DIALOGUE_TARGET_CHARS), OUTLINE_SYSTEM)
        self.assertIn(str(DIALOGUE_MAX_CHARS), OUTLINE_SYSTEM)
        self.assertIn("含标点", OUTLINE_SYSTEM)

    def test_line_over_limit_is_reported_not_dropped(self):
        plan, errs = parse_ai_nodes(plan_with("字" * (DIALOGUE_MAX_CHARS + 1)))
        self.assertIsNotNone(plan)
        self.assertTrue(any("超过 55 字" in e for e in errs), errs)
        self.assertEqual(len(plan["nodes"][0]["segments"]), 1)

    def test_line_at_limit_is_accepted_silently(self):
        plan, errs = parse_ai_nodes(plan_with("字" * DIALOGUE_MAX_CHARS))
        self.assertIsNotNone(plan)
        self.assertFalse(any("超过" in e for e in errs), errs)

    def test_empty_line_is_skipped_with_a_note(self):
        plan, errs = parse_ai_nodes(plan_with("好的。", "   ", ""))
        self.assertIsNotNone(plan)
        self.assertEqual(len(plan["nodes"][0]["segments"]), 1)
        self.assertTrue(any("空台词" in e for e in errs), errs)


if __name__ == "__main__":
    unittest.main()
