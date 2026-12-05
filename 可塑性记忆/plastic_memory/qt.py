"""Qt imports, optional audio support, and object lifetime checks."""

try:
    from PySide6.QtCore import (
        QEasingCurve, QEvent, QObject, QPoint, QPointF, QProcess, QRectF, QSize, Qt, QTimer,
        QPropertyAnimation, QRect, Signal, Slot, QThread, QUrl, QVariantAnimation,
        QIODevice, QSaveFile,
    )
    from PySide6.QtGui import (
        QBrush, QColor, QContextMenuEvent, QDesktopServices, QFont, QFontDatabase, QFontMetricsF,
        QIcon, QKeySequence, QLinearGradient,
        QPainter, QPainterPath, QPainterPathStroker, QPalette, QPen, QPixmap, QPolygonF, QRadialGradient,
        QShortcut, QTextOption, QTransform, QMouseEvent, QImageReader, QImage,
    )
    from PySide6.QtWidgets import (
        QAbstractButton, QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFileDialog,
        QFormLayout, QFrame, QGraphicsBlurEffect, QGraphicsEllipseItem, QGridLayout, QLayout, QSizePolicy,
        QColorDialog,
        QGraphicsItem, QGraphicsObject, QGraphicsPathItem, QGraphicsPixmapItem,
        QGraphicsScene, QGraphicsSceneContextMenuEvent, QGraphicsSimpleTextItem,
        QGraphicsTextItem, QGraphicsView, QHBoxLayout, QInputDialog, QLabel,
        QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
        QProgressBar, QProgressDialog, QPlainTextEdit, QPushButton, QRubberBand, QScrollArea, QSlider, QSpinBox, QSplitter,
        QStackedWidget, QStyle, QTabWidget, QTextEdit, QVBoxLayout, QWidget, QGraphicsOpacityEffect,
    )
    _HAS_QT = True
except Exception:
    _HAS_QT = False

try:                                    # 音频可选：缺 QtMultimedia 时静默降级
    from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
    _HAS_AUDIO = True
except Exception:
    _HAS_AUDIO = False
    QMediaPlayer = QAudioOutput = None

try:                                    # 判断 C++ 对象是否已被销毁（动画回调防悬空）
    from shiboken6 import isValid as _shiboken_valid
except Exception:
    _shiboken_valid = None


def _qt_alive(obj):
    if _shiboken_valid is None:
        return True
    try:
        return bool(_shiboken_valid(obj))
    except Exception:
        return False


def _missing_dep_dialog():
    """双击 .py 直跑、但当前 Python 缺 PySide6 时，给出人话指引而非闪退。"""
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(
            "可塑性记忆 · 无法启动",
            "当前 Python 环境缺少界面库 PySide6。\n\n"
            "请双击同目录下的「可塑性记忆.lnk」启动；\n"
            "或在 PyCharm 中选择已安装 PySide6 的解释器运行。")
        root.destroy()
    except Exception:
        pass


def require_qt():
    """Check the GUI dependency before importing widget modules."""
    if not _HAS_QT:
        _missing_dep_dialog()
        raise SystemExit(1)
