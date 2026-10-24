# BiliLiveAutoTL 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 一个只服务一个 B站直播间的独立同传机器人（正式 21399689，开发/测试 24481463）：手动启动后自动拉直播流音频、本地日语 ASR、DeepSeek 翻译、小号通过 B站 API 发弹幕，全程无人操作；不改动现有 LiveTranslate / BiliDanmakuBridge。

**Architecture:** 主程序用轻量虚拟环境（`bilibili-api-python`、`openai`、`numpy`、`imageio-ffmpeg`、`winotify`）；ASR 用子进程复用 `E:\LiveTranslate\.venv` 里的 FunASR/Torch 和 SenseVoice 模型，通过 localhost TCP 通信。音频由 ffmpeg 直接拉直播流，VAD 切句后依次走 ASR、翻译、发送队列。

**Tech Stack:** Python 3.12、asyncio、bilibili-api-python 17.4.x、openai、numpy、imageio-ffmpeg、winotify、pytest + pytest-asyncio。

**Spec:** `E:\BiliLiveAutoTL\docs\superpowers\specs\2026-10-19-bili-live-auto-translate-design.md`

## Global Constraints

- 项目根目录：`E:\BiliLiveAutoTL`。**绝不修改** `E:\LiveTranslate` 或 `E:\BiliDanmakuBridge` 下的任何文件。
- 单直播间：正式 `room_id=21399689`，开发/测试用 `24481463`；代码只从配置读取房间号，不写死。小号发送；手动启动；不用任务计划程序/服务。
- 默认 `dry_run=true`；只有 Task 0 的 API 测试和用户在场的最终验收允许真实发送。
- 弹幕：`【】`、含括号最多 40 个汉字、正文最少 2 字、删末尾 `。`/`．`、任意两条之间随机 2.0~3.0 秒。
- 任何日志、控制台输出、异常信息中都不得出现 API Key、Cookie、SESSDATA、bili_jct。
- ASR 子进程只读使用 `E:\LiveTranslate\.venv\Scripts\python.exe` 和模型 `E:\LiveTranslate\models\modelscope\models\iic--SenseVoiceSmall`，不向该环境安装/写入任何东西。
- `bilibili-api-python` 使用 17.4.x；Milestone 0 未通过前不得继续实现发送链路。
- 所有测试不访问网络、不发送真实弹幕；用 fake client/server/clock。
- 每个任务结束前必须跑通对应测试并提交；测试命令：
  `.venv\Scripts\python.exe -m pytest -q`
- 代码/注释用中文解释关键决策；标识符用英文；文件编码 UTF-8。
- Windows 10；使用 `msvcrt`、`ctypes`、`winotify`；不引入浏览器、Selenium、Playwright、GUI 框架。

## Review Focus

1. **B站 API 发送是否真的可用**：Task 0 硬门槛；Task 10/11 的 fake 测试只验证队列逻辑，不能替代 Task 0。
2. **扫错账号（大号）**：Task 5 必须覆盖 `expected_uid`/`expected_uname` 不匹配时拒绝启动。
3. **BGM/噪声导致 VAD 误切、长句切不准**：Task 8 用合成音频覆盖静音、短音、长音、预卷。
4. **`用户设置.ini` 写错（中文键、非数字、max<min）**：Task 1 必须给出明确字段名并退出，不能静默用错值。
5. **断流/下播/短暂离线**：Task 7/12 覆盖 ffmpeg 退出重连、离线宽限、等待上限。

---

### Task 0: Milestone 0 — 验证 B站 API 真的能发直播弹幕

**Files:**
- Create: `.gitignore`
- Create: `tools/spike_send_danmaku.py`
- Create: `data/`（运行时目录，gitignore）
- Create: `docs/superpowers/specs/milestone0-result.md`（验证结果记录）

**Interfaces:**
- Produces: `data/credential.json`（小号凭据，gitignore）、已验证可用的库版本；Task 5 复用。
- Produces: `docs/superpowers/specs/milestone0-result.md`，记录成功/失败、库版本、错误信息（不含 Cookie/Key）。

- [ ] **Step 1: 初始化目录和 git**

```bash
cd /d E:\BiliLiveAutoTL
git init
```

`.gitignore` 至少包含：
```
.venv/
data/
config.json
用户设置.ini
__pycache__/
.pytest_cache/
*.pyc
```

- [ ] **Step 2: 创建主虚拟环境并安装发送依赖**

```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -U pip
.venv\Scripts\python.exe -m pip install "bilibili-api-python==17.4.2" qrcode pillow qrcode-terminal
```

- [ ] **Step 3: 写一次性验证脚本 `tools/spike_send_danmaku.py`**

脚本只做四件事：
1. `--room 24481463`（测试房间；正式房间 21399689 在最终验收时再测）；
2. 如果 `data/credential.json` 不存在，用 `bilibili_api.login_v2.QrCodeLogin(QrCodeLoginChannel.TV)` 扫码（Web 端在当前库 17.4.2 拿不到 SESSDATA，TV 端可用），终端打印二维码并保存 `data/login_qr.png`，成功后把凭据写入 `data/credential.json`；文件至少包含 `sessdata`、`bili_jct`、`buvid3`、`dedeuserid`、`uid`、`uname`，供 Task 5 复用；
3. 用 `live.LiveRoom(room_display_id=<--room 参数>, credential=cred)` 调 `send_danmaku`，内容 `【API测试】你好`；
4. 打印返回结果，成功退出 0，失败退出 1。

库的具体二维码 API 以安装版本为准；**唯一不能变的目标是 `LiveRoom.send_danmaku` 成功发出这一条**。

- [ ] **Step 4: 运行验证（需要用户在场扫码）**

```bat
.venv\Scripts\python.exe tools\spike_send_danmaku.py --room 24481463
```

用户在测试房间 24481463 确认看到 `【API测试】你好`；正式房间 21399689 在最终验收时再测。

- [ ] **Step 5: 记录结果并提交**

成功：写 `docs/superpowers/specs/milestone0-result.md`，记录“成功、库版本、发送时间”；提交脚本和记录（不提交 `data/`）。

失败：写清楚错误码/错误信息（不含敏感信息），**停止，不进入 Task 1**，回来和用户重新定方案。

```bash
git add .gitignore tools/spike_send_danmaku.py docs/superpowers/specs/milestone0-result.md
git commit -m "spike: verify bilibili live danmaku send path"
```

---

### Task 1: 项目骨架 + 双层配置

**Files:**
- Create: `requirements.txt`, `requirements-dev.txt`
- Create: `config.example.json`, `用户设置.example.ini`
- Create: `src/__init__.py`, `src/config.py`
- Create: `tests/test_config.py`
- Create: `pytest.ini`

**Interfaces:**
- Produces: `load_config(base_dir: Path) -> dict`
- Produces: `ConfigError(Exception)`，属性 `field: str`、`message: str`
- Produces: `redact_config(cfg: dict) -> dict`
- Produces: `USER_SETTING_MAP: dict[str, tuple[str, str, type]]`（中文键 → 内部路径 + 类型）

- [ ] **Step 0: 创建依赖清单并安装**

`requirements.txt`：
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

`requirements-dev.txt`：
```
-r requirements.txt
pytest
pytest-asyncio
```

```bat
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

`pytest.ini`：
```ini
[pytest]
asyncio_mode = auto
testpaths = tests
```

- [ ] **Step 1: 写失败的测试 `tests/test_config.py`**

测试至少覆盖：
```python
def test_loads_defaults(tmp_path): ...
def test_user_ini_overrides_interval_prefix_and_dry_run(tmp_path): ...
def test_rejects_max_interval_less_than_min(tmp_path): ...
def test_rejects_non_numeric_chinese_setting(tmp_path): ...
def test_unknown_ini_key_is_ignored_with_warning(tmp_path): ...
def test_redact_config_hides_api_key(): ...
def test_missing_api_key_raises(tmp_path): ...
```

关键断言：
- 默认 `cfg["danmaku"]["send_interval_min_seconds"] == 2.0`、`max == 3.0`。
- 写入 `发送间隔最小 = 1.5` 后覆盖为 `1.5`。
- `发送间隔最小 = 4`、`发送间隔最大 = 3` → `ConfigError.field == "发送间隔最小"`。
- `最大字数 = 很多` → `ConfigError.field == "最大字数"`。
- `redact_config` 后 `api_key` 变为 `"***"`。
- 缺少 `translation.api_key` 且环境变量为空 → `ConfigError.field == "translation.api_key"`。

- [ ] **Step 2: 运行测试确认失败**

```bat
.venv\Scripts\python.exe -m pytest tests\test_config.py -v
```
预期：`ModuleNotFoundError: No module named 'src.config'` 或函数不存在。

- [ ] **Step 3: 实现 `src/config.py`**

- `DEFAULTS` 完整照抄设计文档 §7.1 的结构。
- `load_config(base_dir)`：
  1. 读 `config.json`，不存在则读 `config.example.json`；
  2. 读 `用户设置.ini`（不存在则从 `用户设置.example.ini` 复制；仍失败则跳过）；
  3. 用 `configparser.ConfigParser(interpolation=None)`，`encoding="utf-8-sig"`；
  4. 按 `USER_SETTING_MAP` 覆盖；`是/否` → bool；数字用 `float/int`；
  5. `validate_config`；返回 dict。
- `validate_config`：
  - `room_id` 必须 > 0；
  - `send_interval_max >= send_interval_min > 0`；
  - `max_length >= min_length > 0`；
  - `api_key` 或 `DEEPSEEK_API_KEY` 至少一个非空；
  - `expected_uid` 为 int（0 表示未设置）。
- `redact_config`：递归把键名含 `key`、`cookie`、`sessdata`、`bili_jct` 的值替换为 `"***"`。
- 中文键映射（至少）：发送间隔最小、发送间隔最大、前缀、后缀、最大字数、最小字数、删除末尾句号、试运行、直播间号、能量阈值、模型。

- [ ] **Step 4: 运行测试确认通过**

```bat
.venv\Scripts\python.exe -m pytest tests\test_config.py -v
```

- [ ] **Step 5: 提交**

```bash
git add requirements.txt requirements-dev.txt config.example.json 用户设置.example.ini src/config.py src/__init__.py tests/test_config.py pytest.ini
git commit -m "feat: add two-layer configuration loader"
```

---

### Task 2: 弹幕文本格式化与断句

**Files:**
- Create: `src/text_split.py`
- Create: `tests/test_text_split.py`

**Interfaces:**
- Produces: `format_texts(text: str, *, prefix: str, suffix: str, max_length: int, min_length: int, strip_period: bool) -> list[str]`

- [ ] **Step 1: 写失败的测试**

覆盖：
```python
def test_short_text_adds_brackets(): ...
def test_strips_trailing_period_only(): ...          # 世界。 -> 世界；句中。保留
def test_too_short_returns_empty(): ...
def test_long_text_splits_at_strong_punctuation(): ...
def test_long_text_splits_at_weak_punctuation_when_no_strong(): ...
def test_long_text_hard_cuts_without_punctuation(): ...
def test_each_part_with_brackets_is_within_max_length(): ...
def test_empty_prefix_and_suffix_supported(): ...
def test_closing_brackets_stay_with_previous_part(): ...
```

关键断言：每个返回段 `len(part) <= max_length`；段数与内容完整；不丢字。

- [ ] **Step 2: 运行确认失败**

```bat
.venv\Scripts\python.exe -m pytest tests\test_text_split.py -v
```

- [ ] **Step 3: 实现 `src/text_split.py`**

复用现有 `sender_server.py` 的规则（复制，不 import）：
- 强标点 `。！？!?；;…`，弱标点 `，,、`；
- 收尾符号 `」』）】》〉”’"'` 跟随前一段；
- 先过 `min_length`，再删末尾句号；
- 每段自带前后缀；`max_length=0` 表示不限。

- [ ] **Step 4: 运行通过并提交**

```bat
.venv\Scripts\python.exe -m pytest tests\test_text_split.py -v
git add src/text_split.py tests/test_text_split.py
git commit -m "feat: add danmaku text splitting"
```

---

### Task 3: 日志与单实例锁

**Files:**
- Create: `src/logging_setup.py`, `src/lock.py`
- Create: `tests/test_logging_setup.py`, `tests/test_lock.py`

**Interfaces:**
- Produces: `setup_logging(data_dir: Path, cfg: dict) -> logging.Logger`
- Produces: `SingleInstanceLock(path: Path)`，`acquire() -> bool`、`release()`、上下文管理器
- Produces: `RedactFilter(logging.Filter)`

- [ ] **Step 1: 写失败的测试**

```python
def test_log_file_created(tmp_path): ...
def test_redact_filter_masks_api_key_and_cookie(caplog): ...
def test_second_lock_fails_until_released(tmp_path): ...
```

关键断言：日志中 `sk-`、`SESSDATA=`、`bili_jct=` 不出现；第二个锁 `acquire()` 返回 False，释放后可重新获取。

- [ ] **Step 2: 运行确认失败**

```bat
.venv\Scripts\python.exe -m pytest tests\test_logging_setup.py tests\test_lock.py -v
```

- [ ] **Step 3: 实现**

- `setup_logging`：`RotatingFileHandler(data_dir/"logs"/"autotl_YYYYMMDD.log", maxBytes, backupCount)` + 控制台；`RedactFilter` 用正则替换常见密钥模式。
- `SingleInstanceLock`：Windows `msvcrt.locking(fd, LK_NBLCK, 1)`；保持文件句柄打开；`release` 解锁并关闭；`__enter__/__exit__`。
- 非 Windows 环境用 `portalocker` 不在依赖内；本工具只支持 Windows，测试用 `pytest.mark.skipif(sys.platform != "win32")`。

- [ ] **Step 4: 运行通过并提交**

```bat
.venv\Scripts\python.exe -m pytest tests\test_logging_setup.py tests\test_lock.py -v
git add src/logging_setup.py src/lock.py tests/test_logging_setup.py tests/test_lock.py
git commit -m "feat: add logging redaction and single-instance lock"
```

---

### Task 4: Windows 弹窗通知

**Files:**
- Create: `src/notifier.py`
- Create: `tests/test_notifier.py`

**Interfaces:**
- Produces: `Notifier(cfg: dict, backend=None)`
- Produces: `Notifier.notify(event: str, title: str, message: str) -> None`
- Produces: `class ToastBackend(Protocol): def show(self, title: str, message: str, duration: str) -> None`

- [ ] **Step 1: 写失败的测试**

```python
class FakeBackend:
    def __init__(self): self.calls = []
    def show(self, title, message, duration): self.calls.append((title, message))

def test_sends_toast(): ...
def test_dedupes_same_event_within_5_minutes(): ...
def test_disabled_does_nothing(): ...
def test_backend_failure_falls_back_to_powershell(monkeypatch): ...
```

- [ ] **Step 2: 运行确认失败**

```bat
.venv\Scripts\python.exe -m pytest tests\test_notifier.py -v
```

- [ ] **Step 3: 实现**

- `WinotifyBackend`：`winotify.Notification(app_id="BiliLiveAutoTL", title=..., msg=..., duration=cfg["notify"]["duration"])`。
- `PowerShellBackend`：用 `subprocess.run` 调 PowerShell toast（`Windows.UI.Notifications`），失败只写日志。
- `Notifier`：事件白名单、5 分钟去重（按 event）、禁用开关；后端失败自动退回 PowerShell，不抛异常。

- [ ] **Step 4: 运行通过并提交**

```bat
.venv\Scripts\python.exe -m pytest tests\test_notifier.py -v
git add src/notifier.py tests/test_notifier.py
git commit -m "feat: add Windows toast notifier"
```

---

### Task 5: 凭据存储、扫码登录、账号身份校验

**Files:**
- Create: `src/credential_store.py`, `src/login.py`
- Create: `login.bat`
- Create: `tests/test_credential_store.py`

**Interfaces:**
- Produces: `load_credential_data(path: Path) -> dict | None`
- Produces: `save_credential_data(path: Path, data: dict) -> None`
- Produces: `check_identity(data: dict, expected_uid: int, expected_uname: str) -> None`，失败抛 `LoginError`
- Produces: `ensure_login(cfg: dict, notifier, interactive: bool = True) -> Credential`
- Produces: `LoginError(Exception)`

- [ ] **Step 1: 写失败的测试**

```python
def test_save_load_roundtrip(tmp_path): ...
def test_missing_file_returns_none(tmp_path): ...
def test_expected_uid_mismatch_raises(tmp_path): ...
def test_expected_uname_mismatch_raises(tmp_path): ...
def test_expected_uid_zero_skips_check(tmp_path): ...
```

- [ ] **Step 2: 运行确认失败**

```bat
.venv\Scripts\python.exe -m pytest tests\test_credential_store.py -v
```

- [ ] **Step 3: 实现**

- `credential_store.py`：JSON 读写，文件权限尽量收紧；`check_identity` 比对 `uid`/`uname`；错误信息不包含 Cookie。
- `login.py`：
  - 读现有凭据 → 构造 `Credential` → `check_valid()`；
  - 无效：`QrCodeLogin(QrCodeLoginChannel.TV)` 扫码（网页端 Web 在当前库 17.4.2 拿不到 SESSDATA，2026-10-19 已实测），终端打印二维码 + 保存 `data/login_qr.png`；
  - 登录后拉取用户信息，若 `expected_uid`/`uname` 为 0/空：打印“当前登录：昵称（UID）”，要求输入 `yes` 确认，并把值写回 `config.json`（仅这两项）；
  - 不匹配：弹窗 + `LoginError`。
- `login.bat`：`.venv\Scripts\python.exe src\login.py --login-only`。

- [ ] **Step 4: 运行通过并提交**

```bat
.venv\Scripts\python.exe -m pytest tests\test_credential_store.py -v
git add src/credential_store.py src/login.py login.bat tests/test_credential_store.py
git commit -m "feat: add credential store and small-account identity check"
```

---

### Task 6: ASR 子进程与客户端

**Files:**
- Create: `src/asr_worker.py`, `src/asr_client.py`
- Create: `tools/asr_smoke.py`
- Create: `tests/test_asr_client.py`

**Interfaces:**
- Produces: `AsrClient(host: str, port: int, timeout: float)`，`async transcribe(pcm: bytes) -> str`、`async ping()`、`async close()`
- Produces: `clean_sensevoice_text(raw: str) -> str`
- Produces: `start_asr_worker(cfg: dict) -> subprocess.Popen`
- 协议：请求 4 字节大端长度 + PCM int16；响应一行 JSON `{"ok": true, "text": "...", "language": "ja"}`；0 长度 = ping。

- [ ] **Step 1: 写失败的测试**

```python
async def test_transcribe_roundtrip_with_fake_server(): ...
async def test_worker_error_response_raises(): ...
async def test_timeout_raises(): ...
async def test_ping_roundtrip(): ...
def test_clean_sensevoice_text_strips_tags(): ...
```

关键断言：`clean_sensevoice_text("<|ja|><|NEUTRAL|><|Speech|><|woitn|>こんにちは") == "こんにちは"`。

- [ ] **Step 2: 运行确认失败**

```bat
.venv\Scripts\python.exe -m pytest tests\test_asr_client.py -v
```

- [ ] **Step 3: 实现**

- `asr_client.py`：`asyncio.open_connection`；按长度帧发送；读一行 JSON；超时 `asyncio.wait_for`；错误转 `AsrError`。
- `asr_worker.py`：
  - `--model`、`--device`、`--port`；
  - 先把模型根目录解析到 `snapshots/*` 快照；
  - `AutoModel(model=snapshot, device=..., disable_update=True, trust_remote_code=True, hub="ms")`；不要传 `fp16=True`（fbank 是 float32，会和半精度权重 dtype 冲突）；
  - 加载后打印 `READY <port>`；
  - 每请求调 `model.generate(input=audio_float32, language="ja", use_itn=True, batch_size_s=60)`；
  - 清理标签；返回 JSON。
- `tools/asr_smoke.py`：读一个 16k 单声道 PCM/WAV 文件，启动 worker，打印识别结果（用于人工验证模型，不强制）。

- [ ] **Step 4: 运行通过并提交**

```bat
.venv\Scripts\python.exe -m pytest tests\test_asr_client.py -v
git add src/asr_worker.py src/asr_client.py tools/asr_smoke.py tests/test_asr_client.py
git commit -m "feat: add SenseVoice ASR worker and client"
```

---

### Task 7: 直播流取址与 ffmpeg 音频读取

**Files:**
- Create: `src/stream_source.py`
- Create: `tests/test_stream_source.py`

**Interfaces:**
- Produces: `build_ffmpeg_cmd(ffmpeg: str, url: str, audio_cfg: dict) -> list[str]`
- Produces: `async def iter_pcm_chunks(proc: asyncio.subprocess.Process, chunk_bytes: int) -> AsyncIterator[bytes]`
- Produces: `async def get_audio_url(room, credential) -> str`

- [ ] **Step 1: 写失败的测试**

```python
def test_ffmpeg_cmd_is_audio_only_and_low_latency(): ...
def test_ffmpeg_cmd_without_low_latency_omits_flags(): ...
def test_get_audio_url_prefers_dash_audio(): ...
def test_get_audio_url_falls_back_to_flv(): ...
```

关键断言：命令包含 `-vn`、`-ac 1`、`-ar 16000`、`pipe:1`；低延迟时含 `-fflags nobuffer`。

- [ ] **Step 2: 运行确认失败**

```bat
.venv\Scripts\python.exe -m pytest tests\test_stream_source.py -v
```

- [ ] **Step 3: 实现**

- `build_ffmpeg_cmd`：按设计 §6.4 组装；`ffmpeg` 来自 `cfg["ffmpeg_path"]` 或 `imageio_ffmpeg.get_ffmpeg_exe()`。
- `get_audio_url`：用 `room.get_room_play_info()` 的返回结构，优先 `dash.audio[0].base_url`；否则取 FLV/HLS 的第一条；取不到抛 `StreamError`。
- `iter_pcm_chunks`：`await proc.stdout.readexactly(chunk_bytes)`；EOF 结束；不足一块时返回剩余。

- [ ] **Step 4: 运行通过并提交**

```bat
.venv\Scripts\python.exe -m pytest tests\test_stream_source.py -v
git add src/stream_source.py tests/test_stream_source.py
git commit -m "feat: add live stream audio source"
```

---

### Task 8: 能量 VAD

**Files:**
- Create: `src/vad.py`
- Create: `tests/test_vad.py`

**Interfaces:**
- Produces: `EnergyVad(cfg: dict)`，`feed(pcm: bytes) -> list[np.ndarray]`、`flush() -> list[np.ndarray]`
- 输入/输出：16kHz、单声道、s16le；输出 float32 `[-1, 1]`。

- [ ] **Step 1: 写失败的测试**

```python
def test_silence_emits_nothing(): ...
def test_short_tone_below_min_speech_is_dropped(): ...
def test_tone_then_silence_emits_one_utterance(): ...
def test_long_tone_splits_at_max_speech(): ...
def test_pre_roll_includes_audio_before_onset(): ...
def test_noise_below_threshold_is_ignored(): ...
```

用 numpy 生成 440Hz 正弦波和零数组；帧长 30ms；能量用 RMS。

- [ ] **Step 2: 运行确认失败**

```bat
.venv\Scripts\python.exe -m pytest tests\test_vad.py -v
```

- [ ] **Step 3: 实现**

- 维护 pre-roll 环形缓冲、当前语音缓冲、静音计数；
- RMS > `energy_threshold` 视为有声；
- 连续静音 `silence_seconds` 且语音长度 ≥ `min_speech_seconds` → 输出；
- 语音长度 ≥ `max_speech_seconds` → 强制输出；
- `flush()` 输出剩余语音；
- 不改变音频增益。

- [ ] **Step 4: 运行通过并提交**

```bat
.venv\Scripts\python.exe -m pytest tests\test_vad.py -v
git add src/vad.py tests/test_vad.py
git commit -m "feat: add energy VAD"
```

---

### Task 9: DeepSeek 翻译

**Files:**
- Create: `src/translator.py`
- Create: `tests/test_translator.py`

**Interfaces:**
- Produces: `Translator(cfg: dict, client=None)`，`async translate(text: str, context: list[tuple[str, str]]) -> str`
- Produces: `TranslationError(Exception)`、`TranslationAuthError(TranslationError)`
- Produces: `strip_trailing_period(text: str) -> str`

- [ ] **Step 1: 写失败的测试**

```python
async def test_translate_success_with_fake_client(): ...
async def test_context_turns_are_included(): ...
async def test_strips_trailing_period_only(): ...
async def test_empty_response_returns_empty(): ...
async def test_auth_error_raises_translation_auth_error(): ...
async def test_timeout_raises_translation_error(): ...
async def test_429_raises_transient_error(): ...
```

- [ ] **Step 2: 运行确认失败**

```bat
.venv\Scripts\python.exe -m pytest tests\test_translator.py -v
```

- [ ] **Step 3: 实现**

- 用 `openai.AsyncOpenAI(api_key=..., base_url=...)`；
- `thinking_style=deepseek` 时传 `extra_body={"thinking":{"type":"disabled"}}`；否则 deepseek-flash 可能返回空正文（2026-10-20 实测）；
- system prompt 来自 config；context 按 `context_turns` 追加 user/assistant；
- `timeout` 用 `asyncio.wait_for`；
- 401/403/无效模型 → `TranslationAuthError`；429/超时/5xx/网络 → `TranslationError`（429 带 `retry_after` 属性，主流程据此退避）；
- 后处理：strip、删末尾 `。`/`．`；空则返回 `""`。

- [ ] **Step 4: 运行通过并提交**

```bat
.venv\Scripts\python.exe -m pytest tests\test_translator.py -v
git add src/translator.py tests/test_translator.py
git commit -m "feat: add DeepSeek translator"
```

---

### Task 10: 弹幕发送队列（核心）

**Files:**
- Create: `src/danmaku_sender.py`
- Create: `tests/test_danmaku_sender.py`

**Interfaces:**
- Produces: `DanmakuSender(cfg: dict, send_func, notifier, *, rng=None, clock=None, sleep=None)`
- Produces: `async enqueue(text: str) -> None`、`async run() -> None`、`async stop() -> None`
- Produces: `exit_code: int`（0 正常，6 发送被限制）
- Produces: `SendAuthError(Exception)`、`SendTransientError(Exception)`
- `send_func(text: str) -> Awaitable[None]`，测试用 fake。

- [ ] **Step 1: 写失败的测试**

```python
async def test_enqueue_splits_long_text_in_order(): ...
async def test_interval_is_between_2_and_3_seconds(): ...
async def test_dedupe_same_text_within_15_seconds(): ...
async def test_queue_full_drops_oldest(): ...
async def test_dry_run_does_not_call_send_func(): ...
async def test_pipeline_age_drops_stale(): ...
```

用注入的 fake clock/sleep 记录发送时间；断言相邻发送间隔 `2.0 <= dt <= 3.0`；`dry_run` 时 `sent == []`。

- [ ] **Step 2: 运行确认失败**

```bat
.venv\Scripts\python.exe -m pytest tests\test_danmaku_sender.py -v
```

- [ ] **Step 3: 实现**

- `enqueue`：用 Task 2 的 `format_texts` 生成段，按顺序入 `asyncio.Queue`；超过 `max_queue` 丢最旧。
- `run`：单 worker；每次取消息，若与上条发送间隔不足，`await sleep(remain)`；间隔 `rng.uniform(min, max)`。
- 去重：字典记录 `text -> last_enqueue_time`，15 秒内跳过。
- 过期：消息带 `created_at`，超过 `max_pipeline_age_seconds` 丢弃。
- `dry_run`：不调用 `send_func`，写日志。
- 失败策略在 Task 11。

- [ ] **Step 4: 运行通过并提交**

```bat
.venv\Scripts\python.exe -m pytest tests\test_danmaku_sender.py -v
git add src/danmaku_sender.py tests/test_danmaku_sender.py
git commit -m "feat: add danmaku send queue"
```

---

### Task 11: 发送失败策略

**Files:**
- Modify: `src/danmaku_sender.py`
- Modify: `tests/test_danmaku_sender.py`

**Interfaces:**
- Consumes: Task 10 的 `DanmakuSender`、`SendAuthError`、`SendTransientError`
- Produces: `send_failure_count`、`cooldown_count` 状态，`exit_code` 置 6 表示停止

- [ ] **Step 1: 写失败的测试**

```python
async def test_auth_error_sets_exit_code_3_and_stops(): ...
async def test_five_transient_failures_enter_300s_cooldown(): ...
async def test_three_cooldowns_set_exit_code_6(): ...
async def test_success_resets_consecutive_failures(): ...
```

- [ ] **Step 2: 运行确认失败**

```bat
.venv\Scripts\python.exe -m pytest tests\test_danmaku_sender.py -v
```

- [ ] **Step 3: 实现**

- `SendAuthError`：`notifier.notify("auth_error", ...)`，`exit_code=3`，停止 worker。
- `SendTransientError`：重试 `retry_count` 次（1s/2s 退避）；仍失败累计；连续 5 条 → 进入 `send_failure_cooldown_seconds`（300s）冷却，通知“发送连续失败，暂停 5 分钟”；冷却后继续。
- 一场累计 3 次冷却 → `notifier.notify("send_stopped", ...)`，`exit_code=6`，停止。
- 成功发送会重置连续失败计数。

- [ ] **Step 4: 运行通过并提交**

```bat
.venv\Scripts\python.exe -m pytest tests\test_danmaku_sender.py -v
git add src/danmaku_sender.py tests/test_danmaku_sender.py
git commit -m "feat: add danmaku send failure policy"
```

---

### Task 12: 开播/下播状态机

**Files:**
- Create: `src/room_monitor.py`
- Create: `tests/test_room_monitor.py`

**Interfaces:**
- Produces: `RoomStateMachine(offline_exit_seconds: float)`
- Produces: `RoomStateMachine.update(is_live: bool, now: float) -> str`，返回 `"waiting" | "live" | "offline" | "exit"`
- Produces: `RoomMonitor(cfg, get_room_info, notifier, sleep=asyncio.sleep)`
- Produces: `async wait_for_live() -> bool`、`async wait_until_offline() -> None`

- [ ] **Step 1: 写失败的测试**

```python
def test_offline_to_live(): ...
def test_brief_offline_does_not_exit(): ...
def test_offline_after_grace_exits(): ...
def test_max_wait_for_live_exits(): ...
def test_room_api_errors_are_retried(): ...
```

关键断言：`RoomStateMachine(600).update(True, 0) == "live"`；`update(False, 10) == "offline"`；`update(False, 611) == "exit"`。

- [ ] **Step 2: 运行确认失败**

```bat
.venv\Scripts\python.exe -m pytest tests\test_room_monitor.py -v
```

- [ ] **Step 3: 实现**

- 纯状态机不依赖 I/O；`RoomMonitor` 只负责轮询和调用状态机。
- 轮询间隔 `poll_interval_seconds`；API 连续失败 5 次弹窗，30 分钟仍失败退出。
- 启动后 `max_wait_for_live_seconds` 内没开播 → `wait_for_live` 返回 False。

- [ ] **Step 4: 运行通过并提交**

```bat
.venv\Scripts\python.exe -m pytest tests\test_room_monitor.py -v
git add src/room_monitor.py tests/test_room_monitor.py
git commit -m "feat: add room live/offline state machine"
```

---

### Task 13: 译文记录

**Files:**
- Create: `src/transcript_logger.py`
- Create: `tests/test_transcript_logger.py`

**Interfaces:**
- Produces: `TranscriptLogger(data_dir: Path, session_ts: str)`
- Produces: `log(original: str, translation: str, sent: list[str]) -> None`
- Produces: `close() -> None`

- [ ] **Step 1: 写失败的测试**

```python
def test_writes_original_and_translation(tmp_path): ...
def test_does_not_write_secrets(tmp_path): ...
def test_rotates_by_session(tmp_path): ...
def test_removes_transcripts_older_than_retention(tmp_path): ...
```

期望格式：
```
[21:35:33] 原文：車が壊れた、最悪。
          译文：车坏了，糟透了。
          发送：【车坏了，糟透了】
```

- [ ] **Step 2: 运行确认失败**

```bat
.venv\Scripts\python.exe -m pytest tests\test_transcript_logger.py -v
```

- [ ] **Step 3: 实现**

- 文件 `data/transcripts/live_YYYYMMDD_HHMMSS.txt`，UTF-8；
- 追加写、行缓冲；
- 启动时清理超过 `logging.transcript_retention_days` 的旧文件；
- 不写 API Key/Cookie（调用方保证，logger 再加一次简单过滤）。

- [ ] **Step 4: 运行通过并提交**

```bat
.venv\Scripts\python.exe -m pytest tests\test_transcript_logger.py -v
git add src/transcript_logger.py tests/test_transcript_logger.py
git commit -m "feat: add transcript logger"
```

---

### Task 14: 看门狗与防睡眠

**Files:**
- Create: `src/watchdog.py`, `src/sleep_guard.py`
- Create: `tests/test_watchdog.py`, `tests/test_sleep_guard.py`

**Interfaces:**
- Produces: `Watchdog(notifier, interval=5.0)`，`register(name, is_alive, restart)`、`async run()`、`async stop()`
- Produces: `SleepGuard()`，`start()`、`stop()`

- [ ] **Step 1: 写失败的测试**

```python
async def test_watchdog_restarts_dead_component(): ...
async def test_watchdog_notifies_after_restart_failure(): ...
def test_sleep_guard_calls_set_thread_execution_state(monkeypatch): ...
def test_sleep_guard_restores_on_stop(monkeypatch): ...
```

- [ ] **Step 2: 运行确认失败**

```bat
.venv\Scripts\python.exe -m pytest tests\test_watchdog.py tests\test_sleep_guard.py -v
```

- [ ] **Step 3: 实现**

- `Watchdog`：每 `interval` 检查一次 `is_alive()`；死亡则调 `restart()`；连续 3 次重启失败 → 通知 + 停止。
- `SleepGuard`：`ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)`；`stop()` 恢复 `ES_CONTINUOUS`；用常量 `0x80000000`/`0x00000001`。

- [ ] **Step 4: 运行通过并提交**

```bat
.venv\Scripts\python.exe -m pytest tests\test_watchdog.py tests\test_sleep_guard.py -v
git add src/watchdog.py src/sleep_guard.py tests/test_watchdog.py tests/test_sleep_guard.py
git commit -m "feat: add watchdog and sleep guard"
```

---

### Task 15: 主流程编排与启动脚本

**Files:**
- Create: `src/main.py`
- Create: `DanmakuBot.bat`, `init_config.bat`
- Create: `tools/init_config.py`
- Create: `tests/test_main.py`

**Interfaces:**
- Produces: `@dataclass Deps`，字段：
  - `notifier`、`transcript`、`asr`、`translator`、`sender`
  - `room_monitor`、`audio_source`（`Callable[[], AsyncIterator[bytes]]`）
  - `sleep`（`Callable[[float], Awaitable[None]]`）
- Produces: `async run(config: dict, deps: Deps) -> int`

- [ ] **Step 1: 写失败的测试**

```python
async def test_dry_run_processes_one_utterance_and_exits(): ...
async def test_not_live_exits_after_max_wait(): ...
async def test_offline_after_grace_exits(): ...
async def test_auth_error_returns_3(): ...
async def test_translation_auth_error_returns_7(): ...
async def test_repeated_translation_failures_return_7(): ...
async def test_ffmpeg_reconnect_gives_up_after_5(): ...
```

用 fake 的 audio source 产出一段 PCM；fake ASR 返回“テスト”；fake translator 返回“测试”；fake sender 记录 `dry_run` 文本；断言日志/退出码。

- [ ] **Step 2: 运行确认失败**

```bat
.venv\Scripts\python.exe -m pytest tests\test_main.py -v
```

- [ ] **Step 3: 实现**

- 顺序：配置 → 锁 → 日志 → 凭据/登录 → ASR worker → 房间等待 → 管线 → 退出。
- 管线：ffmpeg chunks → VAD → ASR → 翻译（3 轮上下文）→ sender.enqueue。
- 背压：utterance/翻译队列满丢最旧；超过 30 秒丢弃。
- 翻译失败策略：`TranslationAuthError` → 弹窗 + 退出 7；普通失败连续 5 次 → 暂停 60 秒；一场累计 3 次 → 退出 7。
- ffmpeg 退出：直播还在则 1/2/4/8/16 秒退避重连，最多 5 次；仍失败 → 弹窗 + 退出 5。
- sender 的 `exit_code`（3/6）由主流程原样返回。
- `dry_run` 从 config 读取；启动弹窗提示。
- 开发阶段所有联调用测试房间 24481463；正式验收再切回 21399689。
- Ctrl+C：停止 ffmpeg、关闭 ASR、flush 日志、释放锁。
- `DanmakuBot.bat`：调用 `.venv\Scripts\python.exe src\main.py`，错误 `pause`。
- `init_config.bat` 调用 `tools/init_config.py`：复制 `config.example.json` → `config.json`，复制 `用户设置.example.ini` → `用户设置.ini`（不覆盖已有文件）。用 Python 做复制，避免中文文件名写进 .bat 的编码问题。

- [ ] **Step 4: 运行通过并提交**

```bat
.venv\Scripts\python.exe -m pytest tests\test_main.py -v
git add src/main.py DanmakuBot.bat init_config.bat tests/test_main.py
git commit -m "feat: add main orchestration"
```

---

### Task 16: README 与最终验收集

**Files:**
- Create: `README.md`
- Create: `docs/superpowers/specs/2026-10-19-acceptance-checklist.md`

- [ ] **Step 1: 写 README**

必须包含：
- 这是什么；与现有 LiveTranslate/BiliDanmakuBridge 的关系（并行、不同时开）
- 首次配置：`init_config.bat` → 填 API key → 运行 `login.bat` 扫码小号
- 日常启动：双击 `DanmakuBot.bat`
- 常用修改：`用户设置.ini` 的发送间隔、前缀/后缀、字数上限、试运行
- 试运行 vs 真实发送
- 常见问题：登录失效、发送失败、断流、BGM 误触发
- 切回现有方案的方法（不启动新程序，启动旧的）
- 风险提示：非官方 API、小号、封号/法律风险

- [ ] **Step 2: 写验收清单**

逐项打勾：
- [ ] Milestone 0 成功（API 发过一条）
- [ ] 启动时能识别非指定小号并拒绝
- [ ] `dry_run=true` 时零发送
- [ ] 开发阶段在 24481463、正式验收在 21399689 各真实发送 3~5 条，内容/长度/分段正确
- [ ] 相邻两条间隔 2~3 秒
- [ ] 下播 10 分钟后自动退出
- [ ] Cookie 失效弹窗
- [ ] 连续发送失败弹窗/暂停/退出
- [ ] `E:\LiveTranslate` 与 `E:\BiliDanmakuBridge` 无文件被修改
- [ ] 连续运行 2 小时无崩溃/无重复/无明显内存增长

- [ ] **Step 3: 提交**

```bash
git add README.md docs/superpowers/specs/2026-10-19-acceptance-checklist.md
git commit -m "docs: add README and acceptance checklist"
```

---

## 执行顺序与门禁

1. **Task 0 是硬门槛**：API 发送失败 → 停，不写后面的代码。
2. Task 1~14 可独立测试，不访问网络、不发真实弹幕。
3. Task 15 用 fake 依赖跑通后再做真实 dry-run。
4. 真实发送只在用户在场时做 3~5 条，然后改回 `dry_run=true`。
5. 全部完成后，现有方案仍然可用；新项目不修改它的任何文件。
