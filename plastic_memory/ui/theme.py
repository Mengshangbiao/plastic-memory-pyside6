"""Application stylesheet and palette."""

from plastic_memory.constants import (
    ACCENT,
    ACCENT_BRIGHT,
    ACCENT_DEEP,
    FLOAT,
    FONT_UI,
    HAIRLINE,
    PANEL,
    SHELL,
    TEXT_DIM,
    TEXT_MAIN,
    TEXT_SUB,
)
from plastic_memory.qt import QColor, QPalette


QSS = f"""
QMainWindow, QDialog {{ background: {SHELL}; }}
QToolTip {{ background: {FLOAT}; color: {TEXT_MAIN}; border: 1px solid {HAIRLINE}; padding: 4px 8px; }}

QListWidget#toolList {{
    background: {PANEL}; border: 1px solid {HAIRLINE}; border-radius: 4px;
    outline: none; font-family: "{FONT_UI}"; font-size: 14px; color: {TEXT_MAIN};
}}
QListWidget#toolList::item {{ height: 46px; padding-left: 12px; border-radius: 4px; }}
QListWidget#toolList::item:hover {{ background: {FLOAT}; }}
QListWidget#toolList::item:selected {{ background: rgba(92,141,255,0.16); color: {ACCENT_BRIGHT}; }}

QPushButton#btnPrimary {{
    background: transparent; color: {ACCENT}; border: 1px solid {ACCENT}; border-radius: 4px;
    padding: 9px 22px; font-family: "{FONT_UI}"; font-size: 14px; font-weight: 600;
}}
QPushButton#btnPrimary:hover {{ background: rgba(92,141,255,0.12); border-color: {ACCENT_BRIGHT}; color: {ACCENT_BRIGHT}; }}
QPushButton#btnPrimary:disabled {{ color: {TEXT_DIM}; border-color: {HAIRLINE}; background: transparent; }}
QPushButton#btnGhost {{
    background: transparent; color: {TEXT_MAIN}; border: 1px solid {HAIRLINE};
    border-radius: 4px; padding: 8px 18px; font-family: "{FONT_UI}"; font-size: 13px;
}}
QPushButton#btnGhost:hover {{ border-color: {ACCENT}; color: {ACCENT}; }}
QPushButton#btnDanger {{
    background: transparent; color: #FF8A8A; border: 1px solid rgba(255,92,92,0.38);
    border-radius: 4px; padding: 8px 18px; font-family: "{FONT_UI}"; font-size: 13px;
}}
QPushButton#btnDanger:hover {{ background: rgba(255,92,92,0.10); border-color: #FF5C5C; color: #FF6B6B; }}
QPushButton#btnDanger:disabled {{ color: {TEXT_DIM}; border-color: {HAIRLINE}; background: transparent; }}

QPushButton {{
    background: {PANEL}; color: {TEXT_MAIN}; border: 1px solid {HAIRLINE}; border-radius: 4px;
    padding: 6px 16px; font-family: "{FONT_UI}"; font-size: 13px;
}}
QPushButton:hover {{ border-color: rgba(255,255,255,0.24); background: {FLOAT}; }}
QPushButton:pressed {{ background: #0B0D10; }}
QPushButton:default {{ border: 1px solid {ACCENT}; color: {ACCENT}; }}
QPushButton:disabled {{ color: {TEXT_DIM}; border-color: {HAIRLINE}; background: transparent; }}

QFrame#panel {{ background: {PANEL}; border: 1px solid {HAIRLINE}; border-radius: 4px; }}
QLabel#hint, QLabel#msg {{ font-family: "{FONT_UI}"; color: {TEXT_SUB}; font-size: 12px; }}
QLabel#counts {{ font-family: "{FONT_UI}"; color: {TEXT_MAIN}; font-size: 13px; font-weight: 600; }}

QScrollBar:vertical {{ background: transparent; width: 9px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #262B31; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: rgba(92,141,255,0.5); }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 9px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #262B31; border-radius: 4px; min-width: 30px; }}
QScrollBar::handle:horizontal:hover {{ background: rgba(92,141,255,0.5); }}

QSlider::groove:horizontal {{ height: 5px; background: #262B31; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT_DEEP}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    width: 16px; height: 16px; margin: -6px 0; border-radius: 8px;
    background: {PANEL}; border: 2px solid {ACCENT};
}}

QMessageBox {{ background: {FLOAT}; }}
QMessageBox QLabel {{ color: {TEXT_MAIN}; font-size: 14px; font-family: "{FONT_UI}"; }}
QMenuBar, QMenu {{ background: {FLOAT}; color: {TEXT_MAIN}; font-family: "{FONT_UI}"; border: 1px solid {HAIRLINE}; }}
QMenu::item {{ padding: 5px 26px; }}
QMenu::item:selected {{ background: rgba(92,141,255,0.16); color: {ACCENT_BRIGHT}; }}
QComboBox {{ background: {PANEL}; border: 1px solid {HAIRLINE}; border-radius: 4px;
    padding: 6px 10px; font-family: "{FONT_UI}"; font-size: 13px; color: {TEXT_MAIN}; }}
QComboBox:hover {{ border-color: rgba(255,255,255,0.24); }}
QComboBox QAbstractItemView {{ background: {FLOAT}; border: 1px solid {HAIRLINE};
    selection-background-color: rgba(92,141,255,0.16); selection-color: {ACCENT_BRIGHT}; outline: none; }}
QLineEdit {{ background: {PANEL}; border: 1px solid {HAIRLINE}; border-radius: 4px;
    padding: 9px 12px; font-family: "{FONT_UI}"; font-size: 14px; color: {TEXT_MAIN}; }}
QLineEdit:focus {{ border-color: {ACCENT}; }}
QSplitter::handle {{ background: {HAIRLINE}; }}
"""


def _apply_dark_palette(app):
    """强制深色调色板：抵御系统浅色/深色模式下未显式着色控件取错字色。

    QSS 只覆盖自家控件；QInputDialog / QMessageBox 的标签与按钮、
    QCheckBox 等用调色板取色——深色主题下必须锁死深底浅字，
    否则系统浅色模式会反写出黑底黑字不可读（与 v0.3.2 同源问题的镜像）。
    """
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window, QColor(SHELL))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(TEXT_MAIN))
    pal.setColor(QPalette.ColorRole.Base, QColor(PANEL))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor(FLOAT))
    pal.setColor(QPalette.ColorRole.Text, QColor(TEXT_MAIN))
    pal.setColor(QPalette.ColorRole.Button, QColor(PANEL))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT_MAIN))
    pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(FLOAT))
    pal.setColor(QPalette.ColorRole.ToolTipText, QColor(TEXT_MAIN))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(ACCENT))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor(TEXT_MAIN))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(TEXT_DIM))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(TEXT_DIM))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(TEXT_DIM))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor(TEXT_DIM))
    app.setPalette(pal)
