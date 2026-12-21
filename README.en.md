[中文](README.md) | **English**

![Inkstone · Send via Feishu on mobile to local Markdown, auto-archived with Git](assets/readme/hero-en.webp)

Inkstone turns links you send via Telegram or Feishu into local Markdown files, commits them to Git and sends the filenames back to your phone.

[![Tests](https://img.shields.io/github/actions/workflow/status/Fanghj256/Inkstone/test.yml?style=flat-square)](.github/workflows/test.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-315858?style=flat-square)](pyproject.toml)
[![MIT](https://img.shields.io/badge/License-MIT-875534?style=flat-square)](LICENSE)

## A capture in 30 seconds

Share `https://github.com/uiverse-io/galaxy` with your bot.
The [original Telegram receipt](docs/receipt.png) is in Chinese. Here’s the same information in English.

```text
Saved · [GitHub] uiverse-io/galaxy
github · 2,017 characters
github/20261108-[GitHub]-uiverse-io-galaxy-c8c4c85b.md
```

Open that file under `002-references/raw/`. Here’s an excerpt from the capture, followed in the file by the repository details and README.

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

Run `git log -1 --format=%s` in the archive. Here’s the commit subject for this capture.

```text
add: [GitHub] uiverse-io/galaxy
```

The receipt confirms the file was written. The commit can fail independently, so check Git for version history.

## Quick start

These commands use PowerShell on Windows, Python 3.11+, Git and [uv](https://docs.astral.sh/uv/).
Make sure Git has your name and email configured. A [pip setup](docs/operations.en.md#install-with-pip) works too.

### New to Windows + Feishu? Follow the step-by-step guide

No company admin is required: see the [Windows + Feishu quickstart guide](docs/feishu-windows-quickstart.md) (Chinese step-by-step guide) and import the [Feishu permissions JSON](docs/feishu-permissions.json) in one click.

### Already have a Feishu app? Use the setup wizard

From the Inkstone checkout, run these commands. To create an app, see the [Windows + Feishu quickstart guide](docs/feishu-windows-quickstart.md) (Chinese step-by-step guide) or [Feishu setup](docs/operations.en.md#feishu-setup).

```powershell
uv run python manage.py init
uv run python manage.py doctor
```

The Chinese wizard defaults to Feishu only on a fresh install. Confirm creation of a new folder to copy the template and initialize Git, or choose your existing archive. Press Enter to keep saved values.
For local checks only, run `uv run python manage.py doctor --offline`. No test messages are sent. Fix any items marked **需处理**.
Start `uv run inbox.py` before saving the persistent connection event, then create and publish a version. Send `/chatid` in your dedicated group, set `FEISHU_CHAT_IDS` and restart.

The manual steps below let you try local notes first. Skip the template and `.env` copy steps if you used the wizard.

### 1. Install Inkstone and create an archive

Keep the code and your archive in separate repositories. Replace `D:\my-kb` with a path that **doesn’t exist yet**.

```powershell
git clone https://github.com/Fanghj256/Inkstone.git
cd Inkstone
uv sync --locked
Copy-Item -Recurse template D:\my-kb
git -C D:\my-kb init -b main
Copy-Item .env.example .env
notepad .env
```

Set just this one value for now, then save the file.

```dotenv
KB_ROOT=D:\my-kb
```

### 2. Save a note locally

```powershell
uv run inbox.py --text "Next time the request times out, check the proxy port first."
git -C D:\my-kb log -1 --stat
```

Look for a commit adding a Markdown file under `001-inbox/`.
This checks the local write and Git setup without bot credentials.

### 3. Connect your phone

**Telegram** · Send `/newbot` to `@BotFather` and put the token in `TOKEN`.
Set `PROXY` to a working HTTP proxy URL. Leaving it blank makes Inkstone wait for a local proxy.
Leave `CHAT_ID` empty for the first run.

**Feishu** · Follow the [Windows + Feishu quickstart guide](docs/feishu-windows-quickstart.md) (Chinese step-by-step guide, with [one-click permissions JSON](docs/feishu-permissions.json)) or the [Feishu setup guide](docs/operations.en.md#feishu-setup) to create a custom app.
Uncomment and set `FEISHU_APP_ID` and `FEISHU_APP_SECRET`.
For Feishu alone, leave `TOKEN` and `PROXY` blank. You can also run both channels together.

```powershell
uv run inbox.py
```

On your first Telegram run, send a private message to the bot.
Inkstone prints your chat ID and skips that message.
Stop with `Ctrl+C`, set `CHAT_ID` and run the command again.

Try sharing a public article. To reproduce the GitHub example, install [GitHub CLI](https://cli.github.com/) and run `gh auth login` first.

The bot prints its data directory at startup. On Windows, look in `%LOCALAPPDATA%\Inkstone` for `inbox.log` and `feishu_state.json`. Set `INKSTONE_DATA_DIR` in `.env` or your environment to change it. On first use, Feishu copies the old checkpoint from the checkout only if the destination file is missing. See the [operations guide](docs/operations.en.md#runtime-files) for other platforms and upgrade notes.

## How a link reaches disk

![Inkstone v0.2.0 Feishu-first architecture overview: Feishu group direct input → persistent events and backfill → web, video and file pipelines → local Markdown KB with automatic Git commits](assets/readme/workflow-feishu-en.svg)

> Explore the full offline-ready [interactive architecture diagram](docs/architecture.html) in a browser (Chinese, with theme toggle, guided views, and source links).

[inbox.py](inbox.py) starts the configured channels. [channels.py](channels.py) handles links, message prefixes and receipts.
Web pages are fetched inline. Videos from both channels share a single background queue.

| Channel | While running | After a restart |
| --- | --- | --- |
| Telegram | Long polling, restricted to `CHAT_ID` | Pending updates expire after 24 hours. Resend older links. |
| Feishu | Persistent connection plus group history polling | Starts at the current time for each new chat, then resumes from its checkpoint. |

Use a private Feishu group with just you and the bot.
History recovery includes notes, images, files and links shared in messages, rich text and cards.
If a receipt goes missing, check your files and commits before [retrying](docs/operations.en.md#downtime-and-recovery).

### Supported sources

| Link | What you get | Requirements and limits |
| --- | --- | --- |
| Web pages and WeChat articles | Body text via `trafilatura` | Tries a browser if extraction yields fewer than 200 characters |
| GitHub | Repository details and README, or an issue or PR body | Authenticated `gh` |
| X | Posts, articles and images | Tries fxtwitter first, then a browser |
| Zhihu, Weibo, Xiaohongshu | Text visible in the browser | [ego-browser](https://github.com/citrolabs/ego-lite), sometimes a signed-in session |
| Hugging Face Spaces | README and metadata | The running app stays on the site |
| arXiv | Abstract and extractable PDF text | First 40 pages, up to 120,000 body characters |
| Bilibili, YouTube, Douyin, Kuaishou, Vimeo | Timestamped transcript and selected frames | Video dependencies required. Some links need cookies or won’t download. |

[Extractors](sources/__init__.py) are selected by domain.
[store.py](store.py) fingerprints the normalized URL and records the source, author and capture time.
Resending a saved page skips it, even if the page has changed since you saved it.

### Catching a single command in a video

A presenter changes one flag in a terminal. The screen barely moves.
To catch edits that scene detection misses, the [video pipeline](video.py) also samples at transcript paragraph boundaries and regular intervals, then uses OCR to help rank the frames.
It reads platform captions when available and runs Whisper locally otherwise.

Install FFmpeg with both `ffmpeg` and `ffprobe` on your PATH.
Stop any running instance before installing the extra dependencies and restarting Inkstone.

```powershell
uv sync --locked --extra video
uv run --extra video inbox.py
```

Send `/learn` followed by a space and the video ID from the receipt to start a draft in `003-notes/` linked to the source material.
[Frame selection, output files and cookies](docs/video.en.md)

## Why keep sources and notes apart?

It’s hard to predict which sentence will matter later. Three months later, a single flag in a shell command might be the clue that helps you fix a bug.
Inkstone skips the tagging step and saves the extracted text without asking a model to summarize it.

| Folder | What goes there |
| --- | --- |
| `001-inbox/` | A thought sent as plain text |
| `002-references/` | Captures in `raw/`, attachments in `files/` and fetch errors in `failed/` |
| `003-notes/` | Your own conclusions, sent as `/note` followed by a space and some text |
| `004-archive/` | Published work and feedback you file yourself |

The [archive conventions](template/AGENTS.md) (in Chinese) treat `raw/` as read-only.
An [optional Git hook](docs/operations.en.md#maintenance-and-development) checks that rule at commit time.
Extraction can miss paragraphs and speech recognition makes mistakes. Check important quotes against the original.

Use your own editor to read the files. Inkstone has no built-in editor, graph, sync service or automatic summaries.
The archive lives on your computer. Messages still pass through the chat provider.
Inkstone only attempts a push when a remote exists. Set `AUTO_PUSH=0` to disable it.

## Optional semantic search

Start with editor search or `rg`. If you remember the idea but forget the words, you can build a disposable SAG2 index over `raw/`.
Semantic queries require JEV and may send questions and excerpts to an external service.
See the [setup, measurements and caveats](docs/sag-layer.en.md).

## Further reading

- [Windows + Feishu quickstart guide](docs/feishu-windows-quickstart.md) · Personal free team setup on Windows in 3–5 minutes (Chinese step-by-step guide, with [Feishu permissions JSON](docs/feishu-permissions.json))
- [Operations guide](docs/operations.en.md) · Feishu permissions, startup, proxy changes, configuration, troubleshooting and private backups
- [Video processing](docs/video.en.md) · Captions, transcription, frame selection and file sizes
- [Maintenance and development](docs/operations.en.md#maintenance-and-development) · Archive checks, recorded deletions, new sources and offline tests
- [Interactive architecture diagram](docs/architecture.html) · Download and open offline to explore the v0.2.0 Feishu-first architecture and optional Telegram channel (in Chinese)
- [Changelog](CHANGELOG.md)

## Credits and license

[@realchendahuang](https://x.com/realchendahuang)’s post on Git, Wu, Hermes and Ego Lite inspired the combination of local Markdown, Git and browser capture.
Inkstone uses domain-specific scripts to handle multiple sources.
The idea of sampling at transcript boundaries comes from `--text-anchors` in [claude-real-video](https://github.com/HUANGCHIHHUNGLeo/claude-real-video).

[MIT license](LICENSE)
