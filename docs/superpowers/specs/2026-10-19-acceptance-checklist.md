# BiliLiveAutoTL 验收清单

- 日期：2026-10-20
- 测试房间：24481463
- 正式房间：21399689
- 使用账号：小号（UID 1997288766）

## 已完成（有证据）

- [x] **Milestone 0**：小号通过 `LiveRoom.send_danmaku` 在测试房间 24481463 成功发送 2 条测试弹幕；用户确认在直播间看到（2026-10-19）
- [x] **单元测试**：`.venv\Scripts\python.exe -m pytest -q` → 95 passed
- [x] **TV 端二维码登录**：Web 端在 bilibili-api-python 17.4.2 缺 SESSDATA，TV 端可用（2026-10-19 实测）
- [x] **DeepSeek 思考关闭**：`extra_body={"thinking":{"type":"disabled"}}` 后真实翻译返回非空（2026-10-20 实测，897ms）
- [x] **SenseVoice 子进程**：真实模型加载成功；PCM 请求/响应协议通过冒烟（2026-10-20）
- [x] **ffmpeg 音频读取**：本地 WAV 解码为 16k 单声道 PCM，32000 字节/秒

## 待真实直播验证

- [ ] 启动时能识别非指定小号并拒绝（`expected_uid`/`expected_uname`）
- [ ] `dry_run=true` 时零发送（真实直播环境）
- [ ] 开发阶段在 24481463 真实发送 3~5 条，内容/长度/分段正确
- [ ] 正式验收在 21399689 真实发送 3~5 条，内容/长度/分段正确
- [ ] 任意相邻两条弹幕间隔 2~3 秒
- [ ] 主播下播 10 分钟后自动退出
- [ ] Cookie 失效时 Windows 弹窗
- [ ] 连续发送失败：暂停 5 分钟；累计 3 次后停止并弹窗
- [ ] 断流后自动重连；连续 5 次失败后弹窗并退出
- [ ] `E:\LiveTranslate` 与 `E:\BiliDanmakuBridge` 下没有任何文件被修改
- [ ] 连续运行 2 小时：无崩溃、无重复发送、无明显内存增长

## 验收方法

1. 把 `config.json` 的 `room_id` 设为 24481463，`dry_run` 设为 `true`，启动 `start_bot.bat`
2. 用测试房间开播（或等主播开播），确认日志里出现原文/译文，且没有调用发送 API
3. 把 `dry_run` 改成 `false`，在测试房间真实发 3~5 条；确认直播间看到、长度/分段正确
4. 切到正式房间 21399689，重复一次
5. 观察一场完整直播（含下播），确认 10 分钟后自动退出
6. 用任务管理器观察内存；用日志确认没有重复发送
7. 验收前后对比 `E:\LiveTranslate` 和 `E:\BiliDanmakuBridge` 的文件修改时间/哈希（应为空）

## 备注

- 测试房间 24481463 当前没有推流；拉流/ASR 端到端必须等有推流的房间。
- 真实发送前先确认 `用户设置.ini` 的 `试运行 = 否`，并确保 `data\credential.json` 是小号的凭据。
- 不要把 `data\credential.json` 或 `config.json` 提交/分享。
