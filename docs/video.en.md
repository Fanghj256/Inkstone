[Back to Inkstone](../README.en.md) · [中文](video.md)

# Video processing

Each capture keeps the transcript, timestamps and selected frames together. To check a command, search the transcript and look at the frame from the same point in the video.

## Installation and input

Install FFmpeg with `ffmpeg` and `ffprobe` on your PATH. Configure [`.env`](operations.en.md#configuration), then run these commands in the checkout:

```powershell
uv sync --locked --extra video
uv run --extra video inbox.py
```

Send a Bilibili or YouTube link. Inkstone expands short Douyin links first. Kuaishou and Vimeo use the generic download path, so availability varies by link.
Send `/video` followed by a space and a URL to force video processing.
With plain text, the same prefix files a transcript under `003-notes/video trans notes/`.
On Telegram you can also reply to a recent document message with `/video` to move that file there.

Both channels share one background worker. Jobs run in order while Telegram keeps polling. The default duration limit is 7,200 seconds.
For a synchronous command-line run, append a quoted URL to `uv run --extra video inbox.py --url`.

## Captions and cookies

[video.py](../video.py) asks yt-dlp for Chinese and English subtitles, including automatic captions. If none are usable, Whisper transcribes the audio locally.
Some Bilibili captions require a signed-in session. If Douyin reports `Fresh cookies (not necessarily logged in) are needed`, refresh your cookies and retry.

Choose one setting and restart. A cookie file takes precedence if both are set. Keep it outside the repositories and protect it like a password.

```dotenv
VIDEO_COOKIES=D:\private\cookies.txt
```

Alternatively, sign in through Firefox and let yt-dlp read the browser session:

```dotenv
VIDEO_COOKIES_FROM_BROWSER=firefox
```

The first successful run processed a 3½-minute Bilibili tutorial in about 2 minutes 45 seconds on CPU, producing 1,287 characters and eight frames.
In early tests a 20-minute video took roughly 10–20 minutes to transcribe on CPU. Hardware, model choice and caption availability affect timing.

## Why sample at paragraph boundaries?

A command visible for eight seconds can fall between two ten-second samples.
Scene detection alone picks up camera cuts and people moving, even when the code on screen stays the same.
The current implementation combines three ways of finding candidates.

1. Sample every 8, 12, 20 or 30 seconds depending on duration. Add scene cuts and frames near the start of transcript paragraphs.
2. Score text density, visual change, sharpness and new text. OCR ignores the top logo area, the bottom subtitle region and tiny text boxes.
3. Compare dHash fingerprints and recognized text to discard near duplicates. Select across time buckets first, then fill remaining slots by score.
4. Keep at most 8 frames up to 5 minutes, 16 up to 20 minutes, 22 up to an hour and 28 beyond that. Similarity and spacing rules may leave fewer.

OCR helps select frames. Inkstone doesn’t interpret diagrams or generate summaries.
Use timestamps to revisit the original when the transcript or screenshots miss a detail.

## Output files

Each video has a folder under `002-references/raw/video/`.

| File | Contents |
| --- | --- |
| `transcript.md` | Markdown with timestamps and screenshots |
| `transcript.txt` | Timestamped plain text for use in other tools |
| `frames/` | Selected JPEGs, default maximum width 1080 pixels at quality 84 |
| `note.html` | A self-contained page for mobile reading, with embedded previews up to 900 pixels wide at quality 68 by default |
| `meta.json` | Source metadata and frame selection records |

The bot sends a receipt, then `note.html` and `transcript.txt`. Set `VIDEO_HTML=0` to disable HTML.
If HTML is missing or exceeds 45 MiB, the bot sends `transcript.md` instead. Its relative image links need the local `frames/` directory.
An upload failure leaves the files on disk. Send `/learn` followed by a space and the video ID to create a separate study note.

## Design notes

Early experiments with [BiliNote](https://github.com/JefferyHcool/BiliNote) required manual uploads and often picked transitions that added little to a tutorial.
These were the approaches considered at the time.

| Project | Form | Keyframe capability | Output |
|---|---|---|---|
| BiliNote | desktop app | 1-second dense sampling + scene detection + VLM image picking | finished Markdown |
| BiliSum | CLI | Bilibili first, screenshots follow paragraphs, VLM support | Markdown / Obsidian |
| claude-real-video / crv | CLI / MCP | scene changes + three-channel dedup + `--text-anchors` | frames + transcript + MANIFEST |
| claude-video / `watch` | agent skill | local frame extraction + transcription, optional full-video Gemini | agent writes the notes |
| lecture-to-notes | CLI + skill | slide extraction + OCR + VLM + time alignment | Markdown + HTML |

Inkstone keeps the material you can check later and leaves writing until you read it.
The paragraph anchors draw on `--text-anchors` from [crv](https://github.com/HUANGCHIHHUNGLeo/claude-real-video).
