# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- Pixel-art Inkstone hero banners (`assets/readme/hero.webp`, `assets/readme/hero-en.webp`) and GitHub badge header across bilingual READMEs.
- Windows-safe rotating file logging (`logutil.py`, default 5 MB × 3 backups) wired into bot daemon mode.
- `template/.githooks/pre-commit` POSIX hook to enforce append-only `002-references/raw/`, with `ALLOW_RAW_EDIT=1` bypass and `manage.py drop` guidance.
- `.editorconfig` defining UTF-8, indentation, and line-ending rules (LF for git hooks, CRLF with ASCII-only comments for `.vbs`).
- GitHub Actions CI workflow (`.github/workflows/test.yml`) running unit tests on `ubuntu-latest` and `windows-latest` with Python 3.11 and 3.12.
- New test suites in `tests/test_hooks_and_template.py` and `tests/test_polish.py`.

### Changed

- Updated `README.md` and `README.en.md`: fixed broken `openui-lang` tables, generalized local proxy documentation, updated clone URL to `Fanghj256/Inkstone`, clarified Telegram-or-Feishu prerequisites, and synced all `.env` configuration options.
- Updated `start-inbox.bat` and `start-inbox.vbs` to let Python manage `inbox.log` rotation directly (and prefer `.venv` in `start-inbox.bat`).
- Deduplicated `ROUTE_TARGETS` in `inbox.py` to reuse `channels.ROUTE_TARGETS`.
- Updated `template/AGENTS.md` to reference `Inkstone` instead of `kb-inbox`.
- Updated `manage.py install-hooks` to set executable permissions on POSIX platforms automatically.

### Fixed

- Fixed browser fallback author extraction in `sources/web.py` (`meta[name="author"]` content).
- Fixed UTF-8 encoding of comments in `.gitignore` and ignored rotated log files (`*.log.*`).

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
