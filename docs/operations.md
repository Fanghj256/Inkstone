[返回首页](../README.md) · [English](operations.en.md)

# 运行手册

以下命令在 Inkstone 程序目录中运行。`D:\my-kb` 指另一个仓库，也就是 `KB_ROOT`。
[配置表](#配置表) · [停机与补收](#停机与补收) · [常见故障](#常见故障) · [备份](#备份) · [维护与开发](#维护与开发)

## 用 pip 安装

克隆并进入项目后，用以下命令替代 `uv sync`。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

需要视频时再执行 `python -m pip install -r requirements-video.txt`，另装 FFmpeg。
回到[快速开始](../README.md#快速开始)复制模板并配置 `.env`。在激活的环境中把 `uv run` 换成 `python`，例如 `python inbox.py`。
如使用 uv 视频环境，启动或维护时保留 `uv run --extra video`。

## 初始化与排错

- 在代码目录运行 `uv run python manage.py init`。新配置默认选 1（纯飞书），2 同时开两个渠道，3 只用 Telegram。新建知识库会复制模板并初始化 Git，已有文件夹不变。密钥输入时不显示，回车保留已有值，要清空某项请手动编辑 `.env`。还不知道 Telegram 的 `CHAT_ID` 时，先按 README 的手动步骤获取。
- 运行 `uv run python manage.py doctor` 检查配置、目录权限、同步记录、日志末尾、视频依赖和 Windows 进程与启动文件夹。它只读本机文件，不迁移记录、不发消息。飞书启用且凭据齐全时，还会换取临时凭据、列群并试读一个群的一条历史，优先选择白名单内的群。
- 运行 `uv run python manage.py doctor --offline` 跳过飞书请求。网络异常或探测不到进程会显示「提醒」，请稍后复查。只有「需处理」会令退出码为 1，其余为 0。要检查知识库内容和链接，仍用 `uv run manage.py check`。

## 飞书配置

> 新手建议直接看零基础分步版的 [Windows + 飞书“1 人免费团队”保姆教程](feishu-windows-quickstart.md)，并直接使用 [一键导入权限清单](feishu-permissions.json)。

1. 用有权管理应用的账号（或个人免费创建的 1 人团队）进入[飞书开放平台](https://open.feishu.cn)，选择所在组织，创建企业自建应用并启用机器人。
2. 在「权限管理 → 批量导入/导出权限」直接导入 [feishu-permissions.json](feishu-permissions.json)，或手动勾选以下 6 项**推荐权限清单**（稳妥覆盖群聊收发、补漏、单聊与附件，不含用户权限）：
   - 列群：`im:chat:readonly`
   - 读写消息与读群历史：`im:message`、`im:message.group_msg`（群收信和关机补收需要）
   - 接收单聊消息：`im:message.p2p_msg:readonly`
   - 发回执与文件消息：`im:message:send_as_bot`（飞书发消息 API 对 `im:message` 与 `im:message:send_as_bot` 属二选一关系，一并保留更稳妥）
   - 收发图片与文件附件：`im:resource`
3. 在本地 `.env` 填好 `KB_ROOT`、`FEISHU_APP_ID` 和 `FEISHU_APP_SECRET`（推荐运行 `uv run python manage.py init`），运行 `uv run inbox.py` 建立连接。
4. 保持本地程序运行，再保存长连接事件 `im.message.receive_v1`。首次配完权限和事件后，点「版本管理与发布 → 创建版本 → 确认发布」（个人 1 人团队自己就是管理员无需找公司审批；组织应用按组织要求完成审核）。后续再改动时，若免审权限未即时开通或页面出现「待发布」/审核提示，按页面提示创建新版本并发布。
5. 把机器人加入专用群，发 `/chatid`，把返回的群 ID 填入 `FEISHU_CHAT_IDS`，重启程序再发一条纯文本链接。长连接不需要公网 IP 或域名。

[飞书适配器](../feishu.py)会遍历机器人可见的群，`CHAT_ID` 只限制 Telegram。只让机器人进入你愿意归档的群。
在线支持文字、链接、文件和图片。要处理视频，请发链接。两种通道都会把转录文件发回原会话。

## 启动与网络

- 前台运行用 `uv run inbox.py`，或双击 [start-inbox.bat](../start-inbox.bat)。只保留一个实例。
- Windows 登录时自动运行可把 [start-inbox.vbs](../start-inbox.vbs) 的快捷方式放入 `shell:startup`。脚本优先用 `.venv`，注释保留 ASCII，避免旧版脚本宿主按 ANSI 读取时出错。Linux 和 macOS 需自行配置启动方式。
- 默认日志在数据目录的 `inbox.log`，包含消息片段、路径或网址。分享日志前先清理敏感信息。

### 运行文件

启动时或运行 `uv run manage.py check` 可查看数据目录和日志路径。Windows 默认用 `%LOCALAPPDATA%\Inkstone`，找不到时用 `~/AppData/Local/Inkstone`。macOS 用 `~/Library/Application Support/Inkstone`，Linux 用 `$XDG_DATA_HOME/inkstone`，未设置时用 `~/.local/share/inkstone`。

可在 `.env` 或系统环境变量里设置 `INKSTONE_DATA_DIR`。系统环境变量优先，留空用默认值。支持 `~` 和路径变量（`HOME`、`USERPROFILE`、`LOCALAPPDATA`、`APPDATA`、`XDG_DATA_HOME`、`TEMP`、`TMP`），引用的变量必须是绝对路径。默认目录会忽略相对的 `LOCALAPPDATA` 和 `XDG_DATA_HOME` 值，相对路径从程序目录算起。不同机器人请分开设置目录。

升级前先停掉旧程序。首次启用飞书时，如果新目录没有 `feishu_state.json`，程序会自动复制代码目录里的旧记录并保留原件。已有新记录时以它为准。确认新记录无误后可自行删除旧文件。数据目录里的 `feishu_state.json.lock` 用于协调多个进程，请保留。迁移失败时请检查权限，文件损坏时请先从备份恢复。历史日志留在原处。以后更换数据目录时，请停机并把当前同步记录复制到新目录后再启动。

### 在公司和家里切换

Telegram 只在有代理时轮询。想让它在本机代理停止时等待，保留 `TOKEN` 并配置：

```dotenv
PROXY=
TELEGRAM_ENABLED=1
FEISHU_ENABLED=0
```

还要用飞书就把 `FEISHU_ENABLED` 设为 `1`。若网络政策要求彻底停用 Telegram，设 `TELEGRAM_ENABLED=0` 并清空 `TOKEN`。
自动模式每隔约 20 秒检查本机 `7897`、`10808`、`7890` 端口。换回允许使用代理的网络后，手动启动客户端。
连接失败会重新探测，切换端口时保留轮询进度。其他端口请显式填写 `PROXY` 并重启。

[加载配置](../tg.py)时，非空 `PROXY` 会覆盖进程的 `HTTP_PROXY` 和 `HTTPS_PROXY`，也影响 `requests`、`gh` 和 Git。
空值会清除继承的代理变量。飞书的 HTTP 会话忽略环境代理。能收消息不代表能访问目标站点，抓取超时要单独查。

## 停机与补收

程序停止和关机的效果一样。机器人重启后才有机会处理积压消息。

- **Telegram** 只能取尚未过期的更新，不能翻聊天历史。超过 24 小时，回到聊天里找没收到回执的链接，核对本地后重发。
- **飞书** 在长连接之外并行轮询群历史，使用数据目录中的 `feishu_state.json` 记录每个群的进度。首次发现会话时从当前时间起算。之后按时间顺序补收随手记、/note 笔记、图片、文件及文字、富文本和卡片中的链接，范围取决于历史可见性和权限。临时网络故障、附件下载超时或入库抛错时，该群下次轮询会自动重试，其他群继续。明确无效、已删除、已过期或无权下载的附件会记录日志后跳过，以免阻塞后续消息。网页抓取失败且已写入 failed/ 后，补收会继续，不会反复抓取同一条消息。实时和补收共用待续目录。单独发送的 `/note` 会在首条符合条件的文字或附件开始处理时绑定其消息 ID，临时失败时保留绑定，后来的消息不能抢用。并发到达时以先取得绑定的消息为准。新指令覆盖的旧目录只供补收更早的消息使用。游标追上之前，程序会保存已完成的实时消息 ID，重启补收时跳过这些消息的入库操作。历史中单独发送的 `/video` 会静默跳过。
- **已经收到了，处理却中断**时，内存里的视频队列不会恢复。先核对文件，再看 `002-references/failed/` 的 JSON。突然断电可能没有错误记录。

启动时若已配置 Telegram，程序会尝试发送失败总数及最多十条网址和错误。它不自动重试。
修好原因后可重发链接，或在命令行输入要重试的网址：

```powershell
$url = Read-Host "要重试的网址"
uv run inbox.py --url $url
```

已存网页按 URL 指纹跳过。确认成功后可清理对应错误记录。若已存的是残缺原文，先看[维护与开发](#维护与开发)。

## 常见故障

| 现象 | 检查 |
| --- | --- |
| 没有回执 | 查 `git -C D:\my-kb log -1 --stat` 和磁盘。发送超时可能发生在提交之后。 |
| 有文件没提交 | 查 `git -C D:\my-kb status`、提交人配置和钩子。重发已存网址不会补提交。 |
| `409 Conflict` | 检查前台窗口和自启脚本是否同时在轮询同一个机器人。 |
| `ConnectTimeout` 或 TLS 握手超时 | 确认代理客户端运行，实际 HTTP 端口与 `PROXY` 相符。 |
| `gh api` 返回 401 | 重新执行 `gh auth login`。 |
| `ego-browser` 退出码 1 | 检查服务是否运行，浏览器能否打开目标页。 |
| 知乎只有开头，X 返回登录页 | 在采集浏览器登录并检查全文是否能展开。X 公开接口拿不到全文时才用浏览器。 |
| 微博或小红书抓取失败 | 检查 `m.weibo.cn` 登录态，小红书的 `xsec_token` 可能过期，重新分享链接。图文笔记可能只有几句可提取的文字。 |
| 抖音提示 `Fresh cookies` 或转写慢 | 见[视频处理](video.md)。 |

普通网页、公众号、微博和小红书会检查登录、验证和打开 App 等[拦截特征](../sources/base.py)。页脚和法律声明也可能很长，别只看字数。
无配图时，少于 50 个字符判失败。其余少于 300 个字符的正文标 `incomplete: true`（微博阈值为 80）。这只是一条提示。
X 文章图片尽量放回原位，推文图片放在文末，本地文件在 `raw/x/images/`。论文专用提取器只支持 arXiv，知网和其他期刊可自行记录出处。

## 备份

新建空的**私有**仓库。确认本地已提交，检查 `git -C D:\my-kb status` 和已跟踪的文件，排除凭证和不宜上传的资料。
自动提交仅包含当次归档涉及的文件。模板、自己手写的笔记等需另行提交。

```powershell
$remote = Read-Host "私有仓库地址"
git -C D:\my-kb remote add origin $remote
git -C D:\my-kb push -u origin main
```

之后每次成功提交会尝试推送。离线或认证失败不影响本地，后续推送会带上积压提交。
从远端确认备份结果。使用 GitHub 私有库时，也能通过手机上的 GitHub 应用阅读。
只要本地提交就设 `AUTO_PUSH=0`。这不会阻止手动推送。

## 配置表

从 [`.env.example`](../.env.example) 复制。去掉所需行的 `#`，修改后重启。凭证和 Cookie 都不要提交。

| 键 | 作用 |
|---|---|
| `TOKEN` | Telegram bot token。只跑飞书可留空 |
| `PROXY` | 代理地址，Telegram 和抓取共用，留空自动探测本机端口 |
| `TELEGRAM_ENABLED` | 是否启用 Telegram 通道，默认 `1`。设 `0` 关闭 |
| `FEISHU_ENABLED` | 是否启用飞书通道，默认 `1`。设 `0` 关闭 |
| `FEISHU_CHAT_IDS` | 飞书白名单，多个群 ID 用逗号隔开，留空不限制群 |
| `CHAT_ID` | 允许收件和接收通知的 Telegram 会话 ID。留空时只在日志显示 ID，不入库 |
| `FEISHU_APP_ID` | 飞书自建应用 App ID。与密钥配合使用 |
| `FEISHU_APP_SECRET` | 飞书自建应用 App Secret |
| `FEISHU_POLL_SECONDS` | 飞书兜底轮询群历史的间隔秒数，默认 `60`，最小 `20` |
| `KB_ROOT` | 知识库根目录 |
| `AUTO_PUSH` | 每次入库 commit 后是否自动 `git push`，默认 `1`。设 `0` 关闭 |
| `X_MAX_IMAGES` | 每条 X 推文/长文最多下载的图片数，默认 `24` |
| `VIDEO_COOKIES` | 浏览器导出的 cookies.txt 路径（B站/抖音） |
| `VIDEO_COOKIES_FROM_BROWSER` | 直接从浏览器读 cookie，如 `firefox` |
| `WHISPER_MODEL` | `small`（默认）/ `medium`（更准更慢） |
| `WHISPER_LANG` | 如 `zh`，跳过语言检测 |
| `WHISPER_BEAM` | Whisper beam size，默认 5。调大会增加计算量 |
| `VIDEO_MAX_DURATION` | 长视频上限，默认 7200 秒 |
| `VIDEO_MAX_FRAMES` | 覆盖关键帧数量上限 |
| `VIDEO_SCENE_THRESHOLD` | 场景变化灵敏度，默认 0.30 |
| `VIDEO_FRAME_MAX_WIDTH` | 关键帧母版最大宽度，默认 1080 |
| `VIDEO_FRAME_QUALITY` | 关键帧 JPEG 质量，默认 84 |
| `VIDEO_HTML` | 是否生成自包含 `note.html`，默认 1。设 0 不生成 |
| `VIDEO_HTML_MAX_WIDTH` | HTML 内嵌预览图最大宽度，默认 900 |
| `VIDEO_HTML_QUALITY` | HTML 内嵌预览图质量，默认 68 |
| `INKSTONE_DATA_DIR` | 运行数据目录，留空使用系统默认位置 |
| `LOG_FILE` | 日志路径，默认 `<数据目录>/inbox.log`，设 `off` 关闭文件日志 |
| `INKSTONE_LOG_MAX_BYTES` | 日志轮转大小，默认 `5242880` 字节 |
| `INKSTONE_LOG_BACKUPS` | 默认保留 `3` 份旧日志 |
| `VIDEO_MAX_SCENE_FRAMES` | 场景帧上限，默认 `400` |
| `VIDEO_MAX_CANDIDATES` | 合并候选帧上限，默认 `450` |
| `VIDEO_MAX_ANCHORS` | 段落锚点上限，默认 `30` |

## 维护与开发

```powershell
uv run manage.py check
uv run manage.py install-hooks
```

`check` 检查原文改动、文件头和库内链接。`install-hooks` 将知识库的 `core.hooksPath` 指向模板的 [`.githooks`](../template/.githooks/pre-commit)，提交时拦截对已有原文的修改、删除和改名。已有自定义钩子时先核对路径。

确实要移除误收的原文时，下面的命令会**删除文件并提交删除记录**，旧版本仍在 Git 历史中。

```powershell
$target = Read-Host "原文相对路径或网址"
uv run manage.py drop $target --reason "抓取不完整"
```

用 `uv run --extra video manage.py rebuild-html --all` 可重建并提交旧视频的 `note.html`，不改转录。

新增来源时，在 [sources/](../sources/) 实现 `match(url)` 和 `fetch(url)`，导入模块并加入 [`_SOURCES`](../sources/__init__.py)。
新通道实现 `send_text`、`send_file`，将文字传给 [`channels.handle_text`](../channels.py)。
在程序目录运行离线测试：

```powershell
uv run python -m unittest discover -s tests -v
```
