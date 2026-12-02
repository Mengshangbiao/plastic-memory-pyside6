"""Launch the exported BAT using Windows file association and click its UI.

Use only a disposable package copy; records native startup/play screenshots.
"""

import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import time

from PySide6.QtWidgets import QApplication

USER = ctypes.windll.user32
KERNEL = ctypes.windll.kernel32
CALLBACK = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
KERNEL.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
KERNEL.OpenProcess.restype = wintypes.HANDLE
KERNEL.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                            ctypes.POINTER(wintypes.DWORD)]
KERNEL.CloseHandle.argtypes = [wintypes.HANDLE]
USER.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                             ctypes.c_int, ctypes.c_int, wintypes.UINT]


def text(hwnd):
    buffer = ctypes.create_unicode_buffer(2000)
    USER.GetWindowTextW(hwnd, buffer, len(buffer))
    return buffer.value


def windows_for(exe):
    found = []
    @CALLBACK
    def visit(hwnd, _):
        pid = wintypes.DWORD()
        USER.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        process = KERNEL.OpenProcess(0x1000, False, pid.value)
        if process:
            buffer = ctypes.create_unicode_buffer(32768)
            length = wintypes.DWORD(len(buffer))
            okay = KERNEL.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(length))
            KERNEL.CloseHandle(process)
            if okay and Path(buffer.value) == exe and USER.IsWindowVisible(hwnd):
                found.append((hwnd, text(hwnd), pid.value))
        return True
    USER.EnumWindows(visit, 0)
    return found


def physical_click(x, y):
    USER.SetCursorPos(round(x), round(y))
    time.sleep(.1)
    USER.mouse_event(2, 0, 0, 0, 0)
    time.sleep(.07)
    USER.mouse_event(4, 0, 0, 0, 0)
    time.sleep(.3)


def stage_click(hwnd, x, y):
    rect = wintypes.RECT()
    USER.GetClientRect(hwnd, ctypes.byref(rect))
    origin = wintypes.POINT()
    USER.ClientToScreen(hwnd, ctypes.byref(origin))
    scale = min(rect.right / 1600, rect.bottom / 900)
    physical_click(origin.x + (rect.right - 1600 * scale) / 2 + x * scale,
                   origin.y + (rect.bottom - 900 * scale) / 2 + y * scale)


def dialog_button(hwnd, yes):
    rect = wintypes.RECT(); USER.GetClientRect(hwnd, ctypes.byref(rect))
    origin = wintypes.POINT(); USER.ClientToScreen(hwnd, ctypes.byref(origin))
    # The default Yes/No QMessageBox has the two buttons at its lower right.
    physical_click(origin.x + rect.right - (145 if yes else 55), origin.y + rect.bottom - 40)


def escape():
    USER.keybd_event(0x1B, 0, 0, 0)
    time.sleep(.05)
    USER.keybd_event(0x1B, 0, 2, 0)
    time.sleep(.4)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("package", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    exe = (args.package / "play/game.exe").resolve()
    result = {"package": str(args.package), "launcher": "Windows ShellExecute / BAT",
              "outside_source_tree": True, "status": "running"}
    hwnd = None
    try:
        os.chdir(args.package.parent)
        os.startfile(str((args.package / "启动游戏.bat").resolve()))
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            found = windows_for(exe)
            if found:
                hwnd, title, pid = found[0]
                break
            time.sleep(.2)
        else:
            raise RuntimeError("启动后未发现播放器窗口")
        if "Unhandled" in title:
            raise RuntimeError("播放器启动异常")
        USER.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
        USER.SetForegroundWindow(hwnd)
        time.sleep(3.5)
        result["foreground"] = int(USER.GetForegroundWindow())
        result["window"] = int(hwnd)
        client = wintypes.RECT(); USER.GetClientRect(hwnd, ctypes.byref(client))
        origin = wintypes.POINT(); USER.ClientToScreen(hwnd, ctypes.byref(origin))
        result["client"] = [origin.x, origin.y, client.right, client.bottom]
        app.primaryScreen().grabWindow(hwnd).save(str(args.output / "opening.png"))
        # Focus the native client before testing an action on its start button.
        stage_click(hwnd, 20, 20)
        stage_click(hwnd, 1230, 380)
        time.sleep(.6)
        stage_click(hwnd, 200, 850)  # complete first text
        time.sleep(.4)
        app.primaryScreen().grabWindow(hwnd).save(str(args.output / "playing.png"))
        # Use the actual top-right toolbar and native No/Yes buttons.
        rect = wintypes.RECT(); USER.GetClientRect(hwnd, ctypes.byref(rect))
        origin = wintypes.POINT(); USER.ClientToScreen(hwnd, ctypes.byref(origin))
        USER.SetCursorPos(origin.x + rect.right - 50, origin.y + 25)
        time.sleep(.6)
        stage_click(hwnd, 1514, 55)
        time.sleep(.3)
        found = windows_for(exe)
        dialog = next((h for h, title, _ in found if title == "退出游玩"), None)
        if dialog is None:
            # Escape uses the same confirmation when the toolbar is scaled differently.
            escape()
            dialog = next((h for h, title, _ in windows_for(exe) if title == "退出游玩"), None)
        if dialog is None:
            raise RuntimeError("未打开退出确认框")
        app.primaryScreen().grabWindow(dialog).save(str(args.output / "quit-dialog.png"))
        dialog_button(dialog, False)
        if any(title == "退出游玩" for _, title, _ in windows_for(exe)):
            raise RuntimeError("鼠标点击 No 后确认框未关闭")
        escape()
        dialog = next((h for h, title, _ in windows_for(exe) if title == "退出游玩"), None)
        if dialog is None:
            raise RuntimeError("再次打开退出确认失败")
        dialog_button(dialog, True)
        time.sleep(.5)
        if windows_for(exe):
            raise RuntimeError("鼠标点击 Yes 后未退出播放器")
        result.update({"window_title": title, "pid": pid, "native_window": True,
                       "opening_screenshot": True, "playing_screenshot": True,
                       "quit_no_mouse": True, "quit_yes_mouse": True, "status": "passed"})
    except Exception as exc:
        result.update(status="failed", error=str(exc))
    finally:
        # Close only windows owned by this exact disposable executable.
        for handle, title, _ in windows_for(exe):
            USER.SetWindowPos(handle, -2, 0, 0, 0, 0, 0x0001 | 0x0002)
            USER.PostMessageW(handle, 0x0010, 0, 0)
        (args.output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
