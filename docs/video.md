[返回首页](../README.md) · [English](video.en.md)

# 视频处理

一次视频归档留下转录、时间戳和关键画面。要复查一条命令，先搜转录，再对照同一时间的截图。

## 安装与输入

安装 FFmpeg，确保命令行能找到 `ffmpeg` 和 `ffprobe`。配置好 [`.env`](operations.md#配置表) 后，在程序目录运行：

```powershell
uv sync --locked --extra video
uv run --extra video inbox.py
```

发 B 站或 YouTube 链接即可。抖音短链会先展开。快手和 Vimeo 走通用下载流程，能否下载取决于具体链接。
也可以发 `/video` 加空格和链接，强制尝试视频流程。只跟文字时，这个前缀把转写稿放在 `003-notes/video trans notes/`。
Telegram 还可以回复刚发送的文件消息，发 `/video` 把文件移到该目录。

两个入口共用一个后台工作线程。视频逐个处理，Telegram 可以继续轮询。默认时长上限为 7,200 秒。
命令行用 `uv run --extra video inbox.py --url` 后接带引号的网址，直接等待结果。

## 字幕和 Cookie

[video.py](../video.py) 通过 yt-dlp 尝试中英文字幕和自动字幕。没有可用字幕时用本地 Whisper 转写。
B 站有些字幕登录后才能拿到。抖音报 `Fresh cookies (not necessarily logged in) are needed` 时，更新 Cookie 后重试。

任选一种配置，保存后重启。若两项都填，优先用文件。Cookie 等同于登录凭证，放在仓库外。

```dotenv
VIDEO_COOKIES=D:\private\cookies.txt
```

也可以在 Firefox 登录后让 yt-dlp 直接读取：

```dotenv
VIDEO_COOKIES_FROM_BROWSER=firefox
```

第一次跑通的 B 站教程长 3 分半，CPU 处理约 2 分 45 秒，得到 1,287 字和 8 张图。
早期测试中，20 分钟视频用 CPU 转写约需 10–20 分钟。实际耗时受硬件、模型和字幕可用性影响。

## 为什么还要在段落开头取帧

固定每十秒截一次，可能刚好跳过一条只显示八秒的命令。只看场景变化，又会选进不少转场和人物走动。
当前实现把三种信号放在一起：

1. 每隔 8、12、20 或 30 秒采样，视频越长间隔越大。另取场景切换点，在转写段落起点附近补帧。
2. 按文字密度、画面变化、清晰度和文字新颖度打分。OCR 过滤顶部台标区、底部字幕区和过小的文字框。
3. 比较 dHash 和识别出的文字，排除近似重复画面。先按时间段选取，再尝试用高分帧补足。
4. 5 分钟以内最多 8 张，20 分钟以内最多 16 张，60 分钟以内最多 22 张，更长最多 28 张。相似度和时间间隔限制可能让结果更少。

OCR 只辅助选帧。程序不解释图表，也不生成摘要。时间戳方便回看原片，转录和截图都可能遗漏细节。

## 输出文件

每个视频在 `002-references/raw/video/` 下有独立目录。

| 文件 | 用途 |
| --- | --- |
| `transcript.md` | 带时间戳和截图的 Markdown |
| `transcript.txt` | 带时间戳的纯文本，可复制给其他工具 |
| `frames/` | 选中的 JPEG，默认最大宽度 1080 像素，质量 84 |
| `note.html` | 手机可读的独立页面，内嵌预览图默认最大宽度 900 像素，质量 68 |
| `meta.json` | 来源、元数据和选帧记录 |

机器人先发回执，再发 `note.html` 和 `transcript.txt`。设 `VIDEO_HTML=0` 可关闭 HTML。
HTML 缺失或超过 45 MiB 时改发 `transcript.md`，其中的相对图片链接依赖本地 `frames/`。
上传失败不影响已保存的文件。发 `/learn` 加空格和视频编号可另建学习笔记。

## 设计参考

最初试用 [BiliNote](https://github.com/JefferyHcool/BiliNote) 时，手动上传打断了手机分享流程，教程里还经常选到无关的转场。
下面是当时比较过的几种做法，记录的是选型时看到的版本。

| 项目 | 形态 | 关键帧能力 | 输出 |
|---|---|---|---|
| BiliNote | 桌面应用 | 1 秒密集采样 + 场景检测 + VLM 挑图 | 成品 Markdown |
| BiliSum | CLI | B站优先，截图跟随段落，支持 VLM | Markdown / Obsidian |
| claude-real-video / crv | CLI / MCP | 场景变化 + 三通道去重 + `--text-anchors` 文字锚点 | frames + transcript + MANIFEST |
| claude-video / `watch` | Agent skill | 本地抽帧 + 转写，可选 Gemini 整段看 | 交给 agent 写 |
| lecture-to-notes | CLI + skill | 幻灯片提取 + OCR + VLM + 时间对齐 | Markdown + HTML |

Inkstone 选择保留可回看的素材，把写笔记留到阅读时。段落锚点借鉴了 [crv](https://github.com/HUANGCHIHHUNGLeo/claude-real-video) 的 `--text-anchors`。
