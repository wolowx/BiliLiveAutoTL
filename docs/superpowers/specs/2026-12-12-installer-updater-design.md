# Windows 安装器与更新设计

- 日期：2026-12-12
- 范围：面向不懂 Python 的普通用户，提供从 GitHub Releases 下载的 Windows 安装/更新包
- 约束：用户可能无法直连 GitHub，只能用浏览器或代理手动下载 Release 包

## 目标

- 每个版本发布一个自包含的 `BiliLiveAutoTL-Setup-<version>.exe`。
- 用户双击安装器即可完成首次安装，不需要自己装 Python、git 或依赖。
- 更新时下载新版 Setup.exe，双击即可覆盖代码，保留设置、登录、术语表、ASR 模型和历史数据。
- 安装器本身不访问 GitHub；下载动作完全交给用户的浏览器/代理。
- 支持用户自选安装目录。
- 保留当前版本和一份备份，更新失败可回退。

## 非目标

- 不做应用内自动下载/静默更新。
- 不把 ASR 运行时和模型塞进安装包（约 4~6GB）。
- 不自动迁移已有的源码安装。
- 首版不做代码签名；接受 SmartScreen 的“未知发布者”提示。

## 已确认的约束与决定

- 安装目录：用户自选，默认 `%LOCALAPPDATA%\BiliLiveAutoTL`。
- 安装包自带 Python 3.12、机器人依赖和 ffmpeg（imageio-ffmpeg），约 100~150MB。
- ASR 运行时与 SenseVoice 模型在首次安装时从国内源下载（PyTorch 南大镜像、清华 PyPI、ModelScope），可跳过，之后在设置窗口“组件”页补装。
- 更新保留：`data\`、`config.json`、`用户设置.ini`、`提示词.txt`、术语表、`components.json`、`.venv`、ASR venv 和模型。
- 备份：更新前备份上一版代码和配置文件；只保留最近一份备份。
- 图标：`assets\app.ico`（来自用户提供的 256×256 多尺寸 ICO）。
- 无代码签名证书：Setup.exe 会触发 SmartScreen，文档提示用户“更多信息 → 仍要运行”。
- GitHub 仓库：`https://github.com/wolowx/BiliLiveAutoTL`
- Release 页面：`https://github.com/wolowx/BiliLiveAutoTL/releases`
- 维护者可用代理（Clash）上传 Release；安装器本身不访问 GitHub。

## 方案选择

- **采用：自包含 Setup.exe。** 每个版本一个安装包，安装器只处理本地文件；更新就是再运行一次新版 Setup.exe。
- 不采用：应用内下载器。用户环境代理配置复杂，应用自己的 HTTP 请求不保证能访问 GitHub，失败点太多。
- 不采用：只提供 git + `更新.bat`。目标用户不会用 git。
- 不采用：便携 ZIP 覆盖。容易误删用户配置，且无法可靠创建快捷方式/卸载项。

## 安装器技术

- 外层：Inno Setup 6，生成单文件 Setup.exe，负责向导、目录选择、快捷方式、卸载项、版本检测和文件解压。
- 安装向导和卸载器加载打包的 `ChineseSimplified.isl`，界面为简体中文。
- 构建机需要 Inno Setup 6.7.4+；它只用于打包，不随安装包分发。
- 内层：`installer_helper.py`（Tkinter，用安装包自带的 Python 运行）负责：
  - 从自带 Python 创建 `.venv`
  - 离线安装 `wheelhouse` 里的依赖
  - 运行 `tools/init_config.py` 生成首次配置
  - 可选的 ASR 安装与模型下载
  - 写入 `install.json` 安装标记
  - 更新模式的备份、依赖更新和失败回退
- 安装包内容：

```
code (src/, tools/, *.bat, requirements*.txt, assets/, docs/)
python/            # 自带 Python 3.12 完整运行时
wheelhouse/        # 机器人依赖的离线 wheel
installer/         # installer_helper.py 与资源
app.ico
```

## 目录布局

```
<用户选择的目录>\
  src\ tools\ *.bat assets\ ...   # 代码
  python\                         # 自带 Python
  wheelhouse\                     # 离线依赖
  .venv\                          # 安装时创建
  data\                           # 用户数据：日志、译文、Key、凭据、ASR、模型
  config.json
  用户设置.ini
  提示词.txt
  components.json
  install.json                    # 版本、安装目录、依赖哈希、ASR 状态
  backup\<旧版本>\                # 上一版代码 + 配置备份
```

`data\`、四个用户配置文件和 `backup\` 在卸载时默认保留；用户可显式勾选删除。

## 首次安装流程

1. 用户用浏览器/代理从 Releases 下载 `BiliLiveAutoTL-Setup-<version>.exe`。
2. 双击；若出现 SmartScreen，选择“更多信息 → 仍要运行”。
3. 选择安装目录（默认 `%LOCALAPPDATA%\BiliLiveAutoTL`，检查可写和剩余空间）。
4. 选项：
   - 创建桌面/开始菜单快捷方式（默认开）
   - 安装语音识别组件（约 4~6GB，需要联网，默认开）
   - 安装完成后打开设置窗口（默认开）
5. 点击安装：
   - 解压代码、自带 Python、wheelhouse
   - `installer_helper.py` 创建 `.venv`，离线安装依赖
   - 运行 `init_config.py` 生成 `config.json`、`用户设置.ini`、`提示词.txt`、`components.json`
   - 如勾选 ASR：检测 NVIDIA 显卡，运行 `tools/asr_setup.py install --flavor auto`，再 `download-model`；实时显示进度，可取消/跳过
   - 写入 `install.json`，创建快捷方式
6. 完成页打开设置窗口：用户填直播间号、翻译方案/API Key，扫码登录小号，启动机器人。

如果跳过 ASR，机器人不能识别语音；设置窗口“组件”页会显示未安装并提供补装。

## 更新流程

1. 用户用浏览器/代理下载新版 Setup.exe。
2. 双击；安装器通过 Inno 的 AppId/前次安装目录和 `install.json` 找到旧版本。
3. 提示“检测到 <旧版本>，更新到 <新版本>”。
4. 检查 `data\bot.lock`：
   - 机器人在运行 → 提示先关闭；不强制结束进程。
5. 备份：
   - 旧代码复制到 `backup\<旧版本>\code\`
   - `config.json`、`用户设置.ini`、`提示词.txt`、`components.json` 复制到 `backup\<旧版本>\config\`
   - 只保留最近一份备份
6. 覆盖代码，保留 `data\`、用户配置、`.venv`、ASR venv 和模型。
7. `installer_helper.py`：
   - 对比 `requirements.txt` 哈希；变了才重新离线安装依赖
   - 对比自带 Python 版本；变了才重建 `.venv`
   - 更新 `install.json`
8. 启动新版本；日志显示新版本号。

更新失败时用 `backup\<旧版本>\` 恢复代码和配置，并提示用户。

卸载默认保留 `install.json` 作为重装标记。卸载后重新安装到同一目录会按更新处理；`.venv` 不存在时会重新创建并安装依赖。

## 版本与更新提示

- 仓库根目录增加 `VERSION` 文件，例如 `1.0.0`；每次发布同步更新。
- 设置窗口显示当前版本（安装模式读 `install.json`，源码模式读 git commit）。
- “检查更新”按钮只用系统默认浏览器打开 GitHub Releases 页面，不在应用内发请求。
- Release 标签使用 `v1.0.0`；Release 资产只放 `BiliLiveAutoTL-Setup-<version>.exe` 和校验文件。

## 构建与发布

- 新增 `packaging\build_release.py`：
  1. 运行全部测试
  2. 按 `git archive` 收集代码
  3. 收集自带 Python 3.12 完整运行时
  4. 用 `pip download --only-binary --platform win_amd64 --python-version 312` 生成 `wheelhouse`
  5. 调用 Inno Setup 编译 `packaging\installer.iss`
  6. 输出 `dist\BiliLiveAutoTL-Setup-<version>.exe` 和 SHA256
- 构建前先运行完整测试；wheelhouse 必须由与自带 Python 相同版本的构建解释器生成；输出 Setup.exe 同时写 `.sha256`。
- 可在 GitHub Actions 的 Windows runner 上执行，也可本地构建后上传 Release。
- 构建脚本预留 `signtool` 开关；当前没有证书，默认不签名。

## 安全

- 安装器不访问 GitHub，不执行远程脚本。
- ASR/Python 依赖只从文档中列出的国内镜像下载；依赖安装使用自带 wheel，不访问 PyPI。
- 更新包由用户手动下载；SHA256 随 Release 一起发布，用户可自行校验。
- 备份只复制代码与配置文件，不额外复制 Key/凭据。
- 卸载默认保留用户数据；删除数据必须二次确认。

## 构建者检查后的实现决定

### 安装目录与用户状态

- v1 只支持**当前用户可写**的目录；默认 `%LOCALAPPDATA%\BiliLiveAutoTL`。
- 不申请管理员权限，不支持安装到 `Program Files` 等受保护目录；选择不可写目录时直接拒绝并提示换目录。
- `config.json`、`用户设置.ini`、`提示词.txt`、`components.json`、`data\`、`backup\`、根目录术语表都留在安装目录内，不做 `%APPDATA%` 迁移，避免改动机器人的路径逻辑。
- 不做“所有用户”安装。

### 回滚契约

- 更新前备份：旧代码、四个用户配置文件、`wheelhouse\`、`.venv\`。
- 不备份 `data\`：v1 安装器不修改用户数据；未来版本若做数据迁移，必须单独设计备份。
- 覆盖前写 `update_in_progress.json`（旧版本号、备份路径）；成功后删除。
- 助手在依赖安装或安装后冒烟失败时自动恢复备份并报告；用户也可在新版本无法启动时重新运行 Setup 选择回滚。
- 下次运行 Setup 发现 `update_in_progress.json` 时，提示“上次更新未完成”，提供恢复。
- 冒烟检查：用新 `.venv` 导入核心模块，并读取 `config.json` 校验配置；不要求 API Key 在线可用。
- 备份只保留最近一份；磁盘占用约 300MB。
- 自带 Python 保持 3.12 且路径不变；更新版本不改变 Python 目录，避免破坏 `data\asr-venv`。若未来必须升级 Python，需单独迁移 ASR 运行时。

### 术语表

- 根目录 `*术语表.txt` 视为用户数据：
  - 首次安装随安装包放置（`21399689术语表.txt` 作为种子）
  - 更新时 `onlyifdoesntexist`，不覆盖用户已改内容
  - 卸载默认保留
- 备份配置时一并复制术语表；回滚恢复。

### 运行中检测

- 新增设置窗口锁 `data\gui.lock`（复用 `SingleInstanceLock`），窗口打开期间持有。
- 更新前检查安装目录的 `data\bot.lock` 和 `data\gui.lock`：
  - 任一被占用 → 提示“请先关闭机器人和设置窗口”，中止更新
  - 不强制结束进程
- 不检测 `AUTOTL_BASE_DIR` 启动的其他实例；公开用户不会使用该私有入口。

### 目标目录

- 允许：空目录，或已有 `install.json` 的 BiliLiveAutoTL 安装目录。
- 拒绝：非空且没有 `install.json` 的目录（避免覆盖源码安装或无关文件）。
- v1 不提供“修复安装”和“移动安装”；安装目录移动后建议重新安装到新目录并保留 `data\`。

### ASR 取消与跳过

- ASR 安装可跳过；安装器继续完成机器人安装。
- 取消或失败时终止 ASR 子进程；只删除本次新建的 `data\asr-venv`、模型和 `data\runtime\asr.json`。更新前已存在的 ASR 运行时和模型保留，不能因为一次失败或取消破坏现有 ASR。
- 之后可在设置窗口“组件”页重新安装。

### 更新提示

- 设置窗口增加“检查更新”按钮，用 `webbrowser.open` 打开 `https://github.com/wolowx/BiliLiveAutoTL/releases`，不发送任何应用内网络请求。
- Release 地址作为构建期常量，发布前确认与仓库地址一致。

## 风险与未决

- 未签名 exe 的 SmartScreen 提示会降低部分用户信任；后续可补代码签名。
- 首次 ASR 下载 4~6GB，耗时取决于网络；需要清晰的进度和可跳过。
- 用户移动安装目录会导致 `.venv` 的 `pyvenv.cfg` 失效；v1 不提供修复，文档要求不要移动。
- 同一台机器可能有源码安装和安装器安装两套，本次不自动迁移；文档说明二选一。
- 仓库公开前必须审计 git 历史，确认没有提交过 API Key、SESSDATA、Cookie、`data/credential.json` 或 `data/keys`；当前工作区还有用户自己的术语表修改，公开前要决定是否提交。
- 用户本机已有源码安装，和安装器安装可能并存；文档说明二选一，不自动迁移。

## 测试计划

- 安装器辅助逻辑的单元测试：版本比较、依赖哈希、备份/恢复、保留用户文件。
- 干净 Windows 10/11 虚拟机：
  - 无 Python 环境首次安装，跳过 ASR，打开设置窗口
  - 首次安装并完成 ASR，启动机器人
  - 1.0.0 → 1.1.0 更新，确认设置、登录、术语表、日志保留
  - 更新中途失败，确认可从 backup 回退
  - 卸载默认保留数据；勾选删除时二次确认
- 中文用户名/中文安装路径冒烟。
- 无网络（除首次包外）时安装器不访问 GitHub 的验证。
