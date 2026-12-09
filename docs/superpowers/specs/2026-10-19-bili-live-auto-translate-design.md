# BiliLiveAutoTL 设计文档

- 初次日期：2026-10-19
- 最近更新：2026-12-06（按已实现版本回填；与代码、git 或 README 不一致时以代码和 git 为准）
- 状态：已实现并运行；Milestone 0 通过；557 项测试通过；本地分支 `milestone0-api-send`
- 项目目录：`E:\BiliLiveAutoTL`
- 正式直播间：`https://live.bilibili.com/21399689`（room_id = 21399689）
- 开发/测试直播间：`https://live.bilibili.com/24481463`（room_id = 24481463）

---

## 0. 2026-12-06 更新摘要

本文件最初写于 2026-10-19，当时只有“固定 DeepSeek + 固定能量 VAD + 重启生效”的初版设计。此后项目已实现并稳定运行，以下变化已经回填到对应章节：

- **翻译从固定 DeepSeek 改为方案管理器**：`data/翻译方案.json` 保存任意数量 OpenAI 兼容方案（名称、地址、模型、代理、温度、上下文、禁用思考、流式、JSON、无 system 角色），每方案 Key 用 DPAPI 加密存 `data/keys/`；本地 Ollama 为特殊类型；旧四档首次打开自动迁移。代理留空=直连。
- **保存后热更新**：设置窗口点“保存”时写 `data/热更新.json`，运行中的机器人约 1 秒内应用试运行、弹幕、VAD、当前方案温度/上下文等；提示词/术语表也只在保存后生效；其余重启项仍需重启。启动时不应用旧热更新值。
- **运行中显示实际值**：机器人启动写 `data/运行中设置.json`（不含 Key）；热更新应用后同步更新。机器人运行时重开设置窗口，重启项显示机器人实际在用的值，文件里的目标值保留到重启；翻译方案/模型/API 与运行不一致时，整块翻译和提示词/术语表按快照显示。
- **组件化安装**：`install.bat` + 设置窗口“组件”页可安装/更新 ffmpeg、Python 3.12、ASR 运行时（CUDA/CPU）、ASR 模型、Ollama 本体与本地模型；项目内 `data/runtime/` 托管，安装前检查已有环境避免重复下载。
- **下载提速**：Python 用华为镜像、pip 用清华 index、PyTorch 用南大镜像、ASR 模型用 ModelScope；`download_to_file` 支持镜像回退、4 连接 Range 下载、单流断点续传和速度/ETA；Ollama 模型优先从 ModelScope 下载 GGUF 后 `ollama create`，Ollama 本体仍走 GitHub/gh-proxy。
- **窗口位置记忆**：GUI 与 CMD 日志窗口分别保存显示器设备名/矩形/工作区和窗口矩形到 `data/窗口位置.json`；显示器断开、分辨率变化或越界时回退主屏并钳制；GUI 与机器人进程各自自动保存，互不覆盖。
- **VAD 改为自适应优先**：默认自适应底噪（p20 + 灵敏度 dB + 绝对静音门限，带回滞和语音密度检查），保留固定能量阈值模式；音量增益通过 ffmpeg `volume` + `alimiter` 应用。
- **拉流默认最低清晰度**：开播瞬间只有 qn=10000 时，每 60 秒复查并自动降档，不占音频重连次数；HLS 正常 `rc=0` 退出被正确识别为重新取流而不是崩溃。
- **防刷屏**：新增重复译文拦截（连续第 3 次起不发、系统通知、清理上下文），发送前去掉首尾引号；ASR 层过滤 `<|zh|>`/`<|yue|>` 中文标签。
- **日志与观测**：控制台日志改为后台线程非阻塞写入，避免选中文字冻结机器人；启动记录 git 版本，拉流记录 qn/协议/CDN host，ffmpeg stderr 脱敏保留末尾。
- **安全与约束不变**：只用小号；Key 不写明文；不修改/启动/停止 `E:\LiveTranslate`；不与现有方案同时运行；git 只在本地分支，不推送。

> 下文保留最初的设计推理；与实际实现冲突的旧描述已在对应章节就地更新。

---

## 1. 背景与目标

用户是日V观众，希望同房间的中文观众能看懂直播。

现有方案是两条独立的程序：

```
LiveTranslate（桌面软件，抓系统声音）
   → 日语 ASR → DeepSeek 翻译 → 写 transcripts/*_translation.txt
   → BiliDanmakuBridge/sender_server.py
   → 油猴脚本把译文填进直播间弹幕框并发送
```

现有方案的痛点：

- 必须开着 LiveTranslate 桌面软件，而且它要能听到浏览器播放的直播声音；
- 必须有一个直播间页面一直开着，油猴脚本才能在页面里操作弹幕框；
- 每次开播前要人工启动这些程序；
- 页面刷新、浏览器更新、电脑锁屏/休眠、软件崩溃都会中断。

新项目的目标：

> 一个只服务**一个直播间**的独立小机器人。手动启动后，主播开播就自动拉直播流音频、识别日语、翻译成中文、用小号通过 B站 API 发直播弹幕；主播下播后自动退出。全程不需要人操作。
>
> 开发/测试阶段使用 24481463，正式使用 21399689；房间号只从配置读取，代码里不写死。

它是现有方案之外的**第二种方案**，不是替换：

- **不修改** `E:\LiveTranslate` 和 `E:\BiliDanmakuBridge` 的任何文件；
- 不启动、不停止、不写入现有程序的转录目录；
- 现有方案保留，随时可以切回去；
- 两套方案**不要同时运行**，否则同一个直播间会出现两份翻译。

---

## 2. 范围

### 2.1 目标（Goals）

1. 单一主播 / 单一直播间；开发测试用 24481463，正式用 21399689。
2. 双击 `DanmakuBot.bat` 或设置窗口“启动机器人”启动；不装 Windows 服务、不用任务计划程序。
3. 启动后轮询直播间状态：
   - 正在直播 → 立刻接入；
   - 还没开播 → 等待，超过等待上限后退出；
   - 直播结束（离线超过 10 分钟）→ 自动退出。
4. 直接拉取直播流音频，**不开浏览器、不抓系统声音**。
5. 本地 VAD（默认自适应，可选固定能量阈值）+ SenseVoice Small 做日语 ASR；翻译支持任意 OpenAI 兼容方案或本机 Ollama，用哪个方案由设置窗口选择。
6. 小号通过 B站 API 发送直播弹幕。
7. 弹幕格式可配置：默认 `【译文】`、正文最多 38 字（含括号 40 字 = B站 80 字符）、超长按标点断句、发送间隔可调（默认 2~3 秒）、末尾句号删除、15 秒去重、至少 2 字才发；新增重复译文拦截。
8. 发送限速、失败重试、连续失败自动暂停。
9. Windows 弹窗通知关键事件和错误。
10. 试运行模式：只识别、翻译、写记录，不真正发送。
11. 关键日志和译文记录落盘，方便回看和排查。
12. 所有配置、加密凭据、日志、译文都在新项目目录内；API Key 用 Windows DPAPI 加密保存，不写明文，不依赖现有程序的运行状态。
13. 设置窗口保存后，可热更新的项无需重启机器人即可生效；需重启的项在下次启动按保存值生效。机器人运行时重开窗口显示当前实际生效值，文件里的目标值保留。

### 2.2 非目标（Non-goals）

- 多主播、多房间。
- 24 小时常驻、Windows 服务、任务计划程序。
- Web 管理后台、手机 App、远程控制。
- 替换或修改现有 LiveTranslate / BiliDanmakuBridge。
- 与现有方案同时运行。
- 弹幕互动、签到、盲盒、礼物统计、AI 聊天。
- 人工校对翻译、字幕窗口、录制视频。
- 支持非日语直播或自动识别多语言（本期固定日语→中文）。

### 2.3 反目标（Anti-goals，出现即视为失败）

- 往直播间发送测试内容、占位符、重复内容。
- 程序静默失败：没有弹窗、没有日志，用户不知道已经停了。
- 使用用户的大号；必须使用小号。
- 把 API Key / Cookie 写进日志、控制台输出或设计文档。
- 因程序 bug 造成刷屏、被禁言或封号。
- 同一句译文连续刷屏；重复译文拦截必须生效。
- 让直播间的观众看到两份翻译（与现有方案同时运行）。
- 修改 `E:\LiveTranslate` 或 `E:\BiliDanmakuBridge` 下的任何文件。

---

## 3. 约束

### 3.1 环境

- Windows 10 家庭中文版，当前电脑。
- Python 3.12；`install.bat` 创建项目自己的 `.venv` 并安装 `requirements.txt`（约 260MB），不再依赖现有程序的虚拟环境运行主程序。
- ASR 运行时二选一：
  - 新建项目自己的 `data/asr-venv`（有 NVIDIA 显卡装 CUDA 版，没有显卡装 CPU 版）；
  - 或只读复用现有 `E:\LiveTranslate\.venv` 与模型（`use-existing`），不向其中写入任何文件。
- SenseVoice Small 模型可放在项目 `data/models`，也可只读使用现有
  `E:\LiveTranslate\models\modelscope\models\iic--SenseVoiceSmall`。
- NVIDIA GPU 可选；没有 GPU 时自动使用 CPU 版 ASR，速度变慢但仍可运行。
- ffmpeg 由项目管理：`data/runtime/ffmpeg/<version>`（当前实测 9.0.2），也可用 `imageio-ffmpeg` 或 `config.ffmpeg_path` 指定。
- 本地翻译 Ollama 可选：`data/runtime/ollama/<version>` 托管本体，模型放 `data/ollama/models`；不配置时使用云端 OpenAI 兼容方案。
- 小号通过 API 发送已在 Milestone 0 实测通过；曾因模型重复译文被本房间禁言，已加入重复译文拦截。
- `bilibili-api-python` 是非官方库；上游曾因 B站法律行动关停，PyPI 仍可访问（17.4.x）。发送路径已验证，但改版风险仍在。
- 网络可以访问 B站 API、直播流和翻译 API；可能存在抖动，需要超时和重试。代理只在方案里显式填写时使用，留空=直连。

### 3.2 现有方案不可动

- 不修改、不启动、不停止、不写入 `E:\LiveTranslate` 下的任何文件，包括 `user_settings.json`、`.venv`、`models`、`transcripts`、`logs`；只读。
- 不修改 `E:\BiliDanmakuBridge` 下的任何文件。
- 可以**只读**使用（可选，项目也可以完全自包含）：
  - `E:\LiveTranslate\.venv\Scripts\python.exe`（复用 ASR 运行环境）；
  - `E:\LiveTranslate\models\modelscope\models\iic--SenseVoiceSmall`（模型）；
  - 现有提示词/翻译逻辑作为参考（复制到新项目，不 import 现有模块，避免耦合）。
- 两套方案不要同时运行，否则同一房间会出现两份翻译。

### 3.3 使用约束

- 只在一个直播间使用：开发/测试 24481463，正式 21399689；切换只改配置。
- 手动启动；用户会在开播前或开播后自己点开。
- 电脑必须处于开机或睡眠可唤醒状态；程序运行期间会阻止系统自动睡眠。
- 小号必须能正常发弹幕；如果被禁言/限制，程序只报警，不绕过。
- 接受非官方 API 的封号/法律风险；用户已明确同意。
- 发送频率保守：任意两条弹幕之间统一间隔可配置，默认 2~3 秒（实际使用中可调低到 1~2 秒），不区分“同一段译文的分段”和“不同译文”。
- 中文弹幕按 B站规则：80 字符 = 40 汉字。
- 热更新只覆盖可安全切换的项；翻译方案/模型/API/Key/代理、音量增益、预加载、ASR 运行时、组件安装等仍需重启。
- API Key 只在设置窗口填写，按方案 DPAPI 加密保存；不写明文、不进日志。

---

## 4. 用户已经决定的方案

以下不是建议，是已经和用户确认的决定：

| 项目 | 决定 |
|---|---|
| 直播间 | 正式 21399689；开发/测试 24481463 |
| 运行机器 | 当前这台 Windows 电脑 |
| 启动方式 | 双击 `DanmakuBot.bat` 或设置窗口“启动机器人”，不用任务计划程序 |
| 是否常驻 | 不常驻；下播后退出，可选“结束后继续等待” |
| 发送账号 | 小号（必须） |
| 发送方式 | B站 API（`bilibili-api-python`） |
| 音频来源 | 直接拉直播流，不抓系统声音 |
| ASR | SenseVoice Small；项目 ASR venv（CUDA/CPU）或只读复用现有环境 |
| 翻译 | 方案管理器：任意 OpenAI 兼容云方案 / 本地 Ollama；不再固定 DeepSeek |
| 设置生效 | 保存后热更新可热更项（约 1 秒）；重启项下次启动生效 |
| 运行值显示 | 机器人运行时重开窗口显示实际生效值，文件目标值保留 |
| 组件安装 | 项目内托管 ffmpeg / Python 3.12 / ASR / Ollama，安装前检查已有环境 |
| 通知 | Windows 弹窗 |
| 与现有方案关系 | 并行的第二种方案，不修改现有链路，不同时运行 |
| 试运行 | 需要，开发验证阶段只记录不发送 |
| 弹幕格式 | 前后缀/字数/间隔可配，默认 `【】`、40 字、2~3 秒、去重、删末尾句号；有重复译文拦截 |

---

## 5. 总体架构

```
DanmakuBot.bat
  ├─ (默认) pythonw tools\settings_gui.py   设置窗口（独立进程）
  │    ├─ 读写 用户设置.ini / config.json / 翻译方案.json /
  │    │       提示词.txt / {房间号}术语表.txt / 音频配置.json
  │    ├─ 点保存 → 写 data/热更新.json
  │    └─ 机器人运行时读 data/运行中设置.json / audio_status.json
  └─ (--run / 窗口内“启动机器人”) python src\main.py
        ├─ Config                 config.json + 用户设置.ini + 方案文件
        ├─ SingleInstanceLock     msvcrt 文件锁，防止重复启动
        ├─ RunningState           写 data/运行中设置.json（不含 Key）
        ├─ Notifier               Windows 弹窗（winotify，失败时 PowerShell 兜底）
        ├─ Login                  TV 端扫码 / 校验 credential.json
        ├─ RoomMonitor            开播轮询 / 结束后继续等待
        ├─ StreamSource           取流（最低清晰度）→ ffmpeg（音量增益/限幅）→ PCM
        ├─ VadSegmenter           自适应/固定 VAD 切句 → utterance 队列
        ├─ AsrService/AsrClient   SenseVoice 子进程（项目 ASR venv 或现有环境）
        ├─ Translator             方案管理器：OpenAI 兼容 / 本地 Ollama
        ├─ DanmakuSender          B站 API 发送队列（限速/重试/断句/去重/重复拦截）
        ├─ HotReloader            data/热更新.json 每秒轮询并应用
        ├─ OllamaManager          本地翻译时自动启动/停止 Ollama
        ├─ TranscriptLogger       原文/译文/时间写文件
        ├─ Watchdog               组件心跳、断流重连、卡死重启
        └─ SleepGuard             SetThreadExecutionState 防止系统睡眠
```

### 5.1 为什么 ASR 用子进程

主程序如果直接 import `funasr`/`torch`，就必须把这两个大依赖装进主程序的虚拟环境。为了同时满足“主程序轻量”“可完全自包含”和“不重复下载 2GB”：

- **ASR 子进程**优先使用项目自己的 `data/asr-venv`（设置窗口“组件”页按 CUDA/CPU 安装），也可以只读复用 `E:\LiveTranslate\.venv`（不安装任何包）。
- 子进程加载 SenseVoice Small，监听 `127.0.0.1` 的一个随机端口。
- 主程序把 16kHz 单声道 PCM 发过去，子进程返回 JSON 文本。
- 主程序自己的虚拟环境只装轻量依赖：`bilibili-api-python`、`openai`、`numpy`、`imageio-ffmpeg`、`winotify`、`qrcode`、`pillow` 等。

模型可以下载到项目 `data/models`，也可以只读使用现有 LiveTranslate 模型目录；程序逻辑不变。

### 5.2 线程/异步模型

- 设置窗口是独立进程（`pythonw`），不阻塞机器人；保存时写文件 + 热更新文件。
- 主线程：`asyncio` 事件循环，负责房间监控、翻译 HTTP、发送队列、通知。
- ffmpeg：`asyncio.create_subprocess_exec`，异步读取 stdout。
- VAD：轻量计算，直接在事件循环里按块处理；如果耗时明显，放到 `asyncio.to_thread`。
- ASR：独立子进程；主程序通过 TCP 异步请求，单个并发（保持顺序）。
- 翻译：单个并发（保持顺序），异步 HTTP，超时按方案配置（默认 15 秒）。
- 发送：异步队列，单个 worker，任意两条之间按配置间隔。
- 热更新：`HotReloader` 每秒读一次 `data/热更新.json`，校验后直接改运行中对象，并更新运行快照。
- 日志：控制台写线程与事件循环分离，避免 Windows 控制台选中文字时阻塞。

### 5.3 数据流与背压

```
ffmpeg stdout (PCM)
  → 100ms 音频块
  → VAD
  → utterance 队列（maxsize=8）
  → ASR 子进程
  → 翻译队列（maxsize=8）
  → 重复译文拦截 / 断句 / 去重
  → 发送队列（maxsize=50）
  → B站 API
```

- utterance 队列满：丢弃最旧的一条，写日志；不把积压一次性送进 ASR。
- 翻译队列满：丢弃最旧的一条。
- 发送队列满：丢弃最旧的一条。
- 任何一条 utterance 从产生到翻译完成超过 `max_pipeline_age_seconds`（默认 30 秒）就丢弃，避免下播后补发一大段。
- 所有丢弃都写日志；不弹窗（避免噪音），但每秒最多一条汇总日志。
- 热更新不改变数据流，只修改运行中对象参数；运行快照只读不参与音频链路。

---

## 6. 模块与流程

### 6.1 启动与生命周期

`DanmakuBot.bat`：

```
@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe src\main.py
if errorlevel 1 pause
```

`main.py` 顺序：

1. 设置控制台 UTF-8。
2. 读取 `config.json`（高级默认值）+ `用户设置.ini`（日常覆盖；不存在则从 example 复制）+ `data/翻译方案.json`（方案与 Key 引用），完成校验。
3. 创建 `HotReloader` 并 `prime()`：只记录当前 `data/热更新.json` 的 seq，**不应用旧值**，避免覆盖手改配置。
4. 初始化日志（文件 + 非阻塞控制台）。
5. 获取单实例锁；失败则提示“已经在运行”并退出。
6. 写 `data/运行中设置.json`：本次启动实际生效的设置（不含 Key）。
7. 检查 `credential.json`：
   - 不存在/无效 → 进入扫码登录流程（终端/PNG 二维码）。
   - 有效 → 继续。
8. 创建 RoomMonitor、AsrService、Translator、DanmakuSender；按 `preload_asr` 决定是否提前启动 ASR；本地方案时启动 Ollama。
9. 启动 `HotReloader` 轮询；进入主循环：
   - 查询房间状态；
   - 未开播 → 等待，最长 `max_wait_for_live_seconds`；
   - 开播 → 启动 ASR（未预加载时）/看门狗/发送队列/ffmpeg/VAD/翻译/发送；
   - 一场结束：`keep_waiting=false` 退出；`true` 则停服务后继续等待；
   - 离线超过 `offline_exit_seconds` → 退出。
10. 退出时：停止 ffmpeg、关闭 ASR 子进程、停止 Ollama（若由本程序启动）、停止热更新任务、flush 日志、释放锁。

退出码：

| 码 | 含义 |
|---|---|
| 0 | 正常结束（下播 / 等待超时） |
| 2 | 配置错误 |
| 3 | 登录失效且用户没有重新扫码 |
| 4 | 另一个实例在运行 |
| 5 | 关键组件无法启动（ASR/ffmpeg） |
| 6 | 发送持续被限制，已停止 |
| 7 | 翻译配置/认证错误，已停止 |

### 6.2 登录与凭据

- 使用 `bilibili-api-python` 的 `login_v2.QrCodeLogin(platform=QrCodeLoginChannel.TV)`。
- **2026-10-19 实测**：网页端二维码（Web）在当前库 17.4.2 返回的 Credential 缺少 SESSDATA，`get_self_info` 会报 `CredentialNoSessdataException`；TV 端二维码用手机 B站 App 扫码可以正常拿到完整凭据。登录固定用 TV 端。
- 终端打印二维码（`qrcode-terminal` 或等价的块字符输出），同时保存 `data/login_qr.png` 并用系统默认看图程序打开。
- 登录成功后保存 `data/credential.json`，字段以库的 `Credential` 为准（至少 `sessdata`、`bili_jct`、`buvid3`、`dedeuserid`）。
- 每次启动校验凭据：
  - `credential.check_valid()` 或拉取自己的用户信息；
  - 失败 → Windows 弹窗“小号登录已失效，请重新运行 login.bat”，退出码 3。
- **账号身份校验（防止扫错号）**：
  - 如果配置了 `expected_uid` 或 `expected_uname`，登录后拉取自己的用户信息；不匹配 → 弹窗“当前登录的不是指定小号”并退出，退出码 3。
  - 如果未配置，首次登录成功后显示“当前登录：昵称（UID）”，要求用户在控制台输入 `yes` 确认，然后把 UID/昵称写入 config；以后按写入的值校验。
  - 这条不能省：扫错成大号会直接违反本项目最重要的安全约束。
- **任何情况下都不打印 Cookie 内容**；日志中只打印“凭据有效/无效”和“昵称/UID”。
- `login.bat`：只做扫码登录并保存凭据，不启动机器人主流程。
- `change_account.bat`：删除旧凭据，扫码后允许绑定新的小号（`--change-account`），用于主动更换发送账号。

### 6.3 开播检测

- 每 `poll_interval_seconds`（默认 30 秒，可热更新）调用一次直播间信息接口。
- 判断 `live_status == 1` 为直播中；`0` 为未开播；`2` 为轮播（按未开播处理）。
- 状态转换：
  - `offline → live`：写日志、弹窗“开播”、启动管线。
  - `live → offline`：开始计时；超过 `offline_exit_seconds`（默认 600 秒）退出。
  - `offline` 期间短暂回到 `live`：取消退出计时，继续。
- `keep_waiting`（结束后继续等待）：
  - 一场正常结束后停止 ASR/看门狗/发送队列/译文文件，保留进程等待下一场；
  - 等待时长沿用 `max_wait_for_live_seconds`（可热更新）；
  - 音频连续 8 次重连失败但 B 站状态仍显示开播时，先按“本场结束”处理，等直播间真正下线再等下一场。
- 接口连续失败：弹窗“无法获取直播间状态”，继续重试；超过 30 分钟仍失败则退出。
- 不需要连接 `LiveDanmaku`（不监听观众弹幕），只需要房间信息 + 发送 API，减少资源占用。

### 6.4 取流与音频

- 通过 `LiveRoom` 获取播放地址。B 站直播没有纯音频流，当前房间只提供 HLS/fMP4 的 FLV 视频+音频；ffmpeg 用 `-vn` 丢弃视频，音频码率不变。
- **默认请求最低清晰度**（`qn=250` 等）；开播瞬间如果只返回 `qn=10000`，每 `stream_quality_recheck_seconds`（默认 60 秒）复查一次，发现更低清晰度就在音频流内部重启 ffmpeg 切过去，**不占音频重连次数**。
- 开播瞬间元数据未就绪（qn=10000、宽高缺失）时最多重试 30 次 × 2 秒，等 B 站生成低清晰度后再开流。
- 播放地址会过期：每次断流重连都重新获取，不缓存过久。
- ffmpeg 命令（默认低延迟；有增益时额外加 `volume` + `alimiter`）：

```
<ffmpeg> -hide_banner -loglevel warning -nostdin
  -fflags nobuffer -flags low_delay
  -probesize 32 -analyzeduration 0
  -i <stream_url>
  -vn -ac 1 -ar 16000
  [-af "volume=<gain>dB,alimiter=limit=0.95:latency=1:level=0"]
  -f s16le -acodec pcm_s16le pipe:1
```

- `alimiter` 的 `level=0` 必须保留，否则限幅器会自动把音量拉回 0 dBFS。
- `audio.gain_db` 默认 0；原始流偏小时可试 10（约 3 倍），自带限幅防削波。它不改变人声/BGM 的相对差距。
- ffmpeg 优先使用项目管理版本（`data/runtime/ffmpeg/<version>`，当前实测 9.0.2），其次 `imageio-ffmpeg`，也可用 `config.ffmpeg_path` 覆盖。启动日志记录 ffmpeg 路径/版本。
- 读取块大小：100ms（3200 字节 s16le）。
- ffmpeg 退出：
  - HLS 读到播放列表结尾会正常 `rc=0` 退出，这是直播流常态；按断流重新取流处理，不当作崩溃。
  - 直播还在 → 1/2/4/…/128 秒退避重连，最多 `max_audio_reconnect_attempts`（默认 8）次；仍失败则确认直播间状态，已下播正常停止，否则报错退出。
  - 直播已结束 → 正常停止。
- 可选：`audio.low_latency=false` 时去掉低延迟参数，用于排查花屏/断流。

### 6.5 VAD

参考现有 `E:\LiveTranslate\vad_processor.py` 的能量检测实现，复制到新项目并增强；**不修改原文件**。

默认参数（可在 config 覆盖）：

| 参数 | 默认 | 说明 |
|---|---|---|
| `mode` | `adaptive` | `adaptive` 自适应底噪；`fixed` 固定能量阈值（旧行为） |
| `frame_ms` | 30 | 分析帧长 |
| `energy_threshold` | 0.05 | 固定模式的分帧能量阈值；INI 用 `能量阈值百分比`（整数，5 = 5%） |
| `noise_margin_db` | 5.0 | 自适应：当前帧高于底噪多少 dB 才认为有人声 |
| `absolute_floor_dbfs` | -55.0 | 自适应：低于这个电平一律不算人声 |
| `noise_window_seconds` | 10.0 | 自适应：估计底噪的滑动窗口 |
| `density_min` | 0.25 | 语音密度检查，避免单帧噪声触发 |
| `min_speech_seconds` | 1.5 | 短于这个不算一句话 |
| `max_speech_seconds` | 9.0 | 连续说话超过这个强制切段（INI `最长一句`） |
| `silence_seconds` | 0.8 | 连续静音这么久认为说完（INI `句末停顿`） |
| `pre_roll_ms` | 200 | 句首回捞，避免吞字 |

- 自适应模式：用最近窗口的底噪 p20 作为基准，触发线 = 底噪 + `noise_margin_db`，低于 `absolute_floor_dbfs` 一律不算；带 3 dB 回滞和语音密度检查。换直播间通常不用重调。
- 固定模式保留 `能量阈值百分比`，适合已知环境；`能量阈值百分比` 只存整数，填 5 或 5% 都表示 5%。
- 不提供 Silero 切换，避免游戏 BGM 把置信度顶高；BGM/音效仍可能触发，只能靠调高灵敏度/门限减少。
- 输出：float32、16kHz、单声道 numpy 数组；静音段不送 ASR。
- 设置窗口“识别”页可测量当前直播间音量：机器人未运行时录制 60 秒（可调 10~300），机器人运行时直接读最近 60 秒实时统计；结果自动填入建议的增益/模式/灵敏度/门限。
- VAD 模式/灵敏度/门限/最长一句/句末停顿支持保存后热更新（`Vad.apply_hot`）。

### 6.6 ASR 子进程

`asr_worker.py`（放在新项目 `src/` 下，用配置的 ASR 虚拟环境运行；项目自带的 `data/asr-venv` 或只读复用现有 `E:\LiveTranslate\.venv` 均可）：

- 启动参数：`--model <path> --device cuda:0 --port <port>`。
- 安装方式：设置窗口“组件”页可检测 NVIDIA 显卡，按 CUDA/CPU 安装 FunASR/PyTorch 到 `data/asr-venv`，通过 ModelScope 下载 SenseVoiceSmall（约 897MB）到 `data/models`，并写回 `config.json` 的 `asr.python_path`/`asr.model_path`；也支持 `use-existing` 只读复用现有环境。
- 加载（2026-10-20 冒烟实测）：
  - `model_path` 可能是 ModelScope 的模型根目录（`iic--SenseVoiceSmall/`），真正快照在 `snapshots/*` 下，加载前自动解析到快照目录；
  - `AutoModel(model=snapshot, device=device, disable_update=True, trust_remote_code=True, hub="ms")`；
  - **不要用 `fp16=True`**：FunASR 的 fbank 输出是 float32，和半精度权重不匹配，会报 `mat1 and mat2 must have the same dtype`；用 fp32，SenseVoice Small 在 GPU 上仍然够快。
- 模型路径默认可指向项目 `data/models`，也可只读使用
  `E:\LiveTranslate\models\modelscope\models\iic--SenseVoiceSmall`。
- 语言固定 `ja`，`use_itn=True`。
- 去掉 SenseVoice 输出中的 `<|ja|><|NEUTRAL|><|Speech|><|woitn|>` 之类标签；只保留纯文本。
- **语言标签过滤**：SenseVoice 即使指定 `language="ja"`，原始结果也可能带 `<|zh|>`/`<|yue|>`/`<|ja|>` 标签；解析到 `zh`/`yue` 时返回空文本，不送翻译，避免中文原文被再翻译。正常日语里的“中文版”等词不受影响。
- 空文本、纯标点、纯数字短句返回空。
- 协议（localhost TCP，仅本机）：
  - 请求：4 字节大端长度 + PCM int16 数据；
  - 响应：一行 UTF-8 JSON：`{"ok": true, "text": "...", "language": "ja", "elapsed_ms": 123}`；
  - 错误：`{"ok": false, "error": "..."}`。
- 单并发：主程序一次只发一句，收到响应再发下一句，保证顺序。
- 子进程心跳：主程序每 10 秒发一个 0 长度包；3 次无响应判定卡死，杀掉重启。
- 如果 CUDA 初始化失败：自动退回 `cpu`，写日志并弹窗提示“ASR 使用 CPU，速度会慢一些”。

### 6.7 翻译

- **方案管理器**（`data/翻译方案.json`，version 2）：保存任意数量的 OpenAI 兼容方案，设置窗口下拉切换；“另存为新方案 / 删除方案”至少保留一个。
  - 每个方案独立保存：名称、类型（`openai` / `ollama`）、模型、API 地址、代理、温度、上下文轮数、禁用思考方式、流式、结构化 JSON、无 system 角色。
  - API Key 按方案用 Windows DPAPI 加密保存到 `data/keys/<方案id>.bin`，不写进 JSON、INI、`config.json` 或日志。
  - 代理留空 = 直连；填了才走代理；不强制代理或直连。
  - 旧四档（DeepSeek/Gemini/自定义/本地）首次打开设置窗口时自动迁移；`config.json` 的旧字段只在没有方案文件时兼容使用。
- **云端方案**：任何 OpenAI 兼容接口（DeepSeek、Gemini、SiliconFlow、自建等）。
  - 默认 DeepSeek：`https://api.deepseek.com`、`deepseek-flash`、`temperature=0.3`、`context_turns=3`、`timeout=15s`。
  - 禁用思考方式：`auto` / `off` / `deepseek` / `qwen` / `vllm` / `openai`；`auto` 按 API 地址优先、模型名兜底解析。DeepSeek 需 `extra_body={"thinking":{"type":"disabled"}}`，否则可能把 token 花在思考上、正文为空。
  - 流式：累计完整文本后再发送，不把半句送去弹幕。
  - 结构化 JSON：请求 JSON 模式并解析 `{"t":"译文"}`。
  - 无 system 角色：把系统提示词并入 user 消息，兼容不支持 system 的接口。
- **本地方案**：Ollama 的 OpenAI 兼容接口，固定 `http://127.0.0.1:11434/v1`，无 Key/代理；机器人启动时自动拉起 Ollama，退出时停止（外部已在运行的实例复用、不主动停止）。
  - 默认 Hunyuan-MT-7B Q5；质量低于云端，仅作备用。
  - 模型与显存推荐见 `models.json` 和设置窗口“组件”页。
- 系统提示词：以现有 LiveTranslate 的日语→中文提示词为基础，明确只输出译文、不解释、不加引号、人名/专有名词必须中文汉字音译、中文原文返回空。
  - 支持 `提示词.txt` 多行编辑，也支持 `提示词 = 文字` 直接覆盖；`@文件名` 表示读取文件。
  - 根目录存在 `{room_id}术语表.txt` 时自动追加“日文 => 中文”对照；日文可写罗马音。
- 上下文：最近 `context_turns` 轮原文/译文对作为 user/assistant 消息；每个方案独立保存。
- 后处理：
  - `strip()`；删除末尾的 `。` / `．`（不含半角 `.`）；去掉译文首尾引号（`“”`、`「」`、`『』`、半角引号等），句中引号保留。
  - 结果为空 → 丢弃并记录；与原文完全相同（人名/语气词）→ 仍发送。
- 失败分类：
  - 401/403、API Key 无效、模型不存在、额度耗尽等配置/认证错误 → **立即停止**，弹窗“翻译配置/认证错误”，退出码 7。
  - 429（限流）→ 退避后重试；连续多次 → 暂停。
  - 超时/网络错误/5xx → 重试 1 次；仍失败 → 丢弃该句；连续 5 次失败 → 弹窗并暂停 60 秒。
  - 本场累计 3 次暂停 → 弹窗并退出码 7。
- 不在日志里打印 API Key；请求头不记录。

### 6.8 弹幕发送

- 使用 `bilibili-api-python` 的 `live.LiveRoom(room_display_id=config["room_id"], credential=cred)` 和 `send_danmaku`（开发/测试 24481463，正式 21399689）。
- 发送前在本地完成：
  1. 空文本/少于 `min_length`（默认 2）→ 不发；
  2. 去掉译文首尾引号；加 `【】`（前后缀可配置）；
  3. 超过 `max_length=40` 按现有规则断句（优先 `。！？；…`，其次 `，、`，最后硬切）；
  4. 每段单独入队；发送间隔由队列统一控制（见下），不再区分“同一句的分段”和“不同译文”；
  5. 同一原文/译文在 `dedupe_seconds=15` 内只发一次；
  6. **重复译文拦截**：同一句译文连续第 `repeat_guard_max_consecutive+1` 次（默认第 3 次）起不发送，写 WARNING 日志、弹 `repeat_translation` 系统通知，并从上下文移除该译文的旧条目；连续拦截 `repeat_guard_reset_after`（默认 3）次后清空上下文。只对达到 `repeat_guard_min_length`（默认 6 字）的译文生效，避免误伤“嗯/啊”。
  6.1 **异常复读与超长译文拦截**：模型陷入复读时（同字连续 ≥40，或同一短模式占全文 ≥80% 且总长 ≥60 字），整条译文丢弃、不写上下文。单条译文被切成 **4 段及以上**时整条丢弃；依据 2026-12-06 对 3.6 万条历史转录的统计，正常译文最多 3 段（仅 8 条），4 段以上全部是模型复读或翻译说明。**只要触发一次异常拦截，就清空翻译上下文并重置整句重复计数**，避免旧内容继续诱发复读。发送器另对相同分段做连续去重，超过 `repeat_guard_max_consecutive` 次的分段不再入队。
  7. 从产生到发送超过 `max_pipeline_age_seconds=30` → 丢弃。
- 发送队列：
  - 单 worker；
  - 任意两条弹幕之间统一间隔，默认 `send_interval_min_seconds` ~ `send_interval_max_seconds` = 2.0~3.0 秒，可在设置窗口调低；不区分分段和新译文；
  - 每次发送前在区间内随机取值；
  - 分段的后一段优先于后续新译文，保证同一句的两段按顺序发出；
  - 每次发送失败重试 `retry_count=2`，退避 1s/2s；
  - 认证类错误（未登录/CSRF/封禁）→ 立即停止，弹窗，退出码 3；
  - 非认证类连续失败 5 条 → 暂停整个音频管线（停止 ffmpeg/ASR/翻译，避免继续积压），弹窗“发送连续失败，暂停 5 分钟”；5 分钟后从直播当前时刻重新接入；
  - 本场累计 3 次这样的暂停 → 弹窗“发送持续被限制，已停止”，退出码 6，等待人工处理；
  - 暂停和重新接入期间不补发旧内容，只处理之后的新语音。
- B站返回码要记录到日志（不含 Cookie）。
- 试运行 `dry_run=true`：
  - 照常走 VAD/ASR/翻译/断句/限速；
  - 发送步骤只写日志 `[dry-run] 将发送: ...`；
  - 不调用 B站 API；
  - 启动时弹窗“试运行模式，不会真的发弹幕”。
- 不在弹幕里加时间戳、机器人标识或广告。

### 6.9 译文与日志

目录：`E:\BiliLiveAutoTL\data\`

```
data/
├─ credential.json          小号凭据（敏感）
├─ config.json              实际配置（API Key 已清空；敏感项走 DPAPI/方案 Key）
├─ 翻译方案.json            方案列表与当前方案（不含 Key）
├─ keys/<方案id>.bin        每方案 API Key（Windows DPAPI 加密）
├─ 热更新.json              设置窗口保存后写给机器人的热更新
├─ 运行中设置.json          机器人本次启动实际生效的值（不含 Key）
├─ audio_status.json        最近 60 秒音频电平统计与当前增益/VAD
├─ 音频配置.json            按房间保存的音量增益/VAD 参数
├─ 直播间历史.json         用过的直播间
├─ logs/
│  └─ autotl_YYYYMMDD.log
├─ transcripts/
│  └─ live_YYYYMMDD_HHMMSS.txt
├─ login_qr.png             登录二维码（登录后删除）
└─ bot.lock                 单实例锁
```

译文记录格式（与现有习惯接近，便于对照）：

```
[21:35:33] 原文：车が壊れた、最悪。
          译文：车坏了，糟透了。
          发送：【车坏了，糟透了】
```

- 日志级别：INFO 正常、DEBUG 调试；默认 INFO。
- 日志轮转：单文件 5MB，保留 5 个。
- 控制台日志由后台线程 + 有界队列写入，避免 Windows 控制台选中文字时冻结事件循环；文件日志不受影响。
- 启动记录 git 版本；拉流记录 qn/分辨率/协议/CDN host；ffmpeg 退出记录脱敏后的最后 30 行 stderr。
- 热更新日志逐项列出参数和新值，例如 `热更新已应用：试运行=关、发送间隔最小=1.5、VAD 模式='adaptive'`；翻译方案/模型/API 不匹配时记录“跳过翻译参数”。
- 译文记录按场次一个文件，退出时关闭；默认保留 30 天。
- 不写 `E:\LiveTranslate\transcripts`。
- 日志中不出现 Cookie、API Key、完整请求头；URL 查询参数脱敏。

### 6.10 通知（Windows 弹窗）

优先使用 `winotify`；如果导入失败，退回 PowerShell 的 Toast 脚本。

通知事件：

| 事件 | 时机 | 内容示例 |
|---|---|---|
| 启动 | 程序就绪 | “机器人已启动，等待开播” |
| 开播 | offline→live | “主播开播了，开始翻译” |
| 下播 | live→offline 且准备退出 | “主播下播，机器人退出” |
| 登录失效 | 启动校验失败 / 发送认证错误 | “小号登录失效，请运行 login.bat”（事件 `auth_error`） |
| 发送失败 | 连续 5 条失败 | “弹幕连续发送失败，已暂停 5 分钟”（事件 `send_failure`） |
| 发送停止 | 一场累计 3 次冷却 | “发送持续被限制，已停止”（事件 `send_stopped`） |
| 重复译文 | 连续重复达到阈值 | “检测到重复译文，已停止发送该句”（事件 `repeat_translation`） |
| 下播确认 | 音频重连耗尽且确认下播 | “已确认下播，机器人停止翻译”（事件 `live_end`） |
| 管线异常 | ffmpeg/ASR 重启失败 | “音频或识别组件异常，已停止” |
| 试运行 | 启动时 | “试运行模式，不会真的发弹幕” |

- 同类通知 5 分钟内只弹一次，避免刷屏。
- 所有通知同时写日志。
- 不做声音提醒（默认静音）。

### 6.11 看门狗与重连

| 组件 | 监控 | 处理 |
|---|---|---|
| 房间监控 | 连续 API 失败 | 退避重试；30 分钟仍失败 → 弹窗 + 退出 |
| ffmpeg | 进程退出（含 HLS 正常 `rc=0`）/ 5 秒无音频 | 重新取流地址并重连，最多 8 次；`qn=10000` 时每 60 秒复查更低清晰度并原地切换 |
| ASR | 心跳 3 次无响应 | 杀掉子进程，重新启动并加载模型 |
| 翻译 | 连续 5 次失败 / 认证错误 | 失败：暂停 60 秒，累计 3 次 → 弹窗 + 退出 7；认证/配置错误：立即弹窗 + 退出 7 |
| 发送 | 连续 5 条失败 / 认证错误 | 失败：暂停管线 5 分钟，累计 3 次 → 弹窗 + 退出 6；认证错误：立即弹窗 + 退出 3 |
| 主循环 | 组件异常 | 记录、弹窗、按上面的策略重试或退出 |

### 6.12 单实例与防睡眠

- 单实例：`msvcrt.locking` 锁定 `data/bot.lock` 的第一个字节，进程存活期间保持文件打开；进程退出/崩溃时 Windows 自动释放。
- 防睡眠：运行期间调用
  `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)`；
  退出时恢复 `ES_CONTINUOUS`。
- 不阻止屏幕关闭；只保证系统不进入睡眠。
- 程序不会把自己注册为开机启动；用户手动启动。

### 6.13 热更新与运行快照（2026-12-05 新增）

#### 热更新（`data/热更新.json`）

- 设置窗口点“保存”时，先写真实文件，再原子写 `data/热更新.json`（version、seq、scheme_id、room_id、values）。
- 机器人 `HotReloader` 每秒轮询；seq 变化才应用，直接修改运行中的 sender / pipeline / VAD / translator / room monitor。
- 启动时 `prime()` 只记录已有 seq 和基线，**不应用旧热更新值**，防止旧配置覆盖手动修改。
- 可热更新：试运行、结束后继续等待、最长等待、轮询间隔、发送间隔/前后缀/字数/删句号/重复拦截、VAD 模式/灵敏度/门限/最长一句/句末停顿、当前方案温度/上下文/禁用思考/流式/JSON/无 system 角色。
- 翻译热更新只在 `scheme_id`、`model`、`api_base` 与运行中的翻译器一致时应用，避免切方案时套到旧翻译器。
- 提示词、术语表只在点保存后生效；术语表还要求保存的 room_id 与运行房间一致。
- 仍需重启：直播间号、发送账号、提前预加载、ASR 运行时/模型、音量增益、组件安装、翻译方案/类型/模型/API/地址/Key/代理切换。
- 机器人运行时设置窗口左下角提示：只改可热更新项 → “点保存后生效（无需重启机器人）”；改了需重启项 → “需关闭机器人重启生效”；机器人未运行时不显示。
- 日志逐项列出实际应用的值。

#### 运行快照（`data/运行中设置.json`）

- 机器人获取单实例锁后写完整快照：房间、试运行、预加载、等待参数、增益、弹幕、VAD、翻译方案/类型/模型/API/代理、提示词原文、术语表原文；**不含任何 Key/Cookie/凭据**。
- 热更新应用后，`update_running_state` 把真正应用成功的值深合并进快照；被跳过的翻译不写入。
- 设置窗口重开时，若机器人正在运行且快照房间与文件房间一致：
  - 重启项（预加载、增益、翻译方案/类型/模型/API/代理）显示机器人实际在用的值；
  - 翻译方案/模型/API 与运行不一致时，整块翻译和提示词/术语表按快照显示（因为热更新被跳过）；
  - 热更新项直接显示文件保存值（保存后约 1 秒生效）；
  - 文件里等待重启的目标值保留：保存时未改动对应字段就写回目标值，改过才以窗口为准；
  - 换房间或换翻译方案时退出运行视图，恢复文件里的目标值；
  - 旧版本机器人没有快照时，只回退读 `audio_status.json` 的 15 秒内实时增益。
- 重启机器人后，启动快照按新目标值写入，窗口加载的就是重启后的当前值。
- 例外：运行中的房间与文件目标房间不同时，窗口显示目标房间的保存值，不套用另一房间的运行值；API Key 不能从快照显示，方案 Key 字段仍显示该方案保存的 Key（掩码）。

### 6.14 窗口位置记忆（2026-12-09 新增）

- `data/窗口位置.json` 保存 `gui` / `console` 两个独立键：显示器设备名、显示器矩形、工作区、主屏标记、窗口 x/y/宽/高。
- 恢复时要求设备名存在且显示器矩形/工作区一致；否则回退当前主屏，宽高钳制到工作区并居中。
- GUI：启动读取 `gui` 键；`<Configure>` 正常状态防抖 500ms 保存，`on_close` 立即保存；最大化/最小化不覆盖最后普通矩形。
- CMD：`DanmakuBot.bat --run` 设置 `DANMAKUBOT_WINDOW=1`；机器人进程 `GetConsoleWindow` 恢复 `console` 键，后台线程每秒轮询保存。
- 从设置窗口启动 CMD 时，如果有已保存的 `console` 位置，Popen 使用 `STARTUPINFO` + `SW_HIDE` 先把控制台隐藏；`src/main.py` 在导入重模块之前调用 `start_console_tracker`，恢复并 `ShowWindow` 后再继续启动，避免控制台先出现在旧位置再跳过去。
- 两个进程写同一 JSON，使用 `msvcrt.locking` + `.tmp`/`os.replace` 做读改写。
- GUI 与机器人进程都调用 `SetProcessDpiAwareness(1)`，保证多显示器缩放不同时看到同一套坐标；否则 GUI 存的是感知坐标、CMD 存的是虚拟化坐标，恢复时会被判为“显示器变化”而回退主屏。

---

## 7. 配置

### 7.1 `config.example.json`

完整字段以项目根目录的 `config.example.json` 为准；日常修改请看 §7.2 的 `用户设置.ini`。与 2026-10-19 初版相比，新增/变化的关键字段：

| 字段 | 作用 |
|---|---|
| `keep_waiting` | 一场结束后继续等待下一场 |
| `preload_asr` | 等待开播时是否提前加载 ASR |
| `max_audio_reconnect_attempts` | 音频重连上限，默认 8 |
| `stream_quality_recheck_seconds` | `qn=10000` 时复查更低清晰度的间隔（秒），默认 60，0 关闭 |
| `components.*` | 组件检查开关、清单地址、ffmpeg 自动检查/跳过版本 |
| `ffmpeg_path` | 指定 ffmpeg；空则用托管版本或 imageio-ffmpeg |
| `audio.gain_db` | 音量增益 dB，配合 `alimiter` 限幅 |
| `vad.mode` | `adaptive` 自适应 / `fixed` 固定 |
| `vad.noise_margin_db` / `absolute_floor_dbfs` | 自适应灵敏度 / 绝对静音门限 |
| `vad.noise_window_seconds` / `density_min` | 底噪滑动窗口 / 语音密度检查 |
| `translation.ollama_exe` / `ollama_models_dir` / `ollama_start_timeout_seconds` / `ollama_keep_alive` | 本地 Ollama 自动启停与模型目录 |
| `translation.thinking_style` / `streaming` / `json_response` / `no_system_role` | 方案级模型行为默认值 |
| `danmaku.repeat_guard_enabled` / `repeat_guard_min_length` / `repeat_guard_max_consecutive` / `repeat_guard_reset_after` | 重复译文拦截 |
| `logging.transcript_retention_days` | 译文记录保留天数，默认 30 |

新增段的示例（完整文件以 `config.example.json` 为准）：

```json
{
  "preload_asr": false,
  "max_audio_reconnect_attempts": 8,
  "stream_quality_recheck_seconds": 60,
  "components": {
    "check_on_startup": true,
    "manifest_url": "",
    "ffmpeg": {"auto_check": true, "skipped_version": ""}
  },
  "audio": {"gain_db": 0.0},
  "vad": {
    "mode": "adaptive",
    "noise_margin_db": 5.0,
    "absolute_floor_dbfs": -55.0,
    "noise_window_seconds": 10.0,
    "density_min": 0.25
  },
  "danmaku": {
    "repeat_guard_enabled": true,
    "repeat_guard_min_length": 6,
    "repeat_guard_max_consecutive": 2,
    "repeat_guard_reset_after": 3
  }
}
```

- 翻译方案的模型/API/代理/温度/上下文等不再写死在这里的主字段里，而是保存在 `data/翻译方案.json`；`config.json` 的旧字段只在没有方案文件时兼容。
- API Key 不写进 `config.json`；设置窗口按方案 DPAPI 加密保存到 `data/keys/`。

### 7.2 用户设置.ini（日常只改这个）

完整字段以 `用户设置.example.ini` 为准；首次启动不存在时自动复制。当前主要项：

```ini
[弹幕]
# 两条弹幕之间隔多久（秒），会在这个范围里随机
发送间隔最小 = 2.0
发送间隔最大 = 3.0

# 弹幕前后加的符号
前缀 = 【
后缀 = 】

# 每条弹幕最多多少个汉字（含前后缀）；B站上限是 40
最大字数 = 40
最小字数 = 2
删除末尾句号 = 是

[运行]
# 试运行：是 = 只识别/翻译/写日志，不真的发弹幕
试运行 = 是
提前预加载模型 = 否
结束后继续等待 = 否
直播间号 = 21399689

[音频]
# 原始流偏小时可试 10（约 3 倍），自带限幅
音量增益 = 0

[识别]
阈值模式 = 自适应
自适应灵敏度 = 5
绝对静音门限 = -55
最长一句 = 9
句末停顿 = 0.8
能量阈值百分比 = 5

[翻译]
翻译方案 = DeepSeek
提示词 = @提示词.txt
上下文轮数 = 3
本地上下文轮数 = 3
温度 = 0.3
```

> 翻译方案名称、地址、模型、代理、温度、上下文、禁用思考、流式、JSON、无 system 角色保存在 `data/翻译方案.json`；Key 在 `data/keys/`。日常请用设置窗口选择/新增/删除方案。

对应关系（程序内部字段）：

| 用户设置.ini | config.json / 方案文件 |
|---|---|
| 发送间隔最小 / 最大 | `danmaku.send_interval_min_seconds` / `...max...` |
| 前缀 / 后缀 | `danmaku.prefix` / `danmaku.suffix` |
| 最大字数 / 最小字数 | `danmaku.max_length` / `danmaku.min_length` |
| 删除末尾句号 | `danmaku.strip_period` |
| 试运行 | `dry_run` |
| 提前预加载模型 | `preload_asr` |
| 结束后继续等待 | `keep_waiting` |
| 直播间号 | `room_id` |
| 音量增益 | `audio.gain_db` |
| 阈值模式 | `vad.mode` |
| 自适应灵敏度 | `vad.noise_margin_db` |
| 绝对静音门限 | `vad.absolute_floor_dbfs` |
| 最长一句 | `vad.max_speech_seconds` |
| 句末停顿 | `vad.silence_seconds` |
| 能量阈值百分比 | `vad.energy_threshold`（INI 填整数 5，内部 0.05） |
| 翻译方案 | `data/翻译方案.json` 的当前方案名称 |
| 提示词 | `translation.system_prompt`（`@文件` 表示读取文件） |
| 上下文轮数 / 温度 | 当前方案的 `context_turns` / `temperature` |

规则：

- 文件不存在 → 首次启动从 `用户设置.example.ini` 复制；复制失败则全部使用 `config.json` 的值。
- 某一项写错 → 启动时弹窗指出哪一项并退出，避免带错运行。
- 中文键名固定，只改等号右边的值。
- **保存后生效**：在设置窗口点保存，可热更新项约 1 秒内生效，重启项下次启动生效；直接改 INI 后需重启机器人（或重新打开设置窗口点保存）。
- 提示词/术语表只在保存后生效；`提示词 = @提示词.txt` 支持换行，UTF-8。
- `{房间号}术语表.txt` 自动追加到提示词；每行“日文 中文”或“日文 => 中文”，`#` 开头为注释，日文可写罗马音。
- 旧 `能量阈值` 键已改名为 `能量阈值百分比`；旧键忽略并在日志提示，避免把 0.05 当 0.05%。
- 能量阈值百分比只存整数；小数按四舍五入。

### 7.3 配置规则

- `room_id` 与 `room_url` 至少填一个；两者都有时以 `room_id` 为准。
- `expected_uid` / `expected_uname`：小号身份校验。留空则首次登录成功后要求人工确认，并自动写入；填写后每次启动必须匹配。
- `send_interval_min_seconds` / `send_interval_max_seconds`：任意两条弹幕之间的随机间隔，默认 2.0~3.0 秒；`max` 必须大于等于 `min`；可热更新。
- API Key 按方案 DPAPI 加密保存在 `data/keys/<方案id>.bin`；`config.json` 的 `translation.api_key` 会被清空。方案 Key 为空时，兼容读取环境变量 `OPENAI_API_KEY`（GUI 提示）或旧 `DEEPSEEK_API_KEY`。
- 代理：方案里留空 = 直连；填了才走代理；不强制代理或直连。
- `dry_run` 默认 `true`；用户明确改成 `false` 才会真实发送；可热更新。
- `keep_waiting=false`：下播后退出；`true`：下播后继续等下一场；可热更新。
- `preload_asr`：等待开播时是否提前加载 ASR；需重启生效。
- `max_wait_for_live_seconds`：启动后一直没开播的等待上限，默认 2 小时；可热更新。
- `max_audio_reconnect_attempts`：音频重连上限，默认 8；耗尽后确认直播间状态，已下播正常停止，否则报错退出。
- `stream_quality_recheck_seconds`：`qn=10000` 时复查更低清晰度的间隔，默认 60 秒；0 关闭。
- VAD：默认 `adaptive`；`fixed` 使用 `energy_threshold`。自适应参数为 `noise_margin_db`、`absolute_floor_dbfs`、`noise_window_seconds`、`density_min`；VAD 参数可热更新。
- `audio.gain_db`：音量增益，范围 -30~30 dB；需重启生效。
- 重复译文拦截：`danmaku.repeat_guard_*`，默认启用、最少 6 字、允许连续 2 次、连续拦截 3 次清空上下文；可热更新。
- 所有时间单位为秒，除非字段名写明 `_ms`。
- `room_id`：开发/测试用 24481463，正式用 21399689；切换只改这一项（`用户设置.ini` 的“直播间号”）；需重启生效。
- 生效方式：设置窗口保存后可热更新项约 1 秒生效；重启项下次启动生效；直接改 JSON/INI 后需重启机器人（或重开设置窗口点保存）。启动时不会应用旧的热更新文件，避免覆盖手改配置。

### 7.4 设置窗口（`DanmakuBot.bat`）

- 技术：Python 自带 Tkinter，不新增依赖；`pythonw.exe` 启动，不弹黑框；页签可滚动。
- 读写真实文件：`用户设置.ini`、`config.json`、`data/翻译方案.json`、`data/keys/`、`提示词.txt`、`{房间号}术语表.txt`、`data/音频配置.json`；点保存写 `data/热更新.json`；运行中读 `data/运行中设置.json` / `audio_status.json`。**不读写 `.example` 模板**。
- 分页：
  - **运行**：直播间号（下拉历史）、试运行、提前预加载、结束后继续等待、最长等待、轮询间隔、发送账号/更换账号。
  - **弹幕**：发送间隔、前后缀、最大/最小字数、删句号、重复译文拦截（启用/最少字数/允许连续次数/连续拦截后清空上下文）。
  - **识别**：音量增益、测量当前直播间音量、VAD 模式（自适应/固定）、灵敏度、绝对静音门限、最长一句、句末停顿、能量阈值百分比。
  - **翻译**：方案下拉、方案名称/类型/模型/API地址/代理/API Key、温度、上下文、禁用思考、流式、JSON、无 system 角色、提示词；另存为/删除方案。
  - **术语表**：按房间自动切换，日文可写罗马音。
  - **组件**：ffmpeg / Python 3.12 / ASR（CUDA/CPU/模型）/ Ollama（本体/推荐模型）状态与安装按钮；已存在时先确认，避免重复下载。
- 发送账号：只显示 `config.json` 的 `expected_uname`/`expected_uid`，不读取或显示 `credential.json`；点“更换账号（扫码）”启动 `change_account.bat`（新控制台），完成后自动刷新。换号前应先关闭机器人。
- INI 按行更新，保留注释、空行和未知项；缺的键补进对应段。
- 顶部横幅实时显示“试运行：只翻译”或“真实发送：会发弹幕”；`试运行=否` 保存时二次确认。
- API Key 掩码显示；每方案独立加密保存；为空时提醒可能无法启动。
- 提示词支持多行编辑；原提示词写在 INI 里时，保存后迁到 `提示词.txt` 并改为 `@提示词.txt`。
- 换房间号或术语表时，按房间分别保存，不把 A 房间的术语写到 B 房间。
- 机器人运行时左下角显示修改提示：只改热更新项 → “点保存后生效（无需重启机器人）”；改了重启项 → “需关闭机器人重启生效”；机器人未运行时不显示。
- 机器人运行时重开窗口显示当前实际生效值（见 §6.13）。
- 保存后可点击“启动机器人”直接运行；有未保存修改时先询问是否保存，真实发送模式再次确认。
- 滚轮悬停在 Combobox/Spinbox 上只滚页面、不改值；说明文字统一为灰色 9pt、按窗口宽度换行、不用分号。

---

## 8. 状态机

```
[启动]
  → 配置/锁/日志/写运行快照
  → 凭据校验
      ├─ 无效 → 扫码登录（等待）
      └─ 有效
  → 提前预加载 ASR？是 → 启动；否 → 等开播再启动
  → [等待开播] --live_status=1--> [运行中]
        │                              │
        │ 超过等待上限                  │ live_status=0 持续 10 分钟
        ▼                              ▼
     [退出 0]                       [退出 0] / keep_waiting → 停服务 → 回等待

[运行中]
  ├─ 热更新每秒轮询 → 应用可热更新项 → 更新运行快照
  ├─ ffmpeg 断流 → 重新取流并重连（最多 8 次）
  ├─ qn=10000 → 每 60 秒复查更低清晰度并原地切换
  ├─ ASR 卡死 → 重启子进程
  ├─ 重复译文 → 拦截 + 通知 + 清理上下文
  ├─ 发送认证错误 → 暂停 + 弹窗 → [退出 3]
  └─ Ctrl+C → 清理 → [退出 0]
```

---

## 9. 依赖与环境

### 9.1 主程序虚拟环境（轻量）

`install.bat` 创建 `E:\BiliLiveAutoTL\.venv` 并安装 `requirements.txt`：

```
bilibili-api-python==17.4.2
httpx
aiohttp
openai>=1.0
numpy
imageio-ffmpeg
winotify
qrcode
pillow
qrcode-terminal
```

开发测试另装 `requirements-dev.txt`（pytest、pytest-asyncio）。

> 主环境不安装 torch/funasr；它们只在 ASR 子进程环境里。

### 9.2 ASR 子进程环境

二选一：

- 项目自己的 `data/asr-venv`：
  - 有 NVIDIA 显卡：`requirements-asr-cuda.txt`（torch 2.9.1+cu126、torchaudio、funasr 1.4.16、modelscope）；
  - 无显卡：`requirements-asr-cpu.txt`（torch 2.9.1+cpu）；
  - 模型下载到 `data/models`（SenseVoiceSmall，约 897MB）。
- 只读复用现有 `E:\LiveTranslate\.venv`（torch 2.9.1+cu126、funasr 1.4.16）与模型目录，不写入任何文件/包。

> 没有 NVIDIA 显卡时用 CPU 版；速度会慢一些，但可运行。

### 9.2.1 国内镜像与下载器（2026-12-09）

- Python 3.12：默认华为镜像，失败回退 python.org。
- pip：默认清华 index；PyTorch CUDA/CPU 使用南大镜像（写在 `requirements-asr-*.txt` 的 extra index）。
- `download_to_file`：大文件先探测 Range，支持时分 4 连接下载；单流中断后可用 `.part` 续传；`url` 失败后依次尝试 `mirrors`；`on_stats` 供 CLI 打印 MB/s/ETA。
- ASR 模型：继续用 ModelScope `snapshot_download`。
- Ollama 模型：`models.json` 的 `download.kind=modelscope` 时下载 GGUF 并 `ollama create`，否则回退 `ollama pull`。Ollama 本体仍只有 GitHub/gh-proxy 源（约 1.7GB），没有找到国内快源。

### 9.3 ffmpeg

- 查找顺序：`config.ffmpeg_path` → 项目托管 `data/runtime/ffmpeg/<version>/current.json` → `imageio_ffmpeg.get_ffmpeg_exe()`。
- 设置窗口“组件”页可检查/下载 ffmpeg；当前实测 9.0.2。
- 都不可用 → 启动时报错并弹窗。

### 9.4 本地翻译 Ollama（可选）

- 设置窗口“组件”页可安装官方 Windows 绿色版 Ollama 到 `data/runtime/ollama/<version>/`，模型放 `data/ollama/models`。
- 选择本地方案时，机器人自动启动/停止由本程序拉起的 Ollama；外部已在运行的实例复用。
- 不配置路径时自动查找已安装 Ollama。

### 9.5 网络

- 访问 B站 API、直播流、翻译 API；本地方案只访问 `127.0.0.1:11434`。
- 需要允许 Python/ffmpeg 出站。
- 代理只在方案里显式填写时使用；留空=直连；不硬编码代理，不强制代理或直连。

---

## 10. 项目结构

```
E:\BiliLiveAutoTL\
├─ DanmakuBot.bat               默认打开设置窗口；--run 启动机器人
├─ install.bat                  首次安装：检查 Python 3.12、建 .venv、装 requirements、生成配置
├─ init_config.bat
├─ login.bat / change_account.bat
├─ measure_audio.bat            命令行音量测量（GUI 内也可测）
├─ requirements.txt / requirements-dev.txt
├─ requirements-asr.txt / requirements-asr-cuda.txt / requirements-asr-cpu.txt
├─ config.example.json          高级配置模板
├─ components.example.json      组件清单（ffmpeg/Python/ASR/Ollama）
├─ models.json                  本地翻译模型目录与显存建议
├─ 用户设置.example.ini         日常设置模板（带中文注释）
├─ 提示词.example.txt
├─ README.md
├─ docs/
│  └─ superpowers/specs/        设计文档与验收清单
├─ src/
│  ├─ main.py                   入口/生命周期/Pipeline/运行快照
│  ├─ config.py                 配置读取、校验、方案覆盖、提示词/术语表
│  ├─ settings_store.py         INI 读写、parse_settings、超时/重复拦截
│  ├─ model_schemes.py          翻译方案存储/迁移/校验/方案 Key
│  ├─ secret_store.py / dpapi.py / credential_store.py   加密与登录凭据
│  ├─ hot_reload.py             热更新文件轮询/应用/运行快照合并
│  ├─ running_state.py          运行快照读写
│  ├─ room_monitor.py           开播轮询/继续等待
│  ├─ stream_source.py          取流、最低清晰度、自动降档、ffmpeg、增益/限幅
│  ├─ vad.py                    自适应/固定 VAD、电平统计
│  ├─ window_placement.py       多显示器枚举、窗口位置恢复/保存/钳制
│  ├─ asr_client.py / asr_worker.py / asr_setup.py   SenseVoice 子进程与安装
│  ├─ translator.py             OpenAI 兼容/本地 Ollama、思考/流式/JSON
│  ├─ danmaku_sender.py         发送队列、去重、重复拦截
│  ├─ text_split.py             断句/格式
│  ├─ transcript_logger.py      译文记录
│  ├─ audio_profile.py / audio_stats.py / room_history.py
│  ├─ components.py / ollama_setup.py / ollama_manager.py / python_runtime.py
│  ├─ watchdog.py / sleep_guard.py / lock.py / logging_setup.py / notifier.py / version.py
│  └─ login.py
├─ tools/
│  ├─ settings_gui.py           设置窗口（运行/弹幕/识别/翻译/术语表/组件）
│  ├─ bootstrap.py              首次安装入口
│  ├─ init_config.py            复制配置模板
│  ├─ audio_probe.py            音量测量 CLI
│  ├─ components.py             ffmpeg 检查/安装 CLI
│  ├─ asr_setup.py              ASR 运行时/模型安装 CLI
│  ├─ ollama_setup.py           Ollama 本体/模型安装 CLI
│  ├─ python_setup.py           Python 3.12 下载安装
│  ├─ asr_smoke.py              人工验证 SenseVoice
│  └─ spike_send_danmaku.py     Milestone 0 发送验证
├─ tests/                       557 项测试（配置/GUI/热更新/运行快照/ASR/拉流/VAD/翻译/发送等）
└─ data/                        运行时生成，gitignore
   ├─ credential.json
   ├─ 翻译方案.json
   ├─ keys/<方案id>.bin
   ├─ 热更新.json
   ├─ 运行中设置.json
   ├─ 窗口位置.json
   ├─ audio_status.json
   ├─ 音频配置.json
   ├─ 直播间历史.json
   ├─ logs/
   ├─ transcripts/
   ├─ runtime/                  ffmpeg / Python / ASR / Ollama 托管
   └─ bot.lock
```

## 11. 测试与验收

### 11.1 单元测试

当前 **557 项**测试通过（`.venv\Scripts\python.exe -m pytest -q`），覆盖：

- 断句：40 字上限、标点优先、括号、两段/三段、空文本、去首尾引号。
- 配置：缺 Key、缺房间号、非法 URL、默认值、INI 覆盖、旧键迁移。
- 设置读写：`parse_settings`、INI 注释保留、超时、重复拦截、账号。
- 方案管理：方案存储/迁移/校验/加密 Key；旧四档迁移。
- 账号身份：`expected_uid` 不匹配时拒绝启动（模拟凭据）。
- VAD：自适应/固定切句边界、电平统计、热更新。
- 队列：限速、去重、过期丢弃、队列满丢最旧、重复译文拦截。
- 拉流：清晰度选择、qn=10000 复查、ffmpeg 命令、增益/限幅。
- 热更新：写文件、轮询应用、方案不匹配跳过、提示词/术语表房间校验、启动不应用旧值、逐项日志。
- 运行快照：启动写全量、热更新合并、设置窗口显示运行值、保存保留目标值、换房间/换方案退出运行视图。
- GUI：加载/保存、组件页、测量、运行提示。
- 凭据/日志：日志中不出现 Cookie/Key（假值断言）。

### 11.2 集成测试（不发送）

- `dry_run=true`，用本地录制的直播音频/合成音频验证：
  - ffmpeg 读取/解码；
  - VAD 切句；
  - ASR 文本；
  - 翻译；
  - 断句与日志；
  - 不调用发送 API。
- 用真实直播流跑 10 分钟，观察延迟、内存、日志。
- 机器人运行中保存设置，确认热更新约 1 秒应用、日志列出参数、运行快照同步。

### 11.3 真机验收（用户在场）

- 开发阶段在测试房间 24481463 实际发送 3~5 条；正式验收在 21399689 再发 3~5 条。确认：
  - 内容正确、无截断、无重复；
  - 任意相邻两条弹幕（不管是不是同一句的分段）按配置间隔发送（默认 2~3 秒）；
  - 发送频率不触发限制；
  - 用户能在直播间看到。
- 验证重复译文拦截：连续重复达到阈值时不再发送并弹通知。
- 验证 Windows 弹窗：开播/下播/登录失效/重复译文（可模拟）。
- 验证下播 10 分钟后自动退出；开启“结束后继续等待”时停服务后继续等待。
- 验证单实例、Ctrl+C 正常退出。
- 验证 `E:\LiveTranslate` 与 `E:\BiliDanmakuBridge` 下没有任何文件被修改（记录测试前后 mtime/哈希）。

### 11.4 验收指标

- 延迟测量口径：从 **VAD 判定一句话说完（speech end）** 到 **发送 API 返回成功**。
  - 目标：中位数 ≤ 4 秒，p90 ≤ 8 秒（这是目标，不是硬性验收门槛）。
  - 另外记录“从说话开始算”的延迟，但长句（语速慢/句子长）超过 6 秒不视为失败；不允许为了赶时间发送半句。
- 连续运行 2 小时：内存无持续增长；无重复发送；无崩溃。
- 断流后 30 秒内自动恢复；`qn=10000` 时能在 60 秒内自动降档。
- 登录失效时 5 秒内弹窗。
- 试运行模式确实零发送。
- 保存可热更新项后约 1 秒生效；重启项在下次启动生效；重开设置窗口显示机器人当前实际使用值。

---

## 12. 风险与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| B站非官方 API 失效/改版 | 发不出弹幕 | Milestone 0 已验证；保留现有油猴方案；改版时重新评估 |
| `bilibili-api-python` 上游关停/不可安装 | 整个发送模块不可用 | 锁定 17.4.2；失败则改回浏览器方案或自研协议（需用户重新拍板） |
| 小号被禁言/封号 | 无法发送 | 只用小号、低频率；重复译文拦截（连续第 3 次起不发 + 通知 + 清理上下文）；连续失败立即停 |
| 模型反复输出同一句译文 | 刷屏/禁言 | 重复拦截 + 去重 + 上下文清理；必要时换方案/模型 |
| Cookie 过期 | 启动/中途失效 | 启动校验 + 弹窗 + `login.bat`；换号需先关机器人 |
| 直播流地址变化 | 拉不到音频 | 每次重连重新取地址；最多 8 次退避重连 |
| HLS 读到列表结尾正常退出 | 误判断线/重连风暴 | 按设计重新取流，不当崩溃；日志区分 |
| 开播瞬间只有原画 | 整场带宽浪费 | 默认最低清晰度；qn=10000 每 60 秒复查并原地降档 |
| BGM/游戏音效误触发 | 翻译无关内容 | 自适应 VAD + 灵敏度/门限可调；无法完全消除 |
| ASR 模型加载失败/显存不足 | 无法识别 | CUDA 失败退回 CPU；组件页可装 CPU 版；弹窗 |
| 本地模型质量低于云端 | 译文质量下降 | 仅作备用；默认云端方案；实测后再切换 |
| 翻译 API 超时/限流 | 延迟/丢句 | 超时、重试 1 次、连续失败暂停；认证错误立即停 |
| 热更新套用到旧方案 | 参数错乱 | 翻译热更新校验 scheme_id/model/api_base；不匹配时跳过并记日志 |
| 运行快照显示与文件目标值不同 | 用户误以为已生效 | 重启项显示运行值；未改字段保存时保留目标值；换房间/方案回到目标值；启动不应用旧热更新 |
| 程序未启动/电脑睡眠 | 整场没有弹幕 | 用户手动启动；运行期防睡眠；弹窗日志 |
| 与现有方案同时运行 | 双份翻译 | 文档约定 + README 醒目提示；不启动 `E:\LiveTranslate` |
| 日志/快照泄露密钥 | 账号风险 | 快照只写非敏感字段；Key 走 DPAPI；日志统一脱敏；不打印请求头 |
| 组件重复下载 | 时间和磁盘浪费 | 安装前检查已有环境，已存在时确认且默认“否” |
| 磁盘增长 | 空间不足 | 日志轮转；译文按天保留 30 天 |

---

## 13. 实现者已决定的细节（Builder calls，已落地）

| 事项 | 已实现的选择 |
|---|---|
| 主程序虚拟环境 | `install.bat` 创建项目 `.venv`，用 `requirements.txt`；`bilibili-api-python` 锁 17.4.2 |
| 通知 | 首选 `winotify`，失败退回 PowerShell Toast |
| ASR TCP 协议 | 4 字节大端长度 + PCM；响应一行 JSON；随机端口；10 秒心跳，3 次无响应重启 |
| SenseVoice 标签清理 | 在 `asr_client` 中解析 `<|ja|>`/`<|zh|>`/`<|yue|>` 等标签；zh/yue 返回空 |
| VAD | 自适应：最近 10 秒底噪 p20 + 灵敏度 dB + 绝对门限 + 3 dB 回滞 + 密度检查；固定模式用分帧能量 |
| 初始化 API Key | 不从现有 `user_settings.json` 预填；设置窗口按方案 DPAPI 加密保存 |
| 日志/译文保留 | 日志轮转 5MB×5；译文默认保留 30 天 |
| ffmpeg 低延迟 | `audio.low_latency` 可配；默认开启 |
| 本地音频调试输入 | 未实现 `--input-file`，仍是非目标 |
| 本地状态页 | 未实现 `status.html`，仍是非目标 |
| INI 解析 | 标准库 `configparser`（`interpolation=None`、`optionxform=str`），中文键映射在 `config.py` |
| 翻译方案 | `data/翻译方案.json` version 2；每方案 DPAPI Key；旧四档自动迁移 |
| 运行时显示 | 运行快照 + 热更新合并；窗口显示当前生效值，目标值保留到重启 |

---

## 14. 实施顺序与当前进度

0. **Milestone 0（硬门槛）**：已通过，小号通过 API 在测试房间成功发送弹幕。
1. 骨架：配置/INI/日志/单实例/通知/凭据 —— 已完成。
2. 扫码登录 + 账号身份校验 + 房间状态轮询 —— 已完成。
3. 取流 + ffmpeg + VAD —— 已完成，后续加入最低清晰度/自动降档/音量增益。
4. ASR 子进程 + 翻译（dry-run、译文记录）—— 已完成，后续加入语言标签过滤。
5. 断句 + 发送队列 + API 发送 —— 已完成；后续加入重复译文拦截、去首尾引号。
6. 看门狗、重连、退出逻辑、Windows 弹窗 —— 已完成。
7. 真实直播跑 2 小时观察延迟/内存/重复 —— 已多次实测。
8. README/设置窗口/组件页 —— 已完成。
9. 后续里程碑（均已落地）：
   - 自适应 VAD + 音量增益 + 按房间音频配置 + 窗口内测量。
   - 翻译方案管理器（任意 OpenAI 兼容方案 + 本地 Ollama + DPAPI Key）。
   - 设置窗口保存后热更新（`data/热更新.json`），重启项提示。
   - 运行快照（`data/运行中设置.json`），重开窗口显示当前生效值。
   - 组件管理（ffmpeg / Python 3.12 / ASR / Ollama）与首次安装入口。
   - 重复译文拦截、ASR 中文标签过滤、非阻塞控制台日志、ffmpeg 9 对比。

---

## 15. 明确不做的事情（再次强调）

- 不改 `E:\LiveTranslate` 和 `E:\BiliDanmakuBridge` 的任何文件。
- 不把新程序做成常驻服务/开机自启/任务计划。
- 不使用大号；不绕过 B站限制。
- 不在直播间发测试内容（除非用户在场并同意）。
- 不与现有方案同时运行。
- 不在日志/控制台/文档中出现 API Key 或 Cookie。

---

## 16. 完成定义（Definition of Done）

- Milestone 0 通过：小号通过 API 成功发送至少一条弹幕。
- 启动时能识别并拒绝非指定小号。
- 用户能在设置窗口/`用户设置.ini` 修改发送间隔、前后缀、字数、试运行、VAD、音量增益、翻译方案；可热更新项保存后约 1 秒生效，重启项下次启动生效。
- 用户双击 `DanmakuBot.bat`，设置窗口打开；点“启动机器人”后弹窗提示状态。
- 主播开播后，机器人自动拉流并开始发送翻译弹幕；开播只有原画时能自动降档。
- 弹幕格式、长度、分段、去重、限速、重复译文拦截符合本文档。
- 下播 10 分钟后程序自动退出；开启继续等待时停服务后等待下一场。
- 机器人运行时重开设置窗口显示当前实际生效值；未改字段保存时保留文件目标值；换房间/换方案回到目标值。
- 热更新日志逐项列出参数；翻译方案/模型/API 不一致时跳过并记日志。
- 登录失效、连续发送失败、重复译文、管线异常时，用户能在 Windows 弹窗看到。
- 发送连续失败会暂停/退出并弹窗，不会静默空转。
- 试运行模式零发送。
- 现有两套程序的文件和运行状态没有被修改；不与现有方案同时运行。
- 连续运行 2 小时无崩溃、无重复、无明显内存增长。
- 557 项测试通过；README 能让用户独立启动、重新登录、改设置和排查问题。
