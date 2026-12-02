"""Atomic JSON persistence and application settings."""

from pathlib import Path
import json
import os
import shutil

from plastic_memory import paths
from plastic_memory.diagnostics import _trace


def atomic_write_text(path, text, *, backup=False):
    """把文本原子地写到 path：先写同目录临时文件，再 os.replace 顶替。

    · 写到一半崩溃/断电，最多留下一个 .tmp，原文件仍是完整的上一版；
    · backup=True 时，覆盖前把现有文件复制成「<文件名>.bak」留上一版；
    · 失败会抛异常，由调用方提示——但现有文件不会被写坏。
    """
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise OSError(f"无法创建目录 {path.parent}: {e}") from e

    if backup and path.exists():
        try:
            shutil.copy2(path, path.with_name(path.name + ".bak"))
        except (OSError, shutil.Error) as e:
            _trace(f"备份文件失败 {path}: {e}")
            # 备份失败不阻止写入，继续执行

    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except (OSError, IOError) as e:
        # 清理临时文件
        try:
            tmp.unlink()
        except OSError:
            pass
        # 保留原异常类型（PermissionError / FileNotFoundError…），调用方仍能区分
        raise type(e)(f"无法写入文件 {path}: {e}") from e


def save_json(path, data, *, backup=True):
    """工程/存档统一落盘入口：UTF-8 + 缩进 2 + 原子写。"""
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2),
                      backup=backup)


DEFAULT_SETTINGS = {
    "vol_game": 70, "vol_voice": 80, "vol_bgm": 60,
    "text_speed": 50, "fullscreen": False,
}


def load_settings():
    """读 settings.json；不存在/读坏都退回默认值，不拦启动。"""
    try:
        settings_path = paths.settings_file()
        if settings_path.exists():
            data = json.loads(settings_path.read_text("utf-8"))
            if isinstance(data, dict):
                return data
            else:
                _trace(f"settings.json 格式不是字典，使用默认值")
    except (OSError, IOError) as e:
        _trace(f"无法读取 settings.json: {e}")
    except json.JSONDecodeError as e:
        _trace(f"settings.json JSON 格式错误 (行 {e.lineno}, 列 {e.colno}): {e.msg}")
    return dict(DEFAULT_SETTINGS)


def save_settings(settings):
    """保存设置；失败抛给调用方，避免界面把未落盘的设置当作成功。"""
    save_json(paths.settings_file(), settings, backup=False)
    return True
