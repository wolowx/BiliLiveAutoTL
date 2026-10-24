# BiliLiveAutoTL 设计文档

- 日期：2026-10-19
- 状态：待实现者评审（尚未开始写代码）
- 项目目录：`E:\BiliLiveAutoTL`（名字可改，下文以此为准）
- 正式直播间：`https://live.bilibili.com/21399689`（room_id = 21399689）
- 开发/测试直播间：`https://live.bilibili.com/24481463`（room_id = 24481463）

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
5. 本地 VAD + SenseVoice Small 做日语 ASR；DeepSeek 做中译。
6. 小号通过 B站 API 发送直播弹幕。
7. 弹幕格式与现有方案一致：`【译文】`、正文最多 38 字（含括号 40 字 = B站 80 字符）、超长按标点断句、任意两条弹幕之间统一间隔 2~3 秒、末尾句号删除、15 秒去重、至少 2 字才发。
8. 发送限速、失败重试、连续失败自动暂停。
9. Windows 弹窗通知关键事件和错误。
10. 试运行模式：只识别、翻译、写记录，不真正发送。
11. 关键日志和译文记录落盘，方便回看和排查。
12. 所有配置、凭据、日志、译文都在新项目目录内，不依赖现有程序的运行状态。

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
- 让直播间的观众看到两份翻译（与现有方案同时运行）。
- 修改 `E:\LiveTranslate` 或 `E:\BiliDanmakuBridge` 下的任何文件。

---

## 3. 约束

### 3.1 环境

- Windows 10 家庭中文版，当前电脑。
- Python 3.12（LiveTranslate 的 `.venv` 已就绪）。
- NVIDIA GPU 可用，`torch 2.9.1+cu126`，`torch.cuda.is_available() == True`。
- 已安装 `funasr 1.4.16`、`openai 3.29.0`（在 `E:\LiveTranslate\.venv` 内）。
- SenseVoice Small 模型已存在：
  `E:\LiveTranslate\models\modelscope\models\iic--SenseVoiceSmall`
- 系统没有 ffmpeg，需要在项目内提供（推荐 `imageio-ffmpeg` 或单独的 ffmpeg.exe）。
- 小号已在**网页端手动**验证可以在正式房间 21399689 正常发送弹幕；开发/测试房间 24481463 的发送权限也需要在 Milestone 0 一并确认。**通过 API 发送尚未验证**，这是本项目的第一个硬门槛（见 §14 Milestone 0）。
- `bilibili-api-python` 是非官方库；其上游 `Nemo2011/bilibili-api` 曾因 B站法律行动关停。2026-10-19 检查：PyPI 仍可访问，最新版本 17.4.2（17.4.1/17.4.2 均可安装）；但**能否真的发送直播弹幕必须在 Milestone 0 实测确认**，不能假设。
- 网络可以访问 B站 API 和 DeepSeek API；可能存在抖动，需要超时和重试。

### 3.2 现有方案不可动

- 不修改 `E:\LiveTranslate` 下的任何文件，包括 `user_settings.json`、`.venv`、`models`、`transcripts`、`logs`。
- 不修改 `E:\BiliDanmakuBridge` 下的任何文件。
- 可以**只读**使用：
  - `E:\LiveTranslate\.venv\Scripts\python.exe`（运行 ASR 子进程）；
  - `E:\LiveTranslate\models\modelscope\models\iic--SenseVoiceSmall`（模型）；
  - 现有提示词/翻译逻辑作为参考（复制到新项目，不 import 现有模块，避免耦合）。

### 3.3 使用约束

- 只在一个直播间使用：开发/测试 24481463，正式 21399689；切换只改配置。
- 手动启动；用户会在开播前或开播后自己点开。
- 电脑必须处于开机或睡眠可唤醒状态；程序运行期间会阻止系统自动睡眠。
- 小号必须能正常发弹幕；如果被禁言/限制，程序只报警，不绕过。
- 接受非官方 API 的封号/法律风险；用户已明确同意。
- 发送频率保守：任意两条弹幕之间统一间隔 2~3 秒，不区分“同一段译文的分段”和“不同译文”（用户 2026-10-19 明确要求）。
- 中文弹幕按 B站规则：80 字符 = 40 汉字。

---

## 4. 用户已经决定的方案

以下不是建议，是已经和用户确认的决定：

| 项目 | 决定 |
|---|---|
| 直播间 | 正式 21399689；开发/测试 24481463 |
| 运行机器 | 当前这台 Windows 电脑 |
| 启动方式 | 双击 `DanmakuBot.bat` 或设置窗口“启动机器人”，不用任务计划程序 |
| 是否常驻 | 不常驻；下播后退出 |
| 发送账号 | 小号 |
| 发送方式 | B站 API（`bilibili-api-python`） |
| 音频来源 | 直接拉直播流，不抓系统声音 |
| ASR | 本机 SenseVoice Small |
| 翻译 | DeepSeek（现有模型/key） |
| 通知 | Windows 弹窗 |
| 与现有方案关系 | 并行的第二种方案，不修改现有链路，不同时运行 |
| 试运行 | 需要，开发验证阶段只记录不发送 |
| 弹幕格式 | `【】`、40 字上限、任意两条间隔 2~3 秒、去重、末尾句号删除 |

---

## 5. 总体架构

```
DanmakuBot.bat
  └─ .venv\Scripts\python.exe src\main.py
        │
        ├─ Config               读取 config.json，校验必填项
        ├─ SingleInstanceLock   msvcrt 文件锁，防止重复启动
        ├─ Notifier             Windows 弹窗（winotify，失败时 PowerShell 兜底）
        ├─ LoginManager         扫码登录 / 校验 credential.json
        ├─ RoomMonitor          轮询配置里的房间（测试 24481463 / 正式 21399689）
        ├─ AudioSource          取播放地址 → ffmpeg 只拉音频 → PCM
        ├─ VadSegmenter         能量 VAD 切句 →  utterance 队列
        ├─ AsrClient            与 ASR 子进程通信（localhost TCP）
        ├─ Translator           DeepSeek 翻译（async，带上下文）
        ├─ DanmakuSender        B站 API 发送队列（限速/重试/断句/去重）
        ├─ TranscriptLogger     原文/译文/时间写文件
        ├─ Watchdog             组件心跳、断流重连、卡死重启
        └─ SleepGuard           SetThreadExecutionState 防止系统睡眠
```

### 5.1 为什么 ASR 用子进程

主程序如果直接 import `funasr`/`torch`，就必须把这两个大依赖装进主程序的虚拟环境。为了同时满足“不动现有环境”和“不重复下载 2GB”：

- **ASR 子进程**使用 `E:\LiveTranslate\.venv\Scripts\python.exe`（只读使用，不安装任何包）；
- 子进程加载 SenseVoice Small，监听 `127.0.0.1` 的一个随机端口；
- 主程序把 16kHz 单声道 PCM 发过去，子进程返回 JSON 文本；
- 主程序自己的虚拟环境只装轻量依赖：`bilibili-api-python`、`openai`、`numpy`、`imageio-ffmpeg`、`winotify`、`qrcode`、`pillow`。

如果以后现有 `.venv` 被删除，配置里可以改成项目自己的完整虚拟环境（需要安装 torch/funasr），程序逻辑不变。

### 5.2 线程/异步模型

- 主线程：`asyncio` 事件循环，负责房间监控、翻译 HTTP、发送队列、通知。
- ffmpeg：`asyncio.create_subprocess_exec`，异步读取 stdout。
- VAD：轻量计算，直接在事件循环里按块处理；如果耗时明显，放到 `asyncio.to_thread`。
- ASR：独立子进程；主程序通过 TCP 异步请求，单个并发（保持顺序）。
- 翻译：单个并发（保持顺序），异步 HTTP，超时 15 秒。
- 发送：异步队列，单个 worker，任意两条之间间隔 2~3 秒。

### 5.3 数据流与背压

```
ffmpeg stdout (PCM)
  → 100ms 音频块
  → VAD
  → utterance 队列（maxsize=8）
  → ASR 子进程
  → 翻译队列（maxsize=8）
  → 发送队列（maxsize=50）
  → B站 API
```

- utterance 队列满：丢弃最旧的一条，写日志；不把积压一次性送进 ASR。
- 翻译队列满：丢弃最旧的一条。
- 发送队列满：丢弃最旧的一条。
- 任何一条 utterance 从产生到翻译完成超过 `max_pipeline_age_seconds`（默认 30 秒）就丢弃，避免下播后补发一大段。
- 所有丢弃都写日志；不弹窗（避免噪音），但每秒最多一条汇总日志。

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
2. 读取 `config.json`（高级默认值），再读取 `用户设置.ini`（日常覆盖项；不存在则自动从 `用户设置.example.ini` 复制一份）。
3. 获取单实例锁；失败则弹窗“已经在运行”并退出。
4. 初始化日志（文件 + 控制台）。
5. 校验配置；缺项直接弹窗 + 退出。
6. 检查 `credential.json`：
   - 不存在/无效 → 进入扫码登录流程（终端二维码 + 保存 PNG）。
   - 有效 → 继续。
7. 启动 ASR 子进程并等待就绪（加载模型）。
8. 进入主循环：
   - 查询房间状态；
   - 未开播 → 等待；
   - 开播 → 启动 ffmpeg + VAD + 翻译 + 发送；
   - 离线超过 `offline_exit_seconds` → 退出；
   - 启动后一直没开播，超过 `max_wait_for_live_seconds` → 退出。
9. 退出时：停止 ffmpeg、关闭 ASR 子进程、flush 日志、释放锁。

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

- 每 `poll_interval_seconds`（默认 30 秒）调用一次直播间信息接口。
- 判断 `live_status == 1` 为直播中；`0` 为未开播；`2` 为轮播（按未开播处理）。
- 状态转换：
  - `offline → live`：写日志、弹窗“开播”、启动管线。
  - `live → offline`：开始计时；超过 `offline_exit_seconds`（默认 600 秒）退出。
  - `offline` 期间短暂回到 `live`：取消退出计时，继续。
- 接口连续失败 `room_api_fail_threshold`（默认 5 次）：弹窗“无法获取直播间状态”，继续重试；超过 30 分钟仍失败则退出。
- 不需要连接 `LiveDanmaku`（不监听观众弹幕），只需要房间信息 + 发送 API，减少资源占用。

### 6.4 取流与音频

- 通过 `LiveRoom` 获取播放地址，优先选择 **DASH 音频流**（audio only），没有则用 FLV/HLS + `-vn`。
- 播放地址会过期：每次断流重连都重新获取，不缓存超过 10 分钟。
- ffmpeg 命令（默认低延迟）：

```
<ffmpeg> -hide_banner -loglevel warning -nostdin
  -fflags nobuffer -flags low_delay
  -probesize 32 -analyzeduration 0
  -i <stream_url>
  -vn -ac 1 -ar 16000 -f s16le -acodec pcm_s16le pipe:1
```

- 读取块大小：100ms（3200 字节 s16le）。
- ffmpeg 退出：
  - 直播还在 → 1 秒、2 秒、4 秒、8 秒退避重连，最多 5 次；仍失败则弹窗并退出。
  - 直播已结束 → 正常停止。
- 音频不做降噪/增益；保持原始能量，避免改变 VAD 阈值语义。
- 可选：`audio.low_latency=false` 时去掉低延迟参数，用于排查花屏/断流。

### 6.5 VAD

参考现有 `E:\LiveTranslate\vad_processor.py` 的能量检测实现，复制到新项目并简化；**不修改原文件**。

默认参数（可在 config 覆盖）：

| 参数 | 默认 | 说明 |
|---|---|---|
| `frame_ms` | 30 | 分析帧长 |
| `energy_threshold` | 0.05 | 内部小数阈值；用户设置.ini 用 `能量阈值百分比`（整数，5 = 5%） |
| `min_speech_seconds` | 1.5 | 短于这个不算一句话 |
| `max_speech_seconds` | 9.0 | 超过强制切段 |
| `silence_seconds` | 0.8 | 连续静音这么久认为说完 |
| `pre_roll_ms` | 200 | 句首回捞，避免吞字 |

- 输出：float32、16kHz、单声道 numpy 数组。
- 语音段内如果能量长期低于阈值，不额外处理；由 `silence_seconds` 判断。
- 本项目固定使用能量检测（默认即能量检测），不提供 Silero 切换，避免游戏 BGM 把 Silero 置信度顶高。
- BGM/游戏音效仍会触发（和现有方案一样）；只能靠调高 `能量阈值百分比` 减少。
- 静音段不送 ASR。

### 6.6 ASR 子进程

`asr_worker.py`（放在新项目 `src/` 下，用现有 venv 的 Python 运行）：

- 启动参数：`--model <path> --device cuda:0 --port <port>`。
- 加载（2026-10-20 冒烟实测）：
  - `model_path` 可能是 ModelScope 的模型根目录（`iic--SenseVoiceSmall/`），真正快照在 `snapshots/*` 下，加载前自动解析到快照目录；
  - `AutoModel(model=snapshot, device=device, disable_update=True, trust_remote_code=True, hub="ms")`；
  - **不要用 `fp16=True`**：FunASR 的 fbank 输出是 float32，和半精度权重不匹配，会报 `mat1 and mat2 must have the same dtype`；用 fp32，SenseVoice Small 在 GPU 上仍然够快。
- 模型路径默认：
  `E:\LiveTranslate\models\modelscope\models\iic--SenseVoiceSmall`
- 语言固定 `ja`，`use_itn=True`。
- 去掉 SenseVoice 输出中的 `<|ja|><|NEUTRAL|><|Speech|><|woitn|>` 之类标签；只保留纯文本。
- 空文本、纯标点、纯数字短句返回空。
- 协议（localhost TCP，仅本机）：
  - 请求：4 字节大端长度 + PCM int16 数据；
  - 响应：一行 UTF-8 JSON：`{"ok": true, "text": "...", "language": "ja", "elapsed_ms": 123}`；
  - 错误：`{"ok": false, "error": "..."}`。
- 单并发：主程序一次只发一句，收到响应再发下一句，保证顺序。
- 子进程心跳：主程序每 10 秒发一个 0 长度包；3 次无响应判定卡死，杀掉重启。
- 如果 CUDA 初始化失败：自动退回 `cpu`，写日志并弹窗提示“ASR 使用 CPU，速度会慢一些”。

### 6.7 翻译

- DeepSeek OpenAI 兼容接口；默认：
  - `api_base`: `https://api.deepseek.com`
  - `model`: `deepseek-flash`（与现有设置一致）
  - `timeout_seconds`: 15
  - `max_tokens`: 512
  - `temperature`: 0.3
  - `thinking_style`: `deepseek` —— 请求体加 `extra_body={"thinking":{"type":"disabled"}}`；否则 deepseek-flash 可能把 token 花在思考上、正文为空（2026-10-20 实测）
- API Key 放在新项目的 `config.json`，**不读取也不修改** `user_settings.json` 作为运行时依赖；首次配置可以由用户手动复制，或由 `init_config.py` 只读读取现有文件预填（可选，实现者决定）。
- 系统提示词：以现有 LiveTranslate 的日语→中文提示词为基础，明确：
  - 只输出译文，不解释、不加引号；
  - 保留人名/专有名词；
  - 口语化、短句；
  - 结合最近 `上下文轮数` 轮上下文（默认 3，可设为 0）。
  - 支持用户在 `提示词.txt` 中修改，也支持 `提示词 = 文字` 直接覆盖；`@文件名` 表示读取文件。
  - 根目录存在 `{room_id}术语表.txt` 时，自动追加“日文 => 中文”对照到提示词末尾。
- 上下文：最近 `context_turns` 轮（用户设置.ini 的 `上下文轮数`）的原文/译文对，作为 user/assistant 消息；不写入系统提示词的长文本。
- 流式：使用 streaming，累计完整文本后使用；流式只用于降低等待，不把半句送去发送。
- 后处理：
  - `strip()`；
  - 删除末尾的 `。` / `．`（不含半角 `.`）；
  - 如果结果为空 → 丢弃并记录；
  - 如果结果与原文完全相同（人名/语气词）→ 仍然发送（与现有行为一致）。
- 失败分类：
  - 401/403、API Key 无效、模型不存在、额度耗尽等配置/认证错误 → **立即停止**，弹窗“翻译配置/认证错误”，退出码 7；不要无限重试。
  - 429（限流）→ 退避 60 秒后重试；连续 3 次 429 → 弹窗并暂停 5 分钟。
  - 超时/网络错误/5xx → 重试 1 次；仍失败 → 丢弃该句，写日志；连续 5 次失败 → 弹窗“翻译连续失败”，暂停 60 秒后继续。
  - 本场累计 3 次“连续 5 次失败”的暂停 → 弹窗并退出码 7，避免整场无输出还一直空转。
- 不在日志里打印 API Key；请求头不记录。

### 6.8 弹幕发送

- 使用 `bilibili-api-python` 的 `live.LiveRoom(room_display_id=config["room_id"], credential=cred)` 和 `send_danmaku`（开发/测试 24481463，正式 21399689）。
- 发送前在本地完成：
  1. 空文本/少于 `min_length`（默认 2）→ 不发；
  2. 加 `【】`；
  3. 超过 `max_length=40` 按现有规则断句（优先 `。！？；…`，其次 `，、`，最后硬切）；
  4. 每段单独入队；发送间隔由队列统一控制（见下），不再区分“同一句的分段”和“不同译文”；
  5. 同一原文/译文在 `dedupe_seconds=15` 内只发一次；
  6. 从产生到发送超过 `max_pipeline_age_seconds=30` → 丢弃。
- 发送队列：
  - 单 worker；
  - **任意两条弹幕之间统一间隔 2~3 秒**（用户 2026-10-19 明确要求，不区分分段和新译文）；
  - 每次发送前在 `send_interval_min_seconds` ~ `send_interval_max_seconds` 之间随机取值，默认 2.0~3.0 秒；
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
├─ config.json             实际配置（含 API Key，敏感）
├─ logs/
│  └─ autotl_YYYYMMDD.log
├─ transcripts/
│  └─ live_YYYYMMDD_HHMMSS.txt
├─ login_qr.png             登录二维码（登录后删除）
└─ bot.lock                单实例锁
```

译文记录格式（与现有习惯接近，便于对照）：

```
[21:35:33] 原文：车が壊れた、最悪。
          译文：车坏了，糟透了。
          发送：【车坏了，糟透了】
```

- 日志级别：INFO 正常、DEBUG 调试；默认 INFO。
- 日志轮转：单文件 5MB，保留 5 个。
- 译文记录按场次一个文件，退出时关闭。
- 不写 `E:\LiveTranslate\transcripts`。
- 日志中不出现 Cookie、API Key、完整请求头。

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
| 管线异常 | ffmpeg/ASR 重启失败 | “音频或识别组件异常，已停止” |
| 试运行 | 启动时 | “试运行模式，不会真的发弹幕” |

- 同类通知 5 分钟内只弹一次，避免刷屏。
- 所有通知同时写日志。
- 不做声音提醒（默认静音）。

### 6.11 看门狗与重连

| 组件 | 监控 | 处理 |
|---|---|---|
| 房间监控 | 连续 API 失败 | 退避重试；30 分钟仍失败 → 弹窗 + 退出 |
| ffmpeg | 进程退出 / 5 秒无音频 | 重新取流地址并重连，最多 5 次 |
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

---

## 7. 配置

### 7.1 `config.example.json`

> 日常修改请看 §7.2 的 `用户设置.ini`；这里只是完整的高级配置，通常不需要动。

```json
{
  "room_id": 21399689,
  "room_url": "https://live.bilibili.com/21399689",
  "poll_interval_seconds": 30,
  "max_wait_for_live_seconds": 7200,
  "offline_exit_seconds": 600,
  "keep_waiting": false,
  "dry_run": true,

  "expected_uid": 0,
  "expected_uname": "",

  "ffmpeg_path": "",

  "audio": {
    "sample_rate": 16000,
    "channels": 1,
    "chunk_ms": 100,
    "low_latency": true,
    "stall_seconds": 5.0
  },

  "vad": {
    "frame_ms": 30,
    "energy_threshold": 0.05,
    "min_speech_seconds": 1.5,
    "max_speech_seconds": 9.0,
    "silence_seconds": 0.8,
    "pre_roll_ms": 200
  },

  "asr": {
    "python_path": "E:\\LiveTranslate\\.venv\\Scripts\\python.exe",
    "model_path": "E:\\LiveTranslate\\models\\modelscope\\models\\iic--SenseVoiceSmall",
    "device": "cuda:0",
    "language": "ja",
    "language_filter": true,
    "startup_timeout_seconds": 120
  },

  "translation": {
    "api_base": "https://api.deepseek.com",
    "api_key": "",
    "model": "deepseek-flash",
    "timeout_seconds": 15,
    "context_turns": 3,
    "max_tokens": 512,
    "temperature": 0.3,
    "thinking_style": "deepseek",
    "auth_error_is_fatal": true,
    "failure_cooldown_seconds": 60,
    "max_cooldowns": 3,
    "system_prompt": "你是一个日语直播同传翻译。把用户给出的日语翻译成自然、口语化的简体中文。只输出译文，不要解释、不要引号、不要加括号。保留人名和专有名词。"
  },

  "danmaku": {
    "prefix": "【",
    "suffix": "】",
    "max_length": 40,
    "min_length": 2,
    "strip_period": true,
    "send_interval_min_seconds": 2.0,
    "send_interval_max_seconds": 3.0,
    "retry_count": 2,
    "dedupe_seconds": 15,
    "max_queue": 50,
    "max_pipeline_age_seconds": 30,
    "send_failure_cooldown_seconds": 300,
    "send_failure_max_cooldowns": 3
  },

  "notify": {
    "enabled": true,
    "duration": "short",
    "dedupe_seconds": 300
  },

  "logging": {
    "level": "INFO",
    "max_bytes": 5242880,
    "backup_count": 5,
    "transcript_retention_days": 30
  }
}
```

### 7.2 用户设置.ini（日常只改这个）

`config.json` 是完整的高级配置，内容多，不需要经常动。日常要改的东西放在项目根目录的 `用户设置.ini`，用记事本打开就能改，带中文注释；程序启动时用它覆盖 `config.json` 的同名项。

文件编码 UTF-8（带 BOM 也可以），换行 CRLF。首次启动如果文件不存在，程序从 `用户设置.example.ini` 复制一份。

```ini
# ============================================================
#  BiliLiveAutoTL 用户设置
#  改完保存，重启 DanmakuBot.bat 生效
#  只改等号右边的值，不要改键名
# ============================================================

[弹幕]
# 两条弹幕之间隔多久（秒），会在这个范围里随机
发送间隔最小 = 2.0
发送间隔最大 = 3.0

# 弹幕前后加的符号（想改成 『』 就改这里；都不想要就都留空）
前缀 = 【
后缀 = 】

# 每条弹幕最多多少个汉字（含前后缀）；B站上限是 40
最大字数 = 40

# 少于这个字数的译文不发
最小字数 = 2

# 删除译文末尾的句号：是 / 否
删除末尾句号 = 是

[运行]
# 试运行：是 = 只识别/翻译/写日志，不真的发弹幕；否 = 真的发
试运行 = 是

# 直播间号（开发/测试改成 24481463，正式用 21399689）
直播间号 = 21399689

[识别]
# 本项目固定使用能量检测（默认，适合有游戏 BGM 的直播），没有 Silero 切换。
# 能量阈值百分比：整数，填 5 或 5% 都表示 5%（等价于原来的 0.05）。越大越不灵敏。
能量阈值百分比 = 5

[翻译]
# 翻译模型（一般不用改）
模型 = deepseek-flash

# 提示词：@ 开头表示读取文件；也可以直接写文字。
提示词 = @提示词.txt

# 上下文轮数：带最近几轮原文+译文给模型；0 = 不带上下文。
上下文轮数 = 3
```

对应关系（程序内部字段）：

| 用户设置.ini | config.json |
|---|---|
| 发送间隔最小 | `danmaku.send_interval_min_seconds` |
| 发送间隔最大 | `danmaku.send_interval_max_seconds` |
| 前缀 | `danmaku.prefix` |
| 后缀 | `danmaku.suffix` |
| 最大字数 | `danmaku.max_length` |
| 最小字数 | `danmaku.min_length` |
| 删除末尾句号 | `danmaku.strip_period` |
| 试运行 | `dry_run` |
| 直播间号 | `room_id` |
| 能量阈值百分比 | `vad.energy_threshold`（INI 填整数 5，内部存 0.05） |
| 提示词 | `translation.system_prompt`（`@文件` 表示读取文件） |
| 上下文轮数 | `translation.context_turns` |
| 模型 | `translation.model` |

规则：

- 文件不存在 → 首次启动从 `用户设置.example.ini` 复制一份；复制失败则全部使用 `config.json` 的值，不报错。
- 某一项写错（例如字数不是数字、最大间隔小于最小间隔）→ 启动时弹窗指出是哪一项，并退出，避免带错运行。
- 中文键名固定，不要改键名，只改等号右边的值。
- 修改后重启 `DanmakuBot.bat` 生效；不做热加载，避免直播中途行为突变。
- API Key 不放在这个文件里；放在 `config.json` 或环境变量 `DEEPSEEK_API_KEY`。
- `提示词 = @提示词.txt`：首次启动若 `提示词.txt` 不存在，从 `提示词.example.txt` 复制；提示词文件必须是 UTF-8，可自由换行。
- 旧的 `能量阈值` 键已改名为 `能量阈值百分比`；旧键会被忽略并在日志里提示，避免把 `0.05` 当成 `0.05%`。
- `能量阈值百分比` 只存整数；如果写了小数（如 40.6），启动时按四舍五入取整（41%）。
- 根目录存在 `{room_id}术语表.txt` 时自动追加到提示词；每行 `日文 中文`，`#` 开头为注释。

### 7.3 配置规则

- `room_id` 与 `room_url` 至少填一个；两者都有时以 `room_id` 为准。
- `expected_uid` / `expected_uname`：小号身份校验。留空则首次登录成功后要求人工确认，并自动写入；填写后每次启动必须匹配。
- `send_interval_min_seconds` / `send_interval_max_seconds`：任意两条弹幕之间的随机间隔，默认 2.0~3.0 秒；`max` 必须大于等于 `min`。
- `api_key` 为空时启动报错并弹窗；也可以在环境变量 `DEEPSEEK_API_KEY` 中提供（优先使用环境变量，避免写进配置文件）。
- `dry_run` 默认 `true`；用户明确改成 `false` 才会真实发送。
- `keep_waiting=false`：下播后退出；`true`：下播后继续等下一场（本期默认关闭）。
- `max_wait_for_live_seconds`：启动后一直没开播的等待上限，默认 2 小时。
- 所有时间单位为秒，除非字段名写明 `_ms`。
- `room_id`：开发/测试用 24481463，正式用 21399689；切换只改这一项（`用户设置.ini` 的“直播间号”）。
- 配置修改后重启生效；不做热加载。

### 7.4 设置窗口（`DanmakuBot.bat`）

- 技术：Python 自带 Tkinter，不新增依赖；`pythonw.exe` 启动，不弹黑框。
- 读写真实文件：`用户设置.ini`、`提示词.txt`、`{房间号}术语表.txt`、`config.json` 的 `translation.api_key`；**不读写 `.example` 模板**。
- 分页：运行（直播间号/试运行/发送账号）、弹幕（间隔/前后缀/字数/删句号）、识别（能量阈值百分比）、翻译（模型/上下文/API Key/提示词）、术语表。
- 发送账号：只显示 `config.json` 的 `expected_uname`/`expected_uid`，不读取或显示 `credential.json`；点“更换账号（扫码）”启动 `change_account.bat`（新控制台），完成后自动刷新。
- INI 用按行更新，保留注释、空行和未知项；缺的键补进对应段。
- 顶部横幅实时显示“试运行：只翻译”或“真实发送：会发弹幕”；`试运行=否` 保存时二次确认。
- API Key 掩码显示；为空时提醒可能无法启动。
- 提示词支持多行编辑和“恢复默认”；原提示词写在 INI 里时，保存后迁到 `提示词.txt` 并改为 `@提示词.txt`。
- 换房间号时，保存术语表前询问写到新房间还是旧房间。
- 保存后可点击“启动机器人”直接运行；有未保存修改时先询问是否保存，真实发送模式再次确认。

---

## 8. 状态机

```
[启动]
  → 配置/锁/日志
  → 凭据校验
      ├─ 无效 → 扫码登录（等待）
      └─ 有效
  → ASR 子进程启动
  → [等待开播] --live_status=1--> [运行中]
        │                              │
        │ 超过等待上限                  │ live_status=0 持续 10 分钟
        ▼                              ▼
     [退出 0]                       [退出 0]

[运行中]
  ├─ ffmpeg 断流 → 重连（最多 5 次）
  ├─ ASR 卡死 → 重启子进程
  ├─ 发送认证错误 → 暂停 + 弹窗 → [退出 3]
  └─ Ctrl+C → 清理 → [退出 0]
```

---

## 9. 依赖与环境

### 9.1 主程序虚拟环境（轻量）

在 `E:\BiliLiveAutoTL\.venv` 中安装：

```
bilibili-api-python>=17.4.0
httpx
aiohttp
openai>=1.0
numpy
imageio-ffmpeg
winotify
qrcode
pillow
```

> `numpy` 很小；不要在主环境安装 torch/funasr。

### 9.2 ASR 子进程环境（复用现有，不安装）

- Python：`E:\LiveTranslate\.venv\Scripts\python.exe`
- 已具备：torch 2.9.1+cu126、funasr 1.4.16、numpy。
- 模型：`E:\LiveTranslate\models\modelscope\models\iic--SenseVoiceSmall`
- 不向该环境写入任何文件/包。

### 9.3 ffmpeg

- 优先 `imageio_ffmpeg.get_ffmpeg_exe()` 返回的二进制。
- 如果 `config.ffmpeg_path` 非空，使用指定路径。
- 两者都不可用 → 启动时报错并弹窗。

### 9.4 网络

- 访问 B站 API、直播流、DeepSeek API。
- 需要允许 Python/ffmpeg 出站；不使用系统代理时，走系统默认。
- 如使用代理，遵循系统环境变量（不硬编码代理）。

---

## 10. 项目结构

```
E:\BiliLiveAutoTL\
├─ DanmakuBot.bat
├─ login.bat
├─ init_config.bat              (调用 tools/init_config.py)
├─ requirements.txt
├─ config.example.json
├─ config.json                 (运行时生成，含密钥，gitignore)
├─ 用户设置.example.ini         (带中文注释的模板)
├─ 用户设置.ini                 (日常修改，UTF-8 BOM/CRLF，gitignore)
├─ README.md
├─ docs/
│  └─ superpowers/specs/
│     └─ 2026-10-19-bili-live-auto-translate-design.md
├─ src/
│  ├─ main.py                  入口/生命周期
│  ├─ config.py                配置读取与校验
│  ├─ lock.py                  单实例锁
│  ├─ logging_setup.py         日志
│  ├─ notifier.py              Windows 弹窗
│  ├─ login.py                 扫码登录
│  ├─ credential_store.py      凭据读写
│  ├─ room_monitor.py          开播检测
│  ├─ stream_source.py         取流地址 + ffmpeg
│  ├─ vad.py                   能量 VAD
│  ├─ asr_client.py            与子进程通信
│  ├─ asr_worker.py            子进程（用现有 venv 运行）
│  ├─ translator.py            DeepSeek 翻译
│  ├─ text_split.py            断句/格式（参考 sender_server 规则）
│  ├─ danmaku_sender.py        B站发送队列
│  ├─ transcript_logger.py     译文记录
│  ├─ watchdog.py              组件看门狗
│  └─ sleep_guard.py           防睡眠
├─ tools/
│  ├─ init_config.py           复制配置模板（避免 .bat 中文文件名）
│  ├─ asr_smoke.py             人工验证 SenseVoice
│  └─ spike_send_danmaku.py    Milestone 0 验证脚本
├─ tests/
│  ├─ test_config.py
│  ├─ test_text_split.py
│  ├─ test_logging_setup.py
│  ├─ test_lock.py
│  ├─ test_notifier.py
│  ├─ test_credential_store.py
│  ├─ test_asr_client.py
│  ├─ test_stream_source.py
│  ├─ test_vad.py
│  ├─ test_translator.py
│  ├─ test_danmaku_sender.py
│  ├─ test_room_monitor.py
│  ├─ test_transcript_logger.py
│  ├─ test_watchdog.py
│  ├─ test_sleep_guard.py
│  └─ test_main.py
└─ data/                       (运行时生成，gitignore)
   ├─ credential.json
   ├─ logs/
   ├─ transcripts/
   └─ bot.lock
```

---

## 11. 测试与验收

### 11.1 单元测试

- 断句：40 字上限、标点优先、括号、两段/三段、空文本。
- 配置：缺 `api_key`、缺房间号、非法 URL、默认值。
- 账号身份：`expected_uid` 不匹配时拒绝启动（用模拟凭据）。
- VAD：合成的静音 + 正弦波/语音样本，验证切句边界。
- 队列：限速、去重、过期丢弃、队列满丢最旧。
- 凭据：日志中不出现 Cookie/Key（用假值断言）。

### 11.2 集成测试（不发送）

- `dry_run=true`，用一段本地录制的直播音频作为输入（`--input-file` 调试参数），验证：
  - ffmpeg 读取/解码；
  - VAD 切句；
  - ASR 文本；
  - 翻译；
  - 断句与日志；
  - 不调用发送 API。
- 用真实直播流跑 10 分钟，观察延迟、内存、日志。

### 11.3 真机验收（用户在场）

- 开发阶段在测试房间 24481463 实际发送 3~5 条；正式验收在 21399689 再发 3~5 条。确认：
  - 内容正确、无截断、无重复；
  - 任意相邻两条弹幕（不管是不是同一句的分段）间隔 2~3 秒；
  - 发送频率不触发限制；
  - 用户能在直播间看到。
- 验证 Windows 弹窗：开播/下播/登录失效（可模拟）。
- 验证下播 10 分钟后自动退出。
- 验证单实例、Ctrl+C 正常退出。
- 验证 `E:\LiveTranslate` 与 `E:\BiliDanmakuBridge` 下没有任何文件被修改（记录测试前后 mtime/哈希）。

### 11.4 验收指标

- 延迟测量口径：从 **VAD 判定一句话说完（speech end）** 到 **发送 API 返回成功**。
  - 目标：中位数 ≤ 4 秒，p90 ≤ 8 秒（这是目标，不是硬性验收门槛）。
  - 另外记录“从说话开始算”的延迟，但长句（语速慢/句子长）超过 6 秒不视为失败；不允许为了赶时间发送半句。
- 连续运行 2 小时：内存无持续增长；无重复发送；无崩溃。
- 断流后 30 秒内自动恢复。
- 登录失效时 5 秒内弹窗。
- 试运行模式确实零发送。

---

## 12. 风险与对策

| 风险 | 影响 | 对策 |
|---|---|---|
| B站非官方 API 失效/改版 | 发不出弹幕 | **首要风险**：Milestone 0 先实测 API 发送；失败就停下来重新评估，不要在未验证前投入完整管线；保留现有油猴方案 |
| `bilibili-api-python` 上游已关停/不可安装 | 整个发送模块不可用 | 锁定可用的 fork/版本；Milestone 0 验证；失败则改回浏览器方案或自研协议（需用户重新拍板） |
| 小号被禁言/封号 | 无法发送 | 小号、低频率、不刷屏；连续失败立即停 |
| Cookie 过期 | 启动/中途失效 | 启动校验 + 弹窗 + `login.bat` |
| 直播流地址变化 | 拉不到音频 | 每次重连重新取地址；退避重试 |
| BGM/游戏音效误触发 | 翻译无关内容 | 能量 VAD 阈值可调；与现有方案一致，无法完全消除 |
| ASR 模型加载失败/显存不足 | 无法识别 | CUDA 失败退回 CPU；弹窗 |
| 翻译 API 超时/限流 | 延迟/丢句 | 15 秒超时、重试 1 次、连续失败暂停 |
| 程序未启动/电脑睡眠 | 整场没有弹幕 | 用户手动启动；运行期防睡眠；弹窗日志 |
| 与现有方案同时运行 | 双份翻译 | 文档约定 + README 醒目提示 |
| 日志泄露密钥 | 账号风险 | 统一脱敏；不打印请求头；日志级别默认 INFO |
| 磁盘增长 | 空间不足 | 日志轮转；译文按天保留 30 天 |

---

## 13. 留给实现者的决定（Builder calls）

这些是实现细节，设计文档不替实现者做死；实现者可以按常识决定并在代码注释里说明：

1. 主程序虚拟环境用 `uv` 还是 `venv`；包版本锁定方式。
2. `winotify` 还是 PowerShell Toast 作为首选。
3. ASR 子进程的 TCP 协议细节（端口选择、超时、重连）。
4. SenseVoice 标签清理的具体正则（按模型实际输出调整）。
5. 能量 VAD 的具体实现（RMS 还是平均绝对值；是否做噪声底自适应）。
6. `init_config.py` 是否从现有 `user_settings.json` 只读预填 API Key（不修改原文件）。
7. 日志/译文的保留天数是否按 30 天。
8. ffmpeg 低延迟参数在某些流上是否要关闭。
9. 试运行模式的调试输入文件参数（`--input-file`）是否保留。
10. 是否增加一个 `status.html` 本地只读状态页（本期非目标，可后续）。
11. `用户设置.ini` 的解析用标准库 `configparser`（推荐）还是手写 key=value；中文键名到内部字段的映射表放在 `config.py`。

---

## 14. 实施顺序建议（不是正式计划）

0. **Milestone 0（硬门槛）**：在现有环境安装 `bilibili-api-python`，用小号扫码登录，调用 `LiveRoom(24481463).send_danmaku` 在**测试房间**发一条测试弹幕，确认 API 路径真的可用。**失败就停在这里**，先和用户重新定方案；不要在未验证发送路径前写完整管线。
1. 骨架：`config.json` + `用户设置.ini`、日志、单实例、通知、凭据存储。
2. 扫码登录 + 账号身份校验 + 房间状态轮询。
3. 取流 + ffmpeg + VAD（先用本地文件/静音测试）。
4. ASR 子进程 + 翻译（dry-run，写译文记录）。
5. 断句 + 发送队列 + API 发送（先用 dry-run，再小号实测 3~5 条）。
6. 看门狗、重连、退出逻辑、Windows 弹窗。
7. 用真实直播跑 2 小时，观察延迟/内存/重复。
8. 交付 README：怎么启动、怎么重新登录、怎么改阈值、怎么切回现有方案。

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
- 用户能在 `用户设置.ini` 里修改发送间隔、弹幕前缀/后缀、字数上限、试运行开关，重启后生效。
- 用户双击 `DanmakuBot.bat`，程序启动并弹窗提示状态。
- 主播开播后，机器人自动拉流并开始发送翻译弹幕。
- 弹幕格式、长度、分段、去重、限速符合本文档。
- 下播 10 分钟后程序自动退出。
- 登录失效、连续发送失败、管线异常时，用户能在 Windows 弹窗看到。
- 发送连续失败会暂停/退出并弹窗，不会静默空转。
- 试运行模式零发送。
- 现有两套程序的文件和运行状态没有被修改。
- 连续运行 2 小时无崩溃、无重复、无明显内存增长。
- README 能让用户在忘记步骤时独立启动和重新登录。
