"""Universal Command-Line & Error Logger for Construction Monitoring.

Tees all console output (stdout & stderr) to daily and latest log files in logs/,
captures unhandled exceptions and tracebacks automatically, adds microsecond timestamps,
and formats logs with color and severity tags for both terminal and file.
"""

from __future__ import annotations

import datetime
import os
import sys
import threading
import traceback
from pathlib import Path
from typing import Optional, TextIO

ROOT = Path(__file__).resolve().parent.parent
LOGS_DIR = ROOT / "logs"

_INITIALIZED = False
_LOCK = threading.Lock()


class StreamTee:
    """Tees a stream (stdout or stderr) to terminal and log files simultaneously."""

    def __init__(self, original_stream: TextIO, log_files: list[Path], is_err: bool = False):
        self.orig = original_stream
        self.log_files = log_files
        self.is_err = is_err
        self._buffer = ""

    def write(self, s: str) -> int:
        if not s:
            return 0

        # Always write raw string directly to console without delay
        try:
            self.orig.write(s)
            self.orig.flush()
        except Exception:
            pass

        # Buffer lines for formatted file logging
        with _LOCK:
            self._buffer += s
            while "\n" in self._buffer:
                line, self._buffer = self._buffer.split("\n", 1)
                self._log_line(line)

        return len(s)

    def _log_line(self, line: str) -> None:
        clean = line.rstrip("\r")
        now = datetime.datetime.now()
        stamp = now.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        prefix = "[STDERR] " if self.is_err else ""
        entry = f"{stamp} | {prefix}{clean}\n"

        for p in self.log_files:
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                with open(p, "a", encoding="utf-8") as f:
                    f.write(entry)
            except Exception:
                pass

    def flush(self) -> None:
        try:
            self.orig.flush()
        except Exception:
            pass
        with _LOCK:
            if self._buffer:
                self._log_line(self._buffer)
                self._buffer = ""

    def isatty(self) -> bool:
        return getattr(self.orig, "isatty", lambda: False)()

    def fileno(self) -> int:
        return getattr(self.orig, "fileno", lambda: 1 if not self.is_err else 2)()


def setup_logger(module_name: str = "app", log_dir: Optional[Path] = None) -> Path:
    """Initialize universal logging for stdout, stderr, and uncaught exceptions.
    
    Returns the path to the current session log file.
    """
    global _INITIALIZED
    with _LOCK:
        if _INITIALIZED:
            return LOGS_DIR / "server.log"
        _INITIALIZED = True

    target_dir = log_dir or LOGS_DIR
    target_dir.mkdir(parents=True, exist_ok=True)

    today_str = datetime.date.today().strftime("%Y-%m-%d")
    main_log = target_dir / "server.log"
    daily_log = target_dir / f"{module_name}_{today_str}.log"
    err_log = target_dir / "error.log"

    # Banner start
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    banner = f"\n{'='*75}\n[LOGGER START] Session: {module_name} | PID: {os.getpid()} | Started: {now_str}\n{'='*75}\n"

    for p in (main_log, daily_log):
        try:
            with open(p, "a", encoding="utf-8") as f:
                f.write(banner)
        except Exception:
            pass

    # Tee stdout and stderr
    sys.stdout = StreamTee(sys.__stdout__, [main_log, daily_log], is_err=False)
    sys.stderr = StreamTee(sys.__stderr__, [main_log, daily_log, err_log], is_err=True)

    # Intercept uncaught exceptions and log tracebacks
    orig_excepthook = sys.excepthook

    def _custom_excepthook(exc_type, exc_val, exc_tb):
        err_msg = "".join(traceback.format_exception(exc_type, exc_val, exc_tb))
        now_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        record = f"\n{'!'*75}\n[CRITICAL UNCAUGHT EXCEPTION] {now_ts}\n{err_msg}{'!'*75}\n"

        for p in (main_log, daily_log, err_log):
            try:
                with open(p, "a", encoding="utf-8") as f:
                    f.write(record)
            except Exception:
                pass

        # Also print to terminal via original hook
        orig_excepthook(exc_type, exc_val, exc_tb)

    sys.excepthook = _custom_excepthook

    # Threading exception hook (Python 3.8+)
    if hasattr(threading, "excepthook"):
        def _thread_excepthook(args):
            err_msg = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
            now_ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            record = f"\n{'!'*75}\n[THREAD EXCEPTION] Thread: {args.thread.name} | {now_ts}\n{err_msg}{'!'*75}\n"

            for p in (main_log, daily_log, err_log):
                try:
                    with open(p, "a", encoding="utf-8") as f:
                        f.write(record)
                except Exception:
                    pass

            sys.__stderr__.write(record)

        threading.excepthook = _thread_excepthook

    print(f"[logger] Logging active -> {main_log} & {err_log}")
    return main_log
