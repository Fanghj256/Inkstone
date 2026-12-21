"""运行路径在 .env 加载后按需解析。查询路径本身不创建目录。"""

import ntpath
import os
import posixpath
import re
import sys
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent
STATE_NAME = "feishu_state.json"


_PATH_VARS = {"HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "XDG_DATA_HOME", "TEMP", "TMP"}
_VARIABLE = re.compile(r"\$\{(\w+)\}|\$(\w+)|%(\w+)%")


def parse_setting(name, value, *, path=False):
    """路径只接受一层配对引号。解析后的值再次读取时保持不变。"""
    value = value.strip()
    quotes = ("'", '"')
    if len(value) >= 2 and value.startswith(quotes) and value[0] == value[-1]:
        value = value[1:-1]
    if path or name.upper() in _PATH_VARS | {"INKSTONE_DATA_DIR", "LOG_FILE"}:
        value = value.strip()
        if value.startswith(quotes) or value.endswith(quotes):
            raise ValueError(f"{name} 的路径只能用一对匹配的外引号。")
    return value


def _setting(name):
    return parse_setting(name, os.environ.get(name, ""))


def _home():
    configured = _setting("USERPROFILE" if sys.platform == "win32" else "HOME")
    try:
        home = Path(configured) if configured else Path.home()
    except RuntimeError:
        home = None
    if home is None or not home.is_absolute():
        raise ValueError("无法确定用户主目录，请将 INKSTONE_DATA_DIR 设置为绝对路径。")
    return home


def _expand(match):
    name = next(group for group in match.groups() if group)
    if os.name == "nt":
        name = name.upper()
    if name not in _PATH_VARS or not Path(_setting(name)).is_absolute():
        raise ValueError("INKSTONE_DATA_DIR 只能引用已设置的绝对路径变量，请检查配置。")
    return _setting(name)


_SENSITIVE = re.compile(
    r"TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|PRIVATE_KEY|ACCESS_KEY|CREDENTIAL|COOKIE|PROXY", re.I
)


def sensitive_values(source):
    for key, value in source.items():
        if not _SENSITIVE.search(key):
            continue
        raw = parse_setting(key, value).strip()
        yield raw
        if "PROXY" in key.upper() and "@" in raw:
            try:
                url = urlsplit(raw if "://" in raw else "//" + raw)
                parts = (url.username, url.password)
            except ValueError:
                # 即使代理主机格式错误也不要漏掉用户信息。
                parts = raw.split("://", 1)[-1].rsplit("@", 1)[0].split(":", 1)
            for part in parts:
                if part:
                    yield part
                    yield unquote(part)


def _secret_variants(secret):
    # 保留原文，同时覆盖路径折叠、分隔符转换和异常文件名的 repr 转义。
    unix = secret.replace("\\", "/")
    for path in {secret, posixpath.normpath(unix), ntpath.normpath(secret)}:
        if path.strip("/\\") in ("", ".", ".."):
            continue
        # 折叠后可能只剩一个字母，只有原始凭据和多段路径可做子串替换。
        segment_only = path != secret and "/" not in path and "\\" not in path
        for form in {path, path.replace("/", "\\"), path.replace("\\", "/")}:
            for variant in {form, repr(form)[1:-1], form.replace("\\", "\\\\")}:
                yield variant, segment_only


def display(value, extra_secrets=()):
    """路径和系统错误都可能含有凭据，错误中的文件名还可能经过 repr 转义。"""
    text = str(value)
    secrets = set(sensitive_values(os.environ))
    secrets.update(extra_secrets)
    variants = {variant for secret in secrets if secret for variant in _secret_variants(secret)}
    for variant, segment_only in sorted(variants, key=lambda item: -len(item[0])):
        if segment_only:
            pattern = r"""(?<![^/\\'"\s])""" + re.escape(variant) + r"""(?![^/\\'"\s])"""
            text = re.sub(pattern, "***", text)
        else:
            text = text.replace(variant, "***")
    return text


@contextmanager
def safe_path_errors():
    """阻止原始文件名通过异常消息或 traceback 的异常链泄露。"""
    try:
        yield
    except OSError as exc:
        raise type(exc)(display(exc)) from None
    except (ValueError, RuntimeError) as exc:
        raise ValueError(display(exc)) from None


def data_dir():
    custom = _setting("INKSTONE_DATA_DIR")
    if custom:
        path = Path(_VARIABLE.sub(_expand, custom))
        if path.parts and path.parts[0] == "~":
            path = _home().joinpath(*path.parts[1:])
        return (ROOT / path.expanduser()).resolve()
    if sys.platform == "win32":
        local = _setting("LOCALAPPDATA")
        base = Path(local) if Path(local).is_absolute() else _home() / "AppData/Local"
        return base / "Inkstone"
    if sys.platform == "darwin":
        return _home() / "Library/Application Support/Inkstone"
    xdg = _setting("XDG_DATA_HOME")
    return (Path(xdg) if Path(xdg).is_absolute() else _home() / ".local/share") / "inkstone"


def log_file():
    raw = _setting("LOG_FILE")
    if raw.lower() in {"0", "off", "false", "none"}:
        return None
    return Path(raw).absolute() if raw else data_dir() / "inbox.log"


@safe_path_errors()
def show_paths():
    print(f"运行数据目录：{display(data_dir())}", flush=True)
    print(f"日志文件：{display(log_file() or '已关闭文件日志')}", flush=True)
