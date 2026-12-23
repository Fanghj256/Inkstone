# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [0.2.0] - 2026-12-23

### Added

- **Feishu rich messages & forwarded cards**: Added live intake and history catch-up support for Feishu rich text (`post`) and forwarded link/article cards (`interactive`), including double-encoded share cards, structured target URL calibration, titled-image filtering, and isolation between card display text and bot commands.
- **Feishu allowlist & `/chatid`**: Added optional `FEISHU_CHAT_IDS` allowlist filtering across both live message listening and downtime history catch-up, plus a `/chatid` command to inspect the current chat ID.
- **Feishu startup failure reminders**: Extended bounded startup failure summaries (`002-references/failed/`) to Feishu independently of Telegram, sending only to valid chats listed in `FEISHU_CHAT_IDS` when an allowlist is configured, or to the single previously interacted chat when no allowlist is set.
- **Interactive setup & read-only diagnostics**: Added `uv run python manage.py init` (`setup_cli.py`, defaulting to Feishu-only mode with KB template copy, Git init, and hidden secret input) and `uv run python manage.py doctor [--offline]` (`doctor.py`, `windows_status.py`) for read-only, credential-redacted checks of `.env`, `KB_ROOT`, Feishu credentials/group listing/history probe, video extras, log tail, running Windows instance count, and `shell:startup` shortcut status.
- **Separated runtime data directory**: Added `runtime_paths.py` so logs (`inbox.log`) and Feishu checkpoints (`feishu_state.json`, `feishu_state.json.lock`) default to `%LOCALAPPDATA%\Inkstone` on Windows (and platform-native user data directories on macOS/Linux, overridable via `INKSTONE_DATA_DIR`), with safe automatic copy-migration from legacy repo-local `feishu_state.json` on first Feishu startup while keeping the old file as a backup.
- **Windows-safe rotating logging & repo hygiene**: Added `logutil.py` (default 5 MB × 3 backups) wired into `inbox.py`, `template/.githooks/pre-commit` POSIX hook to enforce append-only `002-references/raw/` (with `ALLOW_RAW_EDIT=1` bypass and `manage.py drop` guidance), `.editorconfig`, `.gitattributes` (enforcing LF for git hooks), and GitHub Actions CI (`.github/workflows/test.yml` on `ubuntu-latest` and `windows-latest` with Python 3.11 and 3.12).
- **Onboarding docs & visual refresh**: Added the zero-to-working Windows + Feishu 1-person free team guide (`docs/feishu-windows-quickstart.md`) and 6-scope one-click import permission manifest (`docs/feishu-permissions.json`), rebuilt the offline interactive architecture diagram (`docs/architecture.html`), and added pure-white minimalist bilingual hero banners (`assets/readme/hero.webp`, `assets/readme/hero-en.webp`) and 4-step workflow SVGs (`assets/readme/workflow-feishu.svg`, `assets/readme/workflow-feishu-en.svg`).
- **Expanded test coverage**: Added unit test suites covering Feishu cards/allowlists/backfill, channel stability, startup reminders, runtime paths, setup/diagnostics CLI, Windows video directory publishing, git hooks, and logging (`tests/test_feishu_*.py`, `tests/test_channel_stability.py`, `tests/test_notify_failed.py`, `tests/test_runtime_paths.py`, `tests/test_setup_cli.py`, `tests/test_video_publish.py`, `tests/test_hooks_and_template.py`, `tests/test_polish.py`).

### Changed

- **Feishu downtime catch-up**: Upgraded group history recovery to replay plain text, `/note` notes, images/files, links, rich text, and forwarded cards in chronological order with per-chat resumable cursors, retryable transient failures, explicit skipping of deleted/expired/unauthorized attachments, shared live/backfill pending route binding, and completed live-message deduplication.
- **Feishu long-connection & dual-channel stability**: Serialized tenant access token refresh with generation coalescing and automatic retry on expiration, bounded FIFO message deduplication, enforced complete Feishu credential checks at startup, and made Telegram wait quietly without noisy errors when no local proxy is running.
- **Bilingual README & operations docs**: Rewrote Chinese `README.md` and synchronized `README.en.md` in plain language with a concise public roadmap, clarified that video transcription supports Bilibili/YouTube/Douyin/Kuaishou/Vimeo **video links** (not native Feishu video files), and standardized `uv sync --locked` / `uv sync --locked --extra video`, `uv run python manage.py init`, `uv run python manage.py doctor`, `uv run --extra video inbox.py`, and `start-inbox.vbs` workflows across `docs/operations.md`, `docs/operations.en.md`, and `.env.example`.
- **Launcher & maintenance polish**: Updated `start-inbox.bat` and `start-inbox.vbs` to let Python manage `inbox.log` rotation directly (and prefer `.venv` in `start-inbox.bat`), updated `manage.py install-hooks` to set executable permissions on POSIX automatically, deduplicated `ROUTE_TARGETS` in `inbox.py`, and updated `template/AGENTS.md` to reference `Inkstone`.

### Fixed

- **Windows video publish locking (`WinError 5` / `WinError 32`)**: Fixed video directory publication and staging cleanup failures when Windows Defender, Explorer, or search indexing briefly locks newly written files—using no-replace atomic rename with bounded retries and an atomic copy fallback while failing fast on genuinely denied staging directories so completed video transcriptions are preserved.
- **Cross-process state & credential redaction**: Serialized `feishu_state.json` checkpoint updates across processes with lock files, distinguished Feishu attachment download errors from ordinary JSON attachments, and redacted credentials across normalized and escaped paths in diagnostics and runtime path errors.
- **Extraction & file safety**: Fixed browser fallback author extraction in `sources/web.py` (`meta[name="author"]` content), sanitized Windows/POSIX path separators in `store.save_file`, fixed UTF-8 comments in `.gitignore`, and ignored rotated log files (`*.log.*`).

## [0.1.0] - 2026-11-27

### Added

- Initial personal knowledge-base inbox (`inbox.py`, `store.py`, `template/`) with local Markdown archiving, automatic Git commits, and optional auto-push to a private remote.
- Modular content extractors (`sources/`) for general web pages, Weibo, arXiv, X/Twitter (via fxtwitter with image saving), and Bilibili (`b23.tv` short-link resolution and optional video transcription/keyframe HTML pipeline).
- Shared channel layer (`channels.py`) supporting Telegram (`tg.py`, with automatic local proxy detection/switching and retry) and Feishu long-connection bot (`feishu.py`, with file/image intake, `/note` and `/video` prefixes, and offline history catch-up).
- Maintenance CLI (`manage.py`) providing `drop` (audit-logged raw deletion to `002-references/dropped.md`), `check`, `rebuild-html`, and `install-hooks`.
- `uv`-based dependency management (`pyproject.toml`, `uv.lock`) and bilingual documentation (`README.md`, `README.en.md`).
- Unit test suites (`tests/test_core.py`, `tests/test_reliability.py`, `tests/test_telegram_proxy.py`).

### Fixed

- Hardened intake and archiving reliability: preserved user staging during auto-commit, avoided blocking retries on interrupted video writes, handled same-name concurrent uploads, protected Feishu history cursor and bot self-messages, redacted credentials from Telegram network errors, compressed video HTML preview images, and checked unstaged deletions in `002-references/raw/`.
