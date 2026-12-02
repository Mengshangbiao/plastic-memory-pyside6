"""Export the tested Workshop copy; leave the working project untouched."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from plastic_memory.core.graph import GraphModel, validate_game
from plastic_memory.services.project_io import export_playable_package, find_player_exe


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--replace", action="store_true", help="Replace an existing generated package")
    args = parser.parse_args()
    source = ROOT / "projects/七秒工坊/project.json"
    original = source.read_bytes()
    player = find_player_exe()
    if player is None:
        raise RuntimeError("先在独立构建环境运行 tools/build_player.py")
    old = "乱数能连好几条，但只能连事件"
    new = "乱数能连好几条，可以连事件或结局"
    text = original.decode("utf-8")
    if old not in text and new not in text:
        raise RuntimeError("教程台词已变化，请检查新规则应更新的位置")
    data = json.loads(text.replace(old, new))
    model = GraphModel()
    dropped = model.load_dict(data)
    errors, warnings = validate_game(model)
    if dropped or errors:
        raise RuntimeError(f"导出副本校验失败：{dropped}, {errors}")
    with TemporaryDirectory(prefix="workshop_release_", dir=ROOT / ".temp") as staging:
        game = Path(staging) / "七秒工坊"
        game.mkdir()
        (game / "project.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
        shutil.copytree(source.parent / "assets", game / "assets")
        package = export_playable_package(game / "project.json", data, ROOT / "dist" / "已导出作品",
                                          player_exe=player, overwrite=args.replace)
        outline = (source.parent / "故事线.md").read_text("utf-8").replace(old, new)
        (package / "game/故事线.md").write_text(outline, "utf-8")
    if source.read_bytes() != original:
        raise RuntimeError("导出期间原工程发生变化，请重新确认版本")
    files = sorted(p for p in package.rglob("*") if p.is_file())
    forbidden = [p for p in files if p.name == "settings.json" or ".ai" in p.relative_to(package).parts
                 or p.suffix.lower() in (".env", ".key")]
    if forbidden:
        raise RuntimeError("发布包包含开发配置")
    # Compare configured secret values without ever writing them to logs/evidence.
    secrets = []
    def collect(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if any(s in key.lower() for s in ("key", "token", "secret")) and isinstance(child, str) and len(child) >= 8:
                    secrets.append(child.encode("utf-8"))
                collect(child)
        elif isinstance(value, list):
            for child in value:
                collect(child)
    collect(json.loads((ROOT / "settings.json").read_text("utf-8")))
    for path in files:
        content = path.read_bytes()
        if any(secret in content for secret in secrets):
            raise RuntimeError("发布包检测到配置中的密钥，不可交付")
    evidence = {"package": str(package), "player": str(player),
                "source_sha256": hashlib.sha256(original).hexdigest(),
                "player_sha256": hashlib.sha256(player.read_bytes()).hexdigest(),
                "files": len(files), "bytes": sum(p.stat().st_size for p in files),
                "nodes": len(model.nodes), "edges": len(model.edges),
                "validation": {"errors": errors, "warnings": warnings},
                "source_unchanged": True, "tutorial_updated": True,
                "development_config_absent": True, "configured_secret_scan": "passed",
                "saves_empty": not any((package / "game/saves").iterdir())}
    (ROOT / ".temp/repair-export.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps(evidence, ensure_ascii=False))


if __name__ == "__main__":
    main()
