"""差分集：先基准图、再逐表情图生图的两阶段流程。"""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QImage

from plastic_memory.ai import client
from plastic_memory.ai import workers as ai_workers
from plastic_memory.ai.diff import (
    DEFAULT_EXPRESSIONS,
    FRAMING_LOCK,
    IDENTITY_LOCK,
    MAX_DIFFS,
    base_prompt,
    diff_asset_name,
    diff_prompt,
    expressions_from_card,
    normalize_expressions,
    plan_diffs,
)
from plastic_memory.qt import QApplication, Qt
from plastic_memory.services.assets import AssetManager
from plastic_memory.ui.diff_dialog import DONE, FAILED, DiffSetDialog


class DiffPlanTests(unittest.TestCase):
    def test_asset_names_follow_the_catalog_convention(self):
        self.assertEqual(diff_asset_name("橘爷", "炸毛"), "橘爷_炸毛")
        self.assertEqual(diff_asset_name("橘爷", "炸毛", bust=True), "橘爷_半身_炸毛")
        # 文件名里不能出现 Windows 保留字符，否则入库就失败
        self.assertEqual(diff_asset_name("橘/爷", "炸:毛"), "橘爷_炸毛")

    def test_expressions_dedupe_keep_order_and_cap(self):
        self.assertEqual(normalize_expressions(["笑", "", "笑", " 哭 "]), ["笑", "哭"])
        self.assertEqual(len(normalize_expressions([str(i) for i in range(40)])), MAX_DIFFS)
        self.assertEqual(normalize_expressions("笑、哭"), ["笑", "哭"])

    def test_card_expressions_fall_back_to_generic_set(self):
        self.assertEqual(expressions_from_card({"expressions": ["得意"]}), ["得意"])
        self.assertEqual(expressions_from_card({}), list(DEFAULT_EXPRESSIONS))
        self.assertEqual(expressions_from_card({"expressions": []}), list(DEFAULT_EXPRESSIONS))

    def test_base_prompt_pins_standing_and_neutral_face(self):
        text = base_prompt("char_full", "橘白花猫，琥珀色眼", "日系赛璐璐", "text")
        self.assertIn("橘白花猫", text)          # 文生图必须写全外观
        self.assertIn("站立", text)
        self.assertIn("双脚完整", text)
        self.assertIn("中性表情", text)
        self.assertNotIn(FRAMING_LOCK, text)     # 没有参考图可锁

        image = base_prompt("char_full", "换成浅色毛衣", "日系赛璐璐", "image")
        self.assertIn("换成浅色毛衣", image)
        self.assertIn("中性表情", image)
        self.assertIn("参考图", image)            # 图生图靠参考图锁构图
        self.assertNotIn("双脚完整", image)       # 取景由参考图决定，不硬要求全身

    def test_bust_base_keeps_half_body_framing(self):
        text = base_prompt("char_bust", "", "日系赛璐璐", "text")
        self.assertIn("半身像", text)
        self.assertIn("胸口以上", text)
        self.assertNotIn("双脚完整", text)

    def test_diff_prompt_describes_only_the_face(self):
        prompt = diff_prompt("炸毛", style="日系赛璐璐")
        self.assertIn("表情：炸毛", prompt)
        self.assertIn(FRAMING_LOCK, prompt)      # 不锁，差分之间人物大小会跳
        self.assertIn(IDENTITY_LOCK, prompt)     # 不锁，会悄悄换发色服装
        # 差分不能重复外貌描述，否则文字会盖掉参考图
        self.assertNotIn("橘白花猫", prompt)
        self.assertNotIn("双脚完整", prompt)

    def test_plan_diffs_is_pure_data_for_retry(self):
        jobs = plan_diffs("橘爷", ["得意", "炸毛"], extra="手里拿着工牌")
        self.assertEqual([job["name"] for job in jobs], ["橘爷_得意", "橘爷_炸毛"])
        self.assertTrue(all("手里拿着工牌" in job["prompt"] for job in jobs))
        self.assertTrue(all(job["expression"] for job in jobs))

    def test_per_expression_extra_only_touches_that_expression(self):
        jobs = plan_diffs("橘爷", ["得意", "炸毛"],
                          extra={"炸毛": "手里攥着工牌"})
        prompts = {job["expression"]: job["prompt"] for job in jobs}
        self.assertIn("手里攥着工牌", prompts["炸毛"])
        self.assertNotIn("手里攥着工牌", prompts["得意"])

    def test_empty_style_means_follow_the_reference(self):
        """「沿用原图风格」= 提示词里根本不提画风，让参考图自己决定。"""
        self.assertNotIn("画风：", diff_prompt("得意", style=""))
        self.assertNotIn("画风：", base_prompt("char_full", "橘白花猫", style="", engine="text"))
        self.assertIn("画风：厚涂", diff_prompt("得意", style="厚涂"))


class DiffSetDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.workspace = TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        # 抠图会把 rembg/onnxruntime 真拉起来（首次几十秒），单元测试不该碰它；
        # 这里只保留「生成 → 入库」这条链路。
        matte = patch.object(ai_workers, "matte_image_file", return_value=True)
        matte.start()
        self.addCleanup(matte.stop)
        self.root = Path(self.workspace.name)
        self.project = self.root / "work" / "project.json"
        self.project.parent.mkdir()
        self.assets = AssetManager(self.project)
        self.said = []
        self.editor = SimpleNamespace(
            project_path=self.project, assets=self.assets,
            shell=SimpleNamespace(settings={"ai_roles": {
                "painter": {"provider": "qwen", "key": "fake-painter"}}}),
            say=lambda text, **_: self.said.append(text))
        self.base = self.image("base.png", 0xff0000ff)

    def wait(self, done):
        end = time.monotonic() + 8
        while not done() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertTrue(done(), "差分任务没有结束")

    def image(self, name, color):
        path = self.root / name
        image = QImage(320, 480, QImage.Format.Format_RGB32)
        image.fill(color)
        self.assertTrue(image.save(str(path)))
        return path

    def dialog(self, expressions=("得意", "炸毛")):
        return DiffSetDialog(None, self.editor, "橘爷", self.base,
                             expressions=list(expressions))

    def test_generation_is_image_to_image_and_overwrites_by_name(self):
        dialog = self.dialog()
        self.addCleanup(dialog.deleteLater)
        blob = self.image("out.png", 0xff00ff00).read_bytes()
        seen = []

        def fake(settings, prompt, size="", n=1, seed=None, negative="",
                 model=None, references=(), **kwargs):
            seen.append((prompt, list(references), negative))
            return [blob]

        with patch.object(client, "generate_images", side_effect=fake):
            dialog._b_run.click()
            self.wait(lambda: dialog._thread is None)

        self.assertEqual(len(seen), 2)
        for prompt, references, negative in seen:
            self.assertEqual([Path(p).name for p in references], ["base.png"])
            self.assertIn("表情：", prompt)
            self.assertIn("换装", negative)        # 差分用 negative 挡换装
            self.assertIn("换发色", negative)
        self.assertTrue(self.assets.path("char", "橘爷_得意.png").is_file())
        self.assertTrue(self.assets.path("char", "橘爷_炸毛.png").is_file())
        self.assertEqual(dialog._done, {"得意": "橘爷_得意.png",
                                        "炸毛": "橘爷_炸毛.png"})
        self.assertTrue(any("差分集已入库 2 张" in text for text in self.said))

        # 同名重跑必须覆盖，否则会留下 橘爷_得意 (2).png 破坏命名约定
        with patch.object(client, "generate_images", side_effect=fake):
            dialog._b_run.click()
            self.wait(lambda: dialog._thread is None)
        self.assertEqual(sorted(p.name for p in self.assets.dir("char").iterdir()),
                         ["橘爷_得意.png", "橘爷_炸毛.png"])

    def test_single_failure_keeps_partial_result_and_can_retry(self):
        dialog = self.dialog(("得意", "炸毛"))
        self.addCleanup(dialog.deleteLater)
        blob = self.image("out2.png", 0xffff0000).read_bytes()
        responses = [[blob], RuntimeError("画师繁忙")]
        with patch.object(client, "generate_images", side_effect=responses):
            dialog._b_run.click()
            self.wait(lambda: dialog._thread is None)

        self.assertEqual(dialog._done, {"得意": "橘爷_得意.png"})
        states = {}
        for index in range(dialog._grid.count()):
            data = dialog._grid.item(index).data(Qt.ItemDataRole.UserRole) or {}
            states[data.get("expression")] = data.get("state")
        self.assertEqual(states["得意"], DONE)
        self.assertEqual(states["炸毛"], FAILED)
        self.assertIn("失败 1 张", dialog._status.text())

        with patch.object(client, "generate_images", return_value=[blob]):
            dialog._b_retry.click()
            self.wait(lambda: dialog._thread is None)
        self.assertEqual(dialog._done, {"得意": "橘爷_得意.png",
                                        "炸毛": "橘爷_炸毛.png"})

    def test_unchecked_expressions_are_not_generated(self):
        dialog = self.dialog(("得意", "炸毛"))
        self.addCleanup(dialog.deleteLater)
        dialog._exprs.item(1).setCheckState(Qt.CheckState.Unchecked)   # 只留第一个
        blob = self.image("out3.png", 0xff00ffff).read_bytes()
        with patch.object(client, "generate_images", return_value=[blob]) as fake:
            dialog._b_run.click()
            self.wait(lambda: dialog._thread is None)
        self.assertEqual(fake.call_count, 1)
        self.assertEqual(list(dialog._done), ["得意"])

    def test_missing_base_blocks_generation(self):
        dialog = DiffSetDialog(None, self.editor, "橘爷", self.root / "nope.png")
        self.addCleanup(dialog.deleteLater)
        self.assertFalse(dialog._b_run.isEnabled())
        self.assertIn("缺少基准立绘", dialog._base_name.text())

    def test_expression_of_only_matches_this_character(self):
        dialog = self.dialog(("得意",))
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(dialog._expression_of("橘爷_得意.png"), "得意")
        self.assertEqual(dialog._expression_of("橘爷_半身_得意.png"), None)  # 全身对话框
        self.assertEqual(dialog._expression_of("橘爷.png"), None)
        self.assertEqual(dialog._expression_of("别人_得意.png"), None)
        bust = DiffSetDialog(None, self.editor, "橘爷", self.base,
                             category="char_bust", expressions=["得意"])
        self.addCleanup(bust.deleteLater)
        self.assertEqual(bust._expression_of("橘爷_半身_得意.png"), "得意")
        self.assertEqual(bust._expression_of("橘爷_得意.png"), None)

    def test_loads_existing_diffs_unchecked_and_refines_one_in_place(self):
        import shutil

        target = self.assets.path("char", "橘爷_得意.png")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.base, target)
        dialog = self.dialog(("得意", "炸毛"))
        self.addCleanup(dialog.deleteLater)

        index, item = dialog._grid_row("得意")
        data = item.data(Qt.ItemDataRole.UserRole) or {}
        self.assertEqual(data.get("state"), DONE)
        self.assertEqual(data.get("file"), "橘爷_得意.png")
        self.assertIn("已载入 1 张已有差分", dialog._status.text())
        # 已有的默认不勾选：点「生成所选差分」只补缺的那张
        self.assertEqual(dialog._checked_expressions(), ["炸毛"])

        dialog._grid.setCurrentItem(item)
        dialog._extra_edit.setPlainText("眉毛再压低一点，嘴角别动")
        blob = self.image("refined.png", 0xff998877).read_bytes()
        with patch.object(client, "generate_images", return_value=[blob]) as fake:
            dialog._b_refine.click()
            self.wait(lambda: dialog._thread is None)
        references = fake.call_args.kwargs["references"]
        self.assertEqual([Path(p).name for p in references], ["橘爷_得意.png"])
        prompt = fake.call_args.args[1]
        self.assertIn("眉毛再压低一点", prompt)
        self.assertNotIn("表情：得意", prompt)      # 继续修不重新指定表情
        self.assertTrue(target.is_file())           # 就地覆盖同名
        self.assertEqual(sorted(p.name for p in self.assets.dir("char").iterdir()),
                         ["橘爷_得意.png"])

    def test_send_to_painter_reports_the_filename(self):
        import shutil

        target = self.assets.path("char", "橘爷_炸毛.png")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.base, target)
        dialog = self.dialog(("炸毛",))
        self.addCleanup(dialog.deleteLater)
        index, item = dialog._grid_row("炸毛")
        dialog._grid.setCurrentItem(item)
        seen = []
        dialog.request_painter.connect(seen.append)
        dialog._b_painter.click()
        self.assertEqual(seen, ["橘爷_炸毛.png"])

    def test_redraw_one_uses_its_own_description(self):
        dialog = self.dialog(("得意", "炸毛"))
        self.addCleanup(dialog.deleteLater)
        dialog._grid.setCurrentItem(dialog._grid.item(1))
        self.assertEqual(dialog._extra_edit.toPlainText(), "")
        dialog._extra_edit.setPlainText("手里攥着那张工牌")
        blob = self.image("redraw.png", 0xff123456).read_bytes()
        with patch.object(client, "generate_images", return_value=[blob]) as fake:
            dialog._b_retry_one.click()
            self.wait(lambda: dialog._thread is None)
        self.assertEqual(fake.call_count, 1)              # 只重绘这一张
        prompt = fake.call_args.args[1]
        self.assertIn("表情：炸毛", prompt)
        self.assertIn("手里攥着那张工牌", prompt)
        self.assertEqual(dialog._done, {"炸毛": "橘爷_炸毛.png"})

    def test_rematte_requires_an_ingested_file_and_reports_engine_errors(self):
        dialog = self.dialog(("得意",))
        self.addCleanup(dialog.deleteLater)
        dialog._grid.setCurrentItem(dialog._grid.item(0))
        self.assertFalse(dialog._b_rematte.isEnabled())   # 还没生成，没有文件可抠
        dialog._matte_failed("抠图引擎没装")
        self.assertIn("抠图引擎没装", dialog._status.text())


class PainterTwoStageTests(unittest.TestCase):
    """画师的两个阶段：先出基准图并等人确认，确认之后才谈差分。"""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.workspace = TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        matte = patch.object(ai_workers, "matte_image_file", return_value=True)
        matte.start()
        self.addCleanup(matte.stop)
        self.root = Path(self.workspace.name)
        self.project = self.root / "work" / "project.json"
        self.project.parent.mkdir()
        from plastic_memory.core.graph import GraphModel
        from plastic_memory.ui.ai_dialogs import PainterDialog

        model = GraphModel()
        model.add_character("橘爷")
        self.editor = SimpleNamespace(
            project_path=self.project, assets=AssetManager(self.project),
            model=model, say=lambda *a, **k: None, mark_dirty=lambda: None,
            shell=SimpleNamespace(settings={"ai_roles": {
                "painter": {"provider": "qwen", "model": "qwen-image-3.0",
                            "key": "fake-painter"}}}))
        self.dialog = PainterDialog(None, self.editor)
        self.addCleanup(self.dialog.deleteLater)

    def wait(self, done):
        end = time.monotonic() + 8
        while not done() and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertTrue(done(), "画师任务没有结束")

    def image(self, name, color):
        path = self.root / name
        image = QImage(320, 480, QImage.Format.Format_RGB32)
        image.fill(color)
        self.assertTrue(image.save(str(path)))
        return path

    def test_character_category_prompts_a_neutral_standing_base(self):
        dialog = self.dialog
        dialog._cat.setCurrentIndex(dialog._cat.findData("char_full"))
        self.assertEqual(dialog._b_gen.text(), "生成基准立绘")
        dialog._brief.setPlainText("橘白花猫，琥珀色眼，穿蓝灰工牌")
        seen = []
        blob = self.image("base.png", 0xffaabbcc).read_bytes()

        def fake(settings, prompt, **kwargs):
            seen.append(prompt)
            return [blob]

        with patch.object(client, "generate_images", side_effect=fake), \
                patch("plastic_memory.ai.workers.matte_image_file"):
            dialog._start()
            self.wait(lambda: dialog._thread is None)
        self.assertTrue(seen)
        self.assertIn("中性表情", seen[0])        # 基准图不许带表情
        self.assertIn("双脚完整", seen[0])        # 也不许被裁成膝盖以上
        self.assertIn("橘白花猫", seen[0])        # 文生图仍要写外观

    def test_image_mode_requires_a_reference(self):
        dialog = self.dialog
        dialog._cat.setCurrentIndex(dialog._cat.findData("char_full"))
        dialog._set_mode("image")
        dialog._brief.setPlainText("换成浅色毛衣")
        with patch.object(client, "generate_images") as fake:
            dialog._start()
        fake.assert_not_called()
        self.assertIn("图生图", dialog._status.text())

    def test_confirmed_base_unlocks_the_diff_set(self):
        from plastic_memory.ui import ai_dialogs

        dialog = self.dialog
        dialog._cat.setCurrentIndex(dialog._cat.findData("char_full"))
        target = self.editor.assets.path("char", "橘爷.png")
        target.parent.mkdir(parents=True, exist_ok=True)
        image = QImage(320, 480, QImage.Format.Format_RGB32)
        image.fill(0xff445566)
        self.assertTrue(image.save(str(target)))
        relative = dialog._history.relative(target)
        dialog._turns.append({"request": "基准", "images": [relative],
                              "instructions": ["基准"], "category": "char_full",
                              "style": "日系赛璐璐", "name": "橘爷",
                              "references": []})
        dialog._show_painter_history()
        dialog._gallery.setCurrentRow(0)
        dialog._card.setCurrentIndex(dialog._card.findData("橘爷"))

        self.assertFalse(dialog._b_diff.isEnabled())     # 还没确认
        self.assertTrue(dialog._b_confirm.isEnabled())   # 选中成图就能确认

        dialog._b_confirm.click()
        self.assertEqual(dialog._base_char, "橘爷")
        self.assertEqual(dialog._mode.currentData(), "image")
        self.assertTrue(dialog._b_diff.isEnabled())

        opened = []
        with patch.object(ai_dialogs, "DiffSetDialog") as dialog_class:
            dialog_class.return_value.exec.return_value = 0
            dialog._b_diff.click()
        opened.append(dialog_class.call_args)
        self.assertEqual(opened[0].args[2], "橘爷")
        self.assertEqual(Path(opened[0].args[3]).name, "橘爷.png")

    def test_adopting_a_diff_as_base_switches_to_image_mode(self):
        dialog = self.dialog
        dialog._cat.setCurrentIndex(dialog._cat.findData("char_full"))
        target = self.editor.assets.path("char", "橘爷_得意.png")
        target.parent.mkdir(parents=True, exist_ok=True)
        image = QImage(320, 480, QImage.Format.Format_RGB32)
        image.fill(0xff778899)
        self.assertTrue(image.save(str(target)))
        dialog._adopt_in_painter("橘爷_得意.png")
        self.assertEqual(dialog._mode.currentData(), "image")
        self.assertEqual(dialog._base, dialog._history.relative(target))
        self.assertEqual(dialog._b_gen.text(), "发送修改要求")
        self.assertIn("当底图", dialog._status.text())


if __name__ == "__main__":
    unittest.main()
