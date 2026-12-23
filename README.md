**中文** | [English](README.en.md)

![Inkstone 砚台 · 手机飞书随手发 → 本地原文 Markdown → Git 自动存档](assets/readme/hero.webp)

[![测试](https://img.shields.io/github/actions/workflow/status/Fanghj256/Inkstone/test.yml?style=flat-square&label=%E6%B5%8B%E8%AF%95)](.github/workflows/test.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-315858?style=flat-square)](pyproject.toml)
[![MIT](https://img.shields.io/badge/License-MIT-875534?style=flat-square)](LICENSE)

手机上刷到一篇长文、一个 GitHub 项目，或者一条干货视频，发给「文件传输助手」大多石沉大海，丢进浏览器收藏夹过几个月又容易 404。

**Inkstone（砚台）** 就是为了治这个毛病做的：在手机上把链接、卡片、图片或一句话随手丢进自己的飞书「收件箱」群，家里或工位上的 Windows 电脑会悄悄把它整理成**排版干净的本地 Markdown 原文**，稳稳留在自己硬盘里，不怕原链接哪天打不开。等你回到电脑前，用 VS Code、Obsidian 或任何趁手的编辑器从容细读；哪天想总结、对比或深挖细节了，直接叫手边的 AI 读这些纯文本就行——资料握在自己手里，不被任何云笔记绑架。

## 怎么工作：本地看原文，需要时再问 AI

![Inkstone 砚台 · 4 步跑通从飞书消息到本地知识库：随手发给飞书 → 长连接与群历史补收 → 自动整理成笔记 → 本地沉淀随时用](assets/readme/workflow-feishu.svg)

整套流程很简单，没有复杂的分类规则，也不抢着替你写摘要：

1. **手机随手一丢**：在飞书专属「收件箱」群里直接转发网页、公众号、图文卡片、图片、文档或视频链接，也不用选目录、打标签。
2. **电脑从容看原文**：后台程序按来源把正文和结构留存在本地，存成纯文本 Markdown。回到电脑打开文件夹，就是清爽、无广告、不怕原网页哪天删掉的一手资料。
3. **需要时直接问 AI**：读完想提炼重点、跨文章对比，或者排查三个月前看过的一行命令，直接让 Codex、Claude、ChatGPT 或 Obsidian AI 读本地 Markdown 文件回答，自己说了算。

> 想看完整的数据流和模块细节，可以下载 [交互式架构原理图](docs/architecture.html) 用浏览器离线打开（支持深浅主题切换、视角聚焦与源码跳转）。

## 45 秒实机演示

飞书随手转发网页链接 → 电脑自动落盘成干净的本地 Markdown 原文，在 VS Code 预览里从容细读 → 需要时切进 AI 直接提问整理。

https://github.com/user-attachments/assets/e13acd77-579e-45be-9241-265c938a7470

<sub>如播放器加载较慢，也可直接前往 [v0.2.0 Release 页面](https://github.com/Fanghj256/Inkstone/releases/tag/v0.2.0) 下载观看 `inkstone-v0.2.0-demo.mp4`。</sub>

## 为什么用起来顺手

- **国内 Windows + 飞书开箱即用**：注册一个个人手机号就能免费建“1 人团队”，自己当管理员，免公司审批、免翻墙、免公网服务器；手机微信、浏览器、B 站转发出来的卡片、图文、纯文字、图片都能直接收（也保留了 Telegram 作为可选副通道）。
- **隐私边界干净，收件与补收只看白名单群**：给机器人建一个只有你和它的专属群，把群 ID 填进 `FEISHU_CHAT_IDS` 白名单后，日常收件与开机补收都只看名单里的群，不打扰工作群和私聊。
- **电脑关机也不怕漏**：首次为群记好进度后，电脑重新启动程序时会自动补收机器人仍可读取、可下载的遗漏消息（文字、链接、卡片、图片和文件）；单条临时失败会留住进度等下轮重试，不糊弄跳过；启动时还会把 `002-references/failed/` 里没抓成的清单发到已有明确接收方的会话提醒你。Windows 下视频落盘也加了文件句柄占用重试与安全副本兜底，不容易被杀软或系统索引打断。
- **运行数据与代码分开**：日志（`inbox.log`）和补收进度（`feishu_state.json`）默认放在 `%LOCALAPPDATA%\Inkstone`，以后更新仓库代码不会弄脏目录，也不会丢掉补收记录。
- **纯本地纯文本，目录清爽**：没有私有格式，也不用学新软件。自动入库落在前三层：`001-inbox/` 放随手记，`002-references/` 放抓回来的原文、附件和失败记录，`003-notes/` 放你自己的笔记，`004-archive/` 留给后续整理发布的成品。知识库只要初始化了 Git，每次入库都会自动提交留痕（绑个私有远端还能自动备份，设 `AUTO_PUSH=0` 则只留本地）。

## 快速开始

在 Windows 上配好这套流程大概需要 5 分钟，准备好 Python 3.11+、Git（配好 `user.name` 和 `user.email`）和 [uv](https://docs.astral.sh/uv/) 就能开工；习惯用 `pip` 也可以看 [用 pip 安装](docs/operations.md#用-pip-安装)。

### 1. 拉代码，装依赖

```powershell
git clone https://github.com/Fanghj256/Inkstone.git
cd Inkstone
uv sync --locked
```

> 想顺便把 B 站 / YouTube 视频链接自动转写成带截图的笔记？先装好 FFmpeg（确保 `ffmpeg` 和 `ffprobe` 在 PATH 里），再多跑一行 `uv sync --locked --extra video`。装完后，如果手动在命令行前台启动，推荐用 `uv run --extra video inbox.py`（确保启动时装齐视频依赖；直接双击 `start-inbox.bat` / `start-inbox.vbs` 会走 `.venv`，不用额外加参数）。

### 2. 跑向导填配置，3 分钟配好飞书

```powershell
uv run python manage.py init
```

向导全程中文，新用户一路回车默认就是**纯飞书模式**。填一个还不存在的文件夹路径（比如 `D:\my-kb`）并同意创建，它会自动复制目录模板并初始化 Git。

还没建飞书应用？直接跟着 [Windows + 飞书“1 人免费团队”保姆教程](docs/feishu-windows-quickstart.md) 走就行，附带 [一键导入权限清单](docs/feishu-permissions.json)，照着点几下就能配齐。

记住一个小顺序：**先在本地跑起 `uv run inbox.py`**（装了视频依赖请用 `uv run --extra video inbox.py`），再去飞书开放平台保存长连接事件 `im.message.receive_v1` 并点「创建版本 → 发布」；最后把机器人拉进你的专属群，发一句 `/chatid`，把拿到的群 ID 填进 `.env` 的 `FEISHU_CHAT_IDS` 后重启程序，白名单就锁好了。

### 3. 一键体检看绿灯，切后台安静干活

```powershell
uv run python manage.py doctor
```

体检是只读的，不会乱发消息（暂时不联网可以加 `--offline`）。逐项核对关键项都亮绿灯、在群里实发一句文字和一张图收到回执后，就可以关掉前台黑框，双击目录里的 [start-inbox.vbs](start-inbox.vbs) 静默挂在后台了。把它的**快捷方式**放进 `Win + R` → `shell:startup`，开机自动跑，完全不用操心。

<details>
<summary>想先在本地试一条，或顺手接上 Telegram 副通道？</summary>

- **不配机器人先测本地落盘**：在 `.env` 里填好 `KB_ROOT=D:\my-kb`（可先用 `Copy-Item -Recurse template D:\my-kb` 和 `git -C D:\my-kb init -b main` 建库），然后运行：
  ```powershell
  uv run inbox.py --text "下次排查超时，先核对代理端口"
  git -C D:\my-kb log -1 --stat
  ```
  看到 `001-inbox/` 多出一条 `.md` 和一次提交，就说明本机环境和 Git 都妥了。
- **开启 Telegram 副通道**：如果之前用 `manage.py init` 选过纯飞书模式，`.env` 里默认写着 `TELEGRAM_ENABLED=0`。要补开 Telegram，先把 `.env` 里的 `TELEGRAM_ENABLED=1` 打开，再填入向 `@BotFather` 申请的 `TOKEN`（`PROXY` 留空会自动探测本机代理端口 `7897` / `10808` / `7890`）。第一次先留空 `CHAT_ID`，停掉旧实例后启动 `uv run inbox.py`（装了视频依赖请用 `uv run --extra video inbox.py`），私聊机器人发一句话，终端就会打印会话 ID（这条消息不会入库），按 `Ctrl+C` 停止、填好 `CHAT_ID` 再重启即可。更多双通道和代理切换细节见 [运行手册](docs/operations.md)。

</details>

## 日常能往里丢什么

| 发给机器人的内容 | 会怎么存 | 小提醒 |
| --- | --- | --- |
| 普通网页、微信公众号 | 提取干净正文存入 `002-references/raw/` | 正文不足 200 字会自动尝试浏览器兜底 |
| GitHub 仓库 / Issue / PR | 保存仓库元数据、README 或讨论正文 | 需安装 [GitHub CLI](https://cli.github.com/) 并执行 `gh auth login` |
| X、知乎、微博、小红书 | 抓回正文（X 同时保存配图） | X 优先走 fxtwitter；知乎、微博、小红书按需借助 [ego-browser](https://github.com/citrolabs/ego-lite) |
| arXiv、Hugging Face Spaces | 论文摘要与 PDF 正文 / Space README 与元数据 | arXiv 最多提取前 40 页、12 万字符 |
| B 站 / YouTube / 抖音 / 快手 / Vimeo **视频链接** | 后台队列生成带时间戳的文字转录、关键画面截图与手机可读 `note.html`，完成后回传群里 | 需安装 `--extra video` 和 FFmpeg；注意发的是**视频链接**，不是直接传飞书原生视频文件；发 `/learn <视频编号>` 可在 `003-notes/` 建学习笔记草稿 |
| 纯文字随手记 / `/note` 记笔记 | 直接发存进 `001-inbox/`；加 `/note `（带空格）存进 `003-notes/` | 手机上一闪而过的想法也能顺手落盘 |
| 图片与文档附件 | 原样存进 `002-references/files/` | 关机期间发在群里、重启程序后机器人仍可读取和下载的图片与文件也能自动补收 |
| `/chatid` | 机器人直接回复当前飞书群 ID | 用来填 `FEISHU_CHAT_IDS` 锁定白名单 |

> **小提示**：同一条链接重复发送会按规范化 URL 指纹自动跳过，不会重复建文件；`002-references/raw/` 按 [模板约定](template/AGENTS.md) 视作只读原文，必要时可用 `uv run manage.py install-hooks` 装上提交保护。等以后文章攒多了、只记得大意忘了关键词时，还可以按需加一层可选的 [SAG2 语义检索](docs/sag-layer.md)（平时直接用编辑器全局搜索或 `rg` 就够快）。

## 公开路线图（Public Roadmap）

- **v0.2.0 已就绪**：Windows + 飞书 1 人免费团队主力闭环、中文交互式向导 `manage.py init` 与只读体检 `manage.py doctor`、运行数据目录分离、飞书群历史关机补收与 Windows 视频落盘加固，以及零基础飞书保姆教程与架构图。
- **接下来打算做**：根据大家的真实使用反馈，继续打磨常见中文站点的抓取适配与长期挂机稳定性。
- **后续会探索**：在保持纯本地 Markdown 的前提下，补一些更轻量的日常检索与回顾整理体验。
- **明确不做**：不做云同步服务、不做在线富文本编辑器、暂不硬塞微信或钉钉接入——Inkstone 想一直做一个小而美、本地优先、替你把好内容稳稳存下来的收件箱。

## 进阶文档与许可

- [Windows + 飞书“1 人免费团队”保姆教程](docs/feishu-windows-quickstart.md) · 零基础 3～5 分钟配通（附 [一键导入权限清单](docs/feishu-permissions.json)）
- [运行手册](docs/operations.md) · pip 安装、开机自启、代理切换、完整配置表、停机补收与私有仓库备份
- [视频处理](docs/video.md) · 字幕、Whisper 本地转写、关键帧选择与 Cookie 配置
- [维护与开发](docs/operations.md#维护与开发) · 知识库体检、安全删除误收原文、新增来源与离线测试
- [可选语义检索（SAG2）](docs/sag-layer.md) · 模糊回忆搜索的配置与权衡
- [交互式架构原理图](docs/architecture.html) · 下载后可离线在浏览器查看
- [更新记录](CHANGELOG.md) · [English README](README.en.md)

**缘起与致谢**：本地 Markdown + Git + 浏览器抓取的组合受 [@realchendahuang](https://x.com/realchendahuang) 的《Git + Wu + Hermes + Ego Lite：我的个人知识库方案》启发；视频转写按段落锚点补帧的思路借鉴了 [claude-real-video](https://github.com/HUANGCHIHHUNGLeo/claude-real-video) 的 `--text-anchors`。

基于 [MIT 许可证](LICENSE) 开源。
