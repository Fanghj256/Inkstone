"""只读体检。不要调用收件箱启动、同步或日志初始化代码。"""

import importlib.util
import os
import re
from collections import Counter

import requests

import feishu
import runtime_paths as paths
import tg
from setup_cli import kb_location, masked, settings
from windows_status import check_windows

OK, WARN, FAIL = "通过", "提醒", "需处理"
VIDEO = ("yt_dlp", "faster_whisper", "rapidocr_onnxruntime", "cv2", "numpy", "zhconv")


def _files(report, config):
    try:
        folder = paths.data_dir()
        log = paths.log_file()
        shown = masked(folder, config)
        if folder.is_dir() and os.access(folder, os.R_OK | os.W_OK):
            report(OK, f"运行数据目录可读写：{shown}")
        elif folder.exists():
            report(FAIL, f"请检查运行数据目录类型和读写权限：{shown}")
        else:
            parent = next((p for p in folder.parents if p.exists()), None)
            if parent and parent.is_dir() and os.access(parent, os.W_OK):
                report(WARN, f"运行数据目录尚未创建，首次运行时会创建：{shown}")
            else:
                report(FAIL, f"无法创建运行数据目录，请检查上级文件夹权限：{shown}")
    except (OSError, ValueError, RuntimeError):
        report(FAIL, "请检查 INKSTONE_DATA_DIR、LOG_FILE 的引号、路径变量和访问权限。")
        return

    state = folder / paths.STATE_NAME
    try:
        feishu._read_state(state)
        report(OK, "feishu_state.json 可读，JSON 格式正常。")
    except FileNotFoundError:
        report(WARN, "尚无 feishu_state.json，首次运行飞书后再看。")
    except (ValueError, OSError, RecursionError):
        report(FAIL, "feishu_state.json 损坏或无法读取，请检查权限并从备份恢复。")

    for name, active in ((paths.STATE_NAME, state), ("inbox.log", log)):
        legacy = paths.ROOT / name
        if active != legacy and legacy.is_file():
            report(WARN, f"代码目录有旧版 {name}，确认新目录记录完整后再归档。")

    if log is None:
        report(WARN, "文件日志已关闭，需要排错时请检查 LOG_FILE。")
        return
    try:
        with log.open("rb") as stream:
            stream.seek(max(0, stream.seek(0, os.SEEK_END) - 32768))
            tail = stream.read(32768).decode("utf-8", "replace")
        if re.search(r"error|exception|traceback|critical|失败|异常|报错", tail, re.I):
            report(WARN, "日志末尾有报错线索，请在本机检查最近的 inbox.log。")
        else:
            report(OK, "日志可读，末尾未见明显报错。")
    except FileNotFoundError:
        report(WARN, "尚无 inbox.log，启动后再检查。")
    except OSError:
        report(WARN, "无法读取日志，请检查 LOG_FILE 和文件权限。")


def _whitelist(report):
    raw = os.getenv("FEISHU_CHAT_IDS", "").strip()
    if not raw:
        report(WARN, "FEISHU_CHAT_IDS 留空，在专属群发 /chatid 后填入白名单并重启。")
        return set()
    groups = re.split(r"[,，]", raw)
    ids = set(raw.replace("，", " ").replace(",", " ").split())
    if not all(group.strip() for group in groups) or not all(map(feishu._valid_chat_id, ids)):
        report(FAIL, "FEISHU_CHAT_IDS 有空项或非法 ID，请填写 /chatid 返回的 oc_ 开头的群 ID。")
        return set()
    report(OK, f"飞书白名单格式正常，共 {len(ids)} 个群。")
    return ids


class FeishuError(Exception):
    """只携带可安全展示的诊断，不传播原始响应。"""

    def __init__(self, level, message):
        super().__init__(message)
        self.level = level


def _request(session, endpoint, **kwargs):
    method = session.post if "json" in kwargs else session.get
    response = method(feishu.BASE + endpoint, timeout=8, allow_redirects=False, **kwargs)
    status = response.status_code
    if status == 429 or 500 <= status < 600:
        raise FeishuError(WARN, f"飞书限流或服务暂时不可用（HTTP {status}），请稍后重试。")
    if status == 403:
        return None
    if status != 200 and not 400 <= status < 500:
        raise requests.RequestException
    try:
        body = response.json()
    except ValueError:
        if status == 200:
            raise
        body = {}
    if not isinstance(body, dict):
        raise ValueError
    code = body.get("code")
    if status == 200 and code == 0:
        return body
    msg = str(body.get("msg", ""))
    detail = f"业务码 {code}" if type(code) is int else f"HTTP {status}"
    if re.search(r"rate limit|too many requests|frequency limit|限流|频率过高", msg, re.I):
        raise FeishuError(WARN, f"飞书请求过于频繁（{detail}），请稍后重试。")
    if "json" in kwargs:
        return None
    if re.search(r"not (?:in\b|a member)|chat (?:not found|does not exist)|不在群|群不存在", msg, re.I):
        raise FeishuError(FAIL, f"飞书群不存在或机器人未入群（{detail}），请核对群 ID 和群成员。")
    if code in (99991672, 99991679) or re.search(
        r"permission denied|access denied|insufficient permission|missing scope|scope.*(?:required|denied)|权限不足|无权限", msg, re.I
    ):
        return None
    action = "列群" if endpoint.endswith("/chats") else "读群历史"
    raise FeishuError(FAIL, f"飞书{action}失败（{detail}），请在开放平台核对错误码和应用状态。")


def _online(report, allowed):
    with feishu._session() as session:
        auth = _request(session, "/auth/v3/tenant_access_token/internal", json={
            "app_id": os.environ["FEISHU_APP_ID"].strip(),
            "app_secret": os.environ["FEISHU_APP_SECRET"].strip(),
        })
        token = auth and auth.get("tenant_access_token")
        if not isinstance(token, str) or not token.strip():
            report(FAIL, "飞书凭据验证失败，请核对 App ID 和 App Secret。")
            return
        report(OK, "飞书凭据验证成功。")
        headers = {"Authorization": f"Bearer {token}"}
        joined, seen = [], set()
        params = {"page_size": 50}
        complete = False
        for _ in range(20):
            page = _request(session, "/im/v1/chats", headers=headers, params=params)
            if page is None:
                report(FAIL, "无法列群，请补充 im:chat:readonly 权限，点「创建版本 → 发布」。")
                return
            data = page["data"]
            for item in data.get("items") or []:
                if feishu._valid_chat_id(item.get("chat_id")):
                    joined.append(item["chat_id"])
            if not data.get("has_more"):
                complete = True
                break
            cursor = data.get("page_token")
            if not cursor or cursor in seen:
                break
            seen.add(cursor)
            params = {"page_size": 50, "page_token": cursor}
        if not complete:
            report(WARN, "列群分页重复或达到 20 页上限，白名单只核对了部分群，请手动确认。")
        missing = allowed.difference(joined)
        if missing and complete:
            report(FAIL, f"有 {len(missing)} 个白名单群不在列表中，请核对群 ID 或拉机器人入群。")
        elif allowed and not missing:
            report(OK, "机器人已加入所有白名单群。")
        if not joined:
            if not allowed or not complete:
                report(WARN, "未找到可试读的群，请把机器人拉进专属收集群。")
            return
        report(OK, f"已列出 {len(joined)} 个群。")
        target = next((x for x in joined if x in allowed), joined[0])
        history = _request(session, "/im/v1/messages", headers=headers, params={
            "container_id_type": "chat", "container_id": target, "page_size": 1,
        })
        if history is None:
            report(FAIL, "读群历史失败，请补充 im:message 和 im:message.group_msg 权限，点「创建版本 → 发布」。")
        else:
            report(OK, "群历史试读成功。")


def _config(report, config, offline):
    raw = os.getenv("KB_ROOT", "").strip()
    try:
        kb = kb_location(raw)
        if kb.is_dir() and os.access(kb, os.R_OK | os.W_OK):
            report(OK, "KB_ROOT 文件夹存在且可读写。")
        else:
            report(FAIL, "请设置 KB_ROOT，确认文件夹存在且可读写。")
    except (ValueError, OSError):
        report(FAIL, "请设置 KB_ROOT，检查路径和引号。")
    _files(report, config)

    enabled = []
    for name, keys in (("TELEGRAM", ("TOKEN", "CHAT_ID")), ("FEISHU", ("FEISHU_APP_ID", "FEISHU_APP_SECRET"))):
        switch = os.getenv(name + "_ENABLED")
        present = [bool(os.getenv(key, "").strip()) for key in keys]
        if switch is not None and switch.strip() == "0":
            continue
        # inbox 只在有 TOKEN 时默认启动 Telegram，单独残留的 CHAT_ID 不会启用它。
        configured = present[0] if name == "TELEGRAM" else any(present)
        if switch is None and not configured:
            continue
        enabled.append(name)
        ready = all(present)
        pair = " 和 ".join(keys)
        report(OK if ready else FAIL, f"{pair} 已填写。" if ready else f"请同时填写 {pair}，不用时设 {name}_ENABLED=0。")
        if name == "FEISHU":
            allowed = _whitelist(report)
            if offline:
                report(WARN, "--offline 已跳过飞书联网检查，需要核对权限时去掉该参数。")
            elif ready:
                try:
                    _online(report, allowed)
                except FeishuError as exc:
                    report(exc.level, str(exc))
                except (requests.RequestException, OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
                    report(WARN, "无法完成飞书检查，请检查网络、代理或服务响应，稍后重试或加 --offline。")
            report(WARN, "先启动 uv run inbox.py，再保存长连接事件 im.message.receive_v1，改权限后点「创建版本 → 发布」。")
    if not enabled:
        report(FAIL, "请至少启用一个收信渠道，运行 uv run python manage.py init。")


def diagnose(offline=False, out=print):
    counts = Counter()

    def report(level, message):
        counts[level] += 1
        out(f"[{level}] {message}")

    try:
        config = tg.parse_env((paths.ROOT / ".env").read_text(encoding="utf-8-sig"))
        with settings(config):
            report(OK, ".env 已读取。")
            _config(report, config, offline)
    except FileNotFoundError:
        report(FAIL, "缺少 .env，请运行 uv run python manage.py init。")
    except (ValueError, OSError, RuntimeError):
        report(FAIL, "请检查 .env 编码、权限、路径引号和 INKSTONE_DATA_DIR 设置。")

    try:
        installed = all(importlib.util.find_spec(name) is not None for name in VIDEO)
    except (ImportError, ValueError, OSError):
        installed = False
    if installed:
        report(OK, "视频可选依赖已安装。")
    else:
        report(WARN, "需要视频转笔记时运行 uv sync --locked --extra video")
    check_windows(paths.ROOT, lambda ok, msg: report(OK if ok else WARN, msg))
    out(f"汇总：通过 {counts[OK]} 项，提醒 {counts[WARN]} 项，需处理 {counts[FAIL]} 项。")
    return int(bool(counts[FAIL]))
