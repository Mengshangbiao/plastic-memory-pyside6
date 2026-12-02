"""Resolve application resources separately from writable project/settings data."""

from contextlib import contextmanager
from pathlib import Path
import sys


_DATA_ROOT = None


def resource_root():
    """Keep resources beside the original launcher, or the frozen executable."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def data_root():
    """Production data stays at the application root; checks can override it."""
    return _DATA_ROOT if _DATA_ROOT is not None else resource_root()


def settings_file():
    return data_root() / "settings.json"


def default_project_file():
    return data_root() / "projects" / "default" / "project.json"


def export_root():
    """导出的可玩包统一放在「已导出作品」文件夹里，和源码分开。"""
    p = data_root() / "dist" / "已导出作品"
    p.mkdir(parents=True, exist_ok=True)
    return p


@contextmanager
def use_data_root(root):
    """Temporarily redirect all application data for an isolated check.

    This is process-wide so Qt workers use the same root as their GUI. It is
    intended for verification entry points, before any windows are constructed.
    """
    global _DATA_ROOT
    previous = _DATA_ROOT
    _DATA_ROOT = Path(root).resolve()
    try:
        yield _DATA_ROOT
    finally:
        _DATA_ROOT = previous
