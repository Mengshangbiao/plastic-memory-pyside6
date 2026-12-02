"""Standalone player: no editor entry, development settings, or AI credentials."""

from pathlib import Path
import sys

from plastic_memory.app import run_player
from plastic_memory.qt import QApplication, QMessageBox


def main():
    args = sys.argv[1:]
    if args[:1] == ["--verify-project"] and len(args) == 3:
        from plastic_memory.testing.release_check import verify_project
        return verify_project(Path(args[1]), Path(args[2]))
    if args[:1] == ["--play"]:
        args = args[1:]
    target = Path(args[0]) if args else Path(sys.executable).parent.parent / "game" / "project.json"
    if not target.exists():
        app = QApplication.instance() or QApplication([])
        QMessageBox.warning(None, "找不到游戏", "请从可玩包中的「启动游戏.bat」启动，或传入 project.json。")
        return 2
    return run_player(target)


if __name__ == "__main__":
    raise SystemExit(main())
