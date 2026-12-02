"""Build a reproducible Windows player from this checkout (run in the build venv)."""

from pathlib import Path
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    # Build dependency resolution must not collect unrelated DLLs from tools on
    # the caller's PATH (e.g. Poppler's incompatible icuuc.dll shadows Windows ICU).
    environment = {key: value for key, value in os.environ.items()
                   if key.upper() not in ("PATH", "PYTHONPATH", "PYTHONHOME")}
    windows = Path(os.environ["SystemRoot"])
    environment["PATH"] = os.pathsep.join(map(str, (
        Path(sys.executable).parent, windows / "System32", windows)))
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--windowed",
        "--name", "player", "--distpath", str(ROOT / "dist"),
        "--workpath", str(ROOT / ".temp" / "player-build"),
        "--specpath", str(ROOT / ".temp"), "--paths", str(ROOT),
        # 内置字体（得意黑）随包分发：舞台文字靠它绘制，缺失会回落系统字体
        "--add-data", f"{ROOT / 'plastic_memory' / 'resources'}{os.pathsep}plastic_memory/resources",
        "--exclude-module", "tkinter", "--exclude-module", "rembg",
        "--exclude-module", "onnxruntime", "--exclude-module", "PySide6.QtWebEngineCore",
        "--exclude-module", "PySide6.QtWebEngineWidgets",
        str(ROOT / "tools" / "player_entry.py"),
    ], cwd=ROOT, env=environment, check=True)


if __name__ == "__main__":
    main()
