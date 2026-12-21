"""Telegram Bot API 的最小封装。"""

import os
import sys
from pathlib import Path

import requests

import runtime_paths

ROOT = Path(__file__).resolve().parent
SETUP_KEYS = {
    "KB_ROOT", "INKSTONE_DATA_DIR", "TELEGRAM_ENABLED", "TOKEN", "CHAT_ID", "PROXY",
    "FEISHU_ENABLED", "FEISHU_APP_ID", "FEISHU_APP_SECRET", "FEISHU_CHAT_IDS",
}


def env_key(key):
    """向导管理的键跨平台统一大写，其他自定义键保留平台语义。"""
    key = key.strip()
    return key.upper() if os.name == "nt" or key.upper() in SETUP_KEYS else key


def parse_env(text):
    values = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = env_key(key)
        values[key] = runtime_paths.parse_setting(key, value)
    return values


def load_env(path=None):
    env_file = Path(path) if path else ROOT / ".env"
    if not env_file.exists():
        sys.exit(f"缺少 {env_file}。先复制 .env.example 再填。")

    values = parse_env(env_file.read_text(encoding="utf-8-sig"))
    for key, value in values.items():
        os.environ.setdefault(key, value)

    # requests、gh、飞书 SDK 这些第三方工具只认标准的 HTTP(S)_PROXY。
    # 系统里可能残留旧端口（比如 10808），这里以 .env 的 PROXY 为准强制覆盖。
    proxy = (values.get("PROXY") or "").strip()
    if proxy:
        os.environ["PROXY"] = proxy
        os.environ["HTTP_PROXY"] = proxy
        os.environ["HTTPS_PROXY"] = proxy
    else:
        # 公司网直连模式：连系统里残留的 http(s)_proxy 也要清掉，
        # 否则 requests / 飞书 SDK 还会去连一个已经停掉的代理。
        os.environ["PROXY"] = ""
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
                    "http_proxy", "https_proxy", "all_proxy"):
            os.environ.pop(key, None)


def proxies():
    p = os.environ.get("PROXY", "").strip()
    return {"http": p, "https": p} if p else None


def _request(method, url, **kwargs):
    try:
        return requests.request(method, url, proxies=proxies(), **kwargs)
    except requests.exceptions.ProxyError:
        raise ConnectionError("连不上 Telegram 代理") from None
    except requests.exceptions.Timeout:
        raise ConnectionError("Telegram 请求超时") from None
    except requests.exceptions.RequestException:
        raise ConnectionError("Telegram 网络错误") from None


def _result(response, method):
    try:
        body = response.json()
    except ValueError:
        raise RuntimeError(f"{method} 返回了无效响应（HTTP {response.status_code}）") from None
    if not body.get("ok"):
        code = body.get("error_code")
        raise RuntimeError(f"{method} 失败：{code if isinstance(code, int) else response.status_code}")
    return body["result"]


def api(method, http_timeout=40, **params):
    """调 Bot API。params 里的 timeout 是长轮询等待，不是 HTTP 超时。"""
    token = os.environ["TOKEN"]
    url = f"https://api.telegram.org/bot{token}/{method}"
    return _result(_request("POST", url, json=params, timeout=http_timeout), method)


def download(file_id):
    info = api("getFile", file_id=file_id)
    url = f"https://api.telegram.org/file/bot{os.environ['TOKEN']}/{info['file_path']}"
    response = _request("GET", url, timeout=120)
    if not response.ok:
        raise RuntimeError(f"Telegram 文件下载失败（HTTP {response.status_code}）")
    return response.content


def send(text, chat_id=None):
    """给 .env 里配置的 CHAT_ID 发消息；超长自动截断。"""
    cid = chat_id or os.environ.get("CHAT_ID")
    if not cid:
        return None
    return api("sendMessage", chat_id=int(cid), text=text[:4000])


def send_document(path, chat_id=None, caption=None):
    """发文件（视频笔记的 note.html / transcript.md）。"""
    cid = chat_id or os.environ.get("CHAT_ID")
    if not cid:
        return None
    token = os.environ["TOKEN"]
    url = f"https://api.telegram.org/bot{token}/sendDocument"
    path = Path(path)
    with path.open("rb") as handle:
        resp = _request(
            "POST", url,
            data={"chat_id": int(cid), "caption": (caption or "")[:1024]},
            files={"document": (path.name, handle)},
            timeout=300,
        )
    return _result(resp, "sendDocument")
