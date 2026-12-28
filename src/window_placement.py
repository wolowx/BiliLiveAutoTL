# -*- coding: utf-8 -*-
"""窗口位置记忆：多显示器枚举、位置校验、JSON 持久化。

GUI、CMD 日志窗口、系统声音试译窗口分别保存到 data/窗口位置.json 的
gui / console / console_test 键。
显示器身份使用设备名 + 完整矩形 + 工作区；任一项变化就回退主显示器。
"""

from __future__ import annotations

import atexit
import ctypes
import json
import logging
import os
import re
import subprocess
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("autotl.window")

PLACEMENT_FILE = "窗口位置.json"
CONSOLE_KEY = "console"
SYSTEM_AUDIO_CONSOLE_KEY = "console_test"
DEFAULT_MIN_SIZE = (400, 300)
_TK_GEOMETRY_RE = re.compile(r"^(\d+)x(\d+)([+-]\d+)([+-]\d+)$")
_THREAD_LOCK = threading.Lock()

if os.name == "nt":
    from ctypes import wintypes

    class RECT(ctypes.Structure):
        _fields_ = [
            ("left", wintypes.LONG),
            ("top", wintypes.LONG),
            ("right", wintypes.LONG),
            ("bottom", wintypes.LONG),
        ]

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", RECT),
            ("rcWork", RECT),
            ("dwFlags", wintypes.DWORD),
            ("szDevice", wintypes.WCHAR * 32),
        ]

    class POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class WINDOWPLACEMENT(ctypes.Structure):
        _fields_ = [
            ("length", wintypes.UINT),
            ("flags", wintypes.UINT),
            ("showCmd", wintypes.UINT),
            ("ptMinPosition", POINT),
            ("ptMaxPosition", POINT),
            ("rcNormalPosition", RECT),
        ]

    _MONITORENUMPROC = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(RECT),
        wintypes.LPARAM,
    )

    _USER32 = ctypes.windll.user32
    _USER32.GetMonitorInfoW.argtypes = [
        wintypes.HMONITOR,
        ctypes.POINTER(MONITORINFOEXW),
    ]
    _USER32.GetMonitorInfoW.restype = wintypes.BOOL
    _USER32.EnumDisplayMonitors.argtypes = [
        wintypes.HDC,
        ctypes.POINTER(RECT),
        _MONITORENUMPROC,
        wintypes.LPARAM,
    ]
    _USER32.EnumDisplayMonitors.restype = wintypes.BOOL
    _USER32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
    _USER32.GetWindowRect.restype = wintypes.BOOL
    _USER32.MoveWindow.argtypes = [
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.BOOL,
    ]
    _USER32.MoveWindow.restype = wintypes.BOOL
    _USER32.IsIconic.argtypes = [wintypes.HWND]
    _USER32.IsIconic.restype = wintypes.BOOL
else:  # pragma: no cover - 本项目只运行 Windows
    RECT = None
    MONITORINFOEXW = None
    WINDOWPLACEMENT = None
    _MONITORENUMPROC = None


@dataclass(frozen=True)
class Monitor:
    device: str
    rect: tuple[int, int, int, int]
    work: tuple[int, int, int, int]
    primary: bool


_DPI_READY = False


def enable_dpi_awareness() -> None:
    """与设置窗口使用同一套坐标，避免 GUI/CMD 看到不同的显示器矩形。"""
    global _DPI_READY
    if _DPI_READY or os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    _DPI_READY = True


def placement_path(base_dir: Path) -> Path:
    return Path(base_dir) / "data" / PLACEMENT_FILE


def _rect_tuple(rect) -> tuple[int, int, int, int] | None:
    try:
        values = tuple(int(value) for value in rect)
    except (TypeError, ValueError):
        return None
    if len(values) != 4 or values[2] <= values[0] or values[3] <= values[1]:
        return None
    return values


def _window_tuple(rect) -> tuple[int, int, int, int] | None:
    try:
        x, y, width, height = (int(value) for value in rect)
    except (TypeError, ValueError):
        return None
    if width <= 0 or height <= 0:
        return None
    return (x, y, width, height)


def _work_size(work: tuple[int, int, int, int]) -> tuple[int, int]:
    return (work[2] - work[0], work[3] - work[1])


def _contains(outer: tuple[int, int, int, int], inner) -> bool:
    x, y, width, height = inner
    return (
        outer[0] <= x
        and outer[1] <= y
        and x + width <= outer[2]
        and y + height <= outer[3]
    )


def _overlap_ratio(
    work: tuple[int, int, int, int], window
) -> float:
    """窗口面积中落在工作区内的比例。最大化窗口会略微超出工作区。"""
    x, y, width, height = window
    overlap_width = max(0, min(x + width, work[2]) - max(x, work[0]))
    overlap_height = max(0, min(y + height, work[3]) - max(y, work[1]))
    area = width * height
    if area <= 0:
        return 0.0
    return (overlap_width * overlap_height) / area


def _clamp_to_work(
    rect, work: tuple[int, int, int, int], min_size
) -> tuple[int, int, int, int]:
    x, y, width, height = rect
    work_width, work_height = _work_size(work)
    min_width = min(int(min_size[0]), work_width)
    min_height = min(int(min_size[1]), work_height)
    width = max(min_width, min(width, work_width))
    height = max(min_height, min(height, work_height))
    x = max(work[0], min(x, work[2] - width))
    y = max(work[1], min(y, work[3] - height))
    return (x, y, width, height)


def _center_in_work(
    size, work: tuple[int, int, int, int]
) -> tuple[int, int, int, int]:
    width, height = size
    work_width, work_height = _work_size(work)
    width = max(1, min(int(width), work_width))
    height = max(1, min(int(height), work_height))
    x = work[0] + (work_width - width) // 2
    y = work[1] + (work_height - height) // 2
    return (x, y, width, height)


def enumerate_monitors() -> list[Monitor]:
    """当前所有显示器；非 Windows 或无显示器时返回空列表。"""
    if os.name != "nt":
        return []
    user32 = ctypes.windll.user32
    monitors: list[Monitor] = []

    @_MONITORENUMPROC
    def callback(hmonitor, _hdc, _rect, _data):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(info)
        if user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
            monitors.append(
                Monitor(
                    device=str(info.szDevice),
                    rect=(
                        info.rcMonitor.left,
                        info.rcMonitor.top,
                        info.rcMonitor.right,
                        info.rcMonitor.bottom,
                    ),
                    work=(
                        info.rcWork.left,
                        info.rcWork.top,
                        info.rcWork.right,
                        info.rcWork.bottom,
                    ),
                    primary=bool(info.dwFlags & 1),
                )
            )
        return True

    try:
        user32.EnumDisplayMonitors(None, None, callback, 0)
    except Exception as exc:
        log.warning("枚举显示器失败: %s", exc)
        return []
    return monitors


def monitor_from_rect(rect, monitors: list[Monitor]) -> Monitor | None:
    window = _window_tuple(rect)
    if window is None or not monitors:
        return None
    x, y, width, height = window
    best = None
    best_area = 0
    for monitor in monitors:
        left, top, right, bottom = monitor.rect
        overlap_width = max(
            0, min(x + width, right) - max(x, left)
        )
        overlap_height = max(
            0, min(y + height, bottom) - max(y, top)
        )
        area = overlap_width * overlap_height
        if area > best_area:
            best = monitor
            best_area = area
    if best is not None:
        return best
    cx, cy = x + width // 2, y + height // 2
    for monitor in monitors:
        left, top, right, bottom = monitor.rect
        if left <= cx < right and top <= cy < bottom:
            return monitor
    return next((m for m in monitors if m.primary), monitors[0])


def placement_from_rect(
    rect, monitors: list[Monitor], *, maximized: bool = False
) -> dict | None:
    window = _window_tuple(rect)
    if window is None:
        return None
    monitor = monitor_from_rect(window, monitors)
    if monitor is None:
        return None
    x, y, width, height = window
    return {
        "monitor_device": monitor.device,
        "monitor_rect": list(monitor.rect),
        "monitor_work": list(monitor.work),
        "primary": monitor.primary,
        "maximized": bool(maximized),
        "x": x,
        "y": y,
        "width": width,
        "height": height,
    }


def resolve_placement(
    saved: dict | None,
    monitors: list[Monitor],
    default_size,
    min_size=DEFAULT_MIN_SIZE,
):
    """返回 (显示器, (x,y,w,h))；没有保存或没有显示器时返回 None。"""
    if not monitors:
        return None
    if not isinstance(saved, dict):
        return None
    primary = next((m for m in monitors if m.primary), monitors[0])
    saved_rect = _rect_tuple(saved.get("monitor_rect"))
    saved_work = _rect_tuple(saved.get("monitor_work"))
    window = _window_tuple(
        (
            saved.get("x"),
            saved.get("y"),
            saved.get("width"),
            saved.get("height"),
        )
    )
    size = default_size
    if window is not None:
        size = (window[2], window[3])

    monitor = next(
        (
            item
            for item in monitors
            if item.device == str(saved.get("monitor_device") or "")
        ),
        None,
    )
    if (
        monitor is None
        or saved_rect is None
        or saved_work is None
        or monitor.rect != saved_rect
        or monitor.work != saved_work
        or window is None
    ):
        return primary, _center_in_work(
            _clamp_size(size, primary.work, min_size), primary.work
        )
    if _contains(monitor.work, window):
        return monitor, window
    # 最大化窗口的 GetWindowRect 会比工作区大出不可见的缩放边框，
    # 只要绝大部分仍在原显示器内，就夹回工作区而不是判定为换了显示器。
    if _overlap_ratio(monitor.work, window) >= 0.75:
        return monitor, _clamp_to_work(window, monitor.work, min_size)
    return primary, _center_in_work(
        _clamp_size(size, primary.work, min_size), primary.work
    )


def _clamp_size(size, work, min_size):
    width, height = size
    work_width, work_height = _work_size(work)
    return (
        max(min(int(min_size[0]), work_width), min(int(width), work_width)),
        max(min(int(min_size[1]), work_height), min(int(height), work_height)),
    )


def load_placements(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


@contextmanager
def _file_lock(path: Path):
    lock_path = Path(str(path) + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        with _THREAD_LOCK:
            yield
        return
    import msvcrt

    handle = open(lock_path, "a+b")
    try:
        handle.seek(0)
        if handle.read(1) == b"":
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        deadline = time.monotonic() + 10
        while True:
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    finally:
        handle.close()


def save_placement(path: Path, key: str, placement: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _file_lock(path):
        data = load_placements(path)
        data["version"] = 1
        data[key] = placement
        temp = path.with_name(path.name + ".tmp")
        temp.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temp, path)


def load_window_rect(path: Path, key: str, default_size):
    enable_dpi_awareness()
    saved = load_placements(path).get(key)
    if not isinstance(saved, dict):
        return None
    resolved = resolve_placement(saved, enumerate_monitors(), default_size)
    return resolved[1] if resolved else None


def parse_tk_geometry(text: str):
    match = _TK_GEOMETRY_RE.match(str(text or "").strip())
    if not match:
        return None
    width, height, x, y = (int(part) for part in match.groups())
    if width <= 0 or height <= 0:
        return None
    return (x, y, width, height)


def get_console_window() -> int:
    if os.name != "nt":
        return 0
    try:
        func = ctypes.windll.kernel32.GetConsoleWindow
        func.restype = ctypes.c_void_p
        return int(func() or 0)
    except Exception:
        return 0


def get_window_rect(hwnd: int):
    if os.name != "nt" or not hwnd:
        return None
    try:
        rect = RECT()
        if not ctypes.windll.user32.GetWindowRect(
            ctypes.c_void_p(hwnd), ctypes.byref(rect)
        ):
            return None
        return (
            rect.left,
            rect.top,
            rect.right - rect.left,
            rect.bottom - rect.top,
        )
    except Exception:
        return None


def set_window_rect(hwnd: int, rect) -> bool:
    window = _window_tuple(rect)
    if os.name != "nt" or not hwnd or window is None:
        return False
    try:
        x, y, width, height = window
        return bool(
            ctypes.windll.user32.MoveWindow(
                ctypes.c_void_p(hwnd),
                int(x),
                int(y),
                int(width),
                int(height),
                True,
            )
        )
    except Exception:
        return False


def show_window(hwnd: int, show: bool = True) -> bool:
    if os.name != "nt" or not hwnd:
        return False
    try:
        return bool(
            ctypes.windll.user32.ShowWindow(
                ctypes.c_void_p(hwnd), 5 if show else 0
            )
        )
    except Exception:
        return False


def hidden_console_startup_info(
    base_dir: Path, *, key: str = CONSOLE_KEY
):
    """有已保存的 CMD 位置时，让新控制台先隐藏，等窗口跟踪器摆好再显示。"""
    if os.name != "nt":
        return None
    if base_dir is not None:
        saved = load_placements(placement_path(base_dir)).get(key)
        if not isinstance(saved, dict):
            return None
    info = subprocess.STARTUPINFO()
    info.dwFlags |= 0x00000001  # STARTF_USESHOWWINDOW
    info.wShowWindow = 0  # SW_HIDE
    return info


def is_window_minimized(hwnd: int) -> bool:
    if os.name != "nt" or not hwnd:
        return False
    try:
        return bool(
            ctypes.windll.user32.IsIconic(ctypes.c_void_p(hwnd))
        )
    except Exception:
        return False


def is_window_maximized(hwnd: int) -> bool:
    if os.name != "nt" or not hwnd:
        return False
    try:
        return bool(
            ctypes.windll.user32.IsZoomed(ctypes.c_void_p(hwnd))
        )
    except Exception:
        return False


def get_window_normal_rect(hwnd: int):
    """返回窗口还原后的矩形；最大化时 GetWindowRect 会带不可见边框。"""
    if os.name != "nt" or not hwnd:
        return None
    try:
        placement = WINDOWPLACEMENT()
        placement.length = ctypes.sizeof(placement)
        if not ctypes.windll.user32.GetWindowPlacement(
            ctypes.c_void_p(hwnd), ctypes.byref(placement)
        ):
            return None
        rect = placement.rcNormalPosition
        return (
            rect.left,
            rect.top,
            rect.right - rect.left,
            rect.bottom - rect.top,
        )
    except Exception:
        return None


def maximize_window(hwnd: int) -> bool:
    if os.name != "nt" or not hwnd:
        return False
    try:
        return bool(
            ctypes.windll.user32.ShowWindow(ctypes.c_void_p(hwnd), 3)
        )
    except Exception:
        return False


def _save_window(
    path: Path,
    key: str,
    rect,
    monitors: list[Monitor] | None = None,
    *,
    maximized: bool = False,
) -> None:
    placement = placement_from_rect(
        rect, monitors or enumerate_monitors(), maximized=maximized
    )
    if placement is None:
        return
    try:
        save_placement(path, key, placement)
    except Exception as exc:
        log.warning("保存窗口位置失败: %s", exc)


def _console_save_state(hwnd: int):
    """返回 (要保存的矩形, 是否最大化)；最大化时用还原矩形。"""
    rect = get_window_rect(hwnd)
    if rect is None:
        return None, False
    maximized = is_window_maximized(hwnd)
    if maximized:
        normal = get_window_normal_rect(hwnd)
        if normal is not None:
            rect = normal
    return rect, maximized


def start_console_tracker(
    base_dir: Path,
    *,
    enabled: bool | None = None,
    key: str = CONSOLE_KEY,
    default_size: tuple[int, int] = (900, 600),
):
    """进程内恢复并持续保存 CMD 窗口位置（按 key 区分机器人/试译窗口）。"""
    if os.name != "nt":
        return None
    if enabled is None:
        enabled = os.environ.get("DANMAKUBOT_WINDOW") == "1"
    if not enabled:
        return None
    enable_dpi_awareness()
    hwnd = get_console_window()
    if not hwnd:
        return None
    path = placement_path(base_dir)
    monitors = enumerate_monitors()
    saved = load_placements(path).get(key)
    current = get_window_rect(hwnd)
    if isinstance(saved, dict):
        resolved = resolve_placement(saved, monitors, default_size)
        if resolved is not None:
            _monitor, rect = resolved
            if set_window_rect(hwnd, rect):
                was_maximized = bool(saved.get("maximized"))
                if was_maximized:
                    maximize_window(hwnd)
                current = get_window_rect(hwnd)
                _save_window(
                    path,
                    key,
                    rect,
                    monitors,
                    maximized=was_maximized,
                )
    if current is not None and not is_window_minimized(hwnd):
        save_rect, maximized = _console_save_state(hwnd)
        if save_rect is not None:
            _save_window(
                path,
                key,
                save_rect,
                monitors,
                maximized=maximized,
            )
    show_window(hwnd, True)

    def track() -> None:
        last = _console_save_state(hwnd)
        while True:
            time.sleep(1.0)
            if is_window_minimized(hwnd):
                continue
            state = _console_save_state(hwnd)
            if state[0] is None:
                return
            if state != last:
                _save_window(
                    path,
                    key,
                    state[0],
                    maximized=state[1],
                )
                last = state

    thread = threading.Thread(
        target=track, name="console-window-tracker", daemon=True
    )
    thread.start()

    def save_final() -> None:
        rect, maximized = _console_save_state(hwnd)
        if rect is not None:
            _save_window(path, key, rect, maximized=maximized)

    atexit.register(save_final)
    return thread
