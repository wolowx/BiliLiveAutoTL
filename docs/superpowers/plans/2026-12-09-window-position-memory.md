# 双显示器窗口位置记忆 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** GUI 与 CMD 日志窗口分别记住并恢复所在显示器、位置和大小，显示器变化时回退主屏并保证完整可见。

**Architecture:** 新增 `src/window_placement.py` 负责 Win32 显示器枚举、位置校验/钳制、JSON 持久化与文件锁。GUI 用 Tk `<Configure>`/关闭事件保存；机器人进程用 `GetConsoleWindow` + 后台轮询保存自己的控制台窗口。

**Tech Stack:** Python 3.12、ctypes/Win32、Tkinter、pytest。

**Spec:** `docs/superpowers/specs/2026-12-09-window-position-memory-design.md`

## Global Constraints

- 不改变 UI 样式、窗口功能、日志输出。
- 不改 `E:\LiveTranslate` / `E:\BiliDanmakuBridge`。
- 两个窗口的键必须独立，不能互相覆盖。
- 文件名/路径保持 ASCII 或现有中文数据文件风格；测试不依赖真实显示器。
- 每个任务结束跑全量 pytest 并本地提交。

## Review Focus

- 显示器设备名变化但主屏可用：不能把窗口放到屏幕外。
- 任务栏/工作区变化：工作区不一致时回退主屏。
- GUI 最大化/最小化：不能保存异常矩形。
- 控制台最小化/关闭：轮询不能写入负坐标或异常尺寸。
- 两个进程同时保存：不能丢失另一个键。

---

### Task 1: 窗口位置核心模块

**Files:**
- Create: `src/window_placement.py`
- Test: `tests/test_window_placement.py`

**Interfaces:**
- `Monitor(device, rect, work, primary)` dataclass
- `Placement` dict-like payload: `monitor_device`, `monitor_rect`, `monitor_work`, `primary`, `x`, `y`, `width`, `height`
- `enumerate_monitors() -> list[Monitor]`
- `monitor_from_rect(rect, monitors) -> Monitor | None`
- `placement_from_rect(rect, monitors) -> dict | None`
- `resolve_placement(saved, monitors, default_size, min_size=(400,300)) -> tuple[Monitor, tuple[int,int,int,int]] | None`
- `load_placements(path) -> dict`
- `save_placement(path, key, placement) -> None`（文件锁 + 原子写）
- `data/窗口位置.json` 路径由调用方传入。

- [ ] **Step 1: 写失败测试**
  - `test_resolve_keeps_same_monitor_rect`
  - `test_resolve_falls_back_when_monitor_missing`
  - `test_resolve_falls_back_when_resolution_changed`
  - `test_resolve_falls_back_when_window_outside_work_area`
  - `test_resolve_clamps_oversized_window_to_primary`
  - `test_save_placement_keeps_other_keys`
  - `test_load_placements_handles_missing_or_bad_json`
- [ ] **Step 2: 跑测试确认失败**
- [ ] **Step 3: 实现**
  - Win32 structs + EnumDisplayMonitors/GetMonitorInfoW；非 Windows 返回空列表。
  - 纯函数 resolve：设备名 + 矩形/工作区一致才恢复；否则主屏居中/钳制。
  - 文件锁 `msvcrt.locking`，非 Windows 用 threading.Lock；`.tmp` + `os.replace`。
- [ ] **Step 4: 跑全量测试**
- [ ] **Step 5: 提交** `feat: add window placement memory core`

### Task 2: GUI 恢复与自动保存

**Files:**
- Modify: `tools/settings_gui.py:192-215, 3819-3849`
- Test: `tests/test_window_placement.py`（解析/保存辅助）

**Interfaces:**
- `parse_tk_geometry(text) -> (x,y,w,h) | None`
- `load_window_rect(path, key, default_size) -> (x,y,w,h)`

- [ ] **Step 1: 写失败测试**：`test_parse_tk_geometry_positive_and_negative`、`test_load_window_rect_falls_back_without_saved`。
- [ ] **Step 2: 跑测试确认失败**
- [ ] **Step 3: 实现**
  - `main()` 创建 root 后读取 `gui` 并 `root.geometry(...)`；无保存保持 `930x930`。
  - 根窗口 `<Configure>` 正常状态防抖 500ms 保存；`on_close` 立即保存。
  - 最大化/最小化不更新普通矩形。
- [ ] **Step 4: 跑全量测试**
- [ ] **Step 5: 提交** `feat: remember GUI window placement`

### Task 3: CMD 日志窗口恢复与自动保存

**Files:**
- Modify: `src/main.py:1000-1030, 1290-1295`
- Modify: `DanmakuBot.bat`
- Modify: `src/window_placement.py`
- Test: `tests/test_window_placement.py`

**Interfaces:**
- `get_console_window() -> int`
- `get_window_rect(hwnd) -> tuple | None`
- `set_window_rect(hwnd, rect) -> bool`
- `is_window_minimized(hwnd) -> bool`
- `start_console_tracker(base_dir) -> threading.Thread | None`

- [ ] **Step 1: 写失败测试**：`test_console_tracker_disabled_without_env`（不启动线程）、`test_console_default_rect_is_none_without_window`（mock `get_console_window` 返回 0）。
- [ ] **Step 2: 跑测试确认失败**
- [ ] **Step 3: 实现**
  - `start_console_tracker` 检查 `os.name == "nt"` 和 `DANMAKUBOT_WINDOW=1`；取 HWND，恢复 `console` 键，启动 daemon 轮询，atexit 保存。
  - `DanmakuBot.bat :run_bot` 设置 `DANMAKUBOT_WINDOW=1`。
  - `main()` 启动时调用。
- [ ] **Step 4: 跑全量测试**
- [ ] **Step 5: 提交** `feat: remember CMD console placement`

### Task 4: 文档与最终验证

**Files:**
- Modify: `README.md`
- Modify: `docs/superpowers/specs/2026-10-19-bili-live-auto-translate-design.md`

- [ ] 记录 `data/窗口位置.json`、双窗口独立记忆、显示器变化回退规则。
- [ ] 跑全量 pytest 并记录通过数。
- [ ] 提交 `docs: document window placement memory`。
