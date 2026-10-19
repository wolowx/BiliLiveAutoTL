# Milestone 0 结果：B站 API 发送验证

- 日期：2026-10-19
- 测试房间：24481463（用户指定；当时无推流）
- 库版本：`bilibili-api-python==17.4.2`（PyPI，清华镜像安装）
- HTTP 客户端：`httpx` + `aiohttp`（库要求至少一个，已安装）
- 登录方式：TV 端二维码 `QrCodeLoginChannel.TV`
  - Web 端二维码在当前库 17.4.2 返回的 Credential 缺少 `SESSDATA`，`user.get_self_info` 抛 `CredentialNoSessdataException`。
  - TV 端二维码用手机 B站 App 扫码可正常拿到完整凭据；这是本次验证发现的唯一库兼容问题。
- 小号：UID `1997288766`（昵称见 `data/credential.json`，不记录 Cookie）
- 发送调用：
  `live.LiveRoom(room_display_id=24481463, credential=...).send_danmaku(Danmaku("【API测试】你好"))`
- 返回：`mode_info.extra.send_from_me == True`；第二条 `【API测试】第二次` 同样返回成功标志。
- 结论：**API 发送链路可用；房间没有推流也能发送弹幕。**
- 用户已确认（2026-10-19）：直播间 24481463 里看到了这两条测试弹幕（`【API测试】你好`、`【API测试】第二次`）。
- 安全：`data/credential.json` 含 SESSDATA，已在 `.gitignore` 中，不能提交/分享。
