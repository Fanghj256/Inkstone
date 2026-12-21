"""运行路径在 .env 加载后按需解析。查询路径本身不创建目录。"""

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATE_NAME = "feishu_state.json"


_PATH_VARS = {"HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "XDG_DATA_HOME", "TEMP", "TMP"}
_VARIABLE = re.compile(r"\$\{(\w+)\}|\$(\w+)|%(\w+)%")


def _setting(name):
    value = os.environ.get(name, "").strip()
    if len(value) >= 2 and value[0] in "'\"" and value[0] == value[-1]:
        value = value[1:-1].strip()
    return value


def _expand(match):
    name = next(group for group in match.groups() if group)
    if os.name == "nt":
        name = name.upper()
    if name not in _PATH_VARS or not Path(_setting(name)).is_absolute():
        raise ValueError("INKSTONE_DATA_DIR 只能引用已设置的绝对路径变量，请检查配置。")
    return _setting(name)


def display(path):
    text = str(path)
    for key in ("TOKEN", "FEISHU_APP_SECRET"):
        secret = _setting(key)
        if secret:
            text = text.replace(secret, "***")
    return text


def data_dir():
    custom = _setting("INKSTONE_DATA_DIR")
    if custom:
        return (ROOT / Path(_VARIABLE.sub(_expand, custom)).expanduser()).resolve()
    if sys.platform == "win32":
        local = _setting("LOCALAPPDATA")
        base = Path(local) if Path(local).is_absolute() else Path.home() / "AppData/Local"
        return base / "Inkstone"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Inkstone"
    xdg = _setting("XDG_DATA_HOME")
    return (Path(xdg) if Path(xdg).is_absolute() else Path.home() / ".local/share") / "inkstone"


def log_file():
    raw = _setting("LOG_FILE")
    if raw.lower() in {"0", "off", "false", "none"}:
        return None
    return Path(raw).absolute() if raw else data_dir() / "inbox.log"


def show_paths():
    print(f"运行数据目录：{display(data_dir())}", flush=True)
    print(f"日志文件：{display(log_file() or '已关闭文件日志')}", flush=True)
