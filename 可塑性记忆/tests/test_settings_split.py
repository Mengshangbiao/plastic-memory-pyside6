"""设置分家：游玩设置不带 AI，编辑器的设置才带；文字速度曲线不再慢得像爬。"""

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from plastic_memory.qt import QApplication, QTabWidget
from plastic_memory.runtime.player import segment_speed
from plastic_memory.runtime.stage import Typer
from plastic_memory.services.storage import DEFAULT_SETTINGS
from plastic_memory.ui.settings import (
    PlayerSettingsDialog,
    SettingsDialog,
    text_speed_text,
)


class TyperSpeedTests(unittest.TestCase):
    def test_curve_is_never_slower_than_the_old_line(self):
        old = lambda v: max(18, int(280 - 2.4 * v))     # 旧公式
        for v in range(0, 101, 5):
            self.assertLessEqual(Typer.interval_ms(v), old(v), f"speed={v}")

    def test_default_speed_is_comfortable(self):
        # 默认 50 从旧的 160ms/字 提到 60ms 出头，约 15 字/秒
        self.assertLessEqual(Typer.interval_ms(50), 70)
        self.assertGreaterEqual(Typer.interval_ms(50), 55)

    def test_max_speed_is_near_instant(self):
        self.assertLessEqual(Typer.interval_ms(100), 10)
        self.assertGreaterEqual(Typer.interval_ms(100), 8)

    def test_speed_is_monotonic_and_clamped(self):
        values = [Typer.interval_ms(v) for v in range(0, 101)]
        self.assertEqual(values, sorted(values, reverse=True))
        self.assertEqual(Typer.interval_ms(-20), Typer.interval_ms(0))
        self.assertEqual(Typer.interval_ms(500), Typer.interval_ms(100))

    def test_label_reads_as_chars_per_second(self):
        self.assertTrue(text_speed_text(50).endswith("字/秒"))
        self.assertEqual(text_speed_text(100), "瞬间显示")
        self.assertNotEqual(text_speed_text(10), text_speed_text(90))


class SettingsSplitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_player_dialog_has_no_ai_parts(self):
        dlg = PlayerSettingsDialog(None, dict(DEFAULT_SETTINGS))
        try:
            self.assertEqual(dlg.findChildren(QTabWidget), [])
            self.assertFalse(hasattr(dlg, "_role_ui"))
        finally:
            dlg.deleteLater()

    def test_editor_dialog_keeps_the_ai_workbench(self):
        dlg = SettingsDialog(None, dict(DEFAULT_SETTINGS))
        try:
            tabs = dlg.findChildren(QTabWidget)
            self.assertEqual(len(tabs), 1)
            self.assertEqual(tabs[0].count(), 3)
            self.assertTrue(hasattr(dlg, "_role_ui"))
        finally:
            dlg.deleteLater()

    def test_player_save_keeps_ai_fields_untouched(self):
        settings = dict(DEFAULT_SETTINGS, ai_api_key="keep-me")
        with patch("plastic_memory.ui.settings.save_settings") as save:
            dlg = PlayerSettingsDialog(None, settings)
            dlg._vol_game.setValue(42)
            dlg._text_speed.setValue(80)
            dlg._save()
            written = save.call_args[0][0]
        self.assertEqual(written["vol_game"], 42)
        self.assertEqual(written["text_speed"], 80)
        self.assertEqual(written["ai_api_key"], "keep-me")
        self.assertNotIn("ai_roles", written)


class TyperInstantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def make(self):
        from plastic_memory.qt import QGraphicsScene, QGraphicsTextItem
        scene = QGraphicsScene()
        item = QGraphicsTextItem()
        scene.addItem(item)
        ty = Typer(item)
        ty._scene_keep = scene          # scene 被回收会连带删掉 item
        return ty, item

    def test_full_speed_puts_the_whole_line_up_at_once(self):
        ty, item = self.make()
        hits = []
        ty.done.connect(lambda: hits.append(1))
        ty.start("这一整句话应该一次出现", 100, 34)
        self.assertEqual(hits, [1])
        self.assertEqual(item.toPlainText(), "这一整句话应该一次出现")
        self.assertFalse(ty._timer.isActive())

    def test_normal_speed_still_types_gradually(self):
        ty, item = self.make()
        ty.start("慢速", 10, 34)
        self.assertGreater(ty.interval_ms(10), 100)
        self.assertEqual(item.toPlainText(), "")
        ty.stop()


class SegmentSpeedTests(unittest.TestCase):
    """段落里写死的 0 是历史脏数据，不能压住全局设置（刘看山筑忆记踩过）。"""

    def test_zero_falls_back_to_the_global_setting(self):
        self.assertEqual(segment_speed({"text_speed": 0}, {"text_speed": 90}), 90)
        self.assertEqual(segment_speed({"text_speed": 0.0}, {"text_speed": 70}), 70)
        self.assertEqual(segment_speed({}, {"text_speed": 70}), 70)

    def test_explicit_value_still_wins(self):
        self.assertEqual(segment_speed({"text_speed": 30}, {"text_speed": 90}), 30)

    def test_result_is_clamped(self):
        self.assertEqual(segment_speed({"text_speed": 500}, {}), 100)
        self.assertEqual(segment_speed({"text_speed": -5}, {"text_speed": 50}), 0)
