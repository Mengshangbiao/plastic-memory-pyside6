"""Playable exports, recycle-bin operations, and project naming rules."""

from pathlib import Path
import os
import shutil
import sys
import tempfile
import uuid

from plastic_memory import paths
from plastic_memory.services.storage import save_json


PLAYER_EXE_NAMES = ("可塑性记忆_播放器.exe", "player.exe", "game.exe")


def find_player_exe():
    """找到能跑 --play 的播放器。

    · 打包后的主程序本身就是播放器（--play 启动只建游玩页，不建编辑器）；
    · 从源码运行时，允许旁边放一个 PyInstaller 打好的播放器。
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable)
    for name in PLAYER_EXE_NAMES:
        for base in (paths.resource_root(), paths.resource_root() / "player", paths.resource_root() / "dist",
                     paths.resource_root() / "dist" / "player"):
            p = base / name
            if p.is_file():
                return p
    return None


def _package_dir_name(project_path):
    name = Path(project_path).parent.name
    bad = set('\\/:*?"<>|')
    name = "".join("_" if c in bad else c for c in name).strip(" .")
    return name or "未命名回忆"


def _playable_readme(name, has_player):
    lines = [
        f"《{name}》· 可玩包",
        "",
        "怎么玩",
    ]
    if has_player:
        lines += ["    双击「启动游戏.bat」。", ""]
    else:
        lines += [
            "    这个包没有附带播放器（导出时是从源码运行的）。",
            "    用《可塑性记忆》打开 game\\project.json，点「试玩」即可；",
            "    或用打包后的程序运行：可塑性记忆.exe --play \"game\\project.json\"。",
            "",
        ]
    lines += [
        "操作",
        "    空格 / 回车 / 左键    推进对话（文字没打完时先补全）",
        "    F                     2 倍速",
        "    A                     自动播放（遇到选项会停）",
        "    H                     隐藏对话框，只看画面",
        "    ↑ 或右上「历史」       回看已经看过的对话",
        "    Ctrl+S / Ctrl+L       存档 / 读档（3 个槽位）",
        "    Esc                   退出游玩确认；结局读完后点「返回标题」重玩",
        "",
        "存档",
        "    在 game\\saves\\slot1~3.json；删掉 saves 里的文件就等于清空进度。",
        "",
        "说明",
        "    本包由《可塑性记忆》导出，存档只影响这个包。",
    ]
    return "\n".join(lines) + "\n"


def export_playable_package(project_path, model, dest_dir, *,
                            player_exe=None, overwrite=False, progress=None):
    """先构建新包再替换旧包，替换失败回滚；返回包目录。

    model 可为 GraphModel 或已捕获的工程字典。progress 接收 (百分比, 提示)。
    旧包只在新包就位后尝试移入回收站，失败则保留 .previous 备份。

    <名字>_可玩包/
        启动游戏.bat        （有播放器时）
        玩法说明.txt
        game/project.json
        game/assets/...
        game/saves/         （空，给玩家存档）
        play/game.exe       （可选：同源播放器）
        play/_internal/...  （PyInstaller 单目录形态）
    """
    project_path = Path(project_path).resolve()
    dest_dir = Path(dest_dir).resolve()
    name = _package_dir_name(project_path)
    final = dest_dir / f"{name}_可玩包"
    if final.exists() and not overwrite:
        raise FileExistsError(str(final))
    if project_path.is_relative_to(final.resolve()):
        raise ValueError("导出目标不能包含当前工程，请换一个导出位置。")
    assets_src = project_path.parent / "assets"
    player_exe = Path(player_exe).resolve() if player_exe is not None else None
    internal = player_exe.parent / "_internal" if player_exe is not None else None
    for source in (assets_src, internal):
        if source is not None and dest_dir.is_relative_to(source):
            raise ValueError("不能导出到正在复制的素材或播放器目录内。")
    if player_exe is not None and player_exe.is_relative_to(final.resolve()):
        raise ValueError("导出目标不能包含正在使用的播放器。")
    data = model if isinstance(model, dict) else model.to_dict()
    dest_dir.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f"{name}_可玩包-", suffix=".building", dir=dest_dir))
    previous = None

    def report(value, message):
        if progress is not None:
            progress(value, message)

    try:
        report(0, "正在准备导出……")
        total = sum(1 for source in (assets_src, internal)
                    if source is not None and source.is_dir()
                    for path in source.rglob("*") if path.is_file())
        total += int(player_exe is not None)
        copied = 0

        def copy_file(source, destination):
            nonlocal copied
            report(5 + int(85 * copied / max(1, total)),
                   f"正在复制：{Path(source).name}")
            result = shutil.copy2(source, destination)
            copied += 1
            return result

        game = tmp / "game"
        game.mkdir()
        save_json(game / "project.json", data, backup=False)
        if assets_src.is_dir():
            shutil.copytree(assets_src, game / "assets", copy_function=copy_file)
        else:
            (game / "assets").mkdir()
        (game / "saves").mkdir()

        if player_exe is not None:
            play = tmp / "play"
            play.mkdir()
            copy_file(player_exe, play / "game.exe")
            if internal.is_dir():
                shutil.copytree(internal, play / "_internal", copy_function=copy_file)

        (tmp / "玩法说明.txt").write_text(
            _playable_readme(name, player_exe is not None), "utf-8-sig")
        if player_exe is not None:
            (tmp / "启动游戏.bat").write_text(
                "@echo off\r\n"
                "cd /d \"%~dp0\"\r\n"
                "start \"\" \"play\\game.exe\" --play \"game\\project.json\"\r\n",
                "ascii")
        report(95, "新包已构建，正在完成导出……")
        if final.exists():
            if not overwrite:
                raise FileExistsError(str(final))
            previous = dest_dir / f"{name}_可玩包-{uuid.uuid4().hex}.previous"
            os.replace(final, previous)
        try:
            os.replace(tmp, final)
        except Exception:
            if previous is not None:
                try:
                    os.replace(previous, final)
                except OSError as exc:
                    raise RuntimeError(f"替换失败，旧包仍保留在：{previous}；恢复失败：{exc}") from exc
            raise
    except Exception:
        # tmp 由 mkdtemp 在明确的导出目录内创建，仅清理本次半成品。
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    message = "导出完成"
    if previous is not None:
        try:
            recycled = send_folder_to_recycle(previous)
        except Exception:
            recycled = False
        if not recycled:
            message = f"旧包已保留在：{previous}"
    report(100, message)
    return final


def send_to_recycle(path: Path) -> bool:
    """把文件或整个文件夹移入 Windows 回收站（可找回）。成功返回 True。

    用 SHFileOperationW + FOF_ALLOWUNDO 走系统回收站而不是直接删除，
    用户误删也能找回来；失败返回 False 且不动任何数据。
    """
    try:
        import ctypes
        from ctypes import wintypes

        class _SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND),
                        ("wFunc", ctypes.c_uint),
                        ("pFrom", ctypes.c_wchar_p),
                        ("pTo", ctypes.c_wchar_p),
                        ("fFlags", ctypes.c_ushort),
                        ("fAnyOperationsAborted", wintypes.BOOL),
                        ("hNameMappings", ctypes.c_void_p),
                        ("lpszProgressTitle", ctypes.c_wchar_p)]

        op = _SHFILEOPSTRUCTW()
        op.wFunc = 3                                        # FO_DELETE
        op.pFrom = str(path) + "\x00"                       # 需双 null 结尾
        op.fFlags = 0x40 | 0x10 | 0x4 | 0x400               # ALLOWUNDO|NOCONFIRM|SILENT|NOERRORUI
        result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
        return result == 0 and not op.fAnyOperationsAborted
    except Exception:
        return False


def send_folder_to_recycle(path: Path) -> bool:
    """兼容旧调用：文件夹版回收站删除。"""
    return send_to_recycle(path)


_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def project_name_error(name):
    """校验回忆文件夹名；合法返回空串，否则返回人话原因。"""
    name = str(name or "").strip()
    if not name:
        return "名字不能为空。"
    if len(name) > 60:
        return "名字太长（最多 60 个字）。"
    bad = set('\\/:*?"<>|') & set(name)
    if bad:
        return "名字里不能包含这些字符：" + "".join(sorted(bad))
    if any(ord(ch) < 32 for ch in name):
        return "名字里不能有换行/控制字符。"
    if name in (".", ".."):
        return "这个名字不能用。"
    if name.endswith("."):
        return "名字不能以点结尾。"
    if name.split(".")[0].upper() in _WINDOWS_RESERVED:
        return "这个名字是 Windows 的保留名，换一个吧。"
    return ""
