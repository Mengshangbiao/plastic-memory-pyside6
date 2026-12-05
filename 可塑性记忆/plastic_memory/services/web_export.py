"""Build self-contained browser games without a Python/browser build dependency."""

from copy import deepcopy
import hashlib
import html
import json
import os
from pathlib import Path
import shutil
import tempfile
import uuid

from plastic_memory.constants import ASSET_CATS, AUDIO_EXTS, IMAGE_EXTS
from plastic_memory.core.graph import GraphModel, choice_tag_index, validate_game
from plastic_memory.services.project_io import _package_dir_name, send_folder_to_recycle


def web_package_path(project_path, dest_dir):
    return Path(dest_dir) / f"{_package_dir_name(project_path)}_网页游戏"


def export_web_package(project_path, model, dest_dir, *, overwrite=False, progress=None):
    """Export index.html + local scripts/assets; staging and rollback protect old exports."""
    project_path = Path(project_path).resolve()
    dest_dir = Path(dest_dir).resolve()
    final = web_package_path(project_path, dest_dir)
    assets = project_path.parent / "assets"
    if project_path.is_relative_to(final.resolve()):
        raise ValueError("导出目标不能包含当前工程，请换一个导出位置。")
    if dest_dir.is_relative_to(assets):
        raise ValueError("不能导出到正在复制的素材目录内。")
    if final.exists() and not overwrite:
        raise FileExistsError(str(final))
    data = deepcopy(model if isinstance(model, dict) else model.to_dict())
    graph = GraphModel()
    graph.load_dict(data)
    errors, warnings = validate_game(graph)
    if errors:
        raise ValueError("工程还不能游玩：\n" + "\n".join(errors))
    data = graph.to_dict()
    tags = choice_tag_index(graph)
    # Resolve legacy aliases in Python, using exactly the desktop's ambiguity rules.
    requirements = {}
    for nid, node in graph.nodes.items():
        if node["type"] == "选项":
            requirements[nid] = [next(iter(tags[tag])) if len(tags.get(tag, ())) == 1
                                 else None for tag in node.get("require", [])]
    title = _package_dir_name(project_path)
    opening = next(nid for nid, node in graph.nodes.items() if node["type"] == "开幕")
    identity = hashlib.sha256(f"{project_path}\0{title}\0{opening}".encode("utf-8")).hexdigest()[:24]
    data["web"] = {"version": 1, "title": title, "id": identity,
                   "requirements": requirements, "assets": {}}
    runtime = Path(__file__).resolve().parents[1] / "resources" / "web"
    fonts = runtime.parent / "fonts"
    files = []
    for category, _ in ASSET_CATS:
        source = assets / category
        if source.is_dir():
            for path in sorted(source.rglob("*")):
                if path.is_file() and path.suffix.lower() in AUDIO_EXTS | IMAGE_EXTS:
                    if not path.resolve().is_relative_to(assets.resolve()):
                        raise ValueError(f"素材指向工程目录外：{path.name}，请先复制到工程素材库。")
                    relative = path.relative_to(assets).as_posix()
                    files.append((path, relative))
                    data["web"]["assets"][relative] = "assets/" + relative

    def report(value, message):
        if progress is not None:
            progress(value, message)

    dest_dir.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=final.name + "-", suffix=".building", dir=dest_dir))
    previous = None
    try:
        report(0, "正在准备网页播放器……")
        for name in ("index.html", "player.css", "core.js", "player.js"):
            shutil.copy2(runtime / name, temporary / name)
        index = temporary / "index.html"
        index.write_text(index.read_text("utf-8").replace("{{TITLE}}", html.escape(title)), "utf-8")
        (temporary / "fonts").mkdir()
        for name in ("SmileySans-Oblique.ttf", "LICENSE-SmileySans.txt"):
            shutil.copy2(fonts / name, temporary / "fonts" / name)
        for i, (source, relative) in enumerate(files):
            report(5 + int(85 * i / max(1, len(files))), f"正在复制素材：{source.name}")
            target = temporary / "assets" / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        # Classic local scripts also work under file://, without fetch/CORS or a server.
        payload = json.dumps(data, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
        (temporary / "game-data.js").write_text("window.PLASTIC_GAME = " + payload + ";\n", "utf-8")
        (temporary / "游玩与部署说明.txt").write_text(
            f"《{title}》· 网页游戏\n\n"
            "本机游玩：用 Chrome、Edge、Firefox 或 Safari 打开 index.html，点「进入游戏」。\n"
            "分享：把整个文件夹压缩发给对方，解压后打开 index.html，无需安装 Python。\n"
            "在线发布：将整个文件夹上传到支持静态网页的网站空间，保留目录结构，入口为 index.html。\n"
            "此导出操作不会自动上传。网页游戏运行时不需要后端，也不会调用编辑器的 AI 接口。\n\n"
            "操作：点击画面 / 空格 / 回车推进；A 自动；F 倍速；H 隐藏对话；↑ 历史；Esc 关闭弹窗或返回标题。\n"
            "右上角菜单可存档、读档、跳过、调节音量/文字速度及全屏。选项需要手动选择。\n"
            "存档：三个槽位保存在当前浏览器，可在存读档窗口导出/导入 JSON 备份。\n"
            "浏览器禁止本地存储、隐私模式、清理数据或移动本地文件可能使存档丢失，请导出备份。\n"
            "声音：浏览器要求先点击进入游戏；若系统静音或音频格式不受支持，请检查设备和素材。\n"
            "手机：支持触摸，横屏游玩画面更大。\n"
            + ("\n工程提醒：\n" + "\n".join(warnings) + "\n" if warnings else ""), "utf-8-sig")
        report(95, "网页游戏已构建，正在完成导出……")
        if final.exists():
            if not overwrite:
                raise FileExistsError(str(final))
            previous = dest_dir / f"{final.name}-{uuid.uuid4().hex}.previous"
            os.replace(final, previous)
        try:
            os.replace(temporary, final)
        except Exception:
            if previous is not None:
                try:
                    os.replace(previous, final)
                except OSError as exc:
                    raise RuntimeError(f"替换失败，旧包仍保留在：{previous}；恢复失败：{exc}") from exc
            raise
    except Exception:
        # Only remove the staging directory created above, never a computed user path.
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    message = "网页游戏导出完成"
    if previous is not None:
        try:
            recycled = send_folder_to_recycle(previous)
        except Exception:
            recycled = False
        if not recycled:
            message = f"旧包已保留在：{previous}"
    report(100, message)
    return final
