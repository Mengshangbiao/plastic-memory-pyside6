"""Local polygon erasing and atomic PNG replacement with one backup."""

from dataclasses import dataclass
import math
from pathlib import Path

from plastic_memory.qt import (
    QColor, QImage, QIODevice, QPainter, QPointF, QPolygonF, QRect, QSaveFile, Qt,
)


def _cross(a, b, c):
    return (b.x() - a.x()) * (c.y() - a.y()) - (b.y() - a.y()) * (c.x() - a.x())


def _intersects(a, b, c, d):
    def on_segment(p, q, r):
        return (abs(_cross(p, q, r)) < 1e-8
                and min(p.x(), q.x()) - 1e-8 <= r.x() <= max(p.x(), q.x()) + 1e-8
                and min(p.y(), q.y()) - 1e-8 <= r.y() <= max(p.y(), q.y()) + 1e-8)

    x, y, z, w = _cross(a, b, c), _cross(a, b, d), _cross(c, d, a), _cross(c, d, b)
    return ((x * y < 0 and z * w < 0) or on_segment(a, b, c)
            or on_segment(a, b, d) or on_segment(c, d, a) or on_segment(c, d, b))


def validate_polygon(points, width, height):
    """Return a simple polygon in original image pixels, or a useful error."""
    points = [QPointF(p) if isinstance(p, QPointF) else QPointF(*p) for p in points]
    if len(points) > 1 and points[0] == points[-1]:
        points.pop()
    if len(points) < 3:
        raise ValueError("至少点三个不同的顶点，再点起点或按 Enter 闭合。")
    if any(not math.isfinite(p.x()) or not math.isfinite(p.y())
           or not (0 <= p.x() <= width and 0 <= p.y() <= height) for p in points):
        raise ValueError("请在图片范围内圈选。")
    if len({(p.x(), p.y()) for p in points}) != len(points):
        raise ValueError("顶点不能重复，请右键退回后重新圈选。")
    n = len(points)
    for i, b in enumerate(points):
        a, c = points[i - 1], points[(i + 1) % n]
        if abs(_cross(a, b, c)) < 1e-8 and (
                (a.x() - b.x()) * (c.x() - b.x())
                + (a.y() - b.y()) * (c.y() - b.y())) > 0:
            raise ValueError("轮廓边线不能折回重叠，请右键退回后重新圈选。")
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue
            if _intersects(b, c, points[j], points[(j + 1) % n]):
                raise ValueError("轮廓边线不能交叉，请右键退回后重新圈选。")
    area = sum(p.x() * points[(i + 1) % n].y() - points[(i + 1) % n].x() * p.y()
               for i, p in enumerate(points))
    if abs(area) < 1e-8:
        raise ValueError("这些顶点没有围出区域，请重新圈选。")
    return QPolygonF(points)


@dataclass
class _Patch:
    rect: QRect
    before: QImage
    after: QImage


def _open_output(path):
    output = QSaveFile(str(path))
    output.setDirectWriteFallback(False)
    if not output.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(f"无法写入 {path.name}：{output.errorString()}")
    return output


def _commit(output, path):
    if not output.commit():
        raise OSError(f"无法保存 {path.name}：{output.errorString()}")


class PolygonEditSession:
    """One editing session; pixel patches support exact undo without full snapshots."""

    def __init__(self, path):
        self.path = Path(path)
        if self.path.suffix.lower() != ".png":
            raise ValueError("手动扣除支持 PNG，请先将素材转换成透明 PNG。")
        self._source_bytes = self.path.read_bytes()
        image = QImage.fromData(self._source_bytes, "PNG")
        if image.isNull():
            raise ValueError("这张 PNG 无法读取，请检查素材文件是否完整。")
        self.image = image.convertToFormat(QImage.Format.Format_ARGB32)
        self.image.setDevicePixelRatio(1.0)  # Scene coordinates are physical image pixels.
        self._history = []
        self._position = 0

    @property
    def dirty(self):
        return self._position > 0

    @property
    def can_undo(self):
        return self._position > 0

    @property
    def can_redo(self):
        return self._position < len(self._history)

    def _paste(self, rect, image):
        painter = QPainter(self.image)
        try:
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            painter.drawImage(rect.topLeft(), image)
        finally:
            painter.end()

    def erase(self, points):
        polygon = validate_polygon(points, self.image.width(), self.image.height())
        rect = polygon.boundingRect().adjusted(-1, -1, 1, 1).toAlignedRect()
        rect = rect.intersected(self.image.rect())
        before = self.image.copy(rect)
        after = before.copy()
        painter = QPainter(after)
        try:
            painter.translate(-rect.x(), -rect.y())
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 255))
            painter.drawPolygon(polygon)
        finally:
            painter.end()
        if before == after:
            return False
        self._paste(rect, after)
        del self._history[self._position:]
        self._history.append(_Patch(rect, before, after))
        self._position += 1
        return True

    def undo(self):
        if self.can_undo:
            self._position -= 1
            patch = self._history[self._position]
            self._paste(patch.rect, patch.before)

    def redo(self):
        if self.can_redo:
            patch = self._history[self._position]
            self._paste(patch.rect, patch.after)
            self._position += 1

    def _check_source(self):
        try:
            unchanged = self.path.read_bytes() == self._source_bytes
        except OSError:
            unchanged = False
        if not unchanged:
            raise OSError("原图已被修改或移走，为避免覆盖其他修改，请关闭后重新打开这张图。")

    def save(self):
        """Commit once on dialog acceptance; failures leave the editing state intact."""
        if not self.dirty:
            raise ValueError("还没有需要保存的扣除操作。")
        self._check_source()
        output = _open_output(self.path)
        backup_path = self.path.with_name(self.path.name + ".bak")
        try:
            if not self.image.save(output, "PNG"):
                raise OSError("PNG 写入失败，请检查剩余空间和文件夹权限。")
            backup = _open_output(backup_path)
            try:
                if backup.write(self._source_bytes) != len(self._source_bytes):
                    raise OSError("原图备份没有写完整，本次未覆盖素材。")
                _commit(backup, backup_path)
            finally:
                if backup.isOpen():
                    backup.cancelWriting()
                    backup.commit()  # Discard and close even if a traceback retains this object.
            self._check_source()
            _commit(output, self.path)
        finally:
            if output.isOpen():
                output.cancelWriting()
                output.commit()
        return backup_path
