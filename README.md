# BiliLiveAutoTL

自动把 B 站日语直播翻译成中文弹幕。

```
主播开播 → 自动拉流 → 日语 VAD/ASR → 翻译 → 小号发弹幕
```
## 示意图

<p align="center">
  <img src="docs/images/示意图.png" alt="示意图" width="720">
</p>


## 功能

- 自动等待开播、断线重连、拉流清晰度自动降档
- 本地 SenseVoice ASR，CPU / NVIDIA CUDA 均可
- 翻译方案：DeepSeek、Gemini、SiliconFlow、任意 OpenAI 兼容服务、本地 Ollama
- 设置窗口保存后热更新，多数参数无需重启机器人
- 试运行模式（只翻译、不发弹幕）
- 术语表、提示词、上下文、复读拦截
- 翻译前本地过滤重复游戏台词、手动不翻译清单（省 token）
- 双显示器窗口位置记忆
- Windows 安装器：自带 Python 3.12、依赖和 ffmpeg，更新保留数据和 ASR

## 安装与使用（普通用户）

打开 [Releases](https://github.com/wolowx/BiliLiveAutoTL/releases)，下载最新 `BiliLiveAutoTL-Setup-<版本>.exe`。

1. 双击运行。当前没有代码签名，Windows 可能提示“未知发布者”，点“更多信息 → 仍要运行”。
2. 选择安装目录。默认 `%LOCALAPPDATA%\BiliLiveAutoTL`，不要选 `Program Files`。
3. 首次安装可勾选语音识别（ASR，约 4~6GB，从国内源下载）；也可以跳过，之后在设置窗口“组件”页安装。
4. 安装完成后打开桌面图标设置窗口：填直播间号、选择翻译方案并填 API Key，扫码登录 B站小号，启动机器人。
5. 可选择下载千问35B模型，实测翻译准确度80%左右，但需要硬件32G内存+8G显存及以上，52G硬盘空间。
6. 首次安装后会默认使用当前稳定发送的值，后续可自行更改保存。
	  - 弹幕间隔：1.0~2.0 秒
	  - 前缀/后缀：『』
	  - 结束后继续等待：是
	  - 最长等待：24 小时
	  - 轮询间隔：20 秒
	  - 音量增益：6 dB
	  - 自适应灵敏度：6 dB
	  - 最长一句：8 秒
	  - 固定模式能量阈值：10%
	  - 上下文轮数：10
	  - 识别页测量时长默认：300 秒

安装器不访问 GitHub；设置窗口右上角的“检查更新”会检查 GitHub 最新版本，发现新版本时提示后可跳转到 Releases 页面下载。

## 更新

1. 关闭机器人和设置窗口。
2. 下载新版 Setup.exe，双击运行。
3. 安装器保留 `data\`、配置、术语表、ASR 运行时和模型，并备份上一版代码与配置。
4. 更新失败会自动回滚；卸载后重新安装到同一目录会按更新处理。

## 运行要求

- Windows 10 / 11 x64
- NVIDIA 显卡可选（有 CUDA 时 ASR 更快）
- 一个能发弹幕的 B站小号（**不要用大号**）
- 翻译服务 API Key，或本地 Ollama
- ASR 运行时与模型约 4~6GB

## 源码运行（开发/高级用户）

```bat
git clone https://github.com/wolowx/BiliLiveAutoTL.git
cd BiliLiveAutoTL
install.bat
init_config.bat
DanmakuBot.bat
login.bat
```

- `install.bat`：创建 `.venv` 并安装依赖
- `init_config.bat`：生成 `config.json`、`用户设置.ini`、`提示词.txt` 等
- `DanmakuBot.bat`：打开设置窗口，里面可以保存并启动机器人
- `login.bat`：扫码登录小号

完整配置、组件安装、故障排查见 [详细使用说明](manual/使用说明.md)。

## 注意

- 请只用小号；不要提交 API Key、SESSDATA、Cookie 或 `data\` 下的凭据文件
- 不要同时运行两套翻译方案，否则同一房间会出现两份翻译
- 想并行对比模型时，用试运行或 `AUTOTL_BASE_DIR` 隔离目录
- 本项目仅供个人学习/观看直播使用，请勿商用或大规模滥用

## 文档

- [详细使用说明](manual/使用说明.md)
- [更新日志](manual/更新日志.md)
