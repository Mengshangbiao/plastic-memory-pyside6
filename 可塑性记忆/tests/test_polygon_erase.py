"""Pixel, file transaction, and actual Qt input coverage for manual erasing."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtTest import QTest

from plastic_memory.core.graph import GraphModel
from plastic_memory.qt import QApplication, QColor, QDialog, QImage, QMessageBox, QPointF, Qt
from plastic_memory.services import image_edit
from plastic_memory.services.assets import AssetManager
from plastic_memory.services.image_edit import PolygonEditSession
from plastic_memory.ui.char_preview import CharacterPreviewDialog
from plastic_memory.ui.polygon_erase import PolygonEraseDialog


TRIANGLE = [(8.2, 8.2), (50.7, 8.2), (8.2, 60.7)]


def dispose_dialog(dialog):
    # Flush this window's deferred deletion before another fixture closes all windows.
    with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Discard):
        dialog.close()
    dialog.deleteLater()
    QApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)


class ImageEditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / "角色_微笑.png"
        image = QImage(64, 80, QImage.Format.Format_ARGB32)
        image.fill(QColor(120, 73, 31, 177))
        image.setPixelColor(12, 12, QColor(10, 20, 30, 0))
        self.assertTrue(image.save(str(self.path)))
        self.original_bytes = self.path.read_bytes()
        self.session = PolygonEditSession(self.path)

    def test_interior_edge_and_exterior_preserve_existing_alpha(self):
        before = self.session.image.copy()
        self.assertTrue(self.session.erase(TRIANGLE))
        result = self.session.image
        self.assertEqual(result.pixelColor(16, 16).alpha(), 0)
        self.assertEqual(result.pixelColor(12, 12).alpha(), 0)
        # This point is within the bounding rectangle but outside the triangle.
        self.assertEqual(result.pixelColor(45, 55), before.pixelColor(45, 55))
        self.assertEqual(result.pixelColor(62, 78), before.pixelColor(62, 78))
        edge = False
        for y in range(result.height()):
            for x in range(result.width()):
                alpha = result.pixelColor(x, y).alpha()
                self.assertLessEqual(alpha, before.pixelColor(x, y).alpha())
                edge |= 0 < alpha < 177
        self.assertTrue(edge)
        self.assertEqual(self.path.read_bytes(), self.original_bytes)

    def test_overlap_undo_redo_are_pixel_exact_and_new_edit_discards_redo(self):
        original = self.session.image.copy()
        self.session.erase(TRIANGLE)
        first = self.session.image.copy()
        self.session.erase([(18, 15), (60, 20), (55, 70)])
        second = self.session.image.copy()
        self.session.undo()
        self.assertEqual(self.session.image, first)
        self.session.undo()
        self.assertEqual(self.session.image, original)
        self.assertFalse(self.session.dirty)
        self.session.redo()
        self.session.redo()
        self.assertEqual(self.session.image, second)
        self.session.undo()
        self.session.erase([(40, 60), (55, 60), (55, 75)])
        self.assertFalse(self.session.can_redo)

    def test_invalid_polygons_do_not_change_pixels_or_history(self):
        polygons = [[], [(1, 1), (2, 2)], [(1, 1), (2, 2), (3, 3)],
                    [(1, 1), (40, 40), (1, 40), (40, 1)],
                    [(1, 1), (30, 1), (15, 1), (30, 40), (1, 40)],
                    [(-1, 1), (10, 1), (10, 10)],
                    [(float("nan"), 1), (10, 1), (10, 10)]]
        before = self.session.image.copy()
        for polygon in polygons:
            with self.subTest(polygon=polygon), self.assertRaises(ValueError):
                self.session.erase(polygon)
        self.assertEqual(self.session.image, before)
        self.assertFalse(self.session.dirty)

    def test_concave_polygon_and_boundary_vertices(self):
        self.session.erase([(0, 0), (64, 0), (64, 20), (20, 20), (20, 80), (0, 80)])
        self.assertEqual(self.session.image.pixelColor(5, 70).alpha(), 0)
        self.assertEqual(self.session.image.pixelColor(55, 10).alpha(), 0)
        self.assertEqual(self.session.image.pixelColor(55, 70).alpha(), 177)

    def test_erasing_an_already_transparent_region_adds_no_history(self):
        polygon = [(2, 2), (30, 2), (30, 30), (2, 30)]
        self.session.erase(polygon)
        self.assertFalse(self.session.erase([(5, 5), (20, 5), (20, 20)]))
        self.session.undo()
        self.assertFalse(self.session.dirty)

    def test_save_keeps_size_name_and_exact_original_backup(self):
        self.session.erase(TRIANGLE)
        backup = self.session.save()
        self.assertEqual(backup.read_bytes(), self.original_bytes)
        reopened = QImage(str(self.path))
        self.assertEqual(reopened.size(), self.session.image.size())
        self.assertEqual(reopened.pixelColor(16, 16).alpha(), 0)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()),
                         [self.path.name, self.path.name + ".bak"])
        next_original = self.path.read_bytes()
        next_session = PolygonEditSession(self.path)
        next_session.erase([(40, 60), (55, 60), (55, 75)])
        next_session.save()
        self.assertEqual(backup.read_bytes(), next_original)

    def test_backup_failure_and_commit_failure_preserve_source_and_allow_retry(self):
        self.session.erase(TRIANGLE)
        real_commit = image_edit._commit
        for fail_backup in (True, False):
            def fail(output, path):
                if (path.suffix == ".bak") == fail_backup:
                    raise OSError("模拟磁盘写入失败")
                real_commit(output, path)
            with self.subTest(backup=fail_backup), patch.object(image_edit, "_commit", side_effect=fail):
                with self.assertRaises(OSError):
                    self.session.save()
            self.assertEqual(self.path.read_bytes(), self.original_bytes)
            self.assertTrue(self.session.dirty)
        self.session.save()
        self.assertEqual(QImage(str(self.path)).pixelColor(16, 16).alpha(), 0)

    def test_png_encoding_failure_does_not_replace_source_or_backup(self):
        backup = self.path.with_name(self.path.name + ".bak")
        backup.write_bytes(b"older backup")
        self.session.erase(TRIANGLE)
        with patch.object(QImage, "save", return_value=False), self.assertRaises(OSError):
            self.session.save()
        self.assertEqual(self.path.read_bytes(), self.original_bytes)
        self.assertEqual(backup.read_bytes(), b"older backup")

    def test_changed_or_missing_source_is_not_overwritten(self):
        self.session.erase(TRIANGLE)
        self.path.write_bytes(b"a different version")
        with self.assertRaisesRegex(OSError, "重新打开"):
            self.session.save()
        self.assertEqual(self.path.read_bytes(), b"a different version")
        self.path.unlink()
        with self.assertRaises(OSError):
            self.session.save()
        self.assertFalse(self.path.exists())

    def test_source_changed_during_backup_is_detected_before_commit(self):
        self.session.erase(TRIANGLE)
        real_commit = image_edit._commit
        def change_during_backup(output, path):
            real_commit(output, path)
            if path.suffix == ".bak":
                self.path.write_bytes(b"changed during backup")
        with patch.object(image_edit, "_commit", side_effect=change_during_backup):
            with self.assertRaises(OSError):
                self.session.save()
        self.assertEqual(self.path.read_bytes(), b"changed during backup")

    def test_rgb_png_supported_and_other_formats_rejected(self):
        image = QImage(32, 32, QImage.Format.Format_RGB32)
        image.fill(QColor("red"))
        image.save(str(self.path))
        session = PolygonEditSession(self.path)
        session.erase([(2, 2), (25, 2), (2, 25)])
        session.save()
        self.assertEqual(QImage(str(self.path)).pixelColor(5, 5).alpha(), 0)
        other = self.root / "other.jpg"
        image.save(str(other))
        with self.assertRaisesRegex(ValueError, "PNG"):
            PolygonEditSession(other)


class PolygonUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "角色.png"
        image = QImage(800, 1000, QImage.Format.Format_ARGB32)
        image.fill(QColor("#77BBAA"))
        self.assertTrue(image.save(str(self.path)))
        self.original_bytes = self.path.read_bytes()
        self.dialog = PolygonEraseDialog(None, self.path)
        self.addCleanup(dispose_dialog, self.dialog)
        self.dialog.show()
        self.app.processEvents()

    def click_point(self, x, y):
        canvas = self.dialog.canvas
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton,
                         pos=canvas.mapFromScene(QPointF(x, y)))

    def erase_triangle(self):
        for x, y in [(200, 250), (500, 250), (200, 600)]:
            self.click_point(x, y)
        QTest.keyClick(self.dialog.canvas, Qt.Key.Key_Return)

    def test_closing_polygon_via_enter_does_not_save_or_close(self):
        self.erase_triangle()
        self.assertTrue(self.dialog.isVisible())
        self.assertFalse(self.dialog.canvas.points)
        self.assertEqual(self.dialog.session.image.pixelColor(250, 300).alpha(), 0)
        self.assertEqual(self.path.read_bytes(), self.original_bytes)
        self.assertTrue(self.dialog._b_save.isEnabled())
        # Enter on a focused button must also never save accidentally.
        QTest.keyClick(self.dialog._b_save, Qt.Key.Key_Return)
        self.assertTrue(self.dialog.isVisible())
        self.assertEqual(self.path.read_bytes(), self.original_bytes)

    def test_click_first_vertex_closes_and_undo_redo_restore_pixels(self):
        for point in [(200, 250), (500, 250), (200, 600), (200, 250)]:
            self.click_point(*point)
        self.assertTrue(self.dialog.session.dirty)
        self.assertFalse(self.dialog.canvas.points)
        self.dialog._b_undo.click()
        self.assertEqual(self.dialog.session.image.pixelColor(250, 300).alpha(), 255)
        self.assertFalse(self.dialog._b_save.isEnabled())
        self.dialog._b_redo.click()
        self.assertEqual(self.dialog.session.image.pixelColor(250, 300).alpha(), 0)

    def test_backtrack_escape_and_pending_polygon_save(self):
        self.erase_triangle()
        self.click_point(500, 600)
        self.click_point(600, 600)
        QTest.mouseClick(self.dialog.canvas.viewport(), Qt.MouseButton.RightButton)
        self.assertEqual(len(self.dialog.canvas.points), 1)
        self.dialog.accept()
        self.assertIn("当前轮廓", self.dialog._status.text())
        self.assertEqual(self.path.read_bytes(), self.original_bytes)
        QTest.keyClick(self.dialog.canvas, Qt.Key.Key_Escape)
        self.assertFalse(self.dialog.canvas.points)
        self.assertTrue(self.dialog.isVisible())

    def test_invalid_polygon_and_click_outside_image(self):
        self.dialog.canvas.actual_size()
        self.dialog.canvas.fit_image()
        outside = self.dialog.canvas.mapFromScene(QPointF(-10, 20))
        QTest.mouseClick(self.dialog.canvas.viewport(), Qt.MouseButton.LeftButton, pos=outside)
        self.assertFalse(self.dialog.canvas.points)
        for point in [(200, 200), (500, 600), (200, 600), (500, 200)]:
            self.click_point(*point)
        QTest.keyClick(self.dialog.canvas, Qt.Key.Key_Return)
        self.assertFalse(self.dialog.session.dirty)
        self.assertIn("交叉", self.dialog._status.text())
        self.assertEqual(len(self.dialog.canvas.points), 4)

    def test_zoom_pan_and_resize_keep_original_pixel_coordinates(self):
        canvas = self.dialog.canvas
        pos = canvas.viewport().rect().center()
        wheel = QWheelEvent(QPointF(pos), QPointF(canvas.viewport().mapToGlobal(pos)),
                            QPoint(), QPoint(0, 360), Qt.MouseButton.NoButton,
                            Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        self.app.sendEvent(canvas.viewport(), wheel)
        self.assertGreater(canvas.transform().m11(), 1)
        QTest.mousePress(canvas.viewport(), Qt.MouseButton.MiddleButton, pos=pos)
        moved = pos + QPoint(40, 30)
        move = QMouseEvent(QEvent.Type.MouseMove, QPointF(moved),
                           QPointF(canvas.viewport().mapToGlobal(moved)),
                           Qt.MouseButton.NoButton, Qt.MouseButton.MiddleButton,
                           Qt.KeyboardModifier.NoModifier)
        self.app.sendEvent(canvas.viewport(), move)
        QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.MiddleButton, pos=moved)
        self.dialog.resize(950, 720)
        self.app.processEvents()
        self.erase_triangle()
        self.assertEqual(self.dialog.session.image.pixelColor(250, 300).alpha(), 0)
        self.assertEqual(self.dialog.session.image.pixelColor(500, 600).alpha(), 255)

    def test_save_failure_leaves_dialog_open_for_retry(self):
        self.erase_triangle()
        with patch.object(self.dialog.session, "save", side_effect=OSError("磁盘满")):
            self.dialog._b_save.click()
        self.assertTrue(self.dialog.isVisible())
        self.assertIn("磁盘满", self.dialog._status.text())
        self.assertTrue(self.dialog._b_save.isEnabled())
        self.dialog._b_save.click()
        self.assertEqual(self.dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(QImage(str(self.path)).pixelColor(250, 300).alpha(), 0)
        self.assertEqual(self.path.with_suffix(".png.bak").read_bytes(), self.original_bytes)

    def test_close_cancel_discard_and_save(self):
        self.erase_triangle()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Cancel):
            self.dialog.close()
        self.assertTrue(self.dialog.isVisible())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Discard):
            self.dialog.close()
        self.assertFalse(self.dialog.isVisible())
        self.assertEqual(self.path.read_bytes(), self.original_bytes)
        self.dialog.show()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Save):
            self.dialog.close()
        self.assertFalse(self.dialog.isVisible())
        self.assertEqual(self.dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(QImage(str(self.path)).pixelColor(250, 300).alpha(), 0)


class CharacterPreviewEraseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.assets = AssetManager(Path(self.tmp.name) / "project.json")
        self.assets.dir("char").mkdir(parents=True)
        image = QImage(80, 100, QImage.Format.Format_ARGB32)
        image.fill(QColor("red"))
        for filename in ("角色.png", "角色_微笑.png", "角色_生气.jpg"):
            self.assertTrue(image.save(str(self.assets.path("char", filename))))
        model = GraphModel()
        model.add_character("角色")
        self.said = []
        self.editor = SimpleNamespace(model=model, assets=self.assets, say=self.said.append)
        self.dialog = CharacterPreviewDialog(None, self.editor, "角色")
        self.addCleanup(dispose_dialog, self.dialog)

    def select(self, filename):
        items = self.dialog._asset_list
        for index in range(items.count()):
            if items.item(index).data(Qt.ItemDataRole.UserRole) == filename:
                items.setCurrentRow(index)
                return
        self.fail(f"asset missing: {filename}")

    def test_selection_and_busy_state_gate_manual_and_other_modifications(self):
        self.assertFalse(self.dialog._b_manual.isEnabled())
        self.select("角色.png")
        self.assertTrue(self.dialog._b_manual.isEnabled())
        self.select("角色_生气.jpg")
        self.assertFalse(self.dialog._b_manual.isEnabled())
        self.assertIn("PNG", self.dialog._b_manual.toolTip())
        self.dialog._matte_thread = object()
        self.select("角色_微笑.png")
        for button in (self.dialog._b_manual, self.dialog._b_matte, self.dialog._b_repaint):
            self.assertFalse(button.isEnabled())
        with patch("plastic_memory.ui.polygon_erase.PolygonEraseDialog") as constructor:
            self.dialog._manual_erase_selected()
            constructor.assert_not_called()
        self.dialog._matte_thread = None
        self.dialog._update_asset_actions()
        self.assertTrue(self.dialog._b_manual.isEnabled())

    def test_saved_result_refreshes_selected_preview_and_asset_pixels(self):
        self.select("角色_微笑.png")
        old = self.assets.pixmap("char", "角色_微笑.png")
        self.assertEqual(old.toImage().pixelColor(16, 16).alpha(), 255)
        def edit(dialog):
            dialog.session.erase(TRIANGLE)
            dialog.accept()
            return dialog.result()
        with patch.object(PolygonEraseDialog, "exec", edit):
            self.dialog._b_manual.click()
        self.assertEqual(self.dialog._selected_file(), "角色_微笑.png")
        self.assertIn("已保存", self.dialog._status.text())
        self.assertTrue(self.said)
        self.assertNotIn("角色_微笑.png.bak", self.assets.list("char"))
        self.assertEqual(self.assets.pixmap("char", "角色_微笑.png").toImage().pixelColor(16, 16).alpha(), 0)
        self.assertEqual(self.assets.thumbnail("char", "角色_微笑.png").toImage().pixelColor(16, 16).alpha(), 0)

    def test_cancelled_dialog_does_not_write_or_report_a_save(self):
        self.select("角色.png")
        path = self.assets.path("char", "角色.png")
        original = path.read_bytes()
        with patch.object(PolygonEraseDialog, "exec", return_value=QDialog.DialogCode.Rejected):
            self.dialog._b_manual.click()
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse(self.said)

    def test_missing_or_corrupt_png_reports_error_without_leaving_a_window(self):
        self.select("角色.png")
        path = self.assets.path("char", "角色.png")
        for content in (None, b"broken PNG"):
            if content is None:
                path.unlink()
            else:
                path.write_bytes(content)
            with self.subTest(content=content):
                before = len(self.dialog.findChildren(PolygonEraseDialog))
                self.dialog._manual_erase_selected()
                self.assertIn("无法手动扣除", self.dialog._status.text())
                self.assertEqual(len(self.dialog.findChildren(PolygonEraseDialog)), before)


if __name__ == "__main__":
    unittest.main()
