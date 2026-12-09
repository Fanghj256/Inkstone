"""Windows 安全的轮转日志工具。

由 Python 进程自己独占 `inbox.log` 并做大小轮转，避免外部 `cmd /c ... >> inbox.log`
长期占用文件句柄导致 Windows 上 `RotatingFileHandler` 轮转报 `PermissionError`。
"""

import atexit
import logging
import logging.handlers
import sys
import threading
import time
from pathlib import Path

DEFAULT_MAX_BYTES = 5 * 1024 * 1024
DEFAULT_BACKUP_COUNT = 3

_active_lock = threading.Lock()
_active_handle = None


class _SafeRotatingFileHandler(logging.handlers.RotatingFileHandler):
    """写日志出错时静默吞掉，绝不回写 sys.stderr 造成递归。"""

    def handleError(self, record):  # noqa: N802
        pass


class _TeeStream:
    """线程安全地把 stdout/stderr 同时写向原控制台流和轮转文件处理器。"""

    def __init__(self, orig, handler, lock):
        self._orig = orig
        self._handler = handler
        self._lock = lock
        self._buf = ""
        self._closed = False

    @property
    def encoding(self):
        return getattr(self._orig, "encoding", None) or "utf-8"

    @property
    def errors(self):
        return getattr(self._orig, "errors", None) or "replace"

    def writable(self):
        return True

    def isatty(self):
        if self._orig is None:
            return False
        try:
            return bool(self._orig.isatty())
        except Exception:  # noqa: BLE001
            return False

    def _emit_line(self, line):
        # 保留空行；给没有 `[` 前缀且非缩进的行补上时间戳，既干净又方便排查。
        if line and not line.startswith("[") and not line[0].isspace():
            formatted = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {line}"
        else:
            formatted = line
        try:
            record = logging.LogRecord(
                "inkstone", logging.INFO, "", 0, formatted, (), None,
            )
            self._handler.emit(record)
        except Exception:  # noqa: BLE001
            pass

    def write(self, text):
        if not text:
            return 0
        if not isinstance(text, str):
            text = str(text)

        if self._orig is not None:
            try:
                self._orig.write(text)
            except Exception:  # noqa: BLE001
                pass

        with self._lock:
            if not self._closed:
                self._buf += text
                while "\n" in self._buf:
                    line, self._buf = self._buf.split("\n", 1)
                    self._emit_line(line.rstrip("\r"))

        return len(text)

    def writelines(self, lines):
        for line in lines:
            self.write(line)

    def flush(self):
        if self._orig is not None:
            try:
                self._orig.flush()
            except Exception:  # noqa: BLE001
                pass
        with self._lock:
            if not self._closed:
                try:
                    self._handler.flush()
                except Exception:  # noqa: BLE001
                    pass

    def flush_pending(self):
        """在 teardown 时把最后一行没有换行的缓冲落盘。"""
        with self._lock:
            if self._buf:
                line = self._buf.rstrip("\r")
                self._buf = ""
                if not self._closed:
                    self._emit_line(line)
            self._closed = True

    def __getattr__(self, name):
        if self._orig is not None:
            return getattr(self._orig, name)
        raise AttributeError(name)


class LogHandle:
    """持有已安装的轮转日志状态，支持手动 teardown() 或 with 上下文清理。"""

    def __init__(self, handler, lock, orig_stdout, orig_stderr, out_tee, err_tee):
        self.handler = handler
        self._lock = lock
        self._orig_stdout = orig_stdout
        self._orig_stderr = orig_stderr
        self._out_tee = out_tee
        self._err_tee = err_tee
        self._torn_down = False

    def teardown(self):
        global _active_handle
        with _active_lock:
            if self._torn_down:
                return
            self._torn_down = True
            if _active_handle is self:
                _active_handle = None

        try:
            atexit.unregister(self.teardown)
        except Exception:  # noqa: BLE001
            pass

        self._out_tee.flush_pending()
        self._err_tee.flush_pending()

        if sys.stdout is self._out_tee:
            sys.stdout = self._orig_stdout
        if sys.stderr is self._err_tee:
            sys.stderr = self._orig_stderr

        with self._lock:
            try:
                self.handler.flush()
            except Exception:  # noqa: BLE001
                pass
            try:
                self.handler.close()
            except Exception:  # noqa: BLE001
                pass

    close = teardown

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.teardown()
        return False


def setup_file_logging(
    log_path,
    max_bytes=DEFAULT_MAX_BYTES,
    backup_count=DEFAULT_BACKUP_COUNT,
):
    """开启按大小轮转的文件日志，并把 stdout/stderr 同步写入控制台与日志文件。"""
    global _active_handle

    teardown()

    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    handler = _SafeRotatingFileHandler(
        str(path),
        maxBytes=max_bytes,
        backupCount=backup_count,
        encoding="utf-8",
        errors="replace",
    )
    handler.setFormatter(logging.Formatter("%(message)s"))

    lock = threading.Lock()
    orig_stdout = sys.stdout
    orig_stderr = sys.stderr
    out_tee = _TeeStream(orig_stdout, handler, lock)
    err_tee = _TeeStream(orig_stderr, handler, lock)

    sys.stdout = out_tee
    sys.stderr = err_tee

    handle = LogHandle(handler, lock, orig_stdout, orig_stderr, out_tee, err_tee)
    with _active_lock:
        _active_handle = handle
    atexit.register(handle.teardown)
    return handle


def teardown():
    """关闭当前激活的轮转日志并恢复 sys.stdout / sys.stderr。"""
    with _active_lock:
        handle = _active_handle
    if handle is not None:
        handle.teardown()
