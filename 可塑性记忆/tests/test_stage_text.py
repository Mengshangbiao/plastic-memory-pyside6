"""舞台文字（标题）：排版、绘制、编辑对话框、运行时播放。"""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from plastic_memory.core.stage import _stage_text, is_stage_text
from plastic_memory.qt import (
    QApplication,
    QColor,
    QGraphicsScene,
    QImage,
    QPainter,
    QRectF,
)
from plastic_memory.runtime.stage import StageAnimator
from plastic_memory.services.assets import AssetManager
from plastic_memory.stage_text import (
    draw_stage_text,
    fit_text_box,
    make_text_image,
    text_box_size,
    text_path,
)


def render_text(img, width=900, height=320):
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor(0, 0, 0, 0))
    painter = QPainter(image)
    draw_stage_text(painter, QRectF(0, 0, width, height), img)
    painter.end()
    return image


def ink_pixels(image, step=3):
    return sum(1 for y in range(0, image.height(), step)
               for x in range(0, image.width(), step)
               if image.pixelColor(x, y).alpha() > 8)


class StageTextRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_new_text_measures_its_box(self):
        img = make_text_image("七秒工坊", 800, 300, 120)
        self.assertTrue(is_stage_text(img))
        self.assertGreater(img["w"], 100)
        self.assertGreater(img["h"], 60)
        self.assertEqual(img["size"], 120.0)
        self.assertTrue(img["ref"])
        # 同一段文字两次新建：身份键不同（运行端靠它区分两个文字元素）
        self.assertNotEqual(img["ref"], make_text_image("七秒工坊", 800, 300, 120)["ref"])

    def test_stroke_widens_the_box(self):
        img = make_text_image("标题", 800, 300, 100)
        plain_w, plain_h = text_box_size(img)
        img["stroke_w"] = 12.0
        stroked_w, stroked_h = text_box_size(img)
        self.assertGreater(stroked_w, plain_w)
        self.assertGreater(stroked_h, plain_h)
        fit_text_box(img)
        self.assertAlmostEqual(img["w"], stroked_w, places=3)

    def test_render_paints_text_with_stroke_and_gradient(self):
        img = make_text_image("七秒工坊", 800, 300, 110)
        img["stroke_w"] = 8.0
        img["grad_on"] = True
        img["grad_from"] = "#FFFFFF"
        img["grad_to"] = "#5C8DFF"
        image = render_text(img)
        self.assertGreater(ink_pixels(image), 2000)
        # 渐变：上下两端的色值应当不同
        colors = [image.pixelColor(x, y) for y in range(0, image.height(), 12)
                  for x in range(0, image.width(), 12)
                  if image.pixelColor(x, y).alpha() > 200]
        self.assertTrue(colors)
        self.assertGreater(max(c.blue() for c in colors) - min(c.blue() for c in colors), 20)

    def test_multi_line_title_keeps_center(self):
        one = text_path("标题", 100).boundingRect()
        two = text_path("标题\n第二行", 100).boundingRect()
        self.assertGreater(two.height(), one.height() * 1.6)
        self.assertAlmostEqual(one.center().x(), two.center().x(), delta=2.0)

    def test_windows_line_breaks_are_the_same_as_plain(self):
        crlf = text_path("第一行\r\n第二行", 40).boundingRect()
        plain = text_path("第一行\n第二行", 40).boundingRect()
        self.assertAlmostEqual(crlf.height(), plain.height(), delta=0.5)

    def test_zero_sized_box_draws_nothing_without_crashing(self):
        img = make_text_image("标题", 800, 300, 90)
        image = QImage(80, 60, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor(0, 0, 0, 0))
        painter = QPainter(image)
        draw_stage_text(painter, QRectF(10, 10, 0, 0), img)
        painter.end()
        self.assertEqual(ink_pixels(image), 0)

    def test_empty_text_draws_nothing_without_crashing(self):
        img = make_text_image("", 800, 300, 90)
        image = render_text(img)
        self.assertEqual(ink_pixels(image), 0)


class TitleFontTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_bundled_font_is_registered(self):
        from plastic_memory.fonts import FONT_TITLE_FAMILY, ensure_title_font
        self.assertEqual(ensure_title_font(), FONT_TITLE_FAMILY)

    def test_font_file_ships_with_the_package(self):
        from plastic_memory.fonts import FONT_TITLE_FILE, _candidates
        found = [p for p in _candidates() if p.is_file()]
        self.assertTrue(found, "字体文件没跟着程序走（打包后会退回系统字体）")
        self.assertEqual(found[0].name, FONT_TITLE_FILE)

    def test_player_build_copies_the_fonts_folder(self):
        script = (Path(__file__).resolve().parents[1] / "tools" / "build_player.py")
        text = script.read_text(encoding="utf-8")
        self.assertIn("--add-data", text)
        self.assertIn("plastic_memory/resources", text)


class StageTextDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_dialog_returns_edited_values(self):
        from plastic_memory.ui.stage_dialogs import StageTextDialog
        img = make_text_image("标题", 800, 300, 96)
        dlg = StageTextDialog(None, img)
        try:
            dlg._text.setPlainText("第一章")
            dlg._size.setValue(150)
            dlg._stroke_on.setChecked(True)
            dlg._stroke_w.setValue(9)
            dlg._grad_on.setChecked(True)
            dlg._shadow_on.setChecked(False)
            dlg._sync_preview()
            values = dlg.image()
        finally:
            dlg.deleteLater()
        self.assertEqual(values["text"], "第一章")
        self.assertEqual(values["size"], 150.0)
        self.assertEqual(values["stroke_w"], 9.0)
        self.assertTrue(values["grad_on"])
        self.assertFalse(values["shadow_on"])

    def test_size_change_regrows_the_box(self):
        img = make_text_image("标题", 800, 300, 60)
        small_w = img["w"]
        img["size"] = 180.0
        fit_text_box(img)
        self.assertGreater(img["w"], small_w * 2.5)


class StageTextRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.assets = AssetManager(Path(self.directory.name) / "project.json")
        self.scene = QGraphicsScene()
        self.scene.setSceneRect(0, 0, 1600, 900)
        self.animator = StageAnimator(self.scene, self.assets)
        self.addCleanup(self.animator.clear)

    def test_two_texts_become_two_distinct_items(self):
        title = make_text_image("七秒工坊", 800, 300, 120)
        subtitle = make_text_image("第一章 · 记忆", 800, 460, 64)
        self.animator.play({"images": [title, subtitle]})
        texts = [it for it in self.animator._items.values() if getattr(it, "_is_text", False)]
        self.assertEqual(len(texts), 2)
        self.assertEqual(len(self.animator._items), 2)

    def test_skip_places_text_at_motion_end(self):
        title = make_text_image("七秒工坊", 800, 300, 120)
        title["motions"] = [{"kind": "变化", "dur": 600, "to": {"x": 700, "y": 420}}]
        self.animator.play({"images": [title]})
        self.animator.skip()
        item = next(it for it in self.animator._items.values()
                    if getattr(it, "_is_text", False))
        self.assertAlmostEqual(item._rect.center().x(), 700.0, delta=1.0)
        self.assertAlmostEqual(item._rect.center().y(), 420.0, delta=1.0)

    def test_text_is_rendered_into_the_scene(self):
        title = make_text_image("七秒工坊", 800, 450, 200)
        self.animator.play({"images": [title]})
        image = QImage(160, 90, QImage.Format.Format_ARGB32)
        image.fill(QColor("black"))
        painter = QPainter(image)
        self.scene.render(painter, QRectF(0, 0, 160, 90), QRectF(0, 0, 1600, 900))
        painter.end()
        bright = sum(1 for y in range(0, 90, 2) for x in range(0, 160, 2)
                     if image.pixelColor(x, y).lightness() > 80)
        self.assertGreater(bright, 10)


class StageTextEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_add_text_keeps_measured_size_and_saves(self):
        from types import SimpleNamespace
        from plastic_memory.core.graph import GraphModel
        from plastic_memory.ui.stage_editor import StageEditor

        with TemporaryDirectory() as root:
            model = GraphModel()
            model.add_node("开幕", 0, 0, node_id="start")
            editor = SimpleNamespace(
                model=model, assets=AssetManager(Path(root) / "project.json"),
                mark_dirty=lambda: None, say=lambda *_: None)
            stage = StageEditor(None, editor, {"kind": "opening", "nid": "start"})
            stage._edit_stage_text = lambda idx: None      # 测试里不弹窗
            stage._add_text()
            stage._add_text()
            images = stage.stage["images"]
            self.assertEqual(len(images), 2)
            for img in images:
                self.assertTrue(img.get("is_text"))
                self.assertGreater(img["w"], 0)
                self.assertGreater(img["h"], 0)
            self.assertNotEqual(images[0]["ref"], images[1]["ref"])
            # 拉框放大后，字号同步成等效值（再打开对话框不会跳回原大小）
            item = stage._items[0]
            before = item.img["size"]
            item._vis["w"] *= 2.0
            item._vis["h"] *= 2.0
            item._commit_visual()
            self.assertGreater(item.img["size"], before * 1.8)
            stage._commit(to_model=True)
            saved = model.nodes["start"]["open_stage"]["images"]
            self.assertEqual(len(saved), 2)
            self.assertTrue(all(img.get("is_text") for img in saved))
            stage.close()

    def test_confirm_dialog_rewrites_text_and_box(self):
        from types import SimpleNamespace
        from plastic_memory.core.graph import GraphModel
        from plastic_memory.qt import QDialog
        from plastic_memory.ui import stage_editor as editor_module
        from plastic_memory.ui.stage_editor import StageEditor

        class FakeDialog:
            def __init__(self, parent, img):
                self.img = img

            def exec(self):
                return QDialog.DialogCode.Accepted

            def image(self):
                return {"text": "第一章 · 记忆", "size": 64.0, "color": "#E6E8EB",
                        "stroke_w": 0.0, "stroke_color": "#0B0D10",
                        "grad_on": False, "grad_from": "#FFFFFF", "grad_to": "#8FB4FF",
                        "shadow_on": False, "shadow_dx": 5.0, "shadow_dy": 7.0,
                        "shadow_color": "#000000"}

            def deleteLater(self):
                pass

        original = editor_module.StageTextDialog
        editor_module.StageTextDialog = FakeDialog
        try:
            with TemporaryDirectory() as root:
                model = GraphModel()
                model.add_node("开幕", 0, 0, node_id="start")
                editor = SimpleNamespace(
                    model=model, assets=AssetManager(Path(root) / "project.json"),
                    mark_dirty=lambda: None, say=lambda *_: None)
                stage = StageEditor(None, editor, {"kind": "opening", "nid": "start"})
                stage._add_text()
                stage._edit_stage_text(0)
                img = stage.stage["images"][0]
                self.assertEqual(img["text"], "第一章 · 记忆")
                self.assertEqual(img["size"], 64.0)
                self.assertFalse(img["shadow_on"])
                # 文字框按新字号重算，图元跟着更新且保持选中
                self.assertAlmostEqual(stage._items[0]._vis["w"], img["w"], places=3)
                self.assertTrue(stage._items[0]._selected)
                self.assertIn("第一章 · 记忆", stage._img_list.item(0).text())
                stage.close()
        finally:
            editor_module.StageTextDialog = original


if __name__ == "__main__":
    unittest.main()
