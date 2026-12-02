"""Disposable application data for self-checks and screenshot generation."""

from contextlib import contextmanager
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from plastic_memory import paths


def _close_test_windows():
    qt = sys.modules.get("plastic_memory.qt")
    if qt is None or not qt._HAS_QT:
        return
    app = qt.QApplication.instance()
    if app is None:
        return
    # Verification deliberately changes synthetic projects. Closing them must
    # not wait on an unsaved-changes dialog in an unattended run.
    for widget in app.topLevelWidgets():
        editor = getattr(widget, "editor", None)
        if editor is not None and hasattr(editor, "dirty"):
            editor.dirty = False
        widget.close()
    app.processEvents()


@contextmanager
def isolated_data():
    """Never read real settings or write projects while running verification."""
    with TemporaryDirectory(prefix="plastic_memory_check_") as directory:
        with paths.use_data_root(Path(directory)):
            # Individual HTTP tests override this with deterministic responses.
            with patch("urllib.request.urlopen", side_effect=RuntimeError(
                    "Verification does not allow live network requests")):
                try:
                    yield paths.data_root()
                finally:
                    _close_test_windows()
