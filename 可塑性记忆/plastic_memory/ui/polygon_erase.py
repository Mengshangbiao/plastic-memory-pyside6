"""Manual polygon cleanup of transparent character PNGs."""

from plastic_memory.constants import ACCENT, TEXT_SUB
from plastic_memory.qt import (
    QBrush, QColor, QDialog, QGraphicsScene, QGraphicsView, QHBoxLayout,
    QKeySequence, QLabel, QMessageBox, QPainter, QPen, QPixmap,
    QPolygonF, QPushButton, QRectF, QShortcut, Qt, QTransform, QVBoxLayout, Signal,
)
from plastic_memory.services.image_edit import PolygonEditSession


class _PolygonCanvas(QGraphicsView):
    changed = Signal()
    message = Signal(str)

    def __init__(self, session, parent=None):
        super().__init__(parent)
        self.session = session
        self.points = []
        self._hover = None
        self._pan_start = None
        self._fit_mode = True
        scene = QGraphicsScene(self)
        self.setScene(scene)
        self._image_rect = QRectF(session.image.rect())
        scene.setSceneRect(self._image_rect)
        self._item = scene.addPixmap(QPixmap.fromImage(session.image))
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMinimumSize(400, 300)
        tile = QPixmap(24, 24)
        tile.fill(QColor("#343A43"))
        painter = QPainter(tile)
        painter.fillRect(0, 0, 12, 12, QColor("#454C56"))
        painter.fillRect(12, 12, 12, 12, QColor("#454C56"))
        painter.end()
        self._checker = QBrush(tile)

    def drawBackground(self, painter, rect):
        painter.fillRect(rect, QColor("#171A20"))
        checker = QBrush(self._checker)
        scale = self.transform().m11()
        checker.setTransform(QTransform.fromScale(1 / scale, 1 / scale))
        painter.fillRect(self._image_rect, checker)

    def drawForeground(self, painter, rect):
        if not self.points:
            return
        # Overlay dimensions stay readable at every zoom level.
        points = [self.viewportTransform().map(p) for p in self.points]
        painter.save()
        painter.resetTransform()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(ACCENT), 1.5))
        if len(points) > 1:
            painter.drawPolyline(QPolygonF(points))
        if self._hover is not None:
            hover = self.viewportTransform().map(self._hover)
            painter.setPen(QPen(QColor(ACCENT), 1.5, Qt.PenStyle.DashLine))
            painter.drawLine(points[-1], hover)
            if len(points) > 1:
                painter.drawLine(hover, points[0])
        painter.setPen(QPen(QColor("#FFFFFF"), 1))
        painter.setBrush(QColor(ACCENT))
        for i, point in enumerate(points):
            radius = 5 if i == 0 else 3
            painter.drawEllipse(point, radius, radius)
        painter.restore()

    def fit_image(self):
        self._fit_mode = True
        scale = min((self.viewport().width() - 8) / self._image_rect.width(),
                    (self.viewport().height() - 8) / self._image_rect.height())
        self.setTransform(QTransform.fromScale(max(scale, 0.001), max(scale, 0.001)))
        self.centerOn(self._image_rect.center())
        self.changed.emit()

    def actual_size(self):
        self._fit_mode = False
        center = self.mapToScene(self.viewport().rect().center())
        self.resetTransform()
        self.centerOn(center)
        self.changed.emit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._fit_mode:
            self.fit_image()

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta:
            self._fit_mode = False
            position = event.position().toPoint()
            before = self.mapToScene(position)
            current = self.transform().m11()
            target = max(0.02, min(32.0, current * (1.2 ** (delta / 120))))
            self.scale(target / current, target / current)
            after = self.mapToScene(position)
            center = self.mapToScene(self.viewport().rect().center())
            self.centerOn(center + before - after)
            self.changed.emit()
        event.accept()

    def mousePressEvent(self, event):
        self.setFocus()
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan_start = event.position().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif event.button() == Qt.MouseButton.RightButton:
            self.remove_point()
        elif event.button() == Qt.MouseButton.LeftButton:
            if len(self.points) >= 3:
                first = self.viewportTransform().map(self.points[0])
                delta = first - event.position()
                if delta.x() ** 2 + delta.y() ** 2 <= 8 ** 2:
                    self.finish_polygon()
                    event.accept()
                    return
            point = self.mapToScene(event.position().toPoint())
            if self._image_rect.contains(point) and (not self.points or point != self.points[-1]):
                self.points.append(point)
                self.message.emit(f"已选 {len(self.points)} 个顶点；点起点或按 Enter 扣除，右键退回。")
                self._points_changed()
        event.accept()

    def mouseDoubleClickEvent(self, event):
        event.accept()  # The first click already supplied a vertex.

    def mouseMoveEvent(self, event):
        position = event.position().toPoint()
        if self._pan_start is not None:
            delta = position - self._pan_start
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            self._pan_start = position
        else:
            point = self.mapToScene(position)
            self._hover = point if self._image_rect.contains(point) else None
        self.viewport().update()
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.MiddleButton:
            self._pan_start = None
            self.setCursor(Qt.CursorShape.CrossCursor)
        event.accept()

    def leaveEvent(self, event):
        self._hover = None
        self.viewport().update()
        super().leaveEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.finish_polygon()
            event.accept()
        elif event.key() == Qt.Key.Key_Escape and self.points:
            self.cancel_polygon()
            event.accept()
        else:
            super().keyPressEvent(event)

    def _points_changed(self):
        self.viewport().update()
        self.changed.emit()

    def remove_point(self):
        if self.points:
            self.points.pop()
            self.message.emit("已退回一个顶点。" if self.points else "当前轮廓已取消。")
            self._points_changed()

    def cancel_polygon(self):
        self.points.clear()
        self.message.emit("当前轮廓已取消，可以重新圈选。")
        self._points_changed()

    def finish_polygon(self):
        try:
            changed = self.session.erase(self.points)
        except ValueError as exc:
            self.message.emit(str(exc))
            return
        self.points.clear()
        self.refresh_image()
        self.message.emit("已扣除，可以继续圈选下一块；保存前可撤销。" if changed
                          else "这块区域已经透明，没有新增改动。")

    def refresh_image(self):
        self._item.setPixmap(QPixmap.fromImage(self.session.image))
        self._points_changed()


class PolygonEraseDialog(QDialog):
    """Returns Accepted only after the edited PNG was successfully saved."""

    def __init__(self, parent, path):
        session = PolygonEditSession(path)  # A read failure must not leave a partial Qt window.
        super().__init__(parent)
        self.session = session
        self._saved = False
        self.setWindowTitle(f"手动扣除 · {self.session.path.name}")
        self.resize(1000, 780)
        self.setMinimumSize(700, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        hint = QLabel("左键逐点圈选 · 点回起点 / Enter 扣除 · 右键退一个点 · Esc 取消轮廓\n"
                      "滚轮缩放 · 中键拖动画面 · Ctrl+Z 撤销 · Ctrl+Shift+Z 重做")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color:{TEXT_SUB}; background:transparent;")
        layout.addWidget(hint)
        toolbar = QHBoxLayout()
        self._b_undo = self._button("撤销", self._undo)
        self._b_redo = self._button("重做", self._redo)
        self._b_cancel_polygon = self._button("取消轮廓", self._cancel_polygon)
        for button in (self._b_undo, self._b_redo, self._b_cancel_polygon):
            toolbar.addWidget(button)
        toolbar.addStretch(1)
        self._zoom = QLabel()
        toolbar.addWidget(self._zoom)
        self.canvas = _PolygonCanvas(self.session, self)
        toolbar.addWidget(self._button("适应窗口", self.canvas.fit_image))
        toolbar.addWidget(self._button("100%", self.canvas.actual_size))
        layout.addLayout(toolbar)
        layout.addWidget(self.canvas, 1)
        self._status = QLabel("圈住需要扣掉的区域；棋盘格表示透明。")
        self._status.setWordWrap(True)
        layout.addWidget(self._status)
        footer = QHBoxLayout()
        note = QLabel("保存覆盖同名 PNG，修补前的图保留为同目录 .bak 备份。")
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{TEXT_SUB}; background:transparent;")
        footer.addWidget(note, 1)
        footer.addWidget(self._button("关闭", self.reject))
        self._b_save = self._button("保存并关闭", self.accept)
        self._b_save.setObjectName("btnPrimary")
        footer.addWidget(self._b_save)
        layout.addLayout(footer)
        self.canvas.message.connect(self._status.setText)
        self.canvas.changed.connect(self._sync_controls)
        for key, action in (("Ctrl+Z", self._undo), ("Ctrl+Shift+Z", self._redo),
                            ("Ctrl+Y", self._redo), ("Ctrl+S", self.accept)):
            QShortcut(QKeySequence(key), self).activated.connect(action)
        self._sync_controls()

    def _button(self, text, action):
        button = QPushButton(text, self)
        button.setObjectName("btnGhost")
        button.setAutoDefault(False)
        button.setDefault(False)
        button.clicked.connect(action)
        return button

    def _sync_controls(self):
        pending = bool(self.canvas.points)
        self._b_undo.setEnabled(pending or self.session.can_undo)
        self._b_redo.setEnabled(not pending and self.session.can_redo)
        self._b_cancel_polygon.setEnabled(pending)
        self._b_save.setEnabled(self.session.dirty and not pending)
        self._zoom.setText(f"{self.canvas.transform().m11():.0%}")

    def _cancel_polygon(self):
        self.canvas.cancel_polygon()
        self.canvas.setFocus()

    def _undo(self):
        if self.canvas.points:
            self.canvas.remove_point()
        elif self.session.can_undo:
            self.session.undo()
            self.canvas.refresh_image()
            self._status.setText("已撤销上一次扣除。")

    def _redo(self):
        if not self.canvas.points and self.session.can_redo:
            self.session.redo()
            self.canvas.refresh_image()
            self._status.setText("已重做扣除。")

    def accept(self):
        if self.canvas.points:
            self._status.setText("请先闭合当前轮廓，或取消轮廓，再保存。")
            return
        if not self.session.dirty:
            self._status.setText("还没有需要保存的扣除操作。")
            return
        try:
            self.session.save()
        except (OSError, ValueError) as exc:
            self._status.setText(f"保存失败：{exc}")
            return
        self._saved = True
        super().accept()

    def _confirm_close(self):
        if self._saved or (not self.session.dirty and not self.canvas.points):
            return True
        answer = QMessageBox.question(
            self, "还没有保存", "这张图的修补还没有保存，要保存后关闭吗？",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.Save:
            self.accept()
            return False  # accept() already closed on success, or reported a failure.
        return answer == QMessageBox.StandardButton.Discard

    def reject(self):
        if self._confirm_close():
            super().reject()

    def closeEvent(self, event):
        if self._confirm_close():
            super().reject()
            event.accept()
        else:
            event.ignore()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.canvas.finish_polygon()
            event.accept()
        elif event.key() == Qt.Key.Key_Escape and self.canvas.points:
            self.canvas.cancel_polygon()
            event.accept()
        else:
            super().keyPressEvent(event)
