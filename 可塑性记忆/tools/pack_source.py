"""打一个干净的源码包，用来发 GitHub。

只收代码、测试、工具、文档和入口脚本；工程存档、素材、dist、.temp、.vendor
这些本地的东西一律不进包，图片和音频也不进（文档里的截图在仓库里看）。
"""

from __future__ import annotations

import argparse
import zipfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

INCLUDE = [
    "plastic_memory",
    "tests",
    "tools",
    "docs",
    "可塑性记忆.py",
    "README.md",
    "requirements.txt",
    "requirements-optional.txt",
]
SKIP_DIRS = {"__pycache__", ".vendor", ".temp", ".probe", ".pytest_cache", "dist", "models"}
SKIP_SUFFIXES = {
    ".pyc", ".pyo", ".log",
    ".png", ".jpg", ".jpeg", ".gif", ".webp",
    ".mp3", ".wav", ".ogg", ".m4a", ".flac",
}


def iter_files():
    for name in INCLUDE:
        path = ROOT / name
        if path.is_file():
            yield path
            continue
        for item in path.rglob("*"):
            if not item.is_file():
                continue
            if SKIP_DIRS & set(item.parts):
                continue
            if item.suffix.lower() in SKIP_SUFFIXES:
                continue
            yield item


def main() -> int:
    parser = argparse.ArgumentParser(description="打源码包")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    out = args.out or ROOT / "dist" / f"plastic-memory-source-{date.today():%Y%m%d}.zip"
    files = sorted(iter_files())
    total = 0
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for item in files:
            data = item.read_bytes()
            total += len(data)
            zf.write(item, Path("plastic-memory") / item.relative_to(ROOT))
    print(
        f"{len(files)} 个文件，原始 {total / 1048576:.2f} MB → "
        f"{out}（{out.stat().st_size / 1048576:.2f} MB）"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
