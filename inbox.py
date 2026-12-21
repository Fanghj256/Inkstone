"""收件箱主程序。

两种用法：

  python inbox.py                        # 常驻，收 Telegram 消息
  python inbox.py --url https://...      # 手动测一个链接（不经过 Telegram）

流程：取消息 → 拆链接 → 按域名分派提取器 → 写 YAML + 原子落盘 → git commit → 回执
"""

import argparse
import json
import os
import re
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import channels
import logutil
import store
import tg

# Windows 控制台多为 GBK，emoji 会直接抛 UnicodeEncodeError。
# 只把不可编码字符替换掉，不改编码，避免中文乱码。
try:
    sys.stdout.reconfigure(errors="replace")
except Exception:
    pass

URL_RE = channels.URL_RE
ROUTES = channels.ROUTES

# 刚收到的文件记在这里，方便下一条消息说「这两个存成视频转写稿」。
# 只放内存：bot 重启后失效，30 分钟也够用了。
RECENT_TTL = channels.RECENT_TTL
RECENT_LIMIT = 10
_recent = {}          # chat_id -> [{"path", "name", "unique", "at"}]

# 「这几个文件放到视频转写稿」这类指令的目标目录
ROUTE_TARGETS = channels.ROUTE_TARGETS
_DIRECTIVE_RE = re.compile(
    r"存(?:入|到|成|为|进)|放(?:到|入|进)|移(?:到|入)|归(?:到|入)|"
    r"改(?:成|为|到)|转(?:成|到|为)|作为|当做"
)
_REFER_RE = re.compile(r"这|那|刚才|刚刚|上面|前面|刚发|文件|\.md", re.I)
_QUESTION_RE = re.compile(r"[？?]|哪|吗|怎么|如何")
_COUNT_RE = re.compile(r"([一二两三四五六几])\s*(?:个|篇|份)")
_COUNT = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "几": 3}


def kb_root():
    raw = os.environ.get("KB_ROOT", "").strip()
    if not raw:
        sys.exit("`.env` 里没有 KB_ROOT。")
    return Path(raw)


def process(url, kb):
    """兼容旧调用：抓一篇网页的实际实现已经搬到 channels.process。"""
    return channels.process(url, kb)


def split_prefix(text):
    return channels.split_prefix(text)


def save_text(kb, text, rel_dir="001-inbox", kind="idea"):
    return channels.save_text(kb, text, rel_dir, kind, channel="telegram")


def remember_file(chat_id, doc, path):
    items = _recent.setdefault(chat_id, [])
    items.append({
        "path": path,
        "name": path.name,
        "unique": doc.get("file_unique_id", ""),
        "at": time.time(),
    })
    del items[:-RECENT_LIMIT]


def recent_files(chat_id):
    now = time.time()
    items = [
        i for i in _recent.get(chat_id, [])
        if now - i["at"] <= RECENT_TTL and i["path"].exists()
    ]
    _recent[chat_id] = items
    return items


def detect_file_route(text):
    """识别「这两个存入视频转写稿」这类指令，返回 (目标目录, 取最近几个)。"""
    t = text.strip()
    if not t or len(t) > 40 or _QUESTION_RE.search(t):
        return None
    if not (_DIRECTIVE_RE.search(t) and _REFER_RE.search(t)):
        return None
    folder = next((f for f, words in ROUTE_TARGETS if any(w in t for w in words)), None)
    if not folder:
        return None
    m = _COUNT_RE.search(t)
    return folder, (_COUNT.get(m.group(1)) if m else None)


def move_files(kb, items, folder):
    """把最近收到的文件挪到目标目录，返回新路径。"""
    moved = []
    for item in items:
        src = item["path"]
        dst = kb / folder / src.name
        if src.parent == dst.parent:
            continue
        if dst.exists():
            dst = dst.with_name(f"{dst.stem}-{int(time.time())}{dst.suffix}")
        store.git_move(kb, src, dst, f"move: {src.name} -> {folder}")
        moved.append(dst)
    return moved


def handle_urls(urls, kb):
    """CLI 用：同步处理（视频也等它跑完），返回可直接打印的回执。"""
    return "\n\n".join(channels.fetch_sync(url, kb) for url in urls)


def handle_document(msg, kb, rel_dir=None):
    doc = msg["document"]
    size = doc.get("file_size", 0)
    if size > 19 * 1024 * 1024:
        return f"⚠️ 文件 {size / 1048576:.1f} MB，超过 bot 的 20MB 下载上限。改走本地目录或网盘。"

    data = tg.download(doc["file_id"])

    folder = rel_dir or "002-references/files"
    path = store.save_file(kb, doc.get("file_name", "unnamed"), data, folder)
    store.git_commit(kb, path, f"file: {path.name}")
    remember_file(msg["chat"]["id"], doc, path)
    return f"✅ 文件已存入 {folder}\n{path.name}\n{len(data)} 字节"


def handle_message(msg, kb):
    chat_id = msg["chat"]["id"]
    allowed_chat = os.environ.get("CHAT_ID", "").strip()
    if not allowed_chat:
        print(f"[telegram] 待配置 CHAT_ID：{chat_id}（消息未处理）", flush=True)
        return
    if str(chat_id) != allowed_chat:
        return

    text = (msg.get("text") or msg.get("caption") or "").strip()
    channel = channels.TelegramChannel()

    # /learn <视频编号>：在 003-notes 建一篇关联 raw 视频的学习笔记草稿
    if channels.learn(kb, channel, chat_id, text):
        return

    rel_dir, body = split_prefix(text)
    replied = msg.get("reply_to_message") or {}

    # 回复某个文件消息再发 /video：把那个文件挪过去
    if rel_dir and not msg.get("document") and not body and replied.get("document"):
        doc = replied["document"]
        target = next((
            i for i in reversed(recent_files(chat_id))
            if (doc.get("file_unique_id") and i["unique"] == doc["file_unique_id"])
            or (doc.get("file_name") and i["name"] == doc["file_name"])
        ), None)
        if not target:
            return channel.send_text(
                chat_id,
                "找不到这条文件的入库记录（bot 可能重启过）。重新发一次文件，在说明里带上 /video。",
            )
        moved = move_files(kb, [target], rel_dir)
        _recent[chat_id] = [i for i in _recent.get(chat_id, []) if i is not target]
        channels.clear_pending(channel, chat_id)
        if not moved:
            return channel.send_text(chat_id, f"这个文件已经在 {rel_dir} 里了。")
        return channel.send_text(chat_id, f"✅ 已移入 {rel_dir}\n{moved[0].name}")

    if msg.get("document"):
        folder = rel_dir or channels.take_pending(channel, chat_id)
        reply = handle_document(msg, kb, folder)
        if not folder:
            reply += "\n想存成视频转写稿？在刚才那条文件消息上回复 /video。"
        return channel.send_text(chat_id, reply)

    urls = URL_RE.findall(body)
    if urls:
        channels.handle_urls(
            kb, channel, chat_id, urls,
            force_video=(rel_dir == ROUTES["/video"]),
        )
        return

    route_cmd = detect_file_route(body)
    if route_cmd:
        folder, count = route_cmd
        items = recent_files(chat_id)
        picked = items if not count else items[-count:]
        moved = move_files(kb, picked, folder) if picked else []
        moved_ids = {id(i) for i in picked}
        _recent[chat_id] = [i for i in _recent.get(chat_id, []) if id(i) not in moved_ids]
        channels.clear_pending(channel, chat_id)
        if not picked:
            return channel.send_text(
                chat_id,
                "最近 30 分钟没有可移动的文件。先发文件，或回复文件消息发 /video。",
            )
        if not moved:
            return channel.send_text(chat_id, f"这些文件已经在 {folder} 里了。")
        lines = [f"✅ 已存入 {folder}"]
        lines += [str(p.relative_to(kb)).replace("\\", "/") for p in moved]
        return channel.send_text(chat_id, "\n".join(lines))

    # 只发了一个前缀：记住目标目录，等下一条文件或文字
    if rel_dir and not body:
        channels.set_pending(channel, chat_id, rel_dir)
        return channel.send_text(
            chat_id,
            f"收到，接下来 {RECENT_TTL // 60} 分钟内发的文件或文字会存到 {rel_dir}。",
        )

    if body:
        folder = rel_dir or channels.take_pending(channel, chat_id) or "001-inbox"
        path = save_text(kb, body, folder, kind=folder.split("/")[-1])
        return channel.send_text(chat_id, f"已存入 {folder}\n{path.name}")
    return None


class _TelegramBackoff:
    def __init__(self):
        self.delay = 0
        self.kind = None
        self.next_report = 0
        self.silent = 0

    def failed(self, exc):
        if isinstance(exc, ConnectionError):
            kind = "network"
            message = "Telegram 暂时连不上，国内没开代理时很常见。会自动降低重试频率，不影响飞书。"
        elif re.search(r"\b401\b", str(exc)):
            kind = "auth"
            message = "Telegram 登录失败（401），请检查 .env 里的 TOKEN 并重启。会自动降低重试频率。"
        else:
            kind = "api"
            message = f"Telegram 请求失败（{exc}），会自动降低重试频率。"

        now = time.monotonic()
        if kind != self.kind:
            print(f"[telegram] {message}", flush=True)
            self.kind = kind
            self.next_report = now + 1800
            self.silent = 0
        elif now >= self.next_report:
            print(f"[telegram] Telegram 仍未恢复，期间已静默重试 {self.silent} 次。", flush=True)
            self.next_report = now + 1800
            self.silent = 0
        else:
            self.silent += 1

        initial = 10 if kind == "network" else 5
        self.delay = min(120, self.delay * 2 or initial)
        time.sleep(self.delay)

    def connected(self):
        if self.kind:
            print("[telegram] Telegram 已恢复连接。", flush=True)
            self.kind = None
            self.delay = self.silent = 0


def _serve(kb, auto_proxy=False):
    """验证 Telegram 连接并长轮询。在自动模式下，切换代理时保留 offset。"""
    started = False
    offset = 0
    failed_ports = set()
    backoff = _TelegramBackoff()
    while True:
        try:
            if not started:
                me = tg.api("getMe")
                print(f"[{time.strftime('%H:%M:%S')}] 收件箱已启动 @{me.get('username')}，Ctrl+C 退出。", flush=True)
                backoff.connected()
                started = True
                failed_ports.clear()
                continue

            updates = tg.api(
                "getUpdates", http_timeout=60, timeout=35,
                offset=offset, allowed_updates=["message", "channel_post"],
            )
        except (ConnectionError, RuntimeError) as exc:
            if auto_proxy and isinstance(exc, ConnectionError):
                current_port = _proxy_port_from_env()
                if current_port is not None:
                    failed_ports.add(current_port)
                port = _proxy_port(exclude=frozenset(failed_ports))
                if port is not None:
                    _set_proxy(_proxy_url(port))
                    # 本轮先试完其他端口，避免每次切换都写日志。
                    continue
            failed_ports.clear()
            backoff.failed(exc)
            continue

        backoff.connected()
        failed_ports.clear()
        for u in updates:
            offset = u["update_id"] + 1
            msg = u.get("message") or u.get("channel_post")
            if not msg:
                continue
            try:
                handle_message(msg, kb)
            except Exception as exc:  # noqa: BLE001
                print(f"[{time.strftime('%H:%M:%S')}] 处理消息出错：{exc}", flush=True)


def _failure_line(path):
    def short(value, limit):
        if not isinstance(value, str):
            return ""
        value = " ".join(value.split()).encode("utf-8", "replace").decode("utf-8")
        return value if len(value) <= limit else value[:limit - 1] + "…"

    try:
        record = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return f"· {path.name}\n  这条记录读不出来。"
    if not isinstance(record, dict):
        record = {}
    label = short(record.get("url"), 160) or short(record.get("title"), 160) or path.name
    reason = short(record.get("error"), 100) or "没有记录原因"
    return f"· {label}\n  {reason}"


def _failed_summary(files):
    text = f"上次有 {len(files)} 条内容没抓成功。\n"
    shown = 0
    for path in files[:10]:
        line = _failure_line(path)
        # 飞书截到 3000 字，留出位置给剩余条数和处理提示。
        if len(text) + len(line) + 1 > 2850:
            break
        text += "\n" + line
        shown += 1
    if shown < len(files):
        text += f"\n\n其余 {len(files) - shown} 条请直接查看 002-references/failed/ 文件夹。"
    return text + "\n\n想重试就把原链接再发给我。处理完或不需要了，删掉 002-references/failed/ 里对应的文件就好。"


def _feishu_enabled(*, warn=False):
    if os.environ.get("FEISHU_ENABLED", "1").strip() == "0":
        return False
    keys = ("FEISHU_APP_ID", "FEISHU_APP_SECRET")
    missing = [key for key in keys if not os.environ.get(key, "").strip()]
    if warn and len(missing) == 1:
        print(f"[feishu] 缺少 {missing[0]}，飞书暂未启用。请在 .env 补齐后重启。", flush=True)
    return not missing


def notify_failed(kb, startup_state=None):
    folder = kb / "002-references" / "failed"
    try:
        files = sorted((p for p in folder.glob("*.json") if p.is_file()), reverse=True)
    except OSError as exc:
        print(f"读取失败清单出错：{exc}", flush=True)
        return
    if not files:
        return
    text = _failed_summary(files)
    telegram = (os.environ.get("TOKEN", "").strip()
                and os.environ.get("TELEGRAM_ENABLED", "1").strip() != "0")
    feishu_enabled = _feishu_enabled()
    if telegram and feishu_enabled:
        # Telegram 代理超时时，飞书仍可立即发送。
        worker = threading.Thread(target=_notify_telegram, args=(text,), daemon=True)
        worker.start()
        _notify_feishu(text, startup_state)
        worker.join()
    elif telegram:
        _notify_telegram(text)
    elif feishu_enabled:
        _notify_feishu(text, startup_state)


def _notify_telegram(text):
    try:
        tg.send(text)
    except Exception as exc:  # noqa: BLE001
        print(f"[telegram] 失败提醒没发出去：{exc}", flush=True)


def _notify_feishu(text, startup_state):
    try:
        import feishu
        targets = feishu.summary_targets(startup_state)
    except Exception as exc:  # noqa: BLE001
        print(f"[feishu] 无法确定失败提醒的接收会话：{exc}", flush=True)
        return
    for chat_id in targets:
        try:
            feishu.send_text(chat_id, text)
        except Exception as exc:  # noqa: BLE001
            print(f"[feishu] 失败提醒没发到 {chat_id}：{exc}", flush=True)


def _delayed_summary(kb, startup_state):
    time.sleep(5)
    notify_failed(kb, startup_state)


def _proxy_url(port):
    return f"http://127.0.0.1:{port}"


def _set_proxy(proxy):
    """PROXY 是给 requests/tg 用的；HTTP(S)_PROXY 给 gh/git 等子进程。"""
    os.environ["PROXY"] = proxy
    os.environ["HTTP_PROXY"] = proxy
    os.environ["HTTPS_PROXY"] = proxy


def _proxy_port_from_env():
    """当前 PROXY 里的本机端口；解析不了就当作没匹配到。"""
    raw = os.environ.get("PROXY", "").strip()
    if not raw:
        return None
    try:
        return urlparse(raw).port
    except ValueError:
        return None


def _proxy_port(exclude=()):
    """本机代理是否起来了；Clash 新老版本端口都认。

    exclude 用于连接失败后的重新探测：跳过本轮已失败的端口。
    """
    for port in (7897, 10808, 7890):
        if port in exclude:
            continue
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return port
        except OSError:
            continue
    return None


def _telegram_supervisor(kb):
    """没有代理时静默等待；Clash/代理起来后自动接上 Telegram 并补收。"""
    while True:
        port = _proxy_port()
        if not port:
            time.sleep(20)
            continue
        _set_proxy(_proxy_url(port))
        print(f"[telegram] 检测到代理 {port}，开始连接并补收…", flush=True)
        try:
            _serve(kb, auto_proxy=True)
        except KeyboardInterrupt:
            raise
        except Exception as exc:  # noqa: BLE001
            print(f"[telegram] 代理模式异常：{exc}，30 秒后重试", flush=True)
            time.sleep(30)


def _setup_bot_logging():
    """仅在常驻 bot 模式启用轮转文件日志；可通过环境变量调整或关闭。"""
    raw_path = os.environ.get("LOG_FILE", "").strip()
    if raw_path.lower() in {"0", "off", "false", "none"}:
        return None
    log_path = Path(raw_path) if raw_path else Path(__file__).resolve().parent / "inbox.log"
    try:
        max_bytes = int(os.environ.get("INKSTONE_LOG_MAX_BYTES", str(logutil.DEFAULT_MAX_BYTES)))
    except ValueError:
        max_bytes = logutil.DEFAULT_MAX_BYTES
    try:
        backup_count = int(os.environ.get("INKSTONE_LOG_BACKUPS", str(logutil.DEFAULT_BACKUP_COUNT)))
    except ValueError:
        backup_count = logutil.DEFAULT_BACKUP_COUNT
    return logutil.setup_file_logging(
        log_path,
        max_bytes=max(0, max_bytes),
        backup_count=max(0, backup_count),
    )


def run_bot():
    """守护外壳：进程内任何异常都不退出，30 秒后重来。开机自启靠它兜底。"""
    log_handle = _setup_bot_logging()
    try:
        _run_bot()
    finally:
        if log_handle is not None:
            log_handle.teardown()


def _run_bot():
    kb = kb_root()

    feishu_enabled = _feishu_enabled(warn=True)
    startup_state = {}

    # 飞书通道和 Telegram 并行跑，两个入口共用同一套抓取与落盘
    if feishu_enabled:
        try:
            import feishu
            # 提醒只参考启动前已经确认的互动会话。
            startup_state = feishu._load_state() or {}
            threading.Thread(
                target=feishu.start, args=(kb,), daemon=True, name="feishu",
            ).start()
            print("[feishu] 通道已启用", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"[feishu] 启动失败：{exc}", flush=True)

    threading.Thread(target=_delayed_summary, args=(kb, startup_state), daemon=True).start()

    telegram_enabled = os.environ.get("TELEGRAM_ENABLED", "1").strip() != "0"
    if not telegram_enabled:
        if not feishu_enabled:
            sys.exit("`.env` 里 Telegram 和飞书都被禁用了，没有可启动的通道。")
        print("[telegram] 已禁用（TELEGRAM_ENABLED=0），只跑飞书通道", flush=True)
        while True:
            time.sleep(3600)

    if not os.environ.get("TOKEN", "").strip():
        if not feishu_enabled:
            sys.exit("`.env` 里没有 TOKEN，也没有启用飞书，没有可启动的通道。")
        print("[telegram] 未配置 TOKEN，只跑飞书通道", flush=True)
        while True:
            time.sleep(3600)

    # 公司网不开 Clash 时 PROXY 留空：不撞墙，安静等代理；
    # 换到别的 WiFi 并打开 Clash 后自动接上，补收 Telegram 队列。
    if not os.environ.get("PROXY", "").strip():
        threading.Thread(
            target=_telegram_supervisor, args=(kb,), daemon=True, name="tg-supervisor",
        ).start()
        print("[telegram] 无代理，等待 Clash/代理启动…", flush=True)
        while True:
            time.sleep(3600)

    while True:
        try:
            _serve(kb)
        except KeyboardInterrupt:
            raise
        except Exception as exc:  # noqa: BLE001
            print(f"[{time.strftime('%H:%M:%S')}] 收件箱异常：{exc}，30 秒后重启", flush=True)
            time.sleep(30)


def main():
    parser = argparse.ArgumentParser(description="个人知识库收件箱")
    parser.add_argument("--url", action="append", default=[], help="手动处理链接，可重复")
    parser.add_argument("--text", help="写一条文字（支持 /note /video /idea 前缀）")
    args = parser.parse_args()

    tg.load_env()
    kb = kb_root()

    if args.url:
        print(handle_urls(args.url, kb))
        return
    if args.text:
        rel_dir, body = split_prefix(args.text)
        folder = rel_dir or "001-inbox"
        print(save_text(kb, body, folder, kind=folder.split("/")[-1]))
        return

    run_bot()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n已停止。")
