[中文](README.md) | **English**

![Inkstone · Send via Feishu on mobile to local Markdown, auto-archived with Git](assets/readme/hero-en.webp)

[![Tests](https://img.shields.io/github/actions/workflow/status/Fanghj256/Inkstone/test.yml?style=flat-square)](.github/workflows/test.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-315858?style=flat-square)](pyproject.toml)
[![MIT](https://img.shields.io/badge/License-MIT-875534?style=flat-square)](LICENSE)

Links you forward to yourself on mobile usually vanish in chat history, and browser bookmarks quietly rot into 404s.

**Inkstone** is a quiet local inbox built for how people actually read: drop an article, GitHub repo, note, or video link into your private Feishu group on your phone, and your Windows computer saves a **clean, permanent Markdown original** on disk. Back at your desk, open it in VS Code, Obsidian, or any editor to read at your own pace. Whenever you want to summarize, compare, or dig deeper, point your favorite AI tool (Codex, Claude, ChatGPT, Obsidian AI) straight at those local plain-text files—your archive stays on your own drive, free of cloud lock-in.

## How it works: read clean originals first, ask AI when you want

![Inkstone · 4 Steps from Feishu Message to Local Knowledge Base: Send via Feishu → Always-On Guard → Clean Extraction → Local Archive Ready](assets/readme/workflow-feishu-en.svg)

No forced folders, no tagging ceremony, and no auto-summaries throwing away details:

1. **Drop it from your phone**: Forward links, rich cards, notes, images, files, or video URLs into a private Feishu inbox group.
2. **Read clean Markdown locally**: Inkstone extracts the original text and files it on disk—clutter-free and immune to link rot.
3. **Ask AI on your terms**: When you actually need synthesis, comparisons, or a command you saw three months ago, hand the plain-text Markdown directly to the AI beside you.

> Want the full picture? Download the [interactive architecture diagram](docs/architecture.html) and open it offline in a browser (Chinese UI, with dark/light themes, guided views, and source links).

## 45-Second Live Demo

Forward a web link in Feishu → Inkstone saves a clean local Markdown original to read calmly in VS Code preview → switch to AI whenever you want to ask questions or organize notes.

https://github.com/user-attachments/assets/e13acd77-579e-45be-9241-265c938a7470

<sub>If the player loads slowly, you can also download `inkstone-v0.2.0-demo.mp4` directly from the [v0.2.0 Release page](https://github.com/Fanghj256/Inkstone/releases/tag/v0.2.0).</sub>

## Why it feels effortless

- **Feishu-first on Windows, no proxy or IT approval**: A free personal 1-person Feishu team makes you the admin—zero server hosting, zero VPN needed, and direct capture of links, forwarded cards, plain notes, and images from mobile (Telegram remains supported as an optional second channel).
- **Clean privacy boundary**: Add your dedicated inbox group to `FEISHU_CHAT_IDS`, and live listening plus downtime catch-up stay scoped strictly to allowlisted groups—never disturbing work chats or DMs.
- **Resilient across shutdowns**: Once a group has its initial checkpoint, restarting Inkstone automatically catches up on missed messages that the bot can still read and download (text, links, cards, images, and files). Transient per-item failures hold the cursor for automatic retry instead of skipping silently, and startup sends a summary of anything left in `002-references/failed/` to any chat with a known recipient. On Windows, video publishing also retries around transient file locks with an atomic fallback copy.
- **Runtime files stay out of the repo**: Logs (`inbox.log`) and sync state (`feishu_state.json`) live in `%LOCALAPPDATA%\Inkstone` by default, so updating code never dirties your checkout or loses your checkpoint.
- **Plain local files with Git history**: Everything lands in a simple 4-folder Markdown layout—`001-inbox/` for quick thoughts, `002-references/` for extracted originals, attachments, and failure logs, `003-notes/` for your own notes, and `004-archive/` for finished work you file later. If your archive is a Git repository, every capture commits automatically (add a private remote for automatic backup, or set `AUTO_PUSH=0` to keep it local).

## Quick start

On Windows, setup takes about 5 minutes with Python 3.11+, Git (with `user.name` and `user.email` configured), and [uv](https://docs.astral.sh/uv/). Prefer `pip`? See [install with pip](docs/operations.en.md#install-with-pip).

### 1. Clone and install dependencies

```powershell
git clone https://github.com/Fanghj256/Inkstone.git
cd Inkstone
uv sync --locked
```

> Want Bilibili / YouTube video transcription and keyframe notes too? Install FFmpeg (`ffmpeg` and `ffprobe` on `PATH`), then run `uv sync --locked --extra video`. When starting manually from the CLI afterwards, use `uv run --extra video inbox.py` to ensure video dependencies are available when starting (double-clicking `start-inbox.bat` or `start-inbox.vbs` uses `.venv` directly and needs no extra flag).

### 2. Run the setup wizard and connect Feishu

```powershell
uv run python manage.py init
```

The interactive wizard (in Chinese) defaults to Feishu-only on a fresh install. Point `KB_ROOT` to a new folder (such as `D:\my-kb`) to copy the template and initialize Git automatically.

Need to create your Feishu app first? Follow the [Windows + Feishu quickstart guide](docs/feishu-windows-quickstart.md) (Chinese step-by-step guide) and import the 6 recommended scopes in one click with [feishu-permissions.json](docs/feishu-permissions.json) (or read the English [Feishu setup](docs/operations.en.md#feishu-setup)).

Keep the order in mind: **start `uv run inbox.py` locally first** (or `uv run --extra video inbox.py` if you installed video extras), then save the persistent connection event `im.message.receive_v1` in the Feishu console and create & publish a version. Invite the bot to your private inbox group, send `/chatid`, add the returned ID to `FEISHU_CHAT_IDS`, and restart.

### 3. Run diagnostics and switch to silent background mode

```powershell
uv run python manage.py doctor
```

Diagnostics are read-only and never send messages (pass `--offline` when disconnected). Once the checks are green and a real text + image test succeeds in your group, stop the foreground terminal and double-click [start-inbox.vbs](start-inbox.vbs) to run silently in the background. Place a **shortcut** to `start-inbox.vbs` in `Win + R` → `shell:startup` to start automatically at sign-in.

<details>
<summary>Want to test a local note first, or enable Telegram as a second channel?</summary>

- **Test local capture without a bot**: Set `KB_ROOT=D:\my-kb` in `.env` (after `Copy-Item -Recurse template D:\my-kb` and `git -C D:\my-kb init -b main`), then run:
  ```powershell
  uv run inbox.py --text "Next time the request times out, check the proxy port first."
  git -C D:\my-kb log -1 --stat
  ```
  Confirm a new `.md` file and commit under `001-inbox/`.
- **Enable Telegram**: If you ran `manage.py init` in Feishu-only mode, `.env` sets `TELEGRAM_ENABLED=0`. To turn Telegram on later, set `TELEGRAM_ENABLED=1` alongside your `@BotFather` `TOKEN` (leaving `PROXY` blank auto-detects local proxy ports `7897`, `10808`, `7890`). Stop any running instance first, leave `CHAT_ID` empty on the first run of `uv run inbox.py` (or `uv run --extra video inbox.py` if you installed video extras), send the bot a private message to print your chat ID (that message is skipped), stop with `Ctrl+C`, set `CHAT_ID`, and restart. See the [operations guide](docs/operations.en.md) for dual-channel and proxy details.

</details>

## What you can drop in

| What you send | Where it goes | Notes |
| --- | --- | --- |
| Web articles & WeChat posts | Clean body text in `002-references/raw/` | Falls back to a browser if extraction yields fewer than 200 characters |
| GitHub repos, issues & PRs | Metadata, README, or discussion body | Requires authenticated [GitHub CLI](https://cli.github.com/) (`gh auth login`) |
| X, Zhihu, Weibo, Xiaohongshu | Extracted text (plus inline/attached images for X) | X tries fxtwitter first; Zhihu/Weibo/Xiaohongshu use [ego-browser](https://github.com/citrolabs/ego-lite) when needed |
| arXiv & Hugging Face Spaces | Abstract + PDF text / Space README & metadata | arXiv extracts up to the first 40 pages / 120,000 characters |
| Bilibili, YouTube, Douyin, Kuaishou & Vimeo **video links** | Background queue produces a timestamped transcript, keyframes, and mobile-friendly `note.html`, then sends them back to chat | Requires `--extra video` and FFmpeg; send **video links**, not native Feishu video files; send `/learn <video-id>` to create a draft in `003-notes/` |
| Plain text thoughts & `/note` | Plain text goes to `001-inbox/`; prefix `/note ` (with a space) for `003-notes/` | Quick thoughts from mobile land right beside your archive |
| Images & document attachments | Original files saved in `002-references/files/` | Also caught up after restart when the bot can still read and download them from group history |
| `/chatid` | Bot replies with the current Feishu chat ID | Paste into `FEISHU_CHAT_IDS` to lock the allowlist |

> **Good to know**: Resending an already-archived URL skips it automatically by normalized URL fingerprint. By [archive convention](template/AGENTS.md) (in Chinese), `002-references/raw/` is read-only—run `uv run manage.py install-hooks` if you want Git to enforce that on commit. If your archive grows large and you want fuzzy concept search beyond editor search or `rg`, see the optional [SAG2 semantic layer](docs/sag-layer.en.md).

## Public roadmap

- **Shipped in v0.2.0**: Feishu-first Windows workflow with a free 1-person team, interactive `manage.py init` and read-only `manage.py doctor`, separated runtime data directory, Feishu group history recovery, Windows video publish hardening, step-by-step quickstart guide, and interactive architecture diagram.
- **Next up**: Refine extractors and long-running stability based on real-world feedback.
- **Exploring**: Lightweight local search and review workflows that stay 100% plain-text Markdown.
- **Non-goals**: No cloud sync service, no built-in rich-text editor, and no forced WeChat/DingTalk integrations—Inkstone stays small, focused, and local-first.

## Further reading

- [Windows + Feishu quickstart guide](docs/feishu-windows-quickstart.md) · Personal 1-person free team setup in 3–5 minutes (Chinese, with [feishu-permissions.json](docs/feishu-permissions.json))
- [Operations guide](docs/operations.en.md) · pip setup, startup, proxy switching, configuration table, downtime recovery, and private backups
- [Video processing](docs/video.en.md) · Captions, local Whisper transcription, frame selection, and cookies
- [Maintenance and development](docs/operations.en.md#maintenance-and-development) · Archive checks, audited deletions, adding sources, and offline tests
- [Optional semantic search (SAG2)](docs/sag-layer.en.md) · Setup, measurements, and caveats
- [Interactive architecture diagram](docs/architecture.html) · Download and open offline in a browser (Chinese)
- [Changelog](CHANGELOG.md) · [中文首页](README.md)

**Credits**: The local Markdown + Git + browser-capture workflow was inspired by [@realchendahuang](https://x.com/realchendahuang)’s post on Git, Wu, Hermes, and Ego Lite; transcript-boundary keyframe anchoring draws from `--text-anchors` in [claude-real-video](https://github.com/HUANGCHIHHUNGLeo/claude-real-video).

Licensed under the [MIT license](LICENSE).
