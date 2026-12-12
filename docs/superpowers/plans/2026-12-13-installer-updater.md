# Windows 安装器与更新 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 生成自包含的 `BiliLiveAutoTL-Setup-<version>.exe`：首次安装、覆盖更新、失败回滚，全程不访问 GitHub。

**Architecture:** Inno Setup 负责向导/目录选择/快捷方式/卸载；安装包把代码、自带 Python、wheelhouse 和安装助手解压到 `{app}\_install\<version>`；安装助手负责校验、备份、把 payload 搬到目标目录、创建 `.venv`、离线装依赖、可选 ASR、写入 `install.json`，失败时回滚。

**Tech Stack:** Inno Setup 6、Python 3.12、Tkinter、pip 离线 wheelhouse、pytest。

**Spec:** `docs/superpowers/specs/2026-12-12-installer-updater-design.md`

## Global Constraints

- 安装目录必须是当前用户可写；默认 `%LOCALAPPDATA%\BiliLiveAutoTL`；不支持 Program Files / 所有用户安装。
- 安装器不访问 GitHub；只从本地 payload 安装。ASR 首次安装可从国内镜像下载。
- 更新必须保留 `data\`、`config.json`、`用户设置.ini`、`提示词.txt`、`components.json`、`*术语表.txt`、ASR venv 和模型。
- 运行中的 `data\bot.lock` 或 `data\gui.lock` 必须阻止更新，不强制结束进程。
- 无代码签名；文档提示 SmartScreen。
- 图标：`assets\app.ico`。
- Release 页面：`https://github.com/wolowx/BiliLiveAutoTL/releases`。
- 主仓库只做本计划内的改动；不提交或推送用户的术语表修改。

## Review Focus

- 目标目录非空且没有 `install.json`：必须拒绝，不能覆盖源码安装或无关文件；测试在 Task 3。
- 更新时机器人或设置窗口在运行：必须中止且不覆盖任何文件；测试在 Task 2/3。
- 更新中途异常或依赖安装失败：必须自动恢复旧代码、配置和 `.venv`，用户数据不变；测试在 Task 4。
- ASR 安装取消/断网：不能留下“已安装”的假状态，机器人本身仍安装成功；测试在 Task 5。
- 中文安装路径/术语表：复制、备份、保留都必须按 UTF-8 正常处理；测试在 Task 3/4。

---

### Task 1: 版本信息、Release 地址与图标资源

**Files:**
- Create: `VERSION`
- Create: `src/app_info.py`
- Create: `assets/app.ico`（从 `D:\project1\live_translation_bot_icon_no_text.ico` 复制）
- Test: `tests/test_app_info.py`

**Interfaces:**
- Consumes: `src.version.describe_version(base_dir)`。
- Produces:
  - `APP_NAME = "BiliLiveAutoTL"`
  - `RELEASES_URL = "https://github.com/wolowx/BiliLiveAutoTL/releases"`
  - `read_version(base_dir: Path) -> str`
  - `version_label(base_dir: Path) -> str`

- [ ] **Step 1: 写失败测试**

```python
import json
from pathlib import Path

from src.app_info import read_version, version_label


def test_read_version_prefers_install_marker(tmp_path):
    (tmp_path / "VERSION").write_text("1.2.3\n", encoding="utf-8")
    (tmp_path / "install.json").write_text(
        json.dumps({"version": "1.3.0"}), encoding="utf-8"
    )
    assert read_version(tmp_path) == "1.3.0"
    assert version_label(tmp_path) == "版本 1.3.0"


def test_read_version_falls_back_to_version_file(tmp_path):
    (tmp_path / "VERSION").write_text("1.2.3\n", encoding="utf-8")
    assert read_version(tmp_path) == "1.2.3"


def test_read_version_falls_back_to_commit(tmp_path):
    assert read_version(tmp_path).startswith("commit")
```

- [ ] **Step 2: 运行确认失败**

Run: `cd /e/BiliLiveAutoTL && .venv/Scripts/python.exe -m pytest tests/test_app_info.py -q`
Expected: FAIL，`ModuleNotFoundError: src.app_info`。

- [ ] **Step 3: 实现**

- `VERSION` 写入 `1.0.0`。
- 复制图标：`cp /d/project1/live_translation_bot_icon_no_text.ico /e/BiliLiveAutoTL/assets/app.ico`。
- `read_version` 优先级：`install.json.version` → `VERSION` → `describe_version(base_dir)`；损坏的 JSON 跳过。
- `version_label` 返回 `f"版本 {read_version(base_dir)}"`。

- [ ] **Step 4: 运行确认通过**

Run: `cd /e/BiliLiveAutoTL && .venv/Scripts/python.exe -m pytest tests/test_app_info.py -q`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
cd /e/BiliLiveAutoTL
git add VERSION src/app_info.py assets/app.ico tests/test_app_info.py
git commit -m "feat: add app version metadata and icon"
```

---

### Task 2: 设置窗口图标、版本/更新按钮与 GUI 锁

**Files:**
- Modify: `tools/settings_gui.py`（`main()` 约 3896 行；底栏约 378-391 行）
- Test: `tests/test_settings_gui.py`

**Interfaces:**
- Consumes: Task 1 的 `version_label`、`RELEASES_URL`；`src.lock.SingleInstanceLock`。
- Produces:
  - `main()` 获取 `data/gui.lock`；第二个设置窗口直接提示并退出。
  - 窗口图标从 `assets/app.ico` 加载，缺失时静默跳过。
  - 底栏显示版本，并新增“检查更新”按钮，点击 `webbrowser.open(RELEASES_URL)`。

- [ ] **Step 1: 写失败测试**

在 `tests/test_settings_gui.py` 追加：

```python
def test_check_updates_opens_release_page(monkeypatch):
    import webbrowser
    from tools import settings_gui

    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url))
    settings_gui.open_release_page()
    assert opened == [settings_gui.RELEASES_URL]


def test_second_gui_lock_is_rejected(tmp_path):
    from src.lock import SingleInstanceLock

    first = SingleInstanceLock(tmp_path / "data" / "gui.lock")
    second = SingleInstanceLock(tmp_path / "data" / "gui.lock")
    assert first.acquire() is True
    try:
        assert second.acquire() is False
    finally:
        first.release()
```

- [ ] **Step 2: 运行确认失败**

Run: `cd /e/BiliLiveAutoTL && .venv/Scripts/python.exe -m pytest tests/test_settings_gui.py -q`
Expected: FAIL，`open_release_page` 不存在。

- [ ] **Step 3: 实现**

- 引入 `webbrowser`、`SingleInstanceLock`、`version_label`、`RELEASES_URL`、`assets` 路径。
- 新增模块级 `open_release_page() -> None`：直接 `webbrowser.open(RELEASES_URL)`。
- 新增 `_set_window_icon(root)`：`assets/app.ico` 存在时 `root.iconbitmap(default=...)`，`tk.TclError` 忽略。
- `main()`：
  - 先取 `SingleInstanceLock(base_dir / "data" / "gui.lock")`；失败 `messagebox.showinfo("设置窗口已打开", ...)` 后返回。
  - 创建窗口后调用 `_set_window_icon`。
  - `try: root.mainloop() finally: lock.release()`。
- 底栏：`status` 列 0；新增“检查更新”按钮列 1，版本 Label 列 2；“启动机器人/保存/取消”依次后移。
- 不改变原有 UI 风格、字号和日志逻辑。

- [ ] **Step 4: 运行确认通过**

Run: `cd /e/BiliLiveAutoTL && .venv/Scripts/python.exe -m pytest tests/test_settings_gui.py -q`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
cd /e/BiliLiveAutoTL
git add tools/settings_gui.py tests/test_settings_gui.py
git commit -m "feat: add update link, version label and GUI lock"
```

---

### Task 3: 安装器核心逻辑（校验、锁、备份、标记）

**Files:**
- Create: `packaging/__init__.py`（空）
- Create: `packaging/installer/__init__.py`（空）
- Create: `packaging/installer/install_core.py`
- Test: `tests/test_installer_core.py`

**Interfaces:**
- Consumes: 标准库、`msvcrt`。
- Produces:
  - `class InstallerError(Exception)`
  - `parse_version(text: str) -> tuple[int, ...]`
  - `compare_versions(a: str, b: str) -> int`
  - `requirements_hash(path: Path) -> str`
  - `read_install_marker(base: Path) -> dict | None`
  - `write_install_marker(base: Path, data: dict) -> None`
  - `validate_target(target: Path) -> None`
  - `lock_held(path: Path) -> bool`
  - `backup_current(target: Path, version: str) -> Path`
  - `restore_backup(target: Path, backup_dir: Path) -> None`
  - `copy_payload(payload: Path, target: Path, keep_existing: bool = True) -> None`
  - `CODE_ENTRIES: tuple[str, ...]`
  - `USER_ENTRIES: tuple[str, ...]`
  - `UPDATE_MARKER = "update_in_progress.json"`

- [ ] **Step 1: 写失败测试**

`tests/test_installer_core.py` 覆盖：

```python
def test_validate_target_accepts_empty_and_marker(tmp_path):
    validate_target(tmp_path)
    (tmp_path / "install.json").write_text(
        '{"version": "1.0.0"}', encoding="utf-8"
    )
    validate_target(tmp_path)


def test_validate_target_rejects_nonempty_without_marker(tmp_path):
    (tmp_path / "random.txt").write_text("x", encoding="utf-8")
    with pytest.raises(InstallerError, match="空目录"):
        validate_target(tmp_path)


def test_lock_held_true_for_real_locked_file(tmp_path):
    # Windows-only：子进程持锁，父进程 lock_held 返回 True
    ...


def test_backup_and_restore_keep_user_files(tmp_path):
    # 目标目录含 src/、config.json、data/、术语表
    # backup_current 后改代码；restore_backup 恢复代码和配置，data 不变
    ...


def test_copy_payload_does_not_overwrite_user_files(tmp_path):
    # payload 含 config.json 和 src/；目标已有用户 config.json 与术语表
    # copy_payload 后用户 config 与术语表保持不变
    ...
```

- [ ] **Step 2: 运行确认失败**

Run: `cd /e/BiliLiveAutoTL && .venv/Scripts/python.exe -m pytest tests/test_installer_core.py -q`
Expected: FAIL，模块不存在。

- [ ] **Step 3: 实现**

- `CODE_ENTRIES`：`src`、`tools`、`assets`、`docs`、`*.bat`、`requirements*.txt`、`README.md`、`VERSION`、`models.json`、`pytest.ini`、`config.example.json`、`用户设置.example.ini`、`提示词.example.txt`、`components.example.json`。
- `USER_ENTRIES`：`data`、`config.json`、`用户设置.ini`、`提示词.txt`、`components.json`、`*术语表.txt`、`backup`。
- `validate_target`：目录不存在→可创建；存在且非空且无 `install.json`→`InstallerError`；不可写→错误。
- `lock_held`：Windows 下 `open(..., "a+b")` 被拒绝或 `msvcrt.locking` 失败即 True；非 Windows 返回 False。
- `backup_current`：创建 `target/backup/<version>/{code,config,venv}`；复制 `CODE_ENTRIES`、四个配置文件、术语表、`.venv`；只保留最近一份备份。
- `restore_backup`：删除目标中的代码/配置/`.venv`，从备份复制回来；`data` 不动。
- `copy_payload`：复制 payload 内容；`keep_existing=True` 时对 `USER_ENTRIES` 和术语表不覆盖。

- [ ] **Step 4: 运行确认通过**

Run: `cd /e/BiliLiveAutoTL && .venv/Scripts/python.exe -m pytest tests/test_installer_core.py -q`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
cd /e/BiliLiveAutoTL
git add packaging tests/test_installer_core.py
git commit -m "feat: add installer core validation and backup logic"
```

---

### Task 4: 安装/更新编排（venv、离线依赖、回滚）

**Files:**
- Create: `packaging/installer/apply.py`
- Test: `tests/test_installer_apply.py`

**Interfaces:**
- Consumes: Task 3 的 `install_core`。
- Produces:
  - `install(payload: Path, target: Path, *, runner=subprocess.run, progress=None) -> dict`
  - `ensure_venv(python: Path, venv: Path, runner) -> Path`
  - `install_requirements(venv_python: Path, wheelhouse: Path, requirements: Path, runner) -> None`
  - `run_smoke(venv_python: Path, target: Path, runner) -> None`

- [ ] **Step 1: 写失败测试**

- `test_install_copies_payload_and_writes_marker`：用临时 payload/target 和假 runner；断言 `install.json` 有版本、依赖哈希、安装目录。
- `test_install_rolls_back_on_dependency_failure`：让 runner 在 pip 阶段抛错；断言旧代码/config/`.venv` 恢复、`update_in_progress.json` 被清掉。
- `test_update_preserves_data_and_glossary`：target 有 `data/`、术语表；更新后内容不变。

Run: `cd /e/BiliLiveAutoTL && .venv/Scripts/python.exe -m pytest tests/test_installer_apply.py -q`
Expected: FAIL。

- [ ] **Step 2: 实现**

- `install` 顺序：`validate_target` → `lock_held(bot/gui)` → 读旧 marker → 备份（旧安装）→ 写 `update_in_progress.json` → `copy_payload` → `ensure_venv` → `install_requirements` → `init_config`（仅缺文件时）→ `run_smoke` → 写 `install.json` → 删除 marker → 删除 staging。
- `ensure_venv`：`python -m venv <target>/.venv`；已存在则跳过。
- `install_requirements`：`venv_python -m pip install --no-index --find-links wheelhouse -r requirements.txt`。
- `run_smoke`：`venv_python -c "import bilibili_api, httpx, openai"`。
- 任何异常：`restore_backup`（若有）并删除 marker，再抛 `InstallerError`。

- [ ] **Step 3: 运行确认通过**

Run: `cd /e/BiliLiveAutoTL && .venv/Scripts/python.exe -m pytest tests/test_installer_apply.py -q`
Expected: PASS。

- [ ] **Step 4: 提交**

```bash
cd /e/BiliLiveAutoTL
git add packaging/installer/apply.py tests/test_installer_apply.py
git commit -m "feat: add installer apply and rollback flow"
```

---

### Task 5: 安装器 GUI 与可选 ASR

**Files:**
- Create: `packaging/installer/installer_gui.py`
- Create: `packaging/installer/asr_step.py`
- Test: `tests/test_installer_asr.py`

**Interfaces:**
- Consumes: Task 4 的 `install`。
- Produces:
  - `installer_gui.py --payload <dir> --target <dir>`：显示进度、执行 `install`、可选 ASR、完成后可打开设置窗口。
  - `asr_step.run_asr(target: Path, python: Path, on_line, cancel) -> None`
  - `asr_step.cleanup_partial(target: Path) -> None`

- [ ] **Step 1: 写失败测试**

- `test_cleanup_partial_removes_asr_venv_and_model`：创建 `data/asr-venv` 和模型目录；调用后两者不存在。
- `test_run_asr_skips_when_cancelled`：假 runner 在开始前取消；断言没有启动安装并清理部分目录。

Run: `cd /e/BiliLiveAutoTL && .venv/Scripts/python.exe -m pytest tests/test_installer_asr.py -q`
Expected: FAIL。

- [ ] **Step 2: 实现**

- `installer_gui.py`：Tk 窗口，显示当前步骤/进度；调用 `install`；结束后询问“现在安装 ASR 吗？”；是→`run_asr`，否→完成。
- `asr_step`：用 `tools/asr_setup.py install --flavor auto --python <target>/python/python.exe` 和 `download-model`；逐行读取输出到 GUI；取消时终止进程并 `cleanup_partial`。
- 不把 ASR 失败视为整体安装失败；记录状态并提示可在组件页重装。

- [ ] **Step 3: 运行确认通过**

Run: `cd /e/BiliLiveAutoTL && .venv/Scripts/python.exe -m pytest tests/test_installer_asr.py -q`
Expected: PASS。

- [ ] **Step 4: 提交**

```bash
cd /e/BiliLiveAutoTL
git add packaging/installer/installer_gui.py packaging/installer/asr_step.py tests/test_installer_asr.py
git commit -m "feat: add installer GUI and optional ASR step"
```

---

### Task 6: 构建脚本与 Inno Setup 脚本

**Files:**
- Create: `packaging/build_release.py`
- Create: `packaging/installer.iss`
- Modify: `.gitignore`（`dist/`、`build/`、`wheelhouse/`）
- Test: `tests/test_build_release.py`

**Interfaces:**
- Consumes: `VERSION`、`requirements.txt`、Python 3.12 安装目录、`assets/app.ico`。
- Produces:
  - `build_release.py --no-inno`：生成 `build/payload/{code,python,wheelhouse,installer}`。
  - `build_release.py`：调用 `ISCC.exe packaging/installer.iss`，输出 `dist/BiliLiveAutoTL-Setup-<version>.exe`。
  - `copy_python_runtime(src, dest)`：复制 Python 运行时时排除 `Lib/site-packages`、`Lib/test`、`Lib/idlelib`、`__pycache__`。
  - `collect_code(root, dest)`：按 `CODE_ENTRIES` 复制，排除 `.venv`、`data`、用户配置。

- [ ] **Step 1: 写失败测试**

- `test_copy_python_runtime_excludes_site_packages`：临时目录造 `python.exe`、`Lib/site-packages/x`、`Lib/venv/__init__.py`；断言只保留需要的。
- `test_collect_code_excludes_user_data`：root 含 `src/a.py`、`config.json`、`data/log.txt`；断言 payload 只有 `src/a.py` 和允许的示例。

Run: `cd /e/BiliLiveAutoTL && .venv/Scripts/python.exe -m pytest tests/test_build_release.py -q`
Expected: FAIL。

- [ ] **Step 2: 实现构建脚本**

- `build_release.py` 先用 `--no-inno` 跑通 payload；再查找 `ISCC.exe`（`PATH`、`Program Files (x86)\Inno Setup 6`、`Program Files\Inno Setup 6`）。
- `installer.iss`：
  - `DefaultDirName={localappdata}\BiliLiveAutoTL`
  - `PrivilegesRequired=lowest`
  - `OutputDir=..\dist`、`OutputBaseFilename=BiliLiveAutoTL-Setup-{#AppVersion}`
  - `SetupIconFile=..\assets\app.ico`
  - `[Files]` 把 payload 解压到 `{app}\_install\{#AppVersion}`
  - `[Run]` 启动 `_install\{#AppVersion}\python\pythonw.exe` + `installer\installer_gui.py --payload ... --target {app}`，`waituntilterminated`
  - `[Icons]` 桌面/开始菜单指向 `{app}\.venv\Scripts\pythonw.exe tools\settings_gui.py`
  - `[UninstallDelete]` 删除 `src/tools/assets/python/wheelhouse/.venv/installer/_install/*.bat/install.json/update_in_progress.json`，保留 `data/`、四个配置、术语表、`backup/`
  - `[Code]` 安装前用 `TFileStream` 尝试独占打开 `data\bot.lock`/`data\gui.lock`，被占用则提示并中止

- [ ] **Step 3: 运行确认通过**

Run: `cd /e/BiliLiveAutoTL && .venv/Scripts/python.exe -m pytest tests/test_build_release.py -q`
Expected: PASS。

- [ ] **Step 4: 提交**

```bash
cd /e/BiliLiveAutoTL
git add packaging .gitignore tests/test_build_release.py
git commit -m "feat: add release build script and Inno Setup script"
```

---

### Task 7: 构建 Setup.exe 并做首装/更新冒烟

**Files:**
- 无新代码；修复构建/安装冒烟暴露的问题。

- [ ] **Step 1: 安装 Inno Setup 6（构建机）**

- 若无 `ISCC.exe`，从 `https://jrsoftware.org/isdl.php` 下载并静默安装；记录版本。
- 确认 `ISCC.exe` 可用。

- [ ] **Step 2: 构建**

Run: `cd /e/BiliLiveAutoTL && .venv/Scripts/python.exe packaging/build_release.py`
Expected: 生成 `dist/BiliLiveAutoTL-Setup-1.0.0.exe`，无错误。

- [ ] **Step 3: 首装冒烟（隔离目录，跳过 ASR）**

- 运行 Setup，安装到 `%TEMP%\BiliLiveAutoTL-install-test`。
- 不勾选 ASR；确认 `.venv`、`config.json`、`install.json`、快捷方式生成。
- 启动设置窗口，确认图标、版本、检查更新按钮正常。

- [ ] **Step 4: 更新冒烟**

- 修改 `VERSION` 为 `1.0.1`，重新构建；在测试目录上运行新 Setup。
- 确认旧配置、`data/`、术语表保留，`install.json` 版本变为 `1.0.1`，备份目录存在。

- [ ] **Step 5: 回滚冒烟**

- 人为让 `requirements.txt` 的 wheelhouse 缺失一个包，触发失败；确认旧代码/配置/`.venv` 恢复，`update_in_progress.json` 清除。

- [ ] **Step 6: 提交修复**

```bash
cd /e/BiliLiveAutoTL
git add packaging src tools tests VERSION assets .gitignore README.md
git commit -m "fix: address installer build and smoke issues"
```

---

### Task 8: README 与发布说明

**Files:**
- Modify: `README.md`
- Test: 无（文档）

- [ ] **Step 1: 写 README 安装/更新章节**

- Releases 下载 Setup.exe；SmartScreen “更多信息 → 仍要运行”。
- 首次安装：选目录、自带 Python/依赖、ASR 约 4~6GB 可跳过。
- 更新：关闭机器人和设置窗口，运行新版 Setup；自动保留数据、配置、术语表、ASR。
- 不支持 Program Files、移动安装目录、自动迁移源码安装。
- “检查更新”只打开浏览器页面；用户可用代理下载。

- [ ] **Step 2: 跑全量测试**

Run: `cd /e/BiliLiveAutoTL && .venv/Scripts/python.exe -m pytest -q`
Expected: 全部通过。

- [ ] **Step 3: 提交**

```bash
cd /e/BiliLiveAutoTL
git add README.md
git commit -m "docs: add installer and update guide"
```

---

## 完成标准

- `pytest` 全量通过。
- `dist/BiliLiveAutoTL-Setup-<version>.exe` 可构建。
- 干净目录首装、更新、回滚各成功一次；用户数据始终保留。
- 安装器不访问 GitHub；ASR 可跳过/取消。
- 主仓库没有提交用户的术语表改动。
