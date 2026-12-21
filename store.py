"""落盘：命名、去重、YAML frontmatter、原子写、git commit。"""

import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import requests
import yaml

CST = timezone(timedelta(hours=8))

# 网页抓取和视频转写可能同时提交，避免 git index.lock 冲突
_GIT_LOCK = threading.Lock()

IMAGE_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"
)
IMAGE_EXTS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}

# 这些参数只是追踪用的，去掉之后同一个链接才算同一个
TRACKING = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "spm", "from", "share_from", "ref", "ref_src", "ref_url", "s", "t",
    "fbclid", "gclid", "igshid", "mc_cid", "mc_eid",
}


def now_iso():
    return datetime.now(CST).isoformat(timespec="seconds")


def canonical(url):
    """去掉追踪参数和锚点，让同一篇文章只有一个指纹。"""
    p = urlparse(url.strip())
    query = [(k, v) for k, v in parse_qsl(p.query) if k.lower() not in TRACKING]
    return urlunparse((p.scheme, p.netloc.lower(), p.path, "", urlencode(query), ""))


def url_hash(url):
    return hashlib.sha1(canonical(url).encode("utf-8")).hexdigest()[:8]


def atomic_write_text(path, content):
    """先写 .tmp 再 replace；Windows 下跨盘/占用也不会留下半截文件。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         suffix=".tmp", delete=False) as handle:
            pending = Path(handle.name)
            handle.write(content)
        os.replace(pending, path)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)
    return path


def _save_new_file(path, data):
    """先写完再发布。遇到同名文件时追加编号，保留原文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as handle:
            pending = Path(handle.name)
            handle.write(data)
        candidate = path
        number = 1
        while True:
            try:
                if os.name == "nt":
                    pending.rename(candidate)
                else:
                    os.link(pending, candidate)
                return candidate
            except FileExistsError:
                number += 1
                candidate = path.with_name(f"{path.stem}-{number}{path.suffix}")
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def dump_frontmatter(meta):
    return yaml.safe_dump(meta, allow_unicode=True, sort_keys=False, width=1000).strip()


def md_document(meta, body, heading=None):
    """frontmatter + 可选标题 + 正文。所有 Markdown 落盘只走这一个格式。"""
    front = dump_frontmatter(meta)
    parts = [f"---\n{front}\n---", ""]
    if heading:
        parts += [f"# {heading}", ""]
    parts.append(body.strip())
    return "\n".join(parts) + "\n"


def slugify(title, maxlen=40):
    s = re.sub(r'[\\/:*?"<>|\r\n\t]', " ", title or "")
    s = re.sub(r"\s+", "-", s.strip())
    s = s.strip(".-") or "untitled"
    return s[:maxlen].rstrip(".-")


def find_existing(kb, url):
    h = url_hash(url)
    return next((kb / "002-references" / "raw").rglob(f"*-{h}.md"), None)


def write_note(kb, meta, body):
    """写一篇 markdown，返回路径。原子写：先写 .tmp 再 replace。"""
    source = meta.get("source", "web")
    folder = kb / "002-references" / "raw" / source
    folder.mkdir(parents=True, exist_ok=True)

    date = datetime.now(CST).strftime("%Y%m%d")
    name = f"{date}-{slugify(meta.get('title'))}-{url_hash(meta['url'])}.md"
    path = folder / name

    atomic_write_text(path, md_document(meta, body, heading=meta.get("title", "未命名")))
    return path


def _image_proxies():
    proxy = os.environ.get("PROXY", "").strip()
    return {"http": proxy, "https": proxy} if proxy else None


def _download_image(remote):
    """代理连续下载容易被掐；先重试代理，再直连兜底。"""
    headers = {"User-Agent": IMAGE_UA, "Referer": "https://x.com/"}
    errors = []
    proxies = _image_proxies()
    for attempt in range(3):
        try:
            return requests.get(remote, headers=headers, proxies=proxies, timeout=30)
        except (requests.exceptions.ProxyError,
                requests.exceptions.ConnectionError,
                requests.exceptions.Timeout) as exc:
            errors.append(exc)
            time.sleep(0.8 * (attempt + 1))
    for attempt in range(2):
        try:
            return requests.get(remote, headers=headers, proxies=None, timeout=30)
        except (requests.exceptions.ConnectionError,
                requests.exceptions.Timeout) as exc:
            errors.append(exc)
            time.sleep(1.0)
    raise errors[-1]


def attach_images(kb, source, url, text, images):
    """下载图片到 raw/<source>/images/，替换正文占位符，返回 (正文, 成功, 失败, 路径)。"""
    folder = kb / "002-references" / "raw" / source / "images"
    folder.mkdir(parents=True, exist_ok=True)
    prefix = url_hash(url)

    # 重新抓同一篇时，先清掉旧的同名图片，避免残留
    for old in folder.glob(f"{prefix}-*"):
        try:
            old.unlink()
        except OSError:
            pass

    saved, failed, saved_paths, pending = 0, 0, [], []
    for index, image in enumerate((images or [])[:30], 1):
        remote = str(image.get("url") or "").strip()
        placeholder = str(image.get("placeholder") or "")
        if not remote:
            continue
        try:
            if index > 1:
                time.sleep(0.2)
            resp = _download_image(remote)
            resp.raise_for_status()
            if len(resp.content) > 25 * 1024 * 1024:
                raise RuntimeError("图片超过 25MB")

            ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            ext = IMAGE_EXTS.get(ctype) or Path(urlparse(remote).path).suffix.lower()
            if ext not in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
                ext = ".jpg"
            name = f"{prefix}-{index:02d}{ext}"
            path = folder / name
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_bytes(resp.content)
            os.replace(tmp, path)

            alt = re.sub(r"[\[\]\r\n]", " ", str(image.get("alt") or "图片")).strip()[:80] or "图片"
            markdown = f"![{alt}](images/{name})"
            if placeholder and placeholder in text:
                text = text.replace(placeholder, markdown)
            else:
                pending.append(markdown)
            saved += 1
            saved_paths.append(path)
        except Exception:  # noqa: BLE001
            failed += 1
            if placeholder:
                text = text.replace(placeholder, "")

    # 没有对应占位符的图（普通推文）统一放在文末
    if pending:
        text = text.rstrip() + "\n\n## 图片\n\n" + "\n\n".join(pending) + "\n"
    # 图片下载失败时不要把裸占位符留在正文里
    text = re.sub(r"\{\{IMG:\d+\}\}", "", text)
    return text, saved, failed, saved_paths


def save_file(kb, filename, data: bytes, rel_dir="002-references/files"):
    folder = kb / rel_dir
    # 同时按 / 和 \ 取末段文件名，确保在 Linux/macOS 下也能挡掉 `..\..\x` 这类上传名
    parts = [p for p in re.split(r"[\\/]+", str(filename or "")) if p]
    safe = parts[-1] if parts else ""
    safe = re.sub(r'[\\/:*?"<>|]', "_", safe).strip()
    if safe in ("", ".", ".."):
        safe = "unnamed"
    return _save_new_file(folder / safe, data)


def write_simple(kb, rel_dir, title_hint, meta, body):
    """写一篇没有 URL 的 markdown（随手记、笔记、转写稿）。"""
    folder = kb / rel_dir
    stamp = datetime.now(CST).strftime("%Y%m%d-%H%M%S")
    hint = slugify(title_hint or "", 30) or "note"
    path = folder / f"{stamp}-{hint}.md"

    return _save_new_file(path, md_document(meta, body).encode("utf-8"))


def save_failure(kb, url, error):
    folder = kb / "002-references" / "failed"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{datetime.now(CST).strftime('%Y%m%d-%H%M%S')}-{url_hash(url)}.json"
    path = folder / name
    atomic_write_text(
        path,
        json.dumps({"url": url, "error": str(error)[:1000], "at": now_iso()},
                   ensure_ascii=False, indent=2),
    )
    return path


def git_move(kb, src, dst, message):
    """移动已入库的文件：能 git mv 就保留历史，否则直接搬。"""
    moved = False
    committed = False
    with _GIT_LOCK:
        dst.parent.mkdir(parents=True, exist_ok=True)
        if (kb / ".git").exists():
            r = subprocess.run(
                ["git", "--literal-pathspecs", "-C", str(kb), "mv", "--",
                 str(src.relative_to(kb)), str(dst.relative_to(kb))],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            if r.returncode == 0:
                moved = True
                c = subprocess.run(
                    ["git", "--literal-pathspecs", "-C", str(kb), "commit",
                     "--only", "-m", message, "--",
                     src.relative_to(kb).as_posix(), dst.relative_to(kb).as_posix()],
                    capture_output=True,
                )
                committed = c.returncode == 0
        if not moved:
            os.replace(src, dst)

    # 和 git_commit 一样，移动也要补一次 push，否则远端要等下一次入库才更新
    if committed and os.environ.get("AUTO_PUSH", "1") != "0" and _has_remote(kb):
        _push(kb)
    return committed


def _has_remote(kb):
    r = subprocess.run(["git", "-C", str(kb), "remote"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return bool(r.stdout.strip())


def _push(kb):
    """推远端，失败不影响本地；没网时下一次提交会补上。"""
    try:
        subprocess.run(["git", "-C", str(kb), "push", "--quiet"],
                       capture_output=True, timeout=90)
    except Exception:  # noqa: BLE001
        pass


def git_commit(kb, path, title, extra_paths=None):
    with _GIT_LOCK:
        if not (kb / ".git").exists():
            return False
        paths = [Path(p).absolute().relative_to(kb.absolute()).as_posix()
                 for p in [path, *(extra_paths or [])]]
        command = ["git", "--literal-pathspecs", "-C", str(kb)]
        added = subprocess.run([*command, "add", "--", *paths], capture_output=True)
        if added.returncode != 0:
            return False
        r = subprocess.run(
            [*command, "commit", "--only", "-m", f"add: {title}", "--", *paths],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        ok = r.returncode == 0

    # 配了远端就顺手备份；AUTO_PUSH=0 可以关掉
    if ok and os.environ.get("AUTO_PUSH", "1") != "0" and _has_remote(kb):
        _push(kb)
    return ok
