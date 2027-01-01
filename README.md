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

- 自动等待开播、断线重连、拉流清晰度自动降档，支持结束后继续等待或自动关机
- 本地 SenseVoice ASR（CPU / CUDA），组件页可视化管理 ffmpeg、Python、ASR、Ollama 和千问模型
- 翻译方案：DeepSeek、Gemini、任意 OpenAI 兼容服务、本地 Ollama、本地千问 Qwen4
- 多场景术语表（同一房间可建多个并同时启用）、提示词、上下文、温度、复读拦截
- 设置窗口点“应用”后生效，多数参数运行中约 1 秒热更新，无需重启；支持试运行
- 翻译前本地过滤：自动跳过重复台词和手动不翻译清单，不调用翻译 API、省 token
- 人声分离与主播声纹过滤：减少 BGM、游戏 NPC、他人声音干扰；未采集声纹自动放行
- 系统声音试译：不开播、不登录也能实时测试翻译效果，独立控制台显示并支持热更新
- 桌面字幕：底部“字幕”按钮在机器人或系统声音试译启动后立即显示置顶字幕窗口，显示原文和译文，可拖动并记忆位置；支持设置窗口“字幕”页和字幕窗口齿轮设置窗调整样式
- 多显示器窗口位置记忆、更新检查；Windows 安装器自带 Python 3.12 与离线依赖

## 安装与使用（普通用户）

打开 [Releases](https://github.com/wolowx/BiliLiveAutoTL/releases)，下载最新 `BiliLiveAutoTL-Setup-<版本>.exe`。

1. 双击运行。当前没有代码签名，Windows 可能提示“未知发布者”，点“更多信息 → 仍要运行”。
2. 选择安装目录。默认 `%LOCALAPPDATA%\BiliLiveAutoTL`，不要选 `Program Files`。
3. 首次安装可勾选语音识别（ASR，约 4~6GB，从国内源下载）；也可以跳过，之后在设置窗口“组件”页安装。
4. 安装完成后打开桌面图标设置窗口：填直播间号、选择翻译方案并填 API Key，扫码登录 B站小号，点底部“应用”后启动。
5. 可选择下载千问 35B 模型，实测翻译准确度 80% 左右，但需要 32GB 内存 + 8GB 显存及以上、约 52GB 硬盘空间。
6. 首次安装后会默认使用当前稳定发送的值，后续可自行在设置窗口修改并点“应用”：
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
7. 不开播想先测试翻译效果时，可在“运行”页点击“系统声音试译”，选择输出设备后在新打开的控制台窗口查看实时原文和译文。

安装器不访问 GitHub；设置窗口右上角的“检查更新”会检查 GitHub 最新版本，发现新版本时提示后可跳转到 Releases 页面下载。

## 更新

1. 关闭机器人和设置窗口。
2. 下载新版 Setup.exe，双击运行。
3. 安装器保留 `data\`、配置、术语表、`data\glossaries\`、ASR 运行时和模型，并备份上一版代码与配置。
4. 更新失败会自动回滚；卸载后重新安装到同一目录会按更新处理。
5. 更新完成后检查日志里的版本号；数据目录中的多术语表和人声/声纹模型会继续使用。

## 运行要求

- Windows 10 / 11 x64
- NVIDIA 显卡可选（有 CUDA 时 ASR 更快）
- 一个能发弹幕的 B站小号（**不要用大号**）
- 翻译服务 API Key，或本地 Ollama / 千问 Qwen4 模型
- ASR 运行时与模型约 4~6GB
- 千问 Qwen4-35B-A3B 本地模型：32GB 内存 + 8GB 显存及以上，约 52GB 空闲空间（单次下载过程约需 56GB）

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
- `DanmakuBot.bat`：打开设置窗口，点“应用”并启动
- `login.bat`：扫码登录小号
- `系统声音试译.bat`：直接打开系统声音试译控制台窗口

完整配置、组件安装、多术语表、人声/声纹过滤、故障排查见 [详细使用说明](manual/使用说明.md)。

## 注意

- 请只用小号；不要提交 API Key、SESSDATA、Cookie 或 `data\` 下的凭据文件
- 不要同时运行两套翻译方案，否则同一房间会出现两份翻译
- 想并行对比模型时，用试运行或 `AUTOTL_BASE_DIR` 隔离目录
- 请确保使用项目 Releases 或官方来源下载外部组件，避免使用来路不明的修改版
- 本项目仅供个人学习/观看直播使用，请勿商用或大规模滥用

## 文档

- [详细使用说明](manual/使用说明.md)
- [更新日志](manual/更新日志.md)

## 外部组件与下载地址

本项目使用或可选安装的外部组件及官方下载/发布页：

| 组件 | 用途 | 下载 / 发布页 |
| --- | --- | --- |
| Python 3.12 | 程序运行环境（安装包自带 3.12 运行时） | https://www.python.org/downloads/release/python-31210/ · 国内镜像 https://mirrors.huaweicloud.com/python/3.12.10/ |
| ffmpeg | 直播流拉取与音频解码 | https://www.gyan.dev/ffmpeg/builds/ · 备用发布页 https://github.com/GyanD/codexffmpeg/releases |
| imageio-ffmpeg | Python 内置 ffmpeg 依赖 | https://pypi.org/project/imageio-ffmpeg/ |
| bilibili-api-python | B 站直播、登录与弹幕接口 | https://github.com/Nemo2011/bilibili-api · https://pypi.org/project/bilibili-api-python/ |
| FunASR | 语音识别运行时框架 | https://github.com/modelscope/FunASR · https://pypi.org/project/funasr/ |
| PyTorch / TorchAudio | ASR 深度学习运行时（CPU / CUDA） | https://pytorch.org/get-started/locally/ · https://github.com/pytorch/pytorch/releases |
| SenseVoiceSmall | 日语语音识别模型 | https://modelscope.cn/models/iic/SenseVoiceSmall · https://github.com/FunAudioLLM/SenseVoice |
| Ollama | 本地大模型运行框架 | https://ollama.com/download · https://github.com/ollama/ollama/releases |
| Ollama 本地模型库 | Qwen3 等本地翻译模型 | https://ollama.com/library · https://ollama.com/library/qwen3 |
| Strata | 千问 Qwen4 本地模型控制端与推理引擎 | https://github.com/Niko1221/Strata/releases |
| Qwen4-35B-A3B GGUF | 可选千问本地翻译模型（约 32GB，单次下载约需 56GB 空闲空间） | https://modelscope.cn/models/unsloth/Qwen4-35B-A3B-GGUF |
| sherpa-onnx | 人声分离与声纹识别推理库 | https://github.com/k2-fsa/sherpa-onnx/releases · https://pypi.org/project/sherpa-onnx/ |
| GTCRN 人声分离模型 | 16kHz 实时降噪/人声分离 | https://github.com/k2-fsa/sherpa-onnx/releases/tag/speech-enhancement-models · https://huggingface.co/bitsydarel/gtcrn-onnx |
| 3D-Speaker CAM++ 声纹模型 | 主播声纹识别过滤 | https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models · https://huggingface.co/bitsydarel/campplus-onnx |
| PyAudioWPatch | Windows WASAPI Loopback 系统声音采集 | https://github.com/s0d3s/PyAudioWPatch · https://pypi.org/project/PyAudioWPatch/ |
| Python 依赖包 | httpx、aiohttp、openai、numpy、Pillow、qrcode、qrcode-terminal、winotify、pycryptodomex 等（见 `requirements.txt`） | https://pypi.org/ · 国内镜像 https://pypi.tuna.tsinghua.edu.cn/simple |
| 云端翻译服务 | 可选 DeepSeek、Gemini、硅基流动或任意 OpenAI 兼容接口 | https://platform.deepseek.com/ · https://aistudio.google.com/ · https://cloud.siliconflow.cn/ |
| [LiveTranslate](https://github.com/TheDeathDragon/LiveTranslate) | 桌面字幕功能出处，该功能出处是在该项目的基础上修改而来 | https://github.com/TheDeathDragon/LiveTranslate |
| Inno Setup 6 | Windows 安装器打包工具（构建用） | https://jrsoftware.org/isdl.php · https://github.com/jrsoftware/issrc/releases |
