# 双显示器窗口位置记忆设计

- 日期：2026-12-09
- 范围：设置窗口 GUI + 机器人 CMD 日志窗口
- 约束：不改变现有 UI 样式、窗口功能、日志输出逻辑

## 目标

- GUI 与 CMD 窗口分别记住上次所在显示器、位置和大小。
- 下次启动分别恢复，不统一回主屏。
- 持久化到 `data/窗口位置.json`，两个键互相独立。
- 显示器断开、分辨率/工作区变化、窗口超出屏幕时回退到当前主显示器，并保证完整可见。
- 用户拖动/缩放后自动更新记忆，无需手动保存。

## 非目标

- GUI 不记住最大化/最小化状态（只记普通窗口矩形）；CMD 窗口额外记录是否最大化。
- 不改变日志内容、发送逻辑、设置窗口布局。
- 不处理 Linux/macOS 的多显示器差异。

## 约束

- Windows 多显示器布局可能变化：不能只存显示器编号。
- Tk 窗口与独立控制台窗口由不同进程管理。
- GUI（pythonw）关闭后 CMD 窗口仍可能运行，因此 CMD 位置必须由机器人进程自己保存。
- 两个进程可能同时写同一个 JSON，需要文件锁 + 原子替换。

## 方案选择

- **采用：各进程管理自己的窗口。** GUI 用 Tk `<Configure>` + 关闭事件；机器人用 `GetConsoleWindow` + 后台轮询。共享 JSON，文件锁保护读改写。
- 不采用：GUI 统一轮询两个窗口。GUI 关闭后无法记录 CMD 最终位置。

## 设计

### 持久化格式

`data/窗口位置.json`：

```json
{
  "version": 1,
  "gui": {
    "monitor_device": "\\\\.\\DISPLAY2",
    "monitor_rect": [1920, 0, 3840, 1080],
    "monitor_work": [1920, 0, 3840, 1040],
    "primary": false,
    "x": 2000, "y": 100, "width": 930, "height": 930
  },
  "console": {
    "...": "同上",
    "maximized": false
  }
}
```

`maximized` 只由 CMD 窗口写入；为 `true` 时 `x/y/width/height` 保存的是还原后的普通矩形，而不是最大化时带不可见边框的 `GetWindowRect`。

显示器身份用 `szDevice`（如 `\\.\DISPLAY2`）+ 完整矩形 + 工作区 + 主屏标记。恢复时必须设备存在且矩形/工作区一致；否则回退主屏。

### 恢复规则

1. 读对应键；没有或损坏 → 保持默认（首次启动），随后开始记录。
2. 按 `monitor_device` 找显示器；找不到 → 主屏。
3. 找到但 `monitor_rect`/`monitor_work` 与保存时不同 → 主屏。
4. 窗口矩形未完整落在该显示器工作区内时：若仍有 ≥75% 面积与该工作区重叠（最大化窗口的不可见边框），钳制到工作区并保留原显示器；重叠不足 → 主屏。
5. 回退主屏时：宽高钳制到工作区（保留最小尺寸），居中放置，确保完整可见。
6. 正常恢复：使用保存的绝对矩形；`maximized` 为 `true` 时先摆放普通矩形，再 `ShowWindow(SW_MAXIMIZE)`。

### GUI

- `tools/settings_gui.py main()` 启动时读取 `gui` 键并设置 `geometry`。
- 绑定根窗口 `<Configure>`，正常状态下防抖 500ms 保存；`on_close` 立即保存。
- 最大化/最小化时不覆盖最后一次普通矩形。

### CMD 窗口

- `DanmakuBot.bat` 的 `:run_bot` 设置 `DANMAKUBOT_WINDOW=1`，避免手动 `python src/main.py` 时误移终端。
- `src/main.py` 在 `sys.path` 就绪后、导入重模块之前调用 `start_console_tracker(ROOT)`：
  - `GetConsoleWindow()` 取 HWND，读取 `console` 键并 `MoveWindow` 恢复；保存过最大化时再 `SW_MAXIMIZE`。
  - 最大化时用 `GetWindowPlacement().rcNormalPosition` 作为保存矩形，避免把不可见边框当成窗口越界。
  - 后台线程每秒检查矩形与最大化状态，变化即保存；最小化时跳过。
  - `atexit` 再保存一次。
- 不使用窗口标题查找，避免多实例/标题变化。

### 文件写入

- `src/window_placement.py` 提供 `load_placements` / `save_placement` / `resolve_placement` / `placement_from_rect`。
- 保存用 `.tmp` + `os.replace`；用 `msvcrt.locking` 锁 `data/窗口位置.json.lock` 做读-改-写。

## 留给实现者

- 具体 Win32 结构体/callback 写法、Tk geometry 解析、测试替身。
- 控制台默认尺寸（首次启动不移动，沿用系统默认）。
