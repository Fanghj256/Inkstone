"""交互式配置。只在回答完所有问题后才落盘。"""

import codecs
import getpass
import os
import re
import shutil
import subprocess
import tempfile
import warnings
from contextlib import contextmanager
from pathlib import Path

import runtime_paths as paths
import tg

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
_SETTINGS = paths._PATH_VARS | {
    "INKSTONE_DATA_DIR", "LOG_FILE", "KB_ROOT", "TELEGRAM_ENABLED", "TOKEN", "CHAT_ID",
    "FEISHU_ENABLED", "FEISHU_APP_ID", "FEISHU_APP_SECRET", "FEISHU_CHAT_IDS",
}


@contextmanager
def settings(values, *, override=False):
    """临时让路径解析器看到配置。体检沿用 tg.load_env 的系统变量优先级。"""
    previous = {}
    try:
        for key, value in values.items():
            if key.upper() not in _SETTINGS:
                continue
            if override or key not in os.environ:
                previous[key] = os.environ.get(key)
                os.environ[key] = value
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def masked(value, config):
    secrets = []
    for source in (config, os.environ):
        secrets.extend(paths.sensitive_values(source))
        secrets.extend(re.split(r"[,，\s]+", source.get("FEISHU_CHAT_IDS", "")))
        secrets.append(source.get("CHAT_ID", "").strip())
    return paths.display(value, secrets)


def kb_location(raw):
    location = paths.parse_setting("KB_ROOT", raw, path=True)
    if not location or any(paths._SENSITIVE.search(m[0]) for m in paths._VARIABLE.finditer(location)):
        raise ValueError
    return Path(location)


def _format(key, value):
    if _CONTROL.search(value):
        raise ValueError
    # tg 只去掉一层外引号，不解释转义、行内 # 或反斜杠。
    raw = f'"{value}"' if re.search(r"""[^\w./:\\-]""", value) else value
    if paths.parse_setting(key, raw) != value:
        raise ValueError
    return raw


def _merge(text, changes):
    lines = text.splitlines(keepends=True)
    newline = "\r\n" if "\r\n" in text else "\n"
    remaining = dict(changes)
    seen = set()
    for i in reversed(range(len(lines))):
        key, sep, _ = lines[i].partition("=")
        key = tg.env_key(key)
        if not sep or key not in tg.SETUP_KEYS:
            continue
        if key in seen:
            lines[i] = ""
            continue
        seen.add(key)
        if key in remaining:
            ending = lines[i][len(lines[i].rstrip("\r\n")):]
            lines[i] = f"{key}={_format(key, remaining.pop(key))}{ending}"
    if remaining and lines and not lines[-1].endswith(("\r", "\n")):
        lines.append(newline)
    lines.extend(f"{k}={_format(k, v)}{newline}" for k, v in remaining.items())
    return "".join(lines)


def _save(path, content):
    temp = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".env.", delete=False)
    try:
        with temp:
            temp.write(content)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def _hidden(prompt):
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass(prompt)


def initialize(read=None, out=print):
    path = paths.ROOT / ".env"
    try:
        original = path.read_bytes() if path.exists() else b""
        text = original.decode("utf-8-sig")
        old = tg.parse_env(text)
        changes = {}

        def ask(label, *, key=None, optional=False, secret=False, default=""):
            current = old.get(key, default)
            hint = ""
            if current:
                hint = "已配置（回车保留，输入新值可覆盖）" if secret else f"回车保留 {masked(current, old)}"
            answer = (read or (_hidden if secret else input))(f"{label} {hint}：")
            if _CONTROL.search(answer):
                raise ValueError
            value = answer.strip() or current
            if not value and not optional:
                raise ValueError
            if key and (answer.strip() or key not in old):
                changes[key] = value
            return value

        raw = ask(r"知识库文件夹 KB_ROOT，例如 D:\my-kb", key="KB_ROOT")
        kb = kb_location(raw).expanduser().resolve()
        if "KB_ROOT" in changes:
            changes["KB_ROOT"] = str(kb)
        create = not kb.exists()
        if create:
            if ask("目录不存在，创建并复制模板、初始化 Git 吗？[Y/n]", default="Y").lower() not in ("y", "yes", "是"):
                raise EOFError
        elif not kb.is_dir():
            raise ValueError

        tg_on = old.get("TELEGRAM_ENABLED", "1" if old.get("TOKEN") else "0").strip() != "0"
        fs_on = old.get("FEISHU_ENABLED", "0" if tg_on and not old.get("FEISHU_APP_ID") else "1").strip() != "0"
        default = "2" if tg_on and fs_on else "3" if tg_on else "1"
        choice = ask("收信方式 1 纯飞书（推荐） / 2 飞书 + Telegram / 3 仅 Telegram", default=default)
        if choice not in ("1", "2", "3"):
            raise ValueError
        changes.update(FEISHU_ENABLED=str(int(choice != "3")), TELEGRAM_ENABLED=str(int(choice != "1")))
        if choice != "3":
            ask("飞书开放平台 → 凭证与基础信息 → App ID", key="FEISHU_APP_ID")
            ask("App Secret（输入隐藏）", key="FEISHU_APP_SECRET", secret=True)
            ask("FEISHU_CHAT_IDS 可先留空，首次运行后在专属群发 /chatid 再补白名单",
                key="FEISHU_CHAT_IDS", optional=True, secret=True)
        if choice != "1":
            ask("Telegram TOKEN（输入隐藏）", key="TOKEN", secret=True)
            ask("Telegram CHAT_ID", key="CHAT_ID", secret=True)
            ask("代理 PROXY（可留空）", key="PROXY", optional=True, secret=True)
        data = ask(r"运行数据 INKSTONE_DATA_DIR（留空用系统目录，Windows 默认 %LOCALAPPDATA%\Inkstone）",
                   key="INKSTONE_DATA_DIR", optional=True)
        if "INKSTONE_DATA_DIR" in changes:
            changes["INKSTONE_DATA_DIR"] = paths.parse_setting("INKSTONE_DATA_DIR", data)
        with settings(old | changes, override=True):
            paths.data_dir()
        content = _merge(text, changes).encode("utf-8")
        if create:
            shutil.copytree(Path(__file__).parent / "template", kb)
            subprocess.run(["git", "-C", str(kb), "init", "-b", "main"], check=True, capture_output=True)
        _save(path, (codecs.BOM_UTF8 if original.startswith(codecs.BOM_UTF8) else b"") + content)
    except (KeyboardInterrupt, EOFError):
        out("已取消初始化，未修改 .env")
        return 1
    except (ValueError, RuntimeError):
        out("未修改 .env。请检查必填项、渠道编号、控制字符、路径引号和 INKSTONE_DATA_DIR 变量。")
        return 1
    except (OSError, subprocess.SubprocessError, getpass.GetPassWarning):
        out("未能保存 .env。请检查终端能否隐藏输入、文件夹权限和 Git 安装情况。")
        return 1
    out("已保存 .env。先运行 uv run python manage.py doctor 做一次体检。")
    out("本地启动：uv run inbox.py 或双击 start-inbox.bat。")
    if choice != "3":
        out("启动后再去飞书保存「使用长连接接收事件（im.message.receive_v1）」，点「创建版本 → 发布」。")
        out("在专属收集群发 /chatid，把群 ID 填到 FEISHU_CHAT_IDS 锁定白名单，再重启。")
    out("需要 B 站或 YouTube 视频转笔记？运行 uv sync --locked --extra video")
    return 0
