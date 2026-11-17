"""Crash reporting initialized explicitly by the application entry point."""

import datetime
import sys

from plastic_memory import paths


_CRASH_STREAM = None


def _install_crash_log():
    """把未捕获异常与致命崩溃写进 crash.log（pythonw 没有控制台也能留证据）。"""
    global _CRASH_STREAM
    try:
        import faulthandler
        import threading
        import traceback
        path = paths.data_root() / "crash.log"
        if path.is_file() and path.stat().st_size > 1_500_000:
            try:
                path.replace(path.with_name("crash.old.log"))
            except OSError:
                pass
        _CRASH_STREAM = open(path, "a", encoding="utf-8", buffering=1)
        faulthandler.enable(_CRASH_STREAM, all_threads=True)

        def _hook(exc_type, exc, tb):
            try:
                _CRASH_STREAM.write(
                    f"\n=== {datetime.datetime.now().isoformat()} 未捕获异常 ===\n")
                traceback.print_exception(exc_type, exc, tb, file=_CRASH_STREAM)
                _CRASH_STREAM.flush()
            except Exception:
                pass

        def _thread_hook(args):
            try:
                _CRASH_STREAM.write(
                    f"\n=== {datetime.datetime.now().isoformat()} "
                    f"线程异常 {args.thread.name if args.thread else ''} ===\n")
                traceback.print_exception(args.exc_type, args.exc_value,
                                          args.exc_traceback, file=_CRASH_STREAM)
                _CRASH_STREAM.flush()
            except Exception:
                pass

        sys.excepthook = _hook
        threading.excepthook = _thread_hook
    except Exception:
        _CRASH_STREAM = None


def _trace(msg):
    """轻量步骤日志：只在 crash.log 里留最近几步，便于定位原生崩溃。"""
    if _CRASH_STREAM is None:
        return
    try:
        _CRASH_STREAM.write(
            f"[trace {datetime.datetime.now().strftime('%H:%M:%S.%f')[:-3]}] {msg}\n")
        _CRASH_STREAM.flush()
    except Exception:
        pass
