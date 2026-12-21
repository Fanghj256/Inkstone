"""运行路径在 .env 加载后按需解析。查询路径本身不创建目录。"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATE_NAME = "feishu_state.json"


def data_dir():
    custom = os.environ.get("INKSTONE_DATA_DIR", "").strip()
    if custom:
        return (ROOT / Path(os.path.expandvars(custom)).expanduser()).resolve()
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local) if local else Path.home() / "AppData/Local"
        return base / "Inkstone"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Inkstone"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    return (Path(xdg) if xdg else Path.home() / ".local/share") / "inkstone"


def log_file():
    raw = os.environ.get("LOG_FILE", "").strip()
    if raw.lower() in {"0", "off", "false", "none"}:
        return None
    return Path(raw).absolute() if raw else data_dir() / "inbox.log"


def show_paths():
    print(f"运行数据目录：{data_dir()}", flush=True)
    print(f"日志文件：{log_file() or '已关闭文件日志'}", flush=True)
