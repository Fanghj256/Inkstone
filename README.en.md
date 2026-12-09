<p align="center">
  <img src="./assets/readme/hero-en.webp" width="100%" alt="inkstone — Self-hosted inbox for your personal knowledge base: Phone link to local verbatim Markdown and automatic git archive">
</p>

<p align="center">
  <a href="https://github.com/Fanghj256/Inkstone/actions/workflows/test.yml"><img src="https://img.shields.io/github/actions/workflow/status/Fanghj256/Inkstone/test.yml?label=Tests&style=flat-square" alt="GitHub Actions Tests"></a>
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square" alt="Python 3.11+">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-4A7C59?style=flat-square" alt="License MIT"></a>
  <img src="https://img.shields.io/badge/Platform-Windows%20%2F%20Cross--platform%20core-525E6B?style=flat-square" alt="Platform Windows / Cross-platform core">
</p>

<p align="center">
  <strong>English</strong> | <a href="README.md">中文</a>
</p>

> Inkstone. The stone where ink is ground; where a record begins.

Share a link on your phone → fetch the original text → save it as local Markdown → auto-commit to git → reply with an "archived" receipt.

A self-hosted inbox for your personal knowledge base. Send a link from your phone, get the original text on your own disk, versioned with git. No cloud, no account, no model rewriting the source.

---

## Contents

- [What problem it solves](#what-problem-it-solves)
- [What it is not](#what-it-is-not)
- [Optional: semantic retrieval layer](#optional-semantic-retrieval-layer)
- [See it in 30 seconds](#see-it-in-30-seconds)
- [Quick start](#quick-start)
- [How it works](#how-it-works)
- [Supported sources](#supported-sources)
- [The video pipeline: why not just grab a few frames](#the-video-pipeline-why-not-just-grab-a-few-frames)
- [Mainland China users: can Feishu replace Telegram?](#mainland-china-users-can-feishu-replace-telegram)
- [What happens when the computer is off](#what-happens-when-the-computer-is-off)
- [Switching between office and home networks](#switching-between-office-and-home-networks)
- [Pitfalls we hit](#pitfalls-we-hit)
- [Directory structure](#directory-structure)
- [Backup to a private repo](#backup-to-a-private-repo)
- [Configuration](#configuration)
- [Development and testing](#development-and-testing)
- [FAQ](#faq)
- [Limitations](#limitations)
- [Origin and acknowledgements](#origin-and-acknowledgements)

---

## What problem it solves

### Most knowledge bases die of friction, not laziness

People who build knowledge bases start with high enthusiasm: spend two or three hours studying someone else's workflow, create "Work / Study / Life" folders, subdivide by tech stack, project retrospectives, and reading notes, then pick a nice font and a dark theme. Watching the file list grow, they feel their knowledge system is about to be built.

Then a month later they open it less and less, and it ends on a pile of empty folders.

It is not a matter of discipline. There are three blockers:

1. **Saving is too easy; reading is too expensive.** One tap on your phone saves a link in a second; actually understanding a long article takes forty minutes. The saved list grows, every visit feels like a debt you can never pay off, and eventually you stop opening it.
2. **Too many filing rules kill the urge to jot.** To create a note you first think of a folder, then tags, then three key points, then find old notes to backlink — by the time you finish, the thought has gone cold.
3. **Time goes into formatting and sorting, not into answering real questions.** No matter how pretty the graph, when you are coding, what you actually need is a command, a parameter, a troubleshooting record. Global search will always beat clicking through a graph for that.

**Once the cost of capture exceeds the spark of inspiration or the moment of hitting a bug, the knowledge base loses its core ability: capture.**

### The form-over-substance trap

The two hottest approaches in recent years are Obsidian plus a pile of plugins, and the LLM Wiki (letting AI maintain a wiki layer). Both are good, but they share a trap: **they sell the feeling of how fulfilling it will be to build one.**

Plugins installed, graph connected, theme tuned just right — that moment of satisfaction is real, but it comes from "it looks like a system", not "there is actually something inside". Many people don't even reach a hundred notes; they stop after a few dozen. Because maintaining the system itself becomes the work.

We wanted the opposite: **filling it must be extremely simple, showing it must be extremely simple, save whatever you like.**

### So just three principles

| Principle | What it means in practice | What it buys |
|---|---|---|
| **Toss it in, zero decisions** | A link, a sentence, a file — send it and you're done. No folder, no tag. | Capture friction near zero |
| **Store only the original** | What gets captured is the author's original text; no summary, no rewrite. | You can read the source; nothing is lost when discussing with AI |
| **Minimal presentation** | Four folder levels + plain Markdown; find things with global search. | Still opens in Notepad ten years from now |

The second principle deserves a note. Summaries look like they save time, but they make the trade-off for you in advance, and irreversibly — code parameters, experimental data, boundary conditions are exactly what summaries eat first. When you actually need to debug, a second-hand summary won't save you.

The original has another benefit: **it is verifiable**. Three months later, when you read a passage, you can confirm it is the author's words, not a model's polished version. Once that baseline breaks, the credibility of the whole library is gone.

---

## What it is not

Drawing clear boundaries saves us both time:

- **Not a note-taking app.** No editor, no graph, no backlinks, no mobile app. Write in VS Code, Obsidian, Typora, or any editor you like.
- **No summaries.** You can ask AI to read it, but not to change it.
- **No built-in index; not RAG.** Default retrieval is the filesystem + full-text search (`rg` / editor search), enough for tens of thousands of notes. If you want "search when you can't remember the word", attach a disposable semantic index — see [below](#optional-semantic-retrieval-layer).
- **Not responsible for sync.** Multi-device sync, backups, and version history are all git's job.
- **Not SaaS.** No server, no account, everything on your own disk.

---

## Optional: semantic retrieval layer

The core has only one retrieval method: global search. But `rg` has a precondition — **you have to remember the word**.

If you remember "where are agent memories stored", searching `memory` finds it; if you only remember "there was an article about why models keep forgetting", you're stuck, because the original may not contain the word "forget" at all. This "I know it's there but can't find it" grows as the library grows.

To fill that hole, attach a SAG2 layer: it builds only a keyword inverted index over `raw/`, generates no content, copies no source text, calls no embedding, and can be deleted and rebuilt at any time. **The factual layer stays unchanged; the index layer is disposable.**

```bash
npm install -g @zleap-ai/sag
sag add "D:\my-kb\002-references\raw" --types md
sag "视频抽帧为什么不能只按固定间隔" "D:\my-kb\002-references\raw" -m 5
```

After installing the CLI, you can also run `sag install opencode` (or `claude-code` / `codex`) so the agent searches and answers on its own, without attaching an LLM to SAG.

Four boundaries (JEV is a hard dependency, it won't say "not found", snippets leave your machine, it writes `.sagignore` into the directory) and measured numbers: see [`docs/sag-layer.md`](docs/sag-layer.md) (Chinese).

---

## See it in 30 seconds

![Phone receipt example](docs/receipt.png)

On your phone: share → choose Telegram → send to your own bot. The receipt looks like this (the bot's messages are in Chinese):

```
✅ 已入库
[GitHub] uiverse-io/galaxy
github · 2,017 字
github/20261108-[GitHub]-uiverse-io-galaxy-c8c4c85b.md
```

On your computer you get a plain Markdown file:

```markdown
---
url: https://github.com/uiverse-io/galaxy
title: '[GitHub] uiverse-io/galaxy'
source: github
author: uiverse-io
fetched_at: '2026-11-08T00:55:00+08:00'
fetched_via: gh-api
chars: 2017
stars: 9642
language: TypeScript
---

# [GitHub] uiverse-io/galaxy

> The largest Open-Source UI Library! ...
```

An automatic `git commit` runs at the same time. If a fetch or delete goes wrong, you can always go back one version.

---

## Quick start

### 0. Prerequisites

| Requirement | When you need it | How to install |
|---|---|---|
| Windows 10+ / Python 3.11+ / git | Required | Official sites |
| Telegram bot **or** Feishu custom app | Required (at least one channel; both can run together) | For Telegram, ask @BotFather `/newbot` for a token; Feishu-only needs neither Telegram nor a proxy — see [Feishu setup](#mainland-china-users-can-feishu-replace-telegram) |
| [ego-browser](https://github.com/citrolabs/ego-lite) | X, Zhihu, Xiaohongshu | See its docs; log in to those sites first |
| [gh](https://cli.github.com/) | GitHub | After install, `gh auth login` |
| ffmpeg | Video only | `winget install ffmpeg` or the official site |

> You can skip ego-browser; only X / Zhihu / Xiaohongshu fail. GitHub, WeChat, ordinary web pages, and video don't depend on it.

### 1. Install dependencies

Use [uv](https://docs.astral.sh/uv/) — a Rust-written Python package manager. Install it once, then one command:

```bash
git clone https://github.com/Fanghj256/Inkstone.git
cd Inkstone

uv sync                 # core
uv sync --extra video   # video (optional)
```

`uv.lock` pins the versions, so you get the same dependency set on another machine.

If you don't want uv, pip works:

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pip install -r requirements-video.txt
```

### 2. Create a bot and get credentials (Telegram or Feishu)

For Telegram: find `@BotFather` → `/newbot` → pick a name → get a string like
`123456789:AAH...`. **That string is a password. Do not send it to anyone.**

If you only use Feishu, skip this step and follow the [Feishu setup steps](#setup-steps-15-minutes).

### 3. Fill in the configuration

```powershell
copy .env.example .env
notepad .env
```

For Telegram, fill in at least `TOKEN`, `PROXY`, `CHAT_ID`, and `KB_ROOT` (for `CHAT_ID`, after the first run, send the bot a message and it will be printed in the log). For Feishu only, fill in `FEISHU_APP_ID`, `FEISHU_APP_SECRET`, and `KB_ROOT`, leaving `TOKEN` and `PROXY` empty.

### 4. Create the knowledge base

Copy `template/` to your knowledge base directory:

```powershell
copy -Recurse template D:\my-kb
git -C D:\my-kb init -b main
```

Each of the four folder levels has its own README; `AGENTS.md` at the library root is the rulebook for AI (the "`raw/` is read-only" rule is in there).

### 5. Run it

```bash
uv run inbox.py
```

With pip, use `python inbox.py`.

Send it a link and try. On Windows, to start at login, put a shortcut to `start-inbox.vbs` in `shell:startup`.

---

## How it works

![inkstone architecture](docs/architecture.png)

> Interactive version: [`docs/architecture.html`](docs/architecture.html); download and open it in a browser for node details and path highlighting.

Each module does one thing:

| File | Responsibility |
|---|---|
| `inbox.py` | Receive messages, parse prefixes, dispatch, send receipts, background queue |
| `sources/` | One file per source: `x` / `zhihu` / `weibo` / `wechat` / `github` / `huggingface` / `arxiv` / `xiaohongshu` / `web` |
| `video.py` | Video download, transcription, frame selection, note generation |
| `store.py` | Naming, deduplication, YAML, atomic writes, git commit |
| `tg.py` / `feishu.py` | The two input channels |

Adding a source takes two steps: create a file under `sources/` (exposing `match(url)` and `fetch(url)`), then add one line to `_SOURCES` in `sources/__init__.py`. Routing, wall detection, and storage stay untouched.

There is only one hard design constraint: **no step may modify the original text.**

---

## Supported sources

| Source | How it is fetched | Gotchas |
|---|---|---|
| X posts/long-form | `fxtwitter` first, ego-browser fallback | public posts need no login; falls back to the browser when the API doesn't return full text. Images are downloaded to `raw/x/images/` (inline for articles, appended for posts; up to `X_MAX_IMAGES`, default 24) |
| GitHub repo/issue/PR | `gh api` | needs `gh auth login`; far more stable than scraping |
| Zhihu | real browser via ego-browser | the official API returns summaries only, so it uses a browser; click "read full text" first or you only get the first paragraphs |
| WeChat official accounts | requests + trafilatura | static pages, the easiest kind |
| Bilibili/YouTube video | yt-dlp + subtitles/Whisper + OCR frame selection | subtitles often need login; CPU transcription is slow |
| Douyin video | yt-dlp (needs cookies.txt) | fails without fresh cookies; short links are expanded automatically |
| Kuaishou / Vimeo | yt-dlp | treated as generic video; not every link is guaranteed |
| Hugging Face Space | HF API + README | the page itself is an iframe, so it captures the README and metadata |
| Xiaohongshu | real browser via ego-browser | login required; `xsec_token` expires; image-text notes often contain only a few sentences |
| Weibo | ego-browser (m.weibo.cn) | the guest system blocks direct requests; a real browser is required |
| arXiv papers | official API + PDF full-text extraction | arXiv only; no CNKI or journals |
| Other web pages | requests + trafilatura | when extraction fails, falls back to the real browser once |

Judging completeness is easy: look at the character count in the receipt. A technical long-form piece under 1,000 characters was almost certainly blocked; the file header carries `incomplete: true`, and the raw failure record is in `002-references/failed/`.

The program also recognizes "fake body text" — footers, legal notices, "please open the app" — and treats all of it as failure so it doesn't pollute the library.

---

## The video pipeline: why not just grab a few frames

This is the part of the project that went through the most rework, and it deserves a full write-up.

### Starting point: BiliNote wasn't enough

At first I used [BiliNote](https://github.com/JefferyHcool/BiliNote), a desktop app that turns videos into illustrated notes. Two problems: **you had to open the app and upload manually**, so it couldn't join a "send a link and you're done" flow; and **the screenshots were inaccurate**.

Its candidate frames came from "dense sampling every second + scene-change detection" — any visual change became a candidate: transitions, people walking, camera cuts. It then tiled candidates into a grid for a multimodal model to pick, but the candidates were never deduplicated by text density or knowledge content first. The result: "the picture changed" was treated as "the content changed", and tutorial videos produced piles of irrelevant frames.

### Research: five projects, two approaches

| Project | Form | Keyframe capability | Output |
|---|---|---|---|
| BiliNote | desktop app | 1-second dense sampling + scene detection + VLM image picking | finished Markdown |
| BiliSum (lycohana, ~646★) | CLI | Bilibili first, screenshots follow paragraphs, VLM support | Markdown / Obsidian |
| claude-real-video / crv (~2.3k★, MIT) | CLI / MCP | scene changes + three-channel dedup + `--text-anchors` | frames + transcript + MANIFEST |
| claude-video / `watch` (~20k★, MIT) | agent skill | local frame extraction + transcription, optional full-video Gemini | agent writes the notes |
| lecture-to-notes (~57★) | CLI + skill | slide extraction + OCR + VLM + time alignment | Markdown + HTML |

After the research the split was clear: **one camp produces finished notes directly; the other produces only an evidence package and lets the agent write the notes.**

We chose the second. The reason is simple: a finished note's "summary" is someone else's trade-off made on your behalf, and trade-offs are exactly the step you should not outsource. An evidence package is the opposite: source, timestamps, and original screenshots are all there; you can read it however you like, or let anyone else read it.

### Conclusion: keyframes can't rely on fixed intervals alone

Sampling one frame every 10 seconds has an obvious flaw: the 8 seconds that carry the point may be skipped, while a blank transition frame is kept.

Three things actually matter:

1. **Scene changes** — page turns, screen switches, demo transitions
2. **OCR text density** — in tutorial videos, code, formulas, and terminal output change while the picture barely does; scene detection misses it
3. **Deduplication + timestamps** — don't miss frames, and every frame can jump back to the source video

### What we ended up building

```
platform subtitles first → local Whisper only when there are none
      ↓
three candidate sources: fixed interval every 8–20 s, scene-change points, start of each transcript segment
      ↓
scoring: OCR text density (excluding bottom subtitles / logos / watermarks), scene difference, sharpness, text novelty
      ↓
dedup: dHash + text similarity; keep one frame per page
      ↓
pick one per time bucket, then fill by score (8 / 16 / 22 / 28 frames depending on duration)
      ↓
transcript.md / transcript.txt / note.html / frames/ / meta.json
```

Outputs:

| File | Purpose |
|---|---|
| `transcript.md` | Markdown with timestamps and screenshots, good for reading in the library |
| `transcript.txt` | plain text, ready to paste to AI for summaries/Q&A |
| `note.html` | self-contained HTML (images are compressed previews; easiest to read on a phone) |
| `frames/` | keyframe masters (longest edge 1080 by default) |
| `meta.json` | metadata + frame-selection record |

`frames/` holds the masters; `note.html` embeds only 900px, quality-68 previews, so the same image isn't stored twice at full size. If you don't want HTML, set `VIDEO_HTML=0` and Telegram/Feishu will send `transcript.md` instead.

The first successful run was a 3.5-minute Bilibili tutorial: about 2 min 45 s on CPU, 1,287 characters transcribed, 8 keyframes selected.

**No summaries are generated.** The transcript is the source text; whether to summarize, and who should, is up to you.

Video jobs queue single-threaded in the background, so Telegram polling doesn't block. A 20-minute video takes about 10–20 minutes on CPU.

> Bilibili subtitles are much more accurate than ASR. Install a browser extension to export `cookies.txt`, set `VIDEO_COOKIES=<path>`, and it will prefer the AI subtitles. Douyin has no stable path without cookies.

---

## Mainland China users: can Feishu replace Telegram?

Yes. Telegram and Feishu are now two channels at the same layer: each receives messages, while prefix parsing, fetching, video queuing, storage, and receipts all go through the same logic in `channels.py`.

| | Telegram | Feishu |
|---|---|---|
| Network | proxy required | direct connection in mainland China |
| Message intake | long polling (must reach api.telegram.org) | event subscription over a persistent connection; no public IP or domain needed |
| Messages while the computer is off | server keeps them for 24 hours, then permanently lost | messages in a group can be pulled back by time range |

The third row is the key difference. The Telegram Bot API has no "read history" endpoint; `getUpdates` only returns the last 24 hours. Feishu's `im/v1/messages` can pull a group's chat history by time range — **as long as the bot is still in the group, you can catch up after three days with the computer off.**

So the correct way to use the mainland version is not "DM the bot", but **create a group with only you and the bot, and forward links to the group**. The group is the queue.

Cost: you need a Feishu tenant (a free one with only yourself is fine), create a custom app on the open platform, enable permissions, and configure a persistent connection. The first setup takes about 15 minutes, more work than BotFather, but then you never touch it again.

**Two ways to run it**:

- Feishu only: fill in only `FEISHU_APP_ID` / `FEISHU_APP_SECRET` in `.env`, leave `TOKEN` empty.
- Both: fill in `TOKEN` and the two Feishu keys; both entrances share the same fetching and storage.

### Setup steps (~15 minutes)

1. Open [open.feishu.cn](https://open.feishu.cn) and sign in with a Feishu account (create a free tenant if you don't have one)
2. Create a custom app → "Add app capability" → enable **Bot**
3. Add three permissions under permission management: `im:message`, `im:message:send_as_bot`, `im:chat:readonly`
4. Event subscription → choose **persistent connection** → add the event `im.message.receive_v1`
5. Version management & release → create a version → publish (if you are the admin, it is approved immediately)
6. Put the App ID / App Secret into `.env` and restart the inbox

Then add the bot to a group and **send links in the group** — the group is the queue; messages sent while the computer is off can be pulled after boot.

The Feishu channel supports text, links, files, images, and video. Video shares the same single-threaded queue as Telegram; `note.html` / `transcript.txt` are sent back to the group through Feishu's file upload API. If a file is too large, only a text receipt is sent; the path is still in the library.

---

## What happens when the computer is off

Let's be clear first: **when the program isn't running, it receives nothing.**

| Situation | Telegram | Feishu |
|---|---|---|
| Program running | normal | normal |
| Computer on, program not running | catch up within 24 hours of boot | pull history after boot |
| Off for less than 24 hours | catch up automatically on boot | pull history after boot |
| Off for more than 24 hours | **link permanently lost** | still catch up |
| Received but fetch interrupted | stays in `failed/`, rerun manually | same |

Feishu catch-up happens automatically at boot: it pulls the group history once at startup, processes messages since the last run, then connects to the live persistent connection. The log prints `[feishu] 补收 …`.

**Current remedies (Telegram):**

1. Open the chat with the bot, scroll up, and find links that never got an "archived" receipt;
2. Send them again. Already-archived links are skipped automatically (URL fingerprint dedup), so no duplicate files;
3. For fetches that failed halfway, look in `002-references/failed/`; each record has the URL and the error reason.

> At startup it also checks `failed/`: if there are unprocessed failures, it sends you a summary with URLs and error reasons. For now it only sends the summary; it does not retry automatically.

---

## Switching between office and home networks

When your office network does not allow running a proxy:

```dotenv
PROXY=
TELEGRAM_ENABLED=1
FEISHU_ENABLED=0
```

The bot waits quietly without trying to reach Telegram or hitting blocked endpoints. X / `fxtwitter` / GitHub can work directly where unblocked; Telegram and HuggingFace require a proxy where restricted.

Once you switch to a network that allows proxies and start your own local proxy client (such as Clash), the bot automatically detects common local proxy ports (such as `7897` / `10808`) within 20 seconds, resumes Telegram, and catches up on queued messages from the last **24 hours** (older messages are discarded by Telegram's servers and need to be resent). If your proxy switches to a different local port, a failed connection triggers re-detection automatically — no `.env` edit or bot restart required.

---

## Pitfalls we hit

These all really happened. Writing them down saves you from repeating them:

**1. The proxy was only given to Telegram, not to fetching.**
`PROXY` in `.env` was initially used only for Telegram send/receive; `requests` and `gh` connected directly, so HuggingFace and the GitHub API all timed out. The fix was to export `PROXY` as `HTTP_PROXY` / `HTTPS_PROXY` in `load_env()`, so every standard-library request picks it up automatically.

**2. Receipt timeout ≠ not archived.**
One time the fetch and commit both succeeded, but the Telegram receipt timed out, so the UI showed nothing. Lesson learned: trust git log and the files, not the chat window.

**3. Fake body text is more dangerous than a failed fetch.**
When Xiaohongshu blocks you it returns a footer + legal notice + "please open the app to view" — over 800 characters that look like success. Now there is wall detection: if it matches patterns like "this note is temporarily unavailable" or "abnormal environment", it is marked failed and sent to `failed/`.

**4. Douyin has no stable path without cookies.**
`yt-dlp` reports `Fresh cookies (not necessarily logged in) are needed`. One exported `cookies.txt` lasts from a few days to a few weeks; to make it easier, log in to Douyin in Firefox, set `VIDEO_COOKIES_FROM_BROWSER=firefox`, and let it read cookies itself every time.

**5. Windows `.vbs` can't contain Chinese comments.**
The script is parsed as ANSI; UTF-8 Chinese corrupts the comment line and swallows the next `Set` line, which shows up as "startup does nothing". Change the comments to English and it works.

**6. `409 Conflict` means two instances are receiving messages.**
The previous one didn't exit cleanly, or you opened two windows.

---

## Directory structure

| Directory | What goes here | Who writes |
|---|---|---|
| `001-inbox/` | Passing thoughts, fragments in your own words | You |
| `002-references/raw/` | First-hand source text, split by source `x/github/zhihu/wechat/video/web` | The program |
| `002-references/files/` | PDF / Word files you send directly | The program |
| `002-references/failed/` | Failed fetch records with URL and reason | The program |
| `003-notes/` | What you've figured out and are ready to publish | You |
| `004-archive/` | Published content + reader feedback | You |

One sentence: **002 is what others said, 003 is what you've said, 001 is what you haven't figured out yet, and 004 is what you've put out into the world.**

`AGENTS.md` at the knowledge base root is the rulebook for AI; the most important rule is that `raw/` is read-only — once the original is rewritten, it can never be verified again.

---

## Backup to a private repo

The knowledge base itself is a git repository. Create a **private** repo, configure the remote, and every archive is pushed automatically:

```bash
git -C "D:\my-kb" remote add origin <private repo URL>
git -C "D:\my-kb" push -u origin main
```

Without a network, the push fails silently and the next commit catches up — local storage is never affected. Set `AUTO_PUSH=0` to turn it off.

Install the GitHub app on your phone to read articles in the library directly; it's more convenient than opening a computer on your commute.

## Configuration

Items in `.env`:

| Key | Purpose |
|---|---|
| `TOKEN` | Telegram bot token; leave empty if you only run Feishu |
| `PROXY` | proxy address, shared by Telegram and fetching |
| `TELEGRAM_ENABLED` | enable the Telegram channel, default `1`; set `0` to disable |
| `FEISHU_ENABLED` | enable the Feishu channel, default `1`; set `0` to disable |
| `CHAT_ID` | Telegram chat ID allowed to submit items and receive notifications. When unset, the bot logs the chat ID without saving the message. |
| `FEISHU_APP_ID` | Feishu custom app App ID; the Feishu channel starts only when filled |
| `FEISHU_APP_SECRET` | Feishu custom app App Secret |
| `FEISHU_POLL_SECONDS` | Feishu fallback history polling interval in seconds, default `60`, minimum `20` |
| `KB_ROOT` | knowledge base root directory |
| `AUTO_PUSH` | automatically `git push` after each commit, default `1`; set `0` to disable |
| `X_MAX_IMAGES` | maximum images downloaded per X post/article, default `24` |
| `VIDEO_COOKIES` | path to a browser-exported cookies.txt (Bilibili/Douyin) |
| `VIDEO_COOKIES_FROM_BROWSER` | read cookies directly from a browser, e.g. `firefox` |
| `WHISPER_MODEL` | `small` (default) / `medium` (more accurate, slower) |
| `WHISPER_LANG` | e.g. `zh`, skips language detection |
| `WHISPER_BEAM` | Whisper beam size, default 5; higher is more accurate and slower |
| `VIDEO_MAX_DURATION` | long-video limit, default 7200 seconds |
| `VIDEO_MAX_FRAMES` | force a keyframe count |
| `VIDEO_SCENE_THRESHOLD` | scene-change sensitivity, default 0.30 |
| `VIDEO_FRAME_MAX_WIDTH` | keyframe master longest edge, default 1080 |
| `VIDEO_FRAME_QUALITY` | keyframe JPEG quality, default 84 |
| `VIDEO_HTML` | whether to generate self-contained `note.html`, default 1; set 0 to disable |
| `VIDEO_HTML_MAX_WIDTH` | longest edge of embedded preview in HTML, default 900 |
| `VIDEO_HTML_QUALITY` | quality of embedded preview in HTML, default 68 |

---

## Development and testing

The code has three layers:

- `channels.py`: channel-agnostic intents (`/learn`, links, prefixes, quick notes) and the video queue.
- `inbox.py` / `feishu.py`: only receive and send messages; a new channel only needs `send_text` / `send_file`.
- `store.py`: naming, dedup, frontmatter, atomic writes, git.

Tests don't use the network or touch your real knowledge base:

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

`manage.py` holds knowledge-base maintenance commands:

```powershell
python manage.py drop <path|URL> --reason "..."   # delete raw content and leave a record
python manage.py check                            # health check
python manage.py rebuild-html --all               # recompress note.html for old videos (derived files only)
python manage.py install-hooks                    # enable the raw read-only hook
```

---

## FAQ

| Symptom | Cause |
|---|---|
| `ego-browser exit code 1` | browser service isn't up, or the page didn't load within 20 seconds |
| `gh api failed: 401` | `gh auth login` expired |
| Zhihu fetched only a few hundred characters | not logged in, or the answer itself is short |
| `409 Conflict` | two inbox.py instances are receiving messages |
| `ConnectTimeout` / `TLS handshake timeout` | proxy isn't up, or `PROXY` in `.env` is unreachable |
| Log keeps reporting proxy connection failures | make sure your proxy client is running, check its actual local mixed port (commonly `7897` / `10808` / `7890`), and match `PROXY` in `.env` |
| Office network forbids running a proxy | set `PROXY=` and `FEISHU_ENABLED=0` in `.env`; the bot waits quietly and resumes Telegram once you switch networks and start a local proxy |
| X returns a login page | ego browser has no X login state; log in manually once |
| Video transcription is slow | Whisper on CPU; a 20-minute video takes 10–20 minutes, which is normal |

---

## Limitations

- **Windows first.** Fetching and the video pipeline are cross-platform, but the startup scripts are `.vbs` / `.ps1`; Linux/macOS need replacements.
- **Telegram needs a proxy; Feishu doesn't.** If you only run Feishu, leave `TOKEN` empty; don't set up a proxy just to start.
- **X / Zhihu / Xiaohongshu need a login state.** They use your real local browser, not an API.
- **Xiaohongshu is mostly unusable.** Image-text notes are too short; a plain-text archive isn't worth much.
- **CNKI and journal papers are not supported.** Paywalls + login; save links and abstracts instead.
- **No image understanding beyond OCR.** Screenshots are saved; whether and how to look at them is up to you and AI.

---

## Origin and acknowledgements

This project started from a long post by [@realchendahuang](https://x.com/realchendahuang), "Git + Wu + Hermes + Ego Lite: my personal knowledge base setup" — it explained clearly why knowledge bases gather dust, and gave the skeleton of "local Markdown + Git + real-browser capture".

We changed three things on that skeleton:

- **Replaced Hermes with our own scripts.** The capture path doesn't need an agent; domain routing + extractors are enough, faster and more controllable.
- **Expanded from one source to many.** Added GitHub, Zhihu, WeChat, HF, and video.
- **Added the video pipeline.** Drawing on BiliSum, crv, claude-video, and lecture-to-notes, we took the "evidence package" route.

Special thanks for the video part to [claude-real-video (crv)](https://github.com/HUANGCHIHHUNGLeo/claude-real-video) and its `--text-anchors` idea — adding frames at the start of transcript segments was the single biggest quality improvement for tutorial-video frame selection.

---

## License

MIT
