"""Playable exports, recycle-bin operations, and project naming rules."""

from pathlib import Path
import os
import shutil
import sys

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
        for base in (paths.resource_root(), paths.resource_root() / "player", paths.resource_root() / "dist"):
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
        "    Esc                   回到标题；也可以直接关窗口",
        "",
        "存档",
        "    在 game\\saves\\slot1~3.json；删掉 saves 里的文件就等于清空进度。",
        "",
        "说明",
        "    本包由《可塑性记忆》导出，存档只影响这个包。",
    ]
    return "\n".join(lines) + "\n"


def export_playable_package(project_path, model, dest_dir, *,
                            player_exe=None, overwrite=False):
    """把工程导出成可玩包，返回包目录；失败会清掉半成品再抛异常。

    <名字>_可玩包/
        启动游戏.bat        （有播放器时）
        玩法说明.txt
        game/project.json
        game/assets/...
        game/saves/         （空，给玩家存档）
        play/game.exe       （可选：同源播放器）
        play/_internal/...  （PyInstaller 单目录形态）
    """
    project_path = Path(project_path)
    dest_dir = Path(dest_dir)
    name = _package_dir_name(project_path)
    final = dest_dir / f"{name}_可玩包"
    if final.exists():
        if not overwrite:
            raise FileExistsError(str(final))
        if not send_folder_to_recycle(final):
            shutil.rmtree(final)
    dest_dir.mkdir(parents=True, exist_ok=True)
    tmp = dest_dir / f"{name}_可玩包.building"
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        game = tmp / "game"
        game.mkdir()
        save_json(game / "project.json", model.to_dict(), backup=False)
        assets_src = project_path.parent / "assets"
        if assets_src.is_dir():
            shutil.copytree(assets_src, game / "assets")
        else:
            (game / "assets").mkdir()
        (game / "saves").mkdir()

        if player_exe is not None:
            player_exe = Path(player_exe)
            play = tmp / "play"
            play.mkdir()
            shutil.copy2(player_exe, play / "game.exe")
            internal = player_exe.parent / "_internal"
            if internal.is_dir():
                shutil.copytree(internal, play / "_internal")

        (tmp / "玩法说明.txt").write_text(
            _playable_readme(name, player_exe is not None), "utf-8-sig")
        if player_exe is not None:
            (tmp / "启动游戏.bat").write_text(
                "@echo off\r\n"
                "cd /d \"%~dp0\"\r\n"
                "start \"\" \"play\\game.exe\" --play \"game\\project.json\"\r\n",
                "ascii")
        os.replace(tmp, final)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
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
        return ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) == 0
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
