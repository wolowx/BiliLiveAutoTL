# BiliLiveAutoTL

一个只服务一个 B站直播间的自动同传机器人：

```
主播开播 → 自动拉直播流音频 → 日语 VAD/ASR → DeepSeek 翻译 → 小号通过 B站 API 发弹幕
```

它**不是** LiveTranslate 的替代补丁，而是与现有方案并行的第二种方案：

- 不修改、不启动、不写入 `E:\LiveTranslate`
- 不修改、不启动、不写入 `E:\BiliDanmakuBridge`
- **两套方案不要同时运行**，否则同一个直播间会出现两份翻译

开发/测试房间：`24481463`；正式房间：`21399689`。房间号只从配置读取。

---

## 1. 运行前提

- Windows 10，Python 3.12（`.venv`）
- 本机已有 LiveTranslate 的 SenseVoice 模型和 GPU 环境：
  - `E:\LiveTranslate\.venv\Scripts\python.exe`
  - `E:\LiveTranslate\models\modelscope\models\iic--SenseVoiceSmall`
- 一个能正常发弹幕的**小号**（不要用大号）
- DeepSeek API Key（或兼容的 OpenAI 端点）
- 需要时把 `ffmpeg` 通过 `imageio-ffmpeg` 自动使用，无需单独安装

---

## 2. 首次配置（只做一次）

1. 双击 **`init_config.bat`**，生成：
   - `config.json`（高级配置，含 API Key）
   - `用户设置.ini`（日常设置，带中文注释）
2. 用记事本打开 `config.json`，只填高级项：
   - `translation.api_key`：你的 DeepSeek Key（也可以改用环境变量 `DEEPSEEK_API_KEY`）
3. 用记事本打开 `用户设置.ini`，设置日常项：
   - `直播间号`：开发/测试填 `24481463`，正式填 `21399689`
   - `试运行`：先保持 `是`
   > **注意：`用户设置.ini` 的优先级高于 `config.json`。** `直播间号`/`试运行` 请只改 INI，改 config.json 会被覆盖（启动时会打印警告）。
4. 双击 **`login.bat`**，用小号 B站 App 扫码；第一次会显示“当前登录：昵称（UID）”，输入 `yes` 确认。确认后会把 `expected_uid`/`expected_uname` 写进 `config.json`，以后扫错号会直接拒绝启动。
5. 双击 **`start_bot.bat`** 启动。

---

## 3. 日常使用

- 开播前/后双击 `start_bot.bat`
- 程序会轮询直播间：
  - 没开播：等待，最多等 2 小时（`max_wait_for_live_seconds`）
  - 开播：自动拉流、识别、翻译、发弹幕
  - 下播超过 10 分钟：自动退出（`offline_exit_seconds`）
- 运行期间会阻止系统自动睡眠；电脑完全关机则无法运行
- 关闭窗口或 Ctrl+C 即停止

---

## 4. 日常修改：`用户设置.ini`

只改等号右边的值，不要改键名；改完重启 `start_bot.bat`。

| 想改什么 | 键 |
|---|---|
| 两条弹幕间隔 | `发送间隔最小` / `发送间隔最大`（默认 2.0~3.0 秒随机） |
| 弹幕前后符号 | `前缀` / `后缀`（默认 `【】`；都不要就留空） |
| 每条最多多少字 | `最大字数`（默认 40，含前后缀） |
| 太短不发 | `最小字数`（默认 2） |
| 删末尾句号 | `删除末尾句号 = 是 / 否` |
| 试运行 | `试运行 = 是 / 否` |
| 直播间号 | `直播间号`（测试 24481463，正式 21399689） |
| 识别灵敏度 | `能量阈值`（越小越灵敏；BGM/音效误触发多时往上调，人声识别不到时往下调） |
| 翻译模型 | `模型`（默认 deepseek-flash） |

`config.json` 是完整的高级配置，通常不需要动。

---

## 5. 试运行 vs 真实发送

- `用户设置.ini` 里 `试运行 = 是`：只识别、翻译、写日志，**不会调用发送 API**
- `试运行 = 否`：真正用小号发弹幕
- 建议先用试运行跑一场，确认日志里的原文/译文正常，再切到真实发送

译文记录在 `data\transcripts\`，日志在 `data\logs\`。

---

## 6. 常见问题

| 现象 | 处理 |
|---|---|
| 启动弹窗“登录失效” | 双击 `login.bat` 重新扫码（会强制删除旧凭据） |
| 弹窗“不是指定小号” | 检查扫码用的是不是小号；必要时改 `config.json` 的 `expected_uid`/`expected_uname` |
| 弹窗“发送连续失败，暂停 5 分钟” | 可能被限流；等冷却，或检查小号是否被禁言 |
| 弹窗“发送持续被限制，已停止” | 本场累计 3 次冷却；人工检查账号后重启 |
| 断流后自动重连 | 正常；连续 5 次失败会弹窗并退出 |
| BGM/游戏角色台词被翻译 | 把 `能量阈值` 往上调，减少误触发 |
| 一直“等待开播” | 确认直播间号、主播是否开播；2 小时后会自动退出 |
| 程序启动后没反应 | 看 `data\logs\` 最新日志；确认小号能正常发弹幕 |

---

## 7. 切回现有方案

1. 关掉本程序（Ctrl+C 或关窗口）
2. 启动 `E:\LiveTranslate\start.bat`
3. 启动 `E:\BiliDanmakuBridge\run.bat`，刷新直播间页面

**不要同时运行两套方案**。新项目不会修改现有项目的任何文件。

---

## 8. 风险提示

- 本项目使用 B站**非官方 API**，B站可能改版、限流或封禁；本项目不保证长期可用
- 请使用**小号**，不要用大号；建议保守发送频率
- 自动发送弹幕可能违反 B站用户协议，存在禁言/封号风险；由此产生的后果由使用者承担
- `data\credential.json` 含有 SESSDATA，`config.json` 含有 API Key；**不要分享、不要提交到 git**
- 本项目仅供个人学习/观看直播使用，请勿商用或大规模滥用

---

## 9. 开发与测试

```bat
.venv\Scripts\python.exe -m pytest -q
```

当前测试覆盖：配置、断句、日志、锁、通知、凭据、ASR 客户端、拉流、VAD、翻译、发送队列、失败策略、房间状态、译文记录、看门狗、防睡眠、主流程。

设计文档和实现计划：

- `docs\superpowers\specs\2026-10-19-bili-live-auto-translate-design.md`
- `docs\superpowers\plans\2026-10-19-bili-live-auto-translate.md`

---

## 10. 当前状态

- Milestone 0 已验证：小号通过 API 在测试房间 24481463 成功发送两条测试弹幕（2026-10-19）
- 代码与单元测试已完成（113 项通过）
- 2026-10-20 正式房间 21399689 试运行端到端通过：真实拉流 → VAD → SenseVoice → DeepSeek → 译文（未发送）
- 2026-10-20 正式房间真实发送 2 条测试弹幕成功（API `send_from_me=True`，小号）
- 真实直播的端到端联调仍需要有推流的房间；正式验收清单见
  `docs\superpowers\specs\2026-10-19-acceptance-checklist.md`
