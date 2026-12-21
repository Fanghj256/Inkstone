**中文** | [English](README.en.md)

![Inkstone 砚台 · 手机发链接 → 本地原文 Markdown → Git 自动存档](assets/readme/hero.webp)

从手机发链接给 Telegram 或飞书机器人，Inkstone 会把正文存成 Markdown，提交到电脑上的 Git 仓库，再发回文件名。

[![测试](https://img.shields.io/github/actions/workflow/status/Fanghj256/Inkstone/test.yml?style=flat-square&label=%E6%B5%8B%E8%AF%95)](.github/workflows/test.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-315858?style=flat-square)](pyproject.toml)
[![MIT](https://img.shields.io/badge/License-MIT-875534?style=flat-square)](LICENSE)

## 30 秒看效果

在手机上分享 `https://github.com/uiverse-io/galaxy`，对照看看回执和存下来的文件。

<table>
<tr><th>手机收到的回执</th><th>电脑上的 Markdown 节选</th></tr>
<tr>
<td align="center"><img src="docs/receipt.png" width="186" alt="Telegram 回执显示仓库名、2,017 字和文件路径"></td>
<td>
<pre><code>---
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
&#10;# [GitHub] uiverse-io/galaxy
&#10;&gt; The largest Open-Source UI Library! ...</code></pre>
</td>
</tr>
</table>

文件在 `002-references/raw/github/` 下，里面还有仓库信息和 README。
在知识库里运行 `git log -1 --format=%s`，可看到这次提交的标题。

```text
add: [GitHub] uiverse-io/galaxy
```

回执说明文件已写入。Git 提交可能单独失败，核对版本时以 `git log` 为准。

## 快速开始

下面用 Windows PowerShell、Python 3.11+、Git 和 [uv](https://docs.astral.sh/uv/)。
先确认 Git 已配置提交人姓名和邮箱。也可以[用 pip 安装](docs/operations.md#用-pip-安装)。

### 零基础用 Windows + 飞书？先看保姆教程

没有公司管理员也能 3～5 分钟跑通：直接看 [Windows + 飞书“1 人免费团队”保姆教程](docs/feishu-windows-quickstart.md)（附 [一键导入权限清单](docs/feishu-permissions.json)）。

### 已有飞书应用？用向导快速配置

下载代码并进入 Inkstone 目录后，运行下面两条命令。还没有应用可看 [Windows + 飞书保姆教程](docs/feishu-windows-quickstart.md) 或 [飞书配置](docs/operations.md#飞书配置)。

```powershell
uv run python manage.py init
uv run python manage.py doctor
```

新用户按回车默认只用飞书。输入一个新文件夹并同意创建，向导会复制模板、初始化 Git。已有知识库直接填原路径，已有配置按回车保留。
暂时不联网可用 `uv run python manage.py doctor --offline`。体检不会发消息，看到「需处理」就按提示修复。
先运行 `uv run inbox.py`，再保存飞书长连接事件并点「创建版本 → 发布」。在专属群发 `/chatid`，把群 ID 填入 `FEISHU_CHAT_IDS` 后重启。

下面是手动配置流程，适合先试本地记事。已用向导配置好就跳过复制模板和覆盖 `.env` 的步骤。

### 1. 安装并建库

程序和资料放在两个仓库。把示例里的 `D:\my-kb` 换成一个**还不存在**的目录。

```powershell
git clone https://github.com/Fanghj256/Inkstone.git
cd Inkstone
uv sync --locked
Copy-Item -Recurse template D:\my-kb
git -C D:\my-kb init -b main
Copy-Item .env.example .env
notepad .env
```

先只填这一行，保存文件。

```dotenv
KB_ROOT=D:\my-kb
```

### 2. 先在本机记一条

```powershell
uv run inbox.py --text "下次排查超时，先核对代理端口"
git -C D:\my-kb log -1 --stat
```

看到 `001-inbox/` 下新增的 `.md` 和一次提交，就可以接手机了。
这一步只在本地写文件，不需要机器人凭证。

### 3. 接一个聊天入口

**Telegram** · 给 `@BotFather` 发 `/newbot`，把拿到的密钥填进 `TOKEN`。
`PROXY` 填本机可用的 HTTP 代理地址，留空时程序会等待本地代理。
第一次先留空 `CHAT_ID`。

**飞书** · 按 [Windows + 飞书保姆教程](docs/feishu-windows-quickstart.md)（附 [一键导入权限清单](docs/feishu-permissions.json)）或 [飞书配置](docs/operations.md#飞书配置)创建自建应用，取消 `FEISHU_APP_ID`、`FEISHU_APP_SECRET` 两行的注释并填值。
只用飞书时，`TOKEN` 和 `PROXY` 都可留空。两个通道也可以同时开。

```powershell
uv run inbox.py
```

首次使用 Telegram，先私聊机器人发一句话。终端会打印会话 ID，这条消息不会入库。
按 `Ctrl+C` 停止，填好 `CHAT_ID` 后重新运行上面的命令。

现在发一篇公开网页试试。要复现前面的 GitHub 示例，还需安装 [GitHub CLI](https://cli.github.com/) 并运行 `gh auth login`。

启动时会显示运行数据目录。Windows 默认在 `%LOCALAPPDATA%\Inkstone` 保存 `inbox.log` 和 `feishu_state.json`。可在 `.env` 或系统环境变量中设置 `INKSTONE_DATA_DIR` 更换目录。首次启用飞书时，若新目录没有同步记录，程序会自动复制代码目录里的旧记录并保留原件。其他系统路径和升级注意事项见[运行手册](docs/operations.md#运行文件)。

## 一条链接怎么入库

```mermaid
flowchart LR
    subgraph IN["收件入口"]
        TG["Telegram<br/>长轮询"]
        FS["飞书<br/>长连接 + 群历史"]
    end
    IN --> ROUTE["inbox.py<br/>channels.py 分派"]
    ROUTE --> SRC["sources/<br/>正文与元数据"]
    ROUTE --> VID["video.py<br/>转录与关键帧"]
    SRC --> STORE["store.py<br/>去重 · 原子写入"]
    VID --> STORE
    STORE --> KB["本地 Markdown<br/>Git 自动提交"]
```

[收件程序](inbox.py)启动已配置的通道。[channels.py](channels.py) 处理链接、前缀和回执。
网页同步抓取，视频在后台逐条处理。两个入口共用同一个视频队列。

| 入口 | 在线时 | 程序停了再启动 |
| --- | --- | --- |
| Telegram | 长轮询，只处理 `CHAT_ID` 指定的会话 | 待收更新最多保留 24 小时，过期需重发 |
| 飞书 | 长连接收事件，另有群历史轮询 | 首次从当前时间起算，之后按群补收文字、链接、图片和文件 |

飞书建议单建一个只有你和机器人的群。补收也会读取富文本和转发卡片中的链接。
如果没收到回执，先查文件和提交，再看[补收与排错](docs/operations.md#停机与补收)。

### 能抓哪些来源

| 链接 | 存下什么 | 需要留意 |
| --- | --- | --- |
| 普通网页、微信公众号 | `trafilatura` 提取的正文 | 不足 200 字时再试浏览器 |
| GitHub | 仓库信息和 README，或 issue、PR 正文 | 需要已登录的 `gh` |
| X | 推文、长文和图片 | 先试 fxtwitter，失败再用浏览器 |
| 知乎、微博、小红书 | 浏览器能读到的正文 | 需 [ego-browser](https://github.com/citrolabs/ego-lite)，部分页面需登录 |
| Hugging Face Spaces | README 和元数据 | 不保存运行中的应用 |
| arXiv | 摘要和可提取的 PDF 文本 | 最多前 40 页、正文 12 万字符 |
| B 站、YouTube、抖音、快手、Vimeo | 带时间戳的转录和关键画面 | 需视频依赖，部分链接要登录或无法下载 |

抓取前，[store.py](store.py) 先用规范化网址的指纹查重。
新链接交给[对应域名的提取器](sources/__init__.py)，入库时一并写入来源、作者和抓取时间。
同一网页再发一次会跳过，网页后来改了也不会自动更新。

### 视频里的一行命令

讲师在终端改了一个参数，画面几乎没动。只看转场容易错过它。
[视频管线](video.py)会在转写段落开头补帧，再结合场景变化、定时采样和 OCR 选图。
有可用字幕就读字幕，否则在本地用 Whisper 转写。

安装 FFmpeg，确保 `ffmpeg` 和 `ffprobe` 都在 PATH 中。先停止正在运行的实例，再用下面两条命令安装依赖并启动。

```powershell
uv sync --locked --extra video
uv run --extra video inbox.py
```

收到回执后，发 `/learn` 加空格和视频编号，就能在 `003-notes/` 建一份指向转录和截图的笔记草稿。
[选帧原理、输出文件和登录配置](docs/video.md)

## 为什么把原文和笔记分开

收藏时很难预判以后会用到哪一句。三个月后排错，想找的可能只是示例命令里的一个参数。
收件时不用选目录、打标签，也不让模型先替你删掉细节。

| 目录 | 用法 |
| --- | --- |
| `001-inbox/` | 直接发一句话，先记下来 |
| `002-references/` | `raw/` 放提取的原文，`files/` 放附件，`failed/` 留抓取错误 |
| `003-notes/` | 用 `/note` 加空格和正文写自己的判断 |
| `004-archive/` | 自己整理已发表的文章和反馈 |

[模板约定](template/AGENTS.md)把 `raw/` 当作只读资料。需要 Git 在提交时检查，可另装[保护钩子](docs/operations.md#维护与开发)。
网页提取可能漏段，语音识别也会出错，重要引文请回到来源核对。

Inkstone 不带编辑器、图谱、同步服务或自动摘要。用熟悉的编辑器打开目录就能读。
归档在本地，消息仍经过聊天平台。只有配置远端后才会尝试推送，设 `AUTO_PUSH=0` 可关闭。

## 可选的语义检索

记得关键词，直接用编辑器或 `rg` 搜。只记得大意，可以给 `raw/` 另建一份可重建的 SAG2 索引。
语义查询需要 JEV，问题和原文片段可能发往外部服务。先读[配置、实测和限制](docs/sag-layer.md)。

## 进一步阅读

- [Windows + 飞书保姆教程](docs/feishu-windows-quickstart.md) · 个人 1 人免费团队零基础 3～5 分钟上手（附 [一键导入权限清单](docs/feishu-permissions.json)）
- [运行手册](docs/operations.md) · 飞书权限、开机启动、代理切换、配置表、故障排查和私有仓库备份
- [视频处理](docs/video.md) · 字幕、转写、关键帧与文件大小
- [维护与开发](docs/operations.md#维护与开发) · 检查知识库、删除误收资料、添加来源和离线测试
- [早期交互架构图](docs/architecture.html) · 下载后用浏览器打开，可点选节点，仅展示早期 Telegram 路径
- [更新记录](CHANGELOG.md)

## 缘起与许可

[@realchendahuang](https://x.com/realchendahuang) 的《Git + Wu + Hermes + Ego Lite：我的个人知识库方案》启发了本地 Markdown、Git 和浏览器抓取的组合。
Inkstone 用按域名分派的脚本接入多个来源。转写段落补帧借鉴了 [claude-real-video](https://github.com/HUANGCHIHHUNGLeo/claude-real-video) 的 `--text-anchors`。

[MIT 许可证](LICENSE)
