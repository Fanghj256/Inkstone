[Back to Inkstone](../README.en.md) · [中文](operations.md)

# Operations guide

Run these commands from the Inkstone checkout. `D:\my-kb` is a separate repository, your `KB_ROOT`.
[Configuration](#configuration) · [Downtime](#downtime-and-recovery) · [Troubleshooting](#troubleshooting) · [Backups](#backups) · [Maintenance](#maintenance-and-development)

## Install with pip

After cloning and entering the checkout, replace `uv sync` with:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

For video, also run `python -m pip install -r requirements-video.txt` and install FFmpeg.
Return to the [quick start](../README.en.md#quick-start) to copy the template and set up `.env`.
With the environment active, substitute `python` for `uv run`, as in `python inbox.py`.
If using uv with video support, keep `uv run --extra video` for launch and maintenance commands.

## Setup and diagnostics

- Run `uv run python manage.py init` in the checkout. The Chinese wizard offers 1 for Feishu only (new install default), 2 for both channels and 3 for Telegram only. It copies the template and initializes Git in new folders only. Secret input is hidden. Enter keeps existing values. Edit `.env` manually to clear one. If you need a Telegram `CHAT_ID`, follow the manual steps in the README first.
- Run `uv run python manage.py doctor` to check settings, directory permissions, sync state, recent logs, video dependencies and Windows processes and Startup entries. It never migrates state or sends messages. With Feishu enabled and credentials supplied, it requests a temporary token, lists groups and tries to read one message from one group, preferring an allowlisted group.
- Run `uv run python manage.py doctor --offline` to skip Feishu requests. Network failures and inconclusive process checks produce a warning (提醒). Only items requiring action (需处理) cause exit code 1. Otherwise the exit code is 0. Use `uv run manage.py check` for archive content and links.

## Feishu setup

> For a beginner-friendly walkthrough using a free personal 1-person team on Windows, see the [Windows + Feishu quickstart guide](feishu-windows-quickstart.md) (Chinese step-by-step guide) and the [one-click Feishu permissions JSON](feishu-permissions.json).

1. Sign in to the [Feishu developer console](https://open.feishu.cn) with an account that can manage apps (or a free personal team you created). Select your organization, create a custom app and enable the bot capability.
2. In **Permissions & Scopes → Batch Import/Export**, import [feishu-permissions.json](feishu-permissions.json) directly, or enable this 6-scope **recommended permission set** manually (reliably covers group messaging, catch-up, 1-on-1 DMs and attachments, with no user scopes):
   - List groups: `im:chat:readonly`
   - Read/send messages and group history: `im:message`, `im:message.group_msg` (needed for group capture and downtime recovery)
   - Read 1-on-1 direct messages to the bot: `im:message.p2p_msg:readonly`
   - Send receipts and file messages: `im:message:send_as_bot` (Feishu's send-message API accepts either `im:message` or `im:message:send_as_bot`; including both keeps setup predictable)
   - Download/upload image and file attachments: `im:resource`
3. Set `KB_ROOT`, `FEISHU_APP_ID` and `FEISHU_APP_SECRET` in `.env` (or run `uv run python manage.py init`). Run `uv run inbox.py` to open the connection.
4. Keep Inkstone running while saving the persistent connection event `im.message.receive_v1`. After the initial permission and event setup, create and publish a version (in a personal 1-person team you are the admin so no company approval is needed; org apps follow org review). For later changes, if a permission does not take effect immediately or the console shows a pending publish/review prompt, create and publish a new version as prompted.
5. Invite the bot to a dedicated group, send `/chatid` and set `FEISHU_CHAT_IDS` to the returned ID. Restart Inkstone and post a link as plain text. No public IP address or domain is required.

The [Feishu adapter](../feishu.py) checks groups visible to the bot. `CHAT_ID` only restricts Telegram. Limit membership to groups you intend to archive.
Live events support text, links, files and images. Send video links for processing. Both channels return transcripts to the originating chat.

## Startup and networking

- Run `uv run inbox.py` in a terminal or double-click [start-inbox.bat](../start-inbox.bat). Keep one instance running.
- For automatic startup at Windows sign-in, place a shortcut to [start-inbox.vbs](../start-inbox.vbs) in `shell:startup`. It prefers `.venv`. Keep script comments in ASCII because older script hosts may read them as ANSI. Set up your own launcher on Linux or macOS.
- The default log is `inbox.log` in the data directory. Redact message fragments, file paths and URLs before sharing it.

### Runtime files

Startup and `uv run manage.py check` show the data directory and active log path. Windows uses `%LOCALAPPDATA%\Inkstone` (fallback `~/AppData/Local/Inkstone`), macOS uses `~/Library/Application Support/Inkstone`, and Linux uses `$XDG_DATA_HOME/inkstone` or `~/.local/share/inkstone`.

Set `INKSTONE_DATA_DIR` in `.env` or the process environment. The environment takes precedence. Blank selects the platform default. Relative paths start at the checkout. Home shortcuts and absolute path variables (HOME, USERPROFILE, LOCALAPPDATA, APPDATA, XDG_DATA_HOME, TEMP, TMP) are supported. Defaults ignore relative LOCALAPPDATA and XDG_DATA_HOME values. Give independent bots separate directories.

Stop the old bot before upgrading. On first use, Feishu copies `feishu_state.json` from the checkout if the destination file is missing. An existing destination wins. The original is retained. Verify the new copy before removing the original. Keep `feishu_state.json.lock` in the data directory for cross-process coordination. If migration fails, check permissions and restore a valid backup before retrying. Old logs stay in place. To change directories later, stop the bot and copy the current checkpoint yourself before restarting.

### Moving between office and home networks

Telegram polling requires a proxy in this implementation. To wait while your local proxy is off, keep `TOKEN` set and use:

```dotenv
PROXY=
TELEGRAM_ENABLED=1
FEISHU_ENABLED=0
```

Set `FEISHU_ENABLED=1` to keep Feishu active. If your network requires Telegram to be completely off, set `TELEGRAM_ENABLED=0` and clear `TOKEN`.
Automatic mode checks localhost ports `7897`, `10808` and `7890` about every 20 seconds.
Start your client when you return to a network that permits it.
Connection failures trigger another port check, preserving the polling offset across switches.
For other ports, set `PROXY` explicitly and restart.

When [loading settings](../tg.py), an explicit `PROXY` overrides the process’s `HTTP_PROXY` and `HTTPS_PROXY` for tools including `requests`, `gh` and Git.
A blank setting clears inherited proxy variables. Feishu HTTP sessions ignore environment proxies.
If chat works but a fetch times out, check connectivity to the source separately.

## Downtime and recovery

Stopping the process has the same effect as shutting down the machine. Catch-up begins when Inkstone runs again.

- **Telegram** can retrieve pending updates for up to 24 hours. The bot can’t read chat history. Check older links against local files, then resend any you missed.
- **Feishu** polls group history alongside its live connection. It keeps a checkpoint per group in `feishu_state.json` in the data directory. Each new chat starts at the current time. Recovery includes notes, /note messages, images, files and links in text, rich text and cards, subject to history access. Temporary network failures, attachment timeouts and storage exceptions pause that chat for automatic retry on the next poll. Other chats continue. Invalid, deleted, expired or inaccessible attachments are logged and skipped so later messages can proceed. Once a failed web fetch is recorded in failed/, polling moves on. Live delivery and recovery share pending folders. A standalone `/note` binds to the first eligible text or attachment to claim it before processing. Temporary failures retain that reservation for the same message ID. Concurrent claims can differ from send order. A superseded folder applies only to earlier history. The bot keeps completed live message IDs until the checkpoint catches up, so recovery skips those writes after a restart. Standalone historical `/video` commands are skipped silently.
- **Interrupted jobs** may disappear from the in-memory video queue. Check files and the JSON records in `002-references/failed/`. A hard shutdown may leave no error record.

With Telegram configured, startup attempts to send a failure count and up to ten URLs with errors. Retries are manual.
After fixing the cause, resend the link or enter it at the prompt:

```powershell
$url = Read-Host "URL to retry"
uv run inbox.py --url $url
```

Saved pages are skipped by URL fingerprint. Remove the corresponding error record once you’ve verified the result.
For a partial capture already on disk, see [maintenance](#maintenance-and-development).

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| No receipt | Check `git -C D:\my-kb log -1 --stat` and the files. Delivery can time out after a successful commit. |
| File exists without a commit | Check `git -C D:\my-kb status`, Git identity and hooks. Resending an existing URL won’t repair the commit. |
| `409 Conflict` | Check whether a terminal and the startup script are polling the same bot. |
| `ConnectTimeout` or TLS handshake timeout | Check the running client’s HTTP port against `PROXY`. |
| `gh api` returns 401 | Run `gh auth login` again. |
| `ego-browser` exits with code 1 | Check that the service is running and the browser can load the page. |
| Truncated Zhihu answer or X login page | Sign in through the capture browser and check that you can expand the full text. X tries the public API first. |
| Weibo or Xiaohongshu fails | Check your session on `m.weibo.cn`. Share a new Xiaohongshu link if `xsec_token` expired. Image posts may contain very little text. |
| Douyin requests `Fresh cookies` or transcription is slow | See [video processing](video.en.md). |

Web, WeChat, Weibo and Xiaohongshu extractors check for known [login and verification prompts](../sources/base.py). Even a blocked page can contain a long footer.
Without images, fewer than 50 characters fails the fetch. Remaining bodies under 300 characters get `incomplete: true` (80 for Weibo). Treat this as a hint.
X article images stay inline where possible. Post images follow the text. Local copies live in `raw/x/images/`.
Only arXiv has a dedicated paper extractor. Save citations manually for CNKI and other journals.

## Backups

Create an empty **private** repository. Check that you have a local commit and review `git -C D:\my-kb status` and tracked files for credentials or private material before uploading.
Automatic commits include only the files involved in each capture. Commit template files and handwritten notes separately.

```powershell
$remote = Read-Host "Private repository URL"
git -C D:\my-kb remote add origin $remote
git -C D:\my-kb push -u origin main
```

Inkstone then attempts a push after successful captures. A network or authentication failure leaves local history intact.
The next successful push includes pending commits. Verify the result at the remote. With a private GitHub repository you can read the files in the GitHub mobile app.
Set `AUTO_PUSH=0` for local commits only. Manual pushes still work.

## Configuration

Copy [`.env.example`](../.env.example), uncomment the lines you need and restart after edits. Keep credentials and cookies out of Git.

| Key | Purpose |
|---|---|
| `TOKEN` | Telegram bot token. Leave empty if you only run Feishu |
| `PROXY` | proxy address, shared by Telegram and fetching |
| `TELEGRAM_ENABLED` | enable the Telegram channel, default `1`. Set `0` to disable |
| `FEISHU_ENABLED` | enable the Feishu channel, default `1`. Set `0` to disable |
| `FEISHU_CHAT_IDS` | comma-separated Feishu group IDs. Empty allows all groups |
| `CHAT_ID` | Telegram chat ID allowed to submit items and receive notifications. When unset, the bot logs the chat ID without saving the message. |
| `FEISHU_APP_ID` | Feishu custom app App ID. Also requires the app secret |
| `FEISHU_APP_SECRET` | Feishu custom app App Secret |
| `FEISHU_POLL_SECONDS` | Feishu fallback history polling interval in seconds, default `60`, minimum `20` |
| `KB_ROOT` | knowledge base root directory |
| `AUTO_PUSH` | automatically `git push` after each commit, default `1`. Set `0` to disable |
| `X_MAX_IMAGES` | maximum images downloaded per X post/article, default `24` |
| `VIDEO_COOKIES` | path to a browser-exported cookies.txt (Bilibili/Douyin) |
| `VIDEO_COOKIES_FROM_BROWSER` | read cookies directly from a browser, e.g. `firefox` |
| `WHISPER_MODEL` | `small` (default) / `medium` (more accurate, slower) |
| `WHISPER_LANG` | e.g. `zh`, skips language detection |
| `WHISPER_BEAM` | Whisper beam size, default 5. Higher values increase computation |
| `VIDEO_MAX_DURATION` | long-video limit, default 7200 seconds |
| `VIDEO_MAX_FRAMES` | override the frame count limit |
| `VIDEO_SCENE_THRESHOLD` | scene-change sensitivity, default 0.30 |
| `VIDEO_FRAME_MAX_WIDTH` | keyframe master maximum width, default 1080 |
| `VIDEO_FRAME_QUALITY` | keyframe JPEG quality, default 84 |
| `VIDEO_HTML` | whether to generate self-contained `note.html`, default 1. Set 0 to disable |
| `VIDEO_HTML_MAX_WIDTH` | maximum width of embedded preview in HTML, default 900 |
| `VIDEO_HTML_QUALITY` | quality of embedded preview in HTML, default 68 |
| `INKSTONE_DATA_DIR` | Optional data directory for logs and Feishu checkpoints |
| `LOG_FILE` | log path, defaults to `<data_dir>/inbox.log`, use `off` to disable file logging |
| `INKSTONE_LOG_MAX_BYTES` | log rotation threshold, default `5242880` bytes |
| `INKSTONE_LOG_BACKUPS` | rotated logs to keep, default `3` |
| `VIDEO_MAX_SCENE_FRAMES` | scene frame cap, default `400` |
| `VIDEO_MAX_CANDIDATES` | merged candidate cap, default `450` |
| `VIDEO_MAX_ANCHORS` | paragraph anchor cap, default `30` |

## Maintenance and development

```powershell
uv run manage.py check
uv run manage.py install-hooks
```

`check` inspects source changes, front matter and internal links.
`install-hooks` points the archive’s `core.hooksPath` at the template’s [`.githooks`](../template/.githooks/pre-commit).
The pre-commit hook blocks edits, deletions and renames of existing sources. Review the path first if you already use custom hooks.

To discard a bad capture deliberately, this command **removes the file and commits a deletion record**. Earlier versions remain in Git.

```powershell
$target = Read-Host "Relative source path or URL"
uv run manage.py drop $target --reason "Incomplete capture"
```

Run `uv run --extra video manage.py rebuild-html --all` to regenerate and commit `note.html` for existing videos. Transcripts stay intact.

For a new source, implement `match(url)` and `fetch(url)` in [sources/](../sources/), then import the module and register it in [`_SOURCES`](../sources/__init__.py).
For a new channel, implement `send_text` and `send_file` and pass incoming text to [`channels.handle_text`](../channels.py).
Run the offline tests from the checkout:

```powershell
uv run python -m unittest discover -s tests -v
```
