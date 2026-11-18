"""X（推特）：推文与长文。

优先走 fxtwitter 的公开接口：普通推文直接有全文，X Article 的
`article.content.blocks` 里有完整段落，且不需要登录。
接口失败或只有摘要时，再退回 ego-browser 读 `twitterArticleReadView` /
`tweetText`。浏览器等待时间比原来加长，并重试一次。
"""

import os
import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlsplit, urlunsplit

import requests

from .base import HEADERS, browser

_BODY = r'''
  data = await page.evaluate(() => {
    const pick = (sel) => { const el = document.querySelector(sel); return el ? el.innerText.trim() : ""; };
    const isNum = (s) => /^[\d,.\s]+$/.test(s);

    const article = pick('[data-testid="twitterArticleReadView"]');
    const tweets = Array.from(document.querySelectorAll('[data-testid="tweetText"]'))
      .map((el) => el.innerText.trim()).filter(Boolean);

    let body = article || tweets.join("\n\n---\n\n");

    let title = (document.title || "")
      .replace(/^X 上的 [^：]*：/, "")
      .replace(/^.*? on X: /, "")
      .replace(/ \/ X$/, "")
      .replace(/^[“"「]/, "").replace(/[”"」]$/, "")
      .trim();

    // 文章头部会混进互动数（19 / 15 / 60 / 8,488），连同重复的标题行一起剥掉
    const lines = body.split("\n");
    while (lines.length) {
      const head = lines[0].trim();
      if (!head || isNum(head) || (title && head === title)) { lines.shift(); continue; }
      break;
    }
    body = lines.join("\n").trim();

    if (!title) title = body.split("\n")[0] || "";
    if (title.length > 80) title = title.slice(0, 80).trim() + "…";

    const nameBlock = pick('[data-testid="User-Name"]');
    const images = Array.from(document.querySelectorAll('img[src*="pbs.twimg.com/media"]'))
      .map((el) => ({ url: el.src, alt: el.alt || "" }))
      .filter((v, i, a) => v.url && a.findIndex((x) => x.url === v.url) === i);

    return {
      title: title,
      author: nameBlock.split("\n").filter(Boolean)[1] || "",
      text: body,
      kind: article ? "article" : "tweet",
      url: location.href,
      images: images,
    };
  });
'''


def match(url):
    host = (urlparse(url).netloc or "").lower().split(":")[0]
    return host.endswith("x.com") or host.endswith("twitter.com")


def _proxies():
    proxy = os.environ.get("PROXY", "").strip()
    return {"http": proxy, "https": proxy} if proxy else None


def _tweet_id(url):
    match = re.search(r"/(?:status|statuses|i/web/status)/(\d+)", url)
    return match.group(1) if match else None


def _first_line(text, limit=80):
    for line in (text or "").splitlines():
        line = line.strip().lstrip("#-*> ").strip()
        if line:
            return line[:limit]
    return ""


def _image_url(url):
    """推特图片 CDN 支持 name=large；顺手把原图换成大图，省流量又好读。"""
    parsed = urlsplit(url)
    query = dict(parse_qsl(parsed.query))
    query["name"] = "large"
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), parsed.fragment))


def _article_markdown(article):
    """把 X Article 的 Draft.js blocks 转成 Markdown，并收集内文图片。"""
    content = article.get("content") or {}
    blocks = content.get("blocks") or []
    entities = {
        str(item.get("key")): (item.get("value") or {})
        for item in (content.get("entityMap") or [])
    }

    media = {}
    cover = article.get("cover_media") or {}
    for item in [cover] + list(article.get("media_entities") or []):
        mid = str(item.get("media_id") or "")
        url = ((item.get("media_info") or {}).get("original_img_url") or "").strip()
        if mid and url and mid not in media:
            media[mid] = _image_url(url)

    images, used, lines = [], set(), []

    def add_image(media_id, alt="", inline=True):
        media_id = str(media_id or "")
        url = media.get(media_id)
        if not media_id or not url or media_id in used:
            return ""
        used.add(media_id)
        if inline:
            placeholder = f"{{{{IMG:{len(images)}}}}}"
            images.append({"url": url, "alt": alt or "图片", "placeholder": placeholder})
            return placeholder
        images.append({"url": url, "alt": alt or "图片", "placeholder": ""})
        return ""

    cover_id = str(cover.get("media_id") or "")
    if cover_id:
        placeholder = add_image(cover_id, article.get("title") or "封面")
        if placeholder:
            lines += [placeholder, ""]

    for block in blocks:
        kind = block.get("type") or "unstyled"
        text = (block.get("text") or "").strip()

        if kind == "atomic":
            for entity_range in block.get("entityRanges") or []:
                entity = entities.get(str(entity_range.get("key"))) or {}
                entity_type = entity.get("type")
                data = entity.get("data") or {}
                if entity_type == "MEDIA":
                    for item in data.get("mediaItems") or []:
                        placeholder = add_image(item.get("mediaId"))
                        if placeholder:
                            lines += [placeholder, ""]
                elif entity_type == "DIVIDER":
                    lines += ["---", ""]
                elif entity_type == "TWEET":
                    tweet_id = data.get("tweetId")
                    if tweet_id:
                        lines += [f"> 引用推文：https://x.com/i/status/{tweet_id}", ""]
                elif entity_type == "MARKDOWN":
                    markdown = (data.get("markdown") or "").strip()
                    if markdown:
                        lines += [markdown, ""]
            continue

        if not text:
            continue

        # 笔记本身已经有一级标题，文章内部从二级开始
        if kind == "header-one":
            lines.append(f"## {text}")
        elif kind == "header-two":
            lines.append(f"### {text}")
        elif kind == "header-three":
            lines.append(f"#### {text}")
        elif kind == "unordered-list-item":
            lines.append(f"- {text}")
        elif kind == "ordered-list-item":
            lines.append(f"1. {text}")
        elif kind == "blockquote":
            lines.append(f"> {text}")
        elif kind == "code-block":
            lines.append(f"```\n{text}\n```")
        else:
            lines.append(text)
        lines.append("")

    # 没有在正文里被引用的媒体（例如单独的封面）放到文末
    for media_id, url in media.items():
        if media_id not in used:
            used.add(media_id)
            images.append({"url": url, "alt": "图片", "placeholder": ""})

    body = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return body, images


def _tweet_images(tweet):
    """普通推文的配图；视频只取封面，不下载视频本体。"""
    images, seen = [], set()
    for item in ((tweet.get("media") or {}).get("all") or []):
        if item.get("type") != "photo":
            continue
        url = (item.get("url") or "").strip()
        if not url:
            continue
        url = _image_url(url)
        if url in seen:
            continue
        seen.add(url)
        images.append({
            "url": url,
            "alt": item.get("altText") or f"图{len(images) + 1}",
            "placeholder": "",
        })
    return images


def _fxtwitter(url):
    tweet_id = _tweet_id(url)
    if not tweet_id:
        raise RuntimeError("链接里没有推文 ID")

    resp = requests.get(
        f"https://api.fxtwitter.com/status/{tweet_id}",
        headers=HEADERS, proxies=_proxies(), timeout=30,
    )
    resp.raise_for_status()
    payload = resp.json()
    tweet = payload.get("tweet") or {}
    if payload.get("code") != 200 or not tweet:
        raise RuntimeError(f"fxtwitter 返回 {payload.get('code')}: {payload.get('message')}")

    author = tweet.get("author") or {}
    name = (author.get("name") or "").strip()
    screen = (author.get("screen_name") or "").strip()
    byline = f"{name} (@{screen})" if screen and screen not in name else (name or (f"@{screen}" if screen else ""))

    article = tweet.get("article") or {}
    if article:
        body, images = _article_markdown(article)
        title = (article.get("title") or _first_line(body) or tweet_id).strip()
        kind = "article"
    else:
        body = (tweet.get("text") or tweet.get("raw_text") or "").strip()
        title = _first_line(body, limit=200) or name or f"@{screen}" or tweet_id
        kind = "tweet"
        images = _tweet_images(tweet)

        # 笔记会再加一次标题，正文开头同一行就不重复了
        lines = body.splitlines()
        if lines and lines[0].strip() == title:
            rest = "\n".join(lines[1:]).strip()
            if len(rest) >= 30:
                body = rest

        quote = tweet.get("quote") or {}
        if quote.get("text"):
            qauthor = quote.get("author") or {}
            qname = qauthor.get("name") or qauthor.get("screen_name") or ""
            body += f"\n\n> 引用 {qname}：{quote['text']}"

    limit = int(os.environ.get("X_MAX_IMAGES", "24") or 24)
    images = images[:limit]
    if len(body) < 30 and not images:
        raise RuntimeError(f"fxtwitter 正文只有 {len(body)} 字")

    extra = {
        "extractor": f"fxtwitter/{kind}",
        "likes": tweet.get("likes"),
        "replies": tweet.get("replies"),
        "retweets": tweet.get("retweets"),
        "views": tweet.get("views"),
        "created_at": tweet.get("created_at"),
        "article_id": article.get("id") if article else None,
    }
    if images:
        extra["images"] = images

    return {
        "title": title[:200],
        "author": byline[:80],
        "text": body,
        "kind": kind,
        "url": tweet.get("url") or f"https://x.com/i/status/{tweet_id}",
        "extra": extra,
    }


def fetch(url):
    errors = []

    try:
        data = _fxtwitter(url)
        return data
    except Exception as exc:  # noqa: BLE001
        errors.append(f"fxtwitter：{exc}")

    # 浏览器兜底：X 偶尔加载慢，等到 7 秒还不够就再来一次
    for attempt, wait in enumerate((7000, 9000), 1):
        try:
            data = browser(url, _BODY, wait=wait, space_prefix=f"kb-x-{attempt}")
            raw_images = data.pop("images", None) or []
            if raw_images:
                limit = int(os.environ.get("X_MAX_IMAGES", "24") or 24)
                data.setdefault("extra", {})["images"] = [
                    {
                        "url": _image_url(item["url"]),
                        "alt": item.get("alt") or "",
                        "placeholder": "",
                    }
                    for item in raw_images[:limit] if item.get("url")
                ]
            if (data.get("text") and len(data["text"]) >= 30) or data.get("extra", {}).get("images"):
                data.setdefault("extra", {})["extractor"] = f"ego-browser/{data.get('kind', 'x')}"
                return data
            errors.append(f"浏览器第 {attempt} 次只有 {len(data.get('text') or '')} 字")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"浏览器第 {attempt} 次：{exc}")

    raise RuntimeError("没抓到正文（" + "；".join(errors[-3:]) + "）")
