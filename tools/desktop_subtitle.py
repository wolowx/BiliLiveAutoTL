# -*- coding: utf-8 -*-
"""桌面字幕窗口（Tkinter 实现）。

由机器人/系统声音试译预热启动并保持隐藏；从 stdin 逐行读取 JSON：
    {"type": "show"} / {"type": "hide"}
    {"type": "settings", "settings": {...}}
    {"type": "text", "original": "...", "translation": "..."}
点击左上角齿轮可打开与设置窗口“字幕”页一致的字幕设置窗口。
"""

from __future__ import annotations

import argparse
import ctypes
import json
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import ui_theme  # noqa: E402
from src.desktop_subtitle import (  # noqa: E402
    build_display_texts,
    load_settings,
    normalize_settings,
    save_settings,
    set_enabled,
    update_position,
)

_GWL_EXSTYLE = -20
_WS_EX_TRANSPARENT = 0x20
PLACEHOLDER_TEXT = "等待译文…"


def _enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def _set_window_icon(window) -> None:
    icon = ROOT / "assets" / "app.ico"
    if not icon.exists():
        return
    try:
        window.iconbitmap(str(icon))
    except Exception:
        try:
            window.iconbitmap(default=str(icon))
        except Exception:
            pass


def _font_tuple(family: str, size: int, bold: bool = False):
    try:
        pixels = -abs(int(size))
    except (TypeError, ValueError):
        pixels = -24
    if bold:
        return (family or "Microsoft YaHei", pixels, "bold")
    return (family or "Microsoft YaHei", pixels)


class SubtitleWindow:
    def __init__(self, root: tk.Tk, base_dir: Path, settings=None):
        self.root = root
        self.base_dir = Path(base_dir)
        self.settings = normalize_settings(settings or load_settings(self.base_dir))
        self._sentences: list[tuple[str, str]] = []
        self._labels: list[tk.Label] = []
        self._line_cfgs: list[dict] = []
        self._frame = None
        self._settings_button = None
        self._close_button = None
        self._settings_window = None
        self._settings_panel = None
        self._drag_offset = None
        self._hide_job = None
        self._click_job = None
        self._shown = False
        self._width = int(self.settings.get("window_width", 1000))
        self._x = self.settings.get("window_x")
        self._y = self.settings.get("window_y")
        self._height = 0

        root.withdraw()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.bind("<ButtonPress-1>", self._on_press, add="+")
        root.bind("<B1-Motion>", self._on_drag, add="+")
        root.bind("<ButtonRelease-1>", self._on_release, add="+")
        self._build_window()
        self._setup_input()

    # ------------------------------------------------------------ 构建
    def _build_window(self) -> None:
        if self._frame is not None:
            self._frame.destroy()
        settings = self.settings
        bg = settings.get("bg_color", "#000000")
        self._bg = bg
        try:
            self.root.configure(bg=bg)
        except tk.TclError:
            pass
        opacity = int(settings.get("bg_opacity", 200))
        if opacity <= 0:
            try:
                self.root.attributes("-transparentcolor", bg)
                self.root.attributes("-alpha", 1.0)
            except tk.TclError:
                pass
        else:
            try:
                self.root.attributes("-transparentcolor", "")
            except tk.TclError:
                pass
            try:
                self.root.attributes(
                    "-alpha", max(0.15, min(1.0, opacity / 255.0))
                )
            except tk.TclError:
                pass

        self._width = int(settings.get("window_width", 1000))
        spacing = int(settings.get("line_spacing", 8))
        self._labels = []
        self._line_cfgs = []
        self._frame = tk.Frame(self.root, bg=bg, padx=16, pady=8)
        self._frame.pack(fill="both", expand=True)
        self._settings_button = tk.Button(
            self._frame,
            text="⚙",
            font=("Segoe UI Symbol", 10),
            bd=0,
            relief="flat",
            highlightthickness=0,
            bg=bg,
            fg="#E5E7EB",
            activebackground="#3A3F4B",
            activeforeground="#FFFFFF",
            cursor="hand2",
            padx=2,
            pady=0,
            command=self._open_settings,
        )
        self._close_button = tk.Button(
            self._frame,
            text="✕",
            font=("Segoe UI Symbol", 9),
            bd=0,
            relief="flat",
            highlightthickness=0,
            bg=bg,
            fg="#E5E7EB",
            activebackground="#8B2E2E",
            activeforeground="#FFFFFF",
            cursor="hand2",
            padx=2,
            pady=0,
            command=self._close_from_button,
        )
        self.root.update_idletasks()
        side = max(
            int(self._settings_button.winfo_reqwidth()),
            int(self._close_button.winfo_reqwidth()),
        )
        # 文本在实际宽度内居中显示；左右各留出按钮宽度 + 间距，避免长译文伸到按钮下方
        wrap = max(120, self._width - 36 - 2 * (side + 8))
        for line in settings.get("lines", []):
            if not line.get("enabled", True):
                continue
            kind = line.get("type", "original")
            if kind not in ("original", "translation"):
                continue
            label = tk.Label(
                self._frame,
                text="",
                bg=bg,
                fg=line.get("color", "#FFFFFF"),
                font=_font_tuple(
                    line.get("font_family", "Microsoft YaHei"),
                    line.get("font_size", 24),
                    bold=bool(line.get("bold", kind == "translation")),
                ),
                wraplength=wrap,
                justify="center",
                anchor="center",
            )
            label.pack(fill="x", pady=spacing // 2)
            self._labels.append(label)
            self._line_cfgs.append(line)
        self._settings_button.place(x=2, y=0)
        self._close_button.place(relx=1.0, x=-2, y=0, anchor="ne")
        for button in (self._settings_button, self._close_button):
            button.bind("<ButtonPress-1>", lambda _e: None)
            button.lift()

        self.root.configure(cursor="crosshair")
        for widget in [self._frame, *self._labels]:
            widget.configure(cursor="crosshair")
            widget.bind("<ButtonPress-1>", self._on_press, add="+")
            widget.bind("<B1-Motion>", self._on_drag, add="+")
            widget.bind("<ButtonRelease-1>", self._on_release, add="+")
        if settings.get("click_through", False):
            self._start_click_through()
        else:
            self._stop_click_through()

    def _start_click_through(self) -> None:
        self._apply_click_through()
        if self._click_job is None:
            self._click_job = self.root.after(500, self._click_through_tick)

    def _stop_click_through(self) -> None:
        if self._click_job is not None:
            try:
                self.root.after_cancel(self._click_job)
            except tk.TclError:
                pass
            self._click_job = None
        try:
            hwnd = self._top_hwnd()
            style = ctypes.windll.user32.GetWindowLongW(hwnd, _GWL_EXSTYLE)
            ctypes.windll.user32.SetWindowLongW(
                hwnd, _GWL_EXSTYLE, style & ~_WS_EX_TRANSPARENT
            )
        except Exception:
            pass

    # ------------------------------------------------------------ 显示状态
    def show(self) -> None:
        self._shown = True
        self.settings["enabled"] = True
        self._render(show_now=True)
        self._restart_auto_hide()

    def hide(self) -> None:
        self._shown = False
        self.settings["enabled"] = False
        self._cancel_auto_hide()
        self.root.withdraw()

    def add_sentence(self, original: str, translation: str) -> None:
        self._sentences.append(
            (str(original or ""), str(translation or ""))
        )
        keep = max(1, int(self.settings.get("sentences", 1)))
        if len(self._sentences) > keep:
            self._sentences = self._sentences[-keep:]
        if self._shown:
            self._render(show_now=True)
            self._restart_auto_hide()

    def _display_texts(self) -> list[tuple[str, str]]:
        displayed = build_display_texts(
            self.settings, self._sentences
        )
        if any(text for _kind, text in displayed):
            return displayed
        if not self._shown:
            return []
        kinds = [cfg.get("type", "") for cfg in self._line_cfgs]
        placeholder_kind = (
            "translation" if "translation" in kinds else (
                kinds[0] if kinds else ""
            )
        )
        return [
            (kind, PLACEHOLDER_TEXT if kind == placeholder_kind else "")
            for kind in kinds
        ]

    def _render(self, *, show_now: bool = False) -> None:
        displayed = self._display_texts()
        if not displayed:
            if not self._shown and not show_now:
                return
            for label in self._labels:
                label.configure(text="")
        else:
            by_kind: dict[str, str] = {}
            for kind, text in displayed:
                by_kind[kind] = text
            for label, cfg in zip(self._labels, self._line_cfgs):
                label.configure(text=by_kind.get(cfg.get("type", ""), ""))
        if not self._shown and not show_now:
            return
        was_visible = bool(self.root.winfo_viewable())
        old_h = self._height
        old_y = self._y
        self.root.update_idletasks()
        height = max(32, self._frame.winfo_reqheight() if self._labels else 32)
        self._height = height
        if self._x is None or self._y is None:
            self._x, self._y = self._default_position(height)
        elif was_visible and old_h and old_y is not None:
            self._y = max(0, old_y + old_h - height)
        self.root.geometry(f"{self._width}x{height}+{self._x}+{self._y}")
        self.root.deiconify()
        self.root.lift()
        if self.settings.get("click_through", False):
            self._apply_click_through()

    def _default_position(self, height: int) -> tuple[int, int]:
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        x = max(0, (screen_w - self._width) // 2)
        y = max(0, screen_h - height - 120)
        return x, y

    def _restart_auto_hide(self) -> None:
        self._cancel_auto_hide()
        timeout = int(self.settings.get("auto_hide_timeout", 0) or 0)
        if timeout > 0 and self._shown:
            self._hide_job = self.root.after(
                timeout * 1000, self._on_auto_hide
            )

    def _cancel_auto_hide(self) -> None:
        if self._hide_job is not None:
            try:
                self.root.after_cancel(self._hide_job)
            except tk.TclError:
                pass
            self._hide_job = None

    def _on_auto_hide(self) -> None:
        self._hide_job = None
        self.hide()

    # ------------------------------------------------------------ 鼠标/设置
    def _on_press(self, event) -> None:
        if event.widget in (self._settings_button, self._close_button):
            return
        self._drag_offset = (
            event.x_root - self.root.winfo_x(),
            event.y_root - self.root.winfo_y(),
        )

    def _on_drag(self, event) -> None:
        if self._drag_offset is None:
            return
        dx, dy = self._drag_offset
        self._x = event.x_root - dx
        self._y = event.y_root - dy
        self.root.geometry(f"+{self._x}+{self._y}")

    def _on_release(self, _event) -> None:
        if self._drag_offset is None:
            return
        self._drag_offset = None
        self._x = self.root.winfo_x()
        self._y = self.root.winfo_y()
        self.settings["window_x"] = self._x
        self.settings["window_y"] = self._y
        try:
            update_position(self.base_dir, self._x, self._y)
        except OSError:
            pass

    def _top_hwnd(self) -> int:
        hwnd = self.root.winfo_id()
        try:
            parent = ctypes.windll.user32.GetParent(hwnd)
            return int(parent or hwnd)
        except Exception:
            return int(hwnd)

    def _apply_click_through(self) -> None:
        try:
            hwnd = self._top_hwnd()
            style = ctypes.windll.user32.GetWindowLongW(hwnd, _GWL_EXSTYLE)
            ctypes.windll.user32.SetWindowLongW(
                hwnd, _GWL_EXSTYLE, style | _WS_EX_TRANSPARENT
            )
        except Exception:
            pass

    def _click_through_tick(self) -> None:
        self._click_job = None
        self._apply_click_through()
        self._click_job = self.root.after(500, self._click_through_tick)

    def _close_from_button(self) -> None:
        try:
            set_enabled(self.base_dir, False)
        except OSError:
            pass
        self.hide()

    def _open_settings(self) -> None:
        win = self._settings_window
        if win is not None:
            try:
                if win.winfo_exists():
                    win.deiconify()
                    win.lift()
                    win.focus_force()
                    return
            except tk.TclError:
                pass
            self._settings_window = None
            self._settings_panel = None
        from src.desktop_subtitle_ui import SubtitleSettingsPanel

        win = tk.Toplevel(self.root)
        self._settings_window = win
        win.title("字幕设置")
        _set_window_icon(win)
        win.geometry("580x760")
        win.minsize(520, 480)
        try:
            ui_theme.apply_theme(win)
        except Exception:
            pass

        footer = ttk_frame(win)
        footer.pack(fill="x", side="bottom", padx=12, pady=(0, 12))
        body = ttk_frame(win)
        body.pack(fill="both", expand=True)
        canvas = tk.Canvas(
            body,
            bg=ui_theme.CONTENT_BG,
            highlightthickness=0,
        )
        scrollbar = tk.Scrollbar(
            body, orient="vertical", command=canvas.yview
        )
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        inner = ttk_frame(canvas)
        window_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        panel = SubtitleSettingsPanel(inner, settings=self.settings)
        panel.pack(fill="both", expand=True, padx=12, pady=12)
        self._settings_panel = panel

        def on_inner_configure(_event=None) -> None:
            canvas.configure(scrollregion=canvas.bbox("all"))

        def on_canvas_configure(event) -> None:
            canvas.itemconfigure(window_id, width=event.width)

        inner.bind("<Configure>", on_inner_configure)
        canvas.bind("<Configure>", on_canvas_configure)

        def on_wheel(event) -> str:
            step = int(-event.delta / 120) if event.delta else 0
            if step == 0:
                step = -1 if event.delta > 0 else 1
            canvas.yview_scroll(step, "units")
            return "break"

        canvas.bind("<MouseWheel>", on_wheel)
        inner.bind("<MouseWheel>", on_wheel)

        def on_value_wheel(event) -> str:
            on_wheel(event)
            return "break"

        win.bind_class("TCombobox", "<MouseWheel>", on_value_wheel)
        win.bind_class("TSpinbox", "<MouseWheel>", on_value_wheel)
        win.bind("<MouseWheel>", on_wheel, add="+")

        def apply() -> None:
            collected = panel.collect_settings()
            collected["enabled"] = bool(self._shown)
            collected["window_x"] = self.settings.get("window_x")
            collected["window_y"] = self.settings.get("window_y")
            saved = save_settings(self.base_dir, collected)
            self.apply_settings(saved)

        def close() -> None:
            self._settings_window = None
            self._settings_panel = None
            try:
                win.destroy()
            except tk.TclError:
                pass

        ttk_button(footer, "应用", apply).pack(side="right", padx=(8, 0))
        ttk_button(footer, "关闭", close).pack(side="right")
        win.protocol("WM_DELETE_WINDOW", close)

    def apply_settings(self, settings) -> None:
        normalized = normalize_settings(settings)
        self.settings = normalized
        self._build_window()
        self._render(show_now=self._shown)
        if self._shown:
            self._restart_auto_hide()
        panel = self._settings_panel
        if panel is not None:
            try:
                panel.load_settings(normalized)
            except tk.TclError:
                self._settings_window = None
                self._settings_panel = None

    # ------------------------------------------------------------ 输入
    def _setup_input(self) -> None:
        self._inbox: queue.Queue = queue.Queue()

        def reader() -> None:
            try:
                for raw in sys.stdin.buffer:
                    self._inbox.put(raw)
            except Exception:
                pass
            self._inbox.put(None)

        threading.Thread(
            target=reader, name="desktop-subtitle-stdin", daemon=True
        ).start()
        self._poll_input()

    def _poll_input(self) -> None:
        while True:
            try:
                raw = self._inbox.get_nowait()
            except queue.Empty:
                break
            if raw is None:
                self.close()
                return
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                continue
            if not isinstance(payload, dict):
                continue
            kind = payload.get("type")
            if kind == "text":
                self.add_sentence(
                    payload.get("original", ""),
                    payload.get("translation", ""),
                )
            elif kind == "show":
                self.show()
            elif kind == "hide":
                self.hide()
            elif kind == "settings":
                data = payload.get("settings")
                if isinstance(data, dict):
                    self.apply_settings(data)
        self.root.after(20, self._poll_input)

    def close(self) -> None:
        self._cancel_auto_hide()
        if self._click_job is not None:
            try:
                self.root.after_cancel(self._click_job)
            except tk.TclError:
                pass
            self._click_job = None
        if self._settings_window is not None:
            try:
                self._settings_window.destroy()
            except tk.TclError:
                pass
            self._settings_window = None
            self._settings_panel = None
        try:
            self.root.destroy()
        except tk.TclError:
            pass


def ttk_frame(master):
    from tkinter import ttk

    return ttk.Frame(master, style="App.TFrame")


def ttk_button(master, text: str, command):
    from tkinter import ttk

    return ttk.Button(master, text=text, command=command)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="BiliLiveAutoTL 桌面字幕窗口")
    parser.add_argument("--base-dir", type=str, default=str(ROOT))
    args = parser.parse_args()
    _enable_dpi_awareness()
    base_dir = Path(args.base_dir)
    settings = load_settings(base_dir)
    root = tk.Tk()
    root.title("BiliLiveAutoTL 桌面字幕")
    _set_window_icon(root)
    SubtitleWindow(root, base_dir, settings)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
