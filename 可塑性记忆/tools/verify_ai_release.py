"""Explicit live writer/director verification; never changes the source project."""

import json
from pathlib import Path
import sys
import time
import argparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from plastic_memory import paths
from plastic_memory.ai.client import ai_chat, OUTLINE_SYSTEM
from plastic_memory.ai.config import ai_role_cfg
from plastic_memory.ai.director import build_asset_catalog, compile_director_plan, director_system_prompt
from plastic_memory.ai.workers import DirectorWorker
from plastic_memory.core.graph import GraphModel
from PySide6.QtCore import QCoreApplication
from plastic_memory.services.assets import AssetManager


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--role", choices=("writer", "director"))
    args = parser.parse_args()
    # No configuration is copied into evidence or release folders.
    settings = json.loads((ROOT / "settings.json").read_text("utf-8"))
    source = ROOT / "projects" / "七秒工坊" / "project.json"
    destination = ROOT / ".temp" / "repair-live-ai"
    destination.mkdir(parents=True, exist_ok=True)
    result_file = destination / "result.json"
    results = json.loads(result_file.read_text("utf-8")) if result_file.exists() else {}
    secrets = [ai_role_cfg(settings, role).get("key", "") for role in ("writer", "director", "painter")]

    def safe(text):
        for secret in secrets:
            if secret:
                text = text.replace(secret, "[redacted]")
        return text

    with paths.use_data_root(destination):
        for role in ((args.role,) if args.role else ("writer", "director")):
            started = time.monotonic()
            cfg = ai_role_cfg(settings, role)
            record = {"provider": cfg["provider"], "model": cfg["model"]}
            try:
                if role == "writer":
                    text, _ = ai_chat(settings,
                        "写一份很短的视觉小说故事线：七秒记忆的工坊店主和两位讲解员，"
                        "一个选择，两条互斥路线，分别到两个结局。控制在800字内，保留标准事件、变化、选项格式。",
                        OUTLINE_SYSTEM, role="writer", max_tokens=4096, timeout=120)
                    if not text.strip():
                        raise RuntimeError("返回正文为空")
                    (destination / "writer-outline.md").write_text(safe(text), "utf-8")
                    record.update(status="passed", characters=len(text))
                else:
                    model = GraphModel(); model.load_dict(json.loads(source.read_text("utf-8")))
                    catalog = build_asset_catalog(model, AssetManager(source))
                    outline = source.with_name("故事线.md").read_text("utf-8")
                    worker = DirectorWorker(settings, outline, director_system_prompt(catalog), catalog)
                    plans, failures = [], []
                    worker.ok.connect(lambda p, _: plans.append(p)); worker.fail.connect(failures.append)
                    worker.run()
                    if not plans:
                        raise RuntimeError("\n".join(failures) or "没有返回导演方案")
                    compiled = compile_director_plan(plans[0], catalog, source_text=outline)
                    (destination / "director-plan.json").write_text(
                        safe(json.dumps(plans[0], ensure_ascii=False, indent=2)), "utf-8")
                    record.update(status="passed" if not compiled["errors"] else "failed",
                                  errors=compiled["errors"], nodes=len(compiled["nodes"]),
                                  choices=sum(n["type"] == "选项" for n in compiled["nodes"]),
                                  endings=sum(n["type"] == "结局" for n in compiled["nodes"]))
            except Exception as exc:
                record.update(status="failed", error=safe(str(exc)))
            record["seconds"] = round(time.monotonic() - started, 2)
            results[role] = record
            (destination / "result.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), "utf-8")
            print(json.dumps({role: record}, ensure_ascii=False), flush=True)
    return 0 if all(r["status"] == "passed" for r in results.values()) else 1


if __name__ == "__main__":
    app = QCoreApplication([])
    raise SystemExit(main())
