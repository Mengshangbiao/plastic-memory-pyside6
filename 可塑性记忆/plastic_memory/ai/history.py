"""Project-local AI conversations and image inputs."""

from hashlib import sha256
from pathlib import Path
import base64
import json

from plastic_memory.qt import QImageReader
from plastic_memory.services.storage import save_json


REFERENCE_LIMIT = 3
REFERENCE_MIME = {b"png": "image/png", b"jpeg": "image/jpeg",
                  b"jpg": "image/jpeg", b"webp": "image/webp"}


def reference_mime(path):
    path = Path(path)
    if path.stat().st_size > 10_000_000:
        raise ValueError(f"{path.name} 超过 10 MB。")
    reader = QImageReader(str(path))
    reader.setDecideFormatFromContent(True)
    mime = REFERENCE_MIME.get(bytes(reader.format()))
    size = reader.size()
    short, long = sorted((size.width(), size.height()))
    if not mime or short < 1:
        raise ValueError(f"{path.name} 不是可读取的 PNG、JPEG 或 WebP。")
    if long > 8000 or long > short * 10:
        raise ValueError(f"{path.name} 的长边超过 8000 像素，或宽高比超过 10:1。")
    return mime


def reference_data_url(path):
    mime = reference_mime(path)
    data = base64.b64encode(Path(path).read_bytes()).decode("ascii")
    return f"data:{mime};base64,{data}"


class ProjectAIHistory:
    def __init__(self, project_dir, role):
        self.project_dir = Path(project_dir).resolve()
        self.path = self.project_dir / ".ai" / f"{role}.json"

    def load(self):
        try:
            data = json.loads(self.path.read_text("utf-8"))
        except FileNotFoundError:
            return {}, ""
        except (ValueError, OSError):
            return {}, "无法读取之前的 AI 对话，原记录已保留。"
        if not isinstance(data, dict) or data.get("version") != 1:
            return {}, "无法读取此版本的 AI 对话，原记录已保留。"
        return data, ""

    def save(self, data):
        save_json(self.path, {"version": 1, **data}, backup=False)

    def resolve(self, relative):
        if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
            return None
        try:
            path = (self.project_dir / relative).resolve()
        except (OSError, ValueError, RuntimeError):
            return None
        return path if path.is_relative_to(self.project_dir) else None

    def relative(self, path):
        return Path(path).resolve().relative_to(self.project_dir).as_posix()

    def import_reference(self, source):
        source = Path(source)
        mime = reference_mime(source)
        blob = source.read_bytes()
        digest = sha256(blob).hexdigest()
        suffix = "." + mime.split("/")[1]
        folder = self.path.parent / "references"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / (digest + suffix)
        if not target.is_file():
            temp = target.with_suffix(".tmp")
            try:
                temp.write_bytes(blob)
                temp.replace(target)
            finally:
                temp.unlink(missing_ok=True)
        return {"path": self.relative(target), "label": source.name}
