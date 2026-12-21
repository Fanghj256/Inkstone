"""飞书通道：长连接收消息，复用同一套抓取与落盘逻辑。

和 Telegram 的区别只在"怎么收、怎么回"，抓取和入库走的是同一批函数。
长连接不需要公网 IP，国内直连，不用挂代理。
"""

import json
import os
import re
import tempfile
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import requests

import runtime_paths
from store import atomic_write_text

BASE = "https://open.feishu.cn/open-apis"
_SEEN_LIMIT = 2000
_seen = OrderedDict()  # 仅存已完成消息
_inflight = {}
_seen_lock = threading.Lock()
# 飞书通用错误码：仅重试租户凭证失效，不重试应用/用户凭证或格式错误。
_TOKEN_ERRORS = {99991663, 99991665}
_token_lock = threading.Lock()
_token = {"value": "", "expires_at": 0.0, "credentials": None, "generation": 0}


def _session():
    s = requests.Session()
    s.trust_env = False          # 飞书是国内服务，别让系统代理绕一圈
    return s


def _valid_chat_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r"oc_[A-Za-z0-9_-]+", value))


def _whitelist_configured():
    return bool(re.search(r"[^,，\s]", os.environ.get("FEISHU_CHAT_IDS", "")))


def _allowed_chat_ids():
    raw = os.environ.get("FEISHU_CHAT_IDS", "")
    return {item for item in re.split(r"[,，\s]+", raw) if _valid_chat_id(item)}


def _chat_allowed(chat_id):
    return bool(_string(chat_id)) and (
        not _whitelist_configured() or chat_id in _allowed_chat_ids()
    )


def _credentials():
    app_id = os.environ.get("FEISHU_APP_ID", "").strip()
    app_secret = os.environ.get("FEISHU_APP_SECRET", "").strip()
    if not app_id or not app_secret:
        raise RuntimeError("`.env` 里缺 FEISHU_APP_ID 或 FEISHU_APP_SECRET")
    return app_id, app_secret


def tenant_token(force=False):
    return _token_snapshot(force=force)[0]


def _token_snapshot(*, force=False, stale_generation=None):
    """在同一把锁内取得凭证和版本，即使刷新返回相同字符串也能合并请求。"""
    with _token_lock:
        credentials = _credentials()
        generation = _token["generation"]
        if credentials != _token["credentials"]:
            _token.update(value="", expires_at=0.0, credentials=None)
        if _token["value"] and time.time() < _token["expires_at"]:
            if not force or (stale_generation is not None and generation != stale_generation):
                return _token["value"], generation

        app_id, app_secret = credentials
        r = _session().post(
            f"{BASE}/auth/v3/tenant_access_token/internal",
            json={"app_id": app_id, "app_secret": app_secret}, timeout=30, allow_redirects=False,
        )
        if r.status_code != 200:
            raise RuntimeError(f"飞书鉴权失败：HTTP {r.status_code}")
        data = r.json()
        value = _string(data.get("tenant_access_token")).strip()
        ttl = data.get("expire", 7200)
        if data.get("code") != 0 or not value or type(ttl) is not int or ttl <= 0:
            raise RuntimeError(f"飞书鉴权失败：{data.get('code')} {data.get('msg')}")

        expires_at = time.time() + max(ttl / 2, ttl - 300)
        generation += 1
        _token.update(value=value, expires_at=expires_at, credentials=credentials, generation=generation)
        return value, generation


def _download_error(response):
    """网关可能遗漏 JSON 类型。仅对小响应猜测类型，明确的附件保持原样。"""
    raw = response.content
    disposition = response.headers.get("Content-Disposition", "").partition(";")[0].strip()
    if response.status_code == 200 and disposition.lower() == "attachment":
        return None
    declared_json = "json" in response.headers.get("Content-Type", "").lower()
    if not declared_json and len(raw) > 64 * 1024:
        return None
    raw = raw.removeprefix(b"\xef\xbb\xbf").lstrip()
    if not raw.startswith(b"{"):
        return None
    try:
        body = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(body, dict) or body.keys() - {"code", "msg", "error", "data"}:
        return None
    if not isinstance(body.get("msg"), str) and not isinstance(body.get("error"), dict):
        return None
    code = body.get("code")
    return code if type(code) is int and code else None


class _UnavailableResource(RuntimeError):
    """资源明确不可下载，无需反复请求。"""


def _api(request, url, *, download=False, check_status=False, **kwargs):
    """仅鉴权失败时重放一次。下载成功时直接返回原始字节。"""
    token, generation = _token_snapshot()
    for attempt in range(2):
        if attempt:
            token, generation = _token_snapshot(force=True, stale_generation=generation)
            if "files" in kwargs:
                kwargs["files"]["file"][1].seek(0)
        response = request(url, headers={"Authorization": f"Bearer {token}"}, **kwargs)
        if response.status_code == 401 and not attempt:
            continue

        if download:
            code = _download_error(response)
        else:
            try:
                body = response.json()
            except ValueError:
                response.raise_for_status()
                raise
            code = body.get("code")
        status = response.status_code
        if (not attempt and (200 <= status < 300 or 400 <= status < 500)
                and type(code) is int and code in _TOKEN_ERRORS):
            continue
        if download:
            if response.status_code != 200 or code:
                # 消息资源接口的 234019（查询权限失败）和存储故障仍需重试。
                permanent = code in {
                    230110, 234001, 234003, 234004, 234005, 234009, 234037,
                    234038, 234040, 234041, 234043, 99991672,
                }
                if (status not in (401, 408, 429) and status < 500
                        and code not in _TOKEN_ERRORS | {234019, 234042}
                        and (permanent or status in (400, 403, 404, 410))):
                    raise _UnavailableResource(f"附件不可用 HTTP {status}，错误码 {code}")
                raise RuntimeError(f"下载失败 {response.status_code}: {response.text[:200]}")
            return response.content
        if check_status:
            response.raise_for_status()
        return body


def send_text(chat_id, text):
    data = _api(
        _session().post,
        f"{BASE}/im/v1/messages",
        params={"receive_id_type": "chat_id"},
        json={
            "receive_id": chat_id,
            "msg_type": "text",
            "content": json.dumps({"text": text[:3000]}, ensure_ascii=False),
        },
        timeout=30,
    )
    if data.get("code") != 0:
        print(f"[feishu] 发送失败 {data.get('code')} {data.get('msg')}")
    return data


def _upload_file(path):
    """先传到飞书换 file_key，再发一条文件消息。"""
    path = Path(path)
    with path.open("rb") as handle:
        data = _api(
            _session().post,
            f"{BASE}/im/v1/files",
            data={"file_type": "stream", "file_name": path.name},
            files={"file": (path.name, handle)},
            timeout=300,
        )
    if data.get("code") != 0:
        raise RuntimeError(f"飞书上传失败：{data.get('code')} {data.get('msg')}")
    return data["data"]["file_key"]


def send_file(chat_id, path, caption=""):
    key = _upload_file(path)
    data = _api(
        _session().post,
        f"{BASE}/im/v1/messages",
        params={"receive_id_type": "chat_id"},
        json={
            "receive_id": chat_id,
            "msg_type": "file",
            "content": json.dumps({"file_key": key}, ensure_ascii=False),
        },
        timeout=60,
    )
    if data.get("code") != 0:
        raise RuntimeError(f"飞书发送文件失败：{data.get('code')} {data.get('msg')}")
    # 飞书的文件消息不能带 caption，单独补一条说明
    if caption:
        send_text(chat_id, caption)
    return data


class FeishuChannel:
    """给 channels.handle_text 用的发送适配器。"""

    name = "feishu"
    limit = 3000

    def send_text(self, chat_id, text):
        # 已经落盘的消息不能因为回执发送失败而重复入库。
        try:
            send_text(chat_id, text)
        except Exception as exc:
            print(f"[feishu] {chat_id} 回执发送失败：{exc}", flush=True)

    def send_file(self, chat_id, path, caption=""):
        send_file(chat_id, path, caption)


def _clean(text):
    """群聊里 @机器人 会留下 @_user_1 这样的占位符。"""
    return re.sub(r"@_user_\d+|[\ud800-\udfff]", "", text).strip()


_MEDIA_TYPES = ("image", "file", "audio", "media", "video")
_CARD_FIELDS = (
    "card", "header", "title", "subtitle", "body", "elements", "columns",
    "fields", "text", "content", "markdown", "lark_md", "description",
    "summary", "actions", "behaviors", "link", "card_link", "action", "extra",
)


def _string(value):
    return value if isinstance(value, str) else ""


def _post_content(post, targets):
    import channels

    title = _clean(_string(post.get("title")))
    lines = [title] if title else []
    command = False
    rows = post.get("content")
    if not isinstance(rows, list):
        return lines, command
    for row in rows:
        parts = []
        for node in row if isinstance(row, list) else [row]:
            if not isinstance(node, dict):
                continue
            tag = node.get("tag")
            text = _string(node.get("text"))
            if tag in ("text", "md"):
                if not lines and not parts:
                    visible = _clean(text)
                    if not visible:
                        continue
                    command = visible.startswith("/")
                parts.append(text + " " if channels.URL_RE.search(text) else text)
            elif tag == "a":
                href = _link_url(node.get("href"))
                if href:
                    targets.add(href)
                    if not command and not text.strip().startswith(("https://", "http://")):
                        parts.append(text)
                    parts.append(f" {href} ")
                elif text:
                    parts.append(f" {text} " if channels.URL_RE.search(text) else text)
        line = _clean("".join(parts))
        if line:
            lines.append(line)
    return lines, command


def _link_url(value):
    """一个跳转目标只选一个可用平台，优先通用链接。"""
    if isinstance(value, str):
        value = {"url": value}
    if isinstance(value, dict):
        for field in ("url", "default_url", "pc_url", "android_url", "ios_url"):
            url = _string(value.get(field)).strip()
            if re.fullmatch(r"https?://[^/\s?#]\S*", url):
                return url
    return ""


def _unwrap_card(value):
    """只有外层消息包装可能包含二次编码的卡片，正文原样保留。"""
    if not _string(value).lstrip().startswith("{"):
        return value
    try:
        nested = json.loads(value)
    except (ValueError, RecursionError):
        return value
    if not isinstance(nested, dict):
        return value
    if any(
        isinstance(nested.get(key), expected)
        for key, expected in (("elements", list), ("header", dict), ("body", dict))
    ):
        return nested
    display = {"title", "text", "description", "summary"}
    links = {"url", "href", "multi_url", "default_url", "pc_url", "android_url", "ios_url"}
    if display.intersection(nested) and links.intersection(nested):
        return nested
    if isinstance(nested.get("config"), dict):
        # 包装中的配置不能作为普通文本再次送入网址匹配。
        return nested
    return value


def _card_lines(node, targets, depth=0):
    """只读展示内容和跳转链接，忽略配置、图片标识和按钮回调参数。"""
    if depth > 32:
        return
    if isinstance(node, str):
        yield node
    elif isinstance(node, list):
        for child in node:
            yield from _card_lines(child, targets, depth + 1)
    elif isinstance(node, dict):
        for field in _CARD_FIELDS:
            if field in node:
                child = node[field]
                if depth == 0 and not node.get("tag") and field in ("card", "content"):
                    child = _unwrap_card(child)
                yield from _card_lines(child, targets, depth + 1)
        if url := _link_url(node):
            targets.add(url)
            yield url
        for field in ("href", "url", "multi_url"):
            link = node.get(field)
            if field == "url" and not isinstance(link, dict):
                continue
            if url := _link_url(link):
                targets.add(url)
                yield url
            elif field == "href" and isinstance(link, dict):
                for name, target in link.items():
                    if name in ("config", "metadata", "value"):
                        continue
                    if url := _link_url(target):
                        targets.add(url)
                        yield url


def _parse_message(kind, raw):
    """返回正文和是否允许解析命令。卡片、富文本标题和链接标签不执行命令。"""
    import channels

    try:
        data = json.loads(raw)
    except (ValueError, TypeError, RecursionError):
        return "", False
    if not isinstance(data, dict):
        return "", False
    if kind == "text":
        return _clean(_string(data.get("text"))), True

    targets = set()
    if kind == "post":
        # 同一篇文章只取一个语言版本。
        lines, command = _post_content(data, targets)
        for key in dict.fromkeys(["zh_cn", "en_us", *data]):
            if lines:
                break
            if re.fullmatch("[a-z]{2}_[a-z]{2}", key) and isinstance(data.get(key), dict):
                lines, command = _post_content(data[key], targets)
    else:
        lines = list(_card_lines(data, targets))
        command = False

    # 卡片正文、按钮和分享链接可能指向同一个视频，只排队一次。
    seen = set()
    punctuation = ".,;!?”’」』*`"

    def unique_url(match):
        url = match.group()
        suffix = ""
        if url not in targets:
            # 只用已知目标拆开紧邻的中文，避免截断合法的中文路径。
            for target in ordered_targets:
                if not url.startswith(target):
                    continue
                tail = url[len(target):]
                if re.match(r"[\u3400-\u9fff]", tail):
                    suffix = " " + tail
                    url = target
                    break
                if not tail.strip(punctuation):
                    url = target
                    break
            else:
                url = url.rstrip(punctuation)
        if url in seen:
            return suffix
        seen.add(url)
        return url + suffix

    def markdown_link(match):
        image, label, url = match.groups()
        if label.strip().startswith(("https://", "http://")):
            label = ""
        if image:
            return label
        targets.add(url)
        return f" {url} " if command or not label else f"{label} {url} "

    # 先收齐跳转目标，正文中显示的网址可能出现在按钮之前。
    markdown = r"""(!?)\[([^\[\]\n]*)\]\((https?://[^\s)]+)(?:\s+(?:"[^"]*"|'[^']*'))?\s*\)"""
    lines = [re.sub(markdown, markdown_link, line) for line in lines]
    ordered_targets = sorted(targets, key=len, reverse=True)
    result = []
    for line in lines:
        # 去掉成对的 Markdown 标记，保留网址本身的尾部下划线。
        line = re.sub(r"(\*{1,3}|_{1,2}|~~|`)(https?://[^\s，。]+)\1", r" \2 ", line)
        line = channels.URL_RE.sub(unique_url, line).strip()
        if line:
            result.append(line)
    return _clean("\n".join(result)), command


def _message_text(kind, raw):
    return _parse_message(kind, raw)[0]


# --------------------------------------------------------------------------
# 关机补收：飞书群消息可以按时间段拉回来，Telegram 做不到
# --------------------------------------------------------------------------

_state_lock = threading.RLock()
_transaction = threading.local()
_CONFIRMED = "_confirmed_user_chats"


@contextmanager
def _state_transaction():
    """从读到写持有同一把锁。锁文件不随 JSON 替换，也不能在解锁时删除。"""
    with _state_lock, runtime_paths.safe_path_errors():
        if hasattr(_transaction, "path"):
            yield
            return
        path = runtime_paths.data_dir() / runtime_paths.STATE_NAME
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.with_suffix(".json.lock").open("a+b") as lock:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            # 关闭句柄释放系统锁。嵌套的读取和保存共用外层事务的路径。
            _transaction.path = path
            try:
                yield
            finally:
                del _transaction.path


def _read_state(path):
    raw = path.read_bytes()
    state = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(state, dict):
        raise ValueError("同步记录格式错误")
    return raw, state


def _migrate_state(old, target, raw):
    # 临时文件始终与目标同盘。发布前不动旧记录，断电后也能从旧记录重试。
    target.parent.mkdir(parents=True, exist_ok=True)
    f = tempfile.NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False)
    pending = Path(f.name)
    try:
        with f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        try:
            if os.name == "nt":
                os.rename(pending, target)
            else:
                os.link(pending, target)
        except FileExistsError:
            return
        if os.name == "posix":
            fd = os.open(target.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        pending.unlink(missing_ok=True)
    # 旧版程序不遵守新锁，任何一次比对之后它都可能更新原件。
    print(f"[feishu] 已自动将旧版飞书同步记录迁移到新的数据目录：{runtime_paths.display(target.parent)}。"
          "已保留程序目录中的旧文件，确认旧程序已停止、同步进度无误后可手动删除。", flush=True)


def _present(path):
    # 只有明确不存在才允许初始化，不能把权限错误误判为首次启动。
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _state_path():
    target = _transaction.path
    old = runtime_paths.ROOT / runtime_paths.STATE_NAME
    if old == target or _present(target):
        return target
    try:
        if _present(old):
            raw, _ = _read_state(old)
            _migrate_state(old, target, raw)
    except (OSError, ValueError, RecursionError) as exc:
        raise OSError("旧版飞书同步记录迁移失败，已保留原文件。"
                      f"请检查文件内容和读写权限：{runtime_paths.display(old)}") from exc
    return target


def _load_state():
    with _state_transaction():
        path = _state_path()
        try:
            return _read_state(path)[1]
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, RecursionError) as exc:
            raise OSError(f"无法读取飞书同步记录，请检查文件内容和权限：{runtime_paths.display(path)}") from exc


def startup_state():
    # 启动提醒可跳过。读写进度时仍需重试，不能拿空记录覆盖无法读取的文件。
    try:
        return _load_state()
    except OSError as exc:
        print(f"[feishu] {exc}。暂时跳过失败提醒，下次补收会重试。", flush=True)
        return {}


def _confirmed_chats(state):
    ids = state.get(_CONFIRMED)
    return {item for item in ids if _valid_chat_id(item)} if isinstance(ids, list) else set()


def _confirm_user_chat(chat_id):
    if not _valid_chat_id(chat_id):
        return
    try:
        with _state_transaction():
            state = _load_state()
            confirmed = _confirmed_chats(state)
            if chat_id not in confirmed:
                state[_CONFIRMED] = sorted(confirmed | {chat_id})
                _save_state(state)
    except OSError as exc:
        print(f"[feishu] 无法保存互动会话：{exc}", flush=True)


def summary_targets(startup_state=None):
    if _whitelist_configured():
        allowed = _allowed_chat_ids()
        if not allowed:
            print("[feishu] FEISHU_CHAT_IDS 里没有有效的会话 ID，跳过失败提醒。", flush=True)
        return sorted(allowed)

    # 顶层 chat_id 对应的时间只代表补收进度，即使从未互动也会有游标。
    try:
        state = _load_state() if startup_state is None else startup_state
    except OSError as exc:
        print(f"[feishu] {exc}，跳过失败提醒。", flush=True)
        return []
    confirmed = _confirmed_chats(state)
    if len(confirmed) == 1:
        return list(confirmed)
    reason = "有多个互动会话" if confirmed else "还没有确认过的互动会话"
    print(f"[feishu] {reason}，跳过失败提醒。可在 .env 设置 FEISHU_CHAT_IDS。", flush=True)
    return []


def _save_state(state):
    with _state_transaction():
        atomic_write_text(_state_path(), json.dumps(state, ensure_ascii=False, indent=2))


def _list_chats():
    items, page = [], None
    while True:
        params = {"page_size": 50}
        if page:
            params["page_token"] = page
        r = _api(_session().get, f"{BASE}/im/v1/chats", params=params, timeout=30)
        if r.get("code") != 0:
            raise RuntimeError(f"拉群列表失败 {r.get('code')} {r.get('msg')}")
        data = r.get("data") or {}
        items.extend(data.get("items") or [])
        page = data.get("page_token")
        if not data.get("has_more"):
            break
    return items


def _history(chat_id, start_ts, end_ts):
    params = {
        "container_id_type": "chat",
        "container_id": chat_id,
        "start_time": str(int(start_ts)),
        "end_time": str(int(end_ts)),
        "sort_type": "ByCreateTimeAsc",
        "page_size": 50,
    }
    messages, seen_tokens = [], set()
    with _session() as session:
        while True:
            body = _api(
                session.get, f"{BASE}/im/v1/messages", params=dict(params),
                check_status=True, timeout=30,
            )
            if body.get("code") != 0:
                raise RuntimeError(f"拉历史失败 {body.get('code')} {body.get('msg')}")
            data = body.get("data") or {}
            messages.extend(data.get("items") or [])
            if not data.get("has_more"):
                return messages
            token = data.get("page_token")
            if not token or token in seen_tokens:
                raise RuntimeError("飞书历史分页标记缺失或重复")
            seen_tokens.add(token)
            params["page_token"] = token


def _set_route(state, slot, chat_id, route):
    entries = state.setdefault(slot, {})
    if route:
        old = entries.get(chat_id)
        if old and old.get("bound_msg_id") and old.get("command_id") != route.get("command_id"):
            # 后来的显式命令可以开始新的待续，但不能取消已经在下载或等待重试的消息。
            saved = state.setdefault("_route_reservations", {}).setdefault(chat_id, {})
            saved[old["bound_msg_id"]] = old
        entries[chat_id] = route
    else:
        entries.pop(chat_id, None)
    if not entries:
        del state[slot]


def _route(folder, mid, ms):
    import channels

    return {"folder": folder, "command_id": mid, "command_ms": ms,
            "until": ms + channels.RECENT_TTL * 1000}


def _bind_route(chat_id, mid, ms, *, live):
    """轮询只能使用已走到的指令。实时优先使用尚未轮询到的新指令。"""
    import channels

    with _state_transaction():
        state = _load_state()
        history = state.get("_backfill_pending", {}).get(chat_id)
        current = state.get("_live_pending", {}).get(chat_id)
        # 重试已绑定的消息不受期限或后来指令影响。
        reserved = state.get("_route_reservations", {}).get(chat_id, {}).get(mid)
        for route in (reserved, history, current):
            if route and route.get("bound_msg_id") == mid:
                return route["folder"] if route["folder"] in channels.ROUTES.values() else None
        route = (current if live else None) or history
        if (not route or route.get("bound_msg_id") or ms > route["until"]
                or route["folder"] not in channels.ROUTES.values()):
            return None
        # 旧目录只允许补收新指令之前的消息，不能再次成为实时默认目录。
        if "superseded_ms" in route and (live or ms >= route["superseded_ms"]):
            return None
        route["bound_msg_id"] = mid
        route["create_time_ms"] = ms
        _save_state(state)
        return route["folder"]


def _consume_bound(state, chat_id, mid):
    import channels

    saved = state.get("_route_reservations", {}).get(chat_id, {})
    route = saved.pop(mid, None)
    if route:
        _set_route(state, "_route_reservations", chat_id, saved)
    else:
        for slot in ("_live_pending", "_backfill_pending"):
            route = state.get(slot, {}).get(chat_id)
            if route and route.get("bound_msg_id") == mid:
                _set_route(state, slot, chat_id, None)
                break
        else:
            return False
    source = route.get("command_id") or route.get("source_id")
    if source:
        channels.clear_pending(FeishuChannel(), chat_id, source_id=source)
    return True


class _LiveChannel(FeishuChannel):
    """实时与历史的指令可同时存在，绑定时按消息 ID 互斥。"""

    def __init__(self, chat_id, mid, ms):
        self.chat_id = chat_id
        self.mid = mid
        self.ms = ms
        self.route = None
        self.bound = False

    def set_pending(self, folder):
        import channels

        with _state_transaction():
            state = _load_state()
            history = state.get("_backfill_pending", {}).get(self.chat_id)
            if history and not history.get("bound_msg_id"):
                history["superseded_ms"] = min(self.ms, history.get("superseded_ms", self.ms))
            _set_route(state, "_live_pending", self.chat_id, _route(folder, self.mid, self.ms))
            _save_state(state)
            channels.set_pending(FeishuChannel(), self.chat_id, folder, source_id=self.mid)
        self.route = folder

    def take_pending(self):
        self.route = ""
        folder = _bind_route(self.chat_id, self.mid, self.ms, live=True)
        self.bound = bool(folder)
        return folder

    def complete(self):
        with _state_transaction():
            state = _load_state()
            changed = self.bound and _consume_bound(state, self.chat_id, self.mid)
            seconds = state.get(self.chat_id)
            if type(seconds) is int:
                cursor = seconds * 1000 + state.get("_backfill_ms", {}).get(self.chat_id, 0)
                if self.ms > cursor:
                    done = state.setdefault("_live_done", {}).setdefault(self.chat_id, {})
                    done[self.mid] = {"ms": self.ms, "route": self.route}
                    changed = True
                elif self.ms == cursor:
                    state.setdefault("_boundary_live", {}).setdefault(self.chat_id, {})[self.mid] = self.route
                    changed = True
            if changed:
                _save_state(state)


class _BackfillChannel(FeishuChannel):
    """指令的开启和消费与游标一起提交，绑定在下载或写入之前单独保存。"""

    def __init__(self, chat_id):
        self.chat_id = chat_id

    def advance(self, ms, mid=None):
        self.ms = ms
        self.mid = mid
        self.route = None
        self.replayed_live = False

    def set_pending(self, folder):
        self.route = folder

    def replay(self, route, live):
        self.route = route
        self.replayed_live = live

    def take_pending(self):
        self.route = ""
        return _bind_route(self.chat_id, self.mid, self.ms, live=False)

    def checkpoint(self, state):
        chat_id = self.chat_id
        pending = state.get("_backfill_pending", {}).get(chat_id)
        if self.mid and _consume_bound(state, chat_id, self.mid):
            return
        if self.route:
            current = state.get("_live_pending", {}).get(chat_id)
            saved = state.get("_route_reservations", {}).get(chat_id, {})
            if any(item.get("command_id") == self.mid for item in saved.values()):
                return  # 旧指令已绑定给指定消息，不再开放给其他消息。
            if current and current["command_id"] == self.mid:
                # 转交时保留下载前已写入的绑定，不重新开放目录。
                pending = current
                _set_route(state, "_live_pending", chat_id, None)
            else:
                # 新指令即使用完了，在轮询经过它之前仍有实时完成记录。
                newer = [item["ms"] for item in state.get("_live_done", {}).get(chat_id, {}).values()
                         if item["route"] and item["ms"] > self.ms]
                if current:
                    newer.append(current.get("command_ms", self.ms))
                if not self.replayed_live or newer:
                    pending = _route(self.route, self.mid, self.ms)
                    if newer:
                        pending["superseded_ms"] = min(newer)
                elif pending and not pending.get("bound_msg_id"):
                    pending = None
        elif pending and not pending.get("bound_msg_id"):
            if (self.route == "" or self.ms > pending["until"]
                    or self.ms >= pending.get("superseded_ms", float("inf"))):
                pending = None
        _set_route(state, "_backfill_pending", chat_id, pending)


def _recover_message(kb, chat_id, message, channel):
    import channels

    mid = _string(message.get("message_id"))
    sender = message.get("sender")
    body = message.get("body")
    kind = message.get("msg_type")
    if (not mid or message.get("deleted") or not isinstance(sender, dict)
            or sender.get("sender_type") != "user" or not isinstance(body, dict)
            or kind not in ("image", "file", "text", "post", "interactive")):
        print(f"[feishu] 跳过已撤回、非用户或不支持的消息 {mid} ({kind})")
        return

    raw = body.get("content")
    if kind in ("image", "file"):
        msg = SimpleNamespace(message_id=mid, message_type=kind, content=raw)
    else:
        text, command = _parse_message(kind, raw)
        if not text or (command and text.lower() == "/chatid"):
            print(f"[feishu] 跳过空消息或会话查询 {mid}")
            return

    owner = object()
    if not _claim_message(mid, owner, polling=channel):
        return
    success = False
    try:
        # 占用后再读持久化记录，避免实时线程刚完成而内存记录已经被淘汰。
        state = _load_state()
        done = state.get("_live_done", {}).get(chat_id, {})
        boundary = state.get("_boundary_live", {}).get(chat_id, {})
        if mid in done or mid in boundary:
            channel.replay(done[mid]["route"] if mid in done else boundary[mid], True)
        elif kind in ("image", "file"):
            _handle_file(kb, chat_id, msg, recovery=channel)
        else:
            folder, body = channels.split_prefix(text) if command else (None, text)
            if folder == channels.ROUTES["/video"] and not body:
                print(f"[feishu] 跳过历史待续指令 /video {mid}")
            else:
                if folder:
                    channel.route = ""  # 新的显式路由取代旧的待续命令。
                channels.handle_text(kb, channel, chat_id, text, allow_commands=command)
        success = True
    finally:
        _finish_message(mid, owner, success, channel.route, live=channel.replayed_live)


def _created_ms(message):
    try:
        return int(message.get("create_time"))
    except (ValueError, TypeError, OverflowError):
        return -1


def _advance_live_records(state, chat_id, ms, previous_ms, ids):
    # 同毫秒还有未回放的消息，保留其路由操作，直到逐条经过或离开边界。
    boundary = state.get("_boundary_live", {}).get(chat_id, {}) if ms == previous_ms else {}
    ahead = state.get("_live_done", {}).get(chat_id, {})
    for mid, item in list(ahead.items()):
        if item["ms"] <= ms or mid in ids:
            del ahead[mid]
            if item["ms"] == ms:
                boundary[mid] = item["route"]
    for mid in ids:
        boundary.pop(mid, None)
    for key, entries in (("_live_done", ahead), ("_boundary_live", boundary)):
        if entries:
            state.setdefault(key, {})[chat_id] = entries
        elif key in state:
            state[key].pop(chat_id, None)
            if not state[key]:
                del state[key]


def _prune_reservations(state, chat_id, end_ms):
    # 只有完整扫描过 [since, end) 才能判断消息已不可见。正在下载的消息仍保留。
    candidates = list(state.get("_route_reservations", {}).get(chat_id, {}).items())
    for slot in ("_live_pending", "_backfill_pending"):
        route = state.get(slot, {}).get(chat_id)
        if route and route.get("bound_msg_id"):
            candidates.append((route["bound_msg_id"], route))
    with _seen_lock:
        for mid, route in candidates:
            # 旧状态缺少绑定时间。绑定必定发生在待续期限内，保守地等到期限过去。
            bound_ms = route.get("create_time_ms", route.get("until", end_ms))
            if bound_ms < end_ms and mid not in _inflight:
                _consume_bound(state, chat_id, mid)


def _checkpoint(chat_id, ms, ids=(), channel=None):
    # 顶层秒游标兼容旧文件，额外保存毫秒余数、边界消息和待续命令。
    with _state_transaction():
        state = _load_state()
        current = state.get(chat_id)
        previous_ms = (current * 1000 + state.get("_backfill_ms", {}).get(chat_id, 0)
                       if type(current) is int else -1)
        if previous_ms > ms:
            raise RuntimeError("已有更新的补收进度")
        state[chat_id], offset = divmod(ms, 1000)
        for key, value in (("_backfill_ms", offset), ("_backfill_ids", list(ids))):
            entries = state.setdefault(key, {})
            if value:
                entries[chat_id] = value
            else:
                entries.pop(chat_id, None)
            if not entries:
                del state[key]
        if channel:
            channel.checkpoint(state)
            if channel.mid is None:
                _prune_reservations(state, chat_id, ms)
        _advance_live_records(state, chat_id, ms, previous_ms, ids)
        _save_state(state)


def _recover_chat(kb, chat_id, now_ms):
    state = _load_state()
    since = state.get(chat_id)
    if type(since) is not int or since <= 0:
        _checkpoint(chat_id, now_ms)
        return
    end = now_ms // 1000
    if since >= end:
        return
    messages = _history(chat_id, since, end)
    cursor = since * 1000 + state.get("_backfill_ms", {}).get(chat_id, 0)
    channel = _BackfillChannel(chat_id)
    # 旧版 IDs 覆盖起始秒，新版只需保留当前毫秒的完成记录。
    done = OrderedDict.fromkeys(state.get("_backfill_ids", {}).get(chat_id, []))
    previous_ids = set(done)
    for message in sorted((m for m in messages if isinstance(m, dict)), key=_created_ms):
        ms = _created_ms(message)
        mid = _string(message.get("message_id"))
        if ms < 0:
            print(f"[feishu] 跳过没有有效时间的消息 {mid}")
            continue
        if not cursor <= ms < end * 1000 or mid in previous_ids or mid in done:
            continue
        channel.advance(ms, mid)
        try:
            _recover_message(kb, chat_id, message, channel)
        except Exception as exc:
            print(f"[feishu] {chat_id} 消息 {mid} 补收暂停，下次重试：{exc}", flush=True)
            return
        if ms != cursor:
            done.clear()
            cursor = ms
        if mid:
            done[mid] = None
        _checkpoint(chat_id, cursor, done, channel)
    channel.advance(end * 1000)
    _checkpoint(chat_id, end * 1000, channel=channel)


def backfill(kb):
    """只查询完整的秒，群内逐条保存进度，首次以毫秒为起点。"""
    now_ms = int(time.time() * 1000)
    chat_ids = (sorted(_allowed_chat_ids()) if _whitelist_configured()
                else (chat.get("chat_id") for chat in _list_chats()))
    for chat_id in chat_ids:
        if not _chat_allowed(chat_id):
            continue
        try:
            _recover_chat(kb, chat_id, now_ms)
        except Exception as exc:
            print(f"[feishu] {chat_id} 补收暂停，保留上次进度：{exc}", flush=True)


def download_resource(message_id, file_key, kind="file"):
    """下载消息里的文件或图片。"""
    return _api(
        _session().get,
        f"{BASE}/im/v1/messages/{message_id}/resources/{file_key}",
        params={"type": kind},
        download=True, timeout=180,
    )


def _handle_file(kb, chat_id, msg, *, recovery=None, live=None):
    import channels
    import store

    try:
        try:
            content = json.loads(msg.content or "{}")
        except (TypeError, ValueError, RecursionError):
            content = {}
        if not isinstance(content, dict):
            content = {}
        if msg.message_type == "file":
            key = content.get("file_key")
            name = _string(content.get("file_name")) or f"{msg.message_id}.bin"
            kind = "file"
        elif msg.message_type == "image":
            key = content.get("image_key")
            name = f"{msg.message_id}.jpg"
            kind = "image"
        else:
            send_text(chat_id, "这条消息还收不了，请改发文件或图片。")
            return

        if not re.fullmatch(r"[A-Za-z0-9_-]+", _string(key)):
            if recovery:
                print(f"[feishu] 跳过附件标识缺失或无效的消息 {msg.message_id}")
            else:
                send_text(chat_id, "没读到附件，请重新发送。")
            return

        channel = recovery or live or FeishuChannel()
        folder = channels.take_pending(channel, chat_id) or "002-references/files"
        try:
            data = download_resource(msg.message_id, key, kind)
        except _UnavailableResource as exc:
            if not recovery:
                channel.send_text(chat_id, f"⚠️ {exc}")
                return
            print(f"[feishu] 跳过已删除、无权限或无效的附件 {msg.message_id}：{exc}")
            return
        path = store.save_file(kb, name, data, folder)
        store.git_commit(kb, path, f"file: {path.name}")
        channel.send_text(chat_id, f"✅ 文件已存入 {folder}\n{path.name}\n{len(data):,} 字节")
        return True
    except Exception as exc:  # noqa: BLE001
        if recovery:
            raise
        FeishuChannel().send_text(chat_id, f"⚠️ 文件存入失败：{exc}"[:2000])
        return False


def _handle(kb, chat_id, text, *, allow_commands, live=None):
    import channels

    print(f"[feishu] 收到 {chat_id}: {text[:40]}", flush=True)
    try:
        channels.handle_text(kb, live or FeishuChannel(), chat_id, text, allow_commands=allow_commands)
    except Exception as exc:  # noqa: BLE001
        try:
            send_text(chat_id, f"⚠️ 处理失败：{exc}"[:3000])
        except Exception:  # noqa: BLE001
            pass
        return False


def _claim_message(mid, owner, *, polling=None):
    with _seen_lock:
        if mid in _seen:
            if polling is not None:
                polling.replay(*_seen[mid])
            return False
        if mid in _inflight:
            if polling:
                raise RuntimeError("这条消息还在处理中")
            return False
        _inflight[mid] = owner
        return True


def _finish_message(mid, owner, success, route=None, *, live=False):
    with _seen_lock:
        if _inflight.get(mid) is not owner:
            return
        del _inflight[mid]
        if success:
            _seen[mid] = (route, live)
            if len(_seen) > _SEEN_LIMIT:
                _seen.popitem(last=False)


def _run_live(kb, msg, *, owner, from_user):
    success = False
    ms = _created_ms({"create_time": getattr(msg, "create_time", None)})
    live = _LiveChannel(msg.chat_id, msg.message_id, ms if ms >= 0 else int(time.time() * 1000))
    try:
        success = _dispatch(kb, msg, from_user=from_user, live=live) is not False
        if success:
            live.complete()
    finally:
        _finish_message(msg.message_id, owner, success, live.route, live=True)


def _dispatch(kb, msg, *, from_user=False, live=None):
    if not _chat_allowed(getattr(msg, "chat_id", None)):
        return
    kind = getattr(msg, "message_type", None)
    if kind in _MEDIA_TYPES:
        result = _handle_file(kb, msg.chat_id, msg, live=live)
        if result and from_user:
            _confirm_user_chat(msg.chat_id)
        return result
    text, command = _parse_message(kind, getattr(msg, "content", None))
    if from_user and text:
        _confirm_user_chat(msg.chat_id)
    if command and text.lower() == "/chatid":
        try:
            send_text(msg.chat_id, (
                f"当前会话 ID：{msg.chat_id}\n"
                "想让机器人只看这里，把下面这行复制到 .env 里，然后重启机器人。\n"
                f"FEISHU_CHAT_IDS={msg.chat_id}"
            ))
        except Exception as exc:  # noqa: BLE001
            print(f"[feishu] 会话 ID 发送失败：{exc}", flush=True)
        return
    if text:
        return _handle(kb, msg.chat_id, text, allow_commands=command, live=live)
    elif kind != "text":
        hint = ("没读到文字或链接。如果是图片，请直接发图片。" if kind == "post"
                else "没读到这条消息的内容，请复制链接或文字发给我。")
        try:
            send_text(msg.chat_id, hint)
        except Exception as exc:  # noqa: BLE001
            print(f"[feishu] 提示发送失败：{exc}", flush=True)


def _on_message(kb, event):
    sender_type = getattr(getattr(event, "sender", None), "sender_type", "")
    if sender_type == "app":
        return
    msg = getattr(event, "message", None)
    mid = _string(getattr(msg, "message_id", None))
    owner = object()
    if not mid or not _chat_allowed(getattr(msg, "chat_id", None)) or not _claim_message(mid, owner):
        return
    try:
        threading.Thread(target=_run_live, args=(kb, msg),
                         kwargs={"owner": owner, "from_user": sender_type == "user"}, daemon=True).start()
    except Exception:
        _finish_message(mid, owner, False)
        raise


def start(kb):
    """阻塞式启动长连接；断线自动重连。"""
    import lark_oapi as lark
    from lark_oapi.api.im.v1 import P2ImMessageReceiveV1

    allowed = _allowed_chat_ids()
    if _whitelist_configured():
        print(f"[feishu] 白名单模式（仅监听 {len(allowed)} 个指定会话）", flush=True)
    else:
        print("[feishu] 未设白名单（监听全部可见会话）", flush=True)

    def on_message(data: P2ImMessageReceiveV1) -> None:
        _on_message(kb, getattr(data, "event", None))

    handler = (
        lark.EventDispatcherHandler.builder("", "")
        .register_p2_im_message_receive_v1(on_message)
        .build()
    )

    # 长连接会偶发 keepalive 超时且不自动恢复；用历史轮询兜底。
    # 长连接正常时 _seen 会去重，不会重复处理同一条消息。
    interval = max(20, int(os.environ.get("FEISHU_POLL_SECONDS", "60") or 60))

    def _poll_job():
        while True:
            try:
                backfill(kb)
            except Exception as exc:  # noqa: BLE001
                print(f"[feishu] 轮询跳过：{exc}", flush=True)
            time.sleep(interval)

    threading.Thread(target=_poll_job, daemon=True, name="feishu-poll").start()

    while True:
        try:
            app_id, app_secret = _credentials()
            client = lark.ws.Client(
                app_id, app_secret,
                event_handler=handler,
                log_level=lark.LogLevel.WARNING,
            )
            print("[feishu] 长连接启动中…", flush=True)
            client.start()
        except Exception as exc:  # noqa: BLE001
            print(f"[feishu] 连接断开：{exc}，30 秒后重连", flush=True)
        time.sleep(30)
