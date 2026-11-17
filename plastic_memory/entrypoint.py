"""Command-line dispatch; GUI and verification tools are imported on demand."""

import os
import sys

from plastic_memory import paths


def main():
    argv = sys.argv[1:]
    native = "--native" in argv
    if ("--interact" in argv or "--screenshot" in argv) and not native:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    from plastic_memory.qt import require_qt
    require_qt()

    if "--smoke" in argv:
        from plastic_memory.testing.smoke import run_smoke
        return run_smoke()
    if "--interact" in argv:
        from plastic_memory.testing.interact import run_interact
        return run_interact()
    if "--screenshot" in argv:
        from plastic_memory.testing.screenshots import run_screenshots
        return run_screenshots(paths.data_root() / ".temp" / "shots", native=native)

    from plastic_memory.diagnostics import _install_crash_log
    _install_crash_log()
    from plastic_memory.app import Shell, run_player
    if "--play" in argv:
        index = argv.index("--play")
        target = argv[index + 1] if index + 1 < len(argv) else ""
        if not target:
            print("用法：可塑性记忆.py --play <工程文件夹 或 project.json>")
            return 2
        return run_player(target)
    if argv and not argv[0].startswith("-") and argv[0].lower().endswith(".json"):
        return run_player(argv[0])

    from plastic_memory.qt import QApplication
    from plastic_memory.ui.theme import QSS, _apply_dark_palette
    app = QApplication(sys.argv)
    _apply_dark_palette(app)
    app.setStyleSheet(QSS)
    shell = Shell()
    shell.show()
    return app.exec()
