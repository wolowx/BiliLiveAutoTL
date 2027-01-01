# -*- coding: utf-8 -*-
"""桌面字幕设置面板：设置窗口“字幕”页签与字幕弹窗齿轮设置窗共用。"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from tkinter import colorchooser, ttk

from src import ui_theme
from src.desktop_subtitle import (
    DEFAULT_LINES,
    DEFAULT_SETTINGS,
    normalize_settings,
)

_LINE_LABELS = {"original": "原文行", "translation": "译文行"}


def _default_line(kind: str) -> dict:
    for item in DEFAULT_LINES:
        if item["type"] == kind:
            return dict(item)
    return dict(DEFAULT_LINES[0])


def _safe_int(text, default: int) -> int:
    try:
        return int(float(str(text).strip()))
    except (TypeError, ValueError):
        return default


def _safe_float(text, default: float) -> float:
    try:
        return float(str(text).strip())
    except (TypeError, ValueError):
        return default


def _bind_adaptive_wrap(
    label: ttk.Label, container: tk.Misc, fixed=(), *, padding: int = 8, minimum: int = 90
) -> None:
    """宽窗口单行显示，缩窄时按像素自适应换行（与设置窗口说明文字一致）。"""
    raw = str(label.cget("text"))
    font_spec = label.cget("font")

    def update(_event=None) -> None:
        width = int(container.winfo_width())
        if width <= 1:
            width = int(container.winfo_reqwidth())
        if width <= 1:
            return
        used = 0
        for widget in fixed:
            try:
                used += int(widget.winfo_reqwidth()) + 8
            except Exception:
                pass
        available = max(minimum, width - padding - used)
        text = ui_theme.wrap_text_pixels(raw, label, font_spec, available)
        if str(label.cget("text")) != text:
            label.configure(text=text)
        label.configure(wraplength=available, justify="left", anchor="w")

    container.bind("<Configure>", update, add="+")
    update()


class SubtitleSettingsPanel(ttk.Frame):
    """字幕样式设置面板：load_settings / collect_settings / reset_defaults。"""

    def __init__(self, master, settings=None, *, on_change=None):
        super().__init__(master)
        self._on_change = on_change
        self._base = normalize_settings(settings or {})
        self._font_families = sorted(
            set(tkfont.families(master.winfo_toplevel()))
        )
        if "Microsoft YaHei" not in self._font_families:
            self._font_families.insert(0, "Microsoft YaHei")
        self._line_vars: dict[str, dict] = {}
        self._color_vars: list[tk.StringVar] = []
        self._all_vars: list[tk.Variable] = []

        self.columnconfigure(0, weight=1)
        self._build_window_group()
        self._build_line_group("original")
        self._build_line_group("translation")
        reset_row = ttk.Frame(self)
        reset_row.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        reset_btn = ttk.Button(
            reset_row,
            text="恢复默认样式",
            command=self.reset_defaults,
        )
        reset_btn.pack(side="left")
        reset_hint = ttk.Label(
            reset_row,
            text="恢复当前默认外观，保留开关和窗口位置",
            foreground=ui_theme.MUTED,
            font=ui_theme.HINT_FONT,
        )
        reset_hint.pack(side="left", padx=(10, 0), fill="x", expand=True)
        _bind_adaptive_wrap(
            reset_hint,
            reset_row,
            (reset_btn,),
            padding=16,
            minimum=80,
        )
        self.load_settings(self._base)

    # ------------------------------------------------------------ 控件
    def _track(self, var: tk.Variable):
        self._all_vars.append(var)
        if self._on_change is not None:
            var.trace_add(
                "write", lambda *_args: self._notify_change()
            )
        return var

    def _notify_change(self) -> None:
        if self._on_change is not None:
            self._on_change()

    def _color_row(
        self, parent, row: int, label: str, variable: tk.StringVar
    ) -> None:
        ttk.Label(parent, text=label).grid(
            row=row, column=0, sticky="w", pady=(6, 0)
        )
        row_frame = ttk.Frame(parent)
        row_frame.grid(row=row, column=1, sticky="ew", pady=(6, 0))
        entry = ttk.Entry(row_frame, textvariable=variable, width=10)
        entry.pack(side="left")
        swatch = tk.Label(
            row_frame, width=3, bg=variable.get(), relief="solid", bd=1
        )
        swatch.pack(side="left", padx=(6, 0))

        def update_swatch(*_args) -> None:
            value = variable.get().strip()
            try:
                swatch.configure(bg=value)
            except tk.TclError:
                swatch.configure(bg="#FFFFFF")

        variable.trace_add("write", update_swatch)

        def pick() -> None:
            _rgb, hex_color = colorchooser.askcolor(
                color=variable.get().strip() or "#FFFFFF",
                parent=self,
                title=f"选择{label}",
            )
            if hex_color:
                variable.set(hex_color.upper())

        ttk.Button(row_frame, text="选择...", command=pick).pack(
            side="left", padx=(6, 0)
        )
        hint = ttk.Label(
            row_frame,
            text="#RRGGBB",
            foreground=ui_theme.MUTED,
            font=ui_theme.HINT_FONT,
        )
        hint.pack(side="left", padx=(8, 0))

    def _build_window_group(self) -> None:
        group = ttk.LabelFrame(self, text="窗口", padding=8)
        group.grid(row=0, column=0, sticky="ew")
        group.columnconfigure(1, weight=1)
        r = 0

        ttk.Label(group, text="显示句数").grid(row=r, column=0, sticky="w")
        self.var_sentences = self._track(
            tk.StringVar(value=str(DEFAULT_SETTINGS["sentences"]))
        )
        ttk.Spinbox(
            group,
            from_=1,
            to=5,
            increment=1,
            textvariable=self.var_sentences,
            width=6,
        ).grid(row=r, column=1, sticky="w")
        r += 1

        ttk.Label(group, text="窗口宽度").grid(
            row=r, column=0, sticky="w", pady=(6, 0)
        )
        self.var_width = self._track(
            tk.StringVar(value=str(DEFAULT_SETTINGS["window_width"]))
        )
        width_row = ttk.Frame(group)
        width_row.grid(row=r, column=1, sticky="ew", pady=(6, 0))
        ttk.Spinbox(
            width_row,
            from_=200,
            to=3840,
            increment=20,
            textvariable=self.var_width,
            width=7,
        ).pack(side="left")
        ttk.Label(width_row, text="px").pack(side="left", padx=(4, 0))
        r += 1

        ttk.Label(group, text="行距").grid(
            row=r, column=0, sticky="w", pady=(6, 0)
        )
        self.var_spacing = self._track(
            tk.StringVar(value=str(DEFAULT_SETTINGS["line_spacing"]))
        )
        spacing_row = ttk.Frame(group)
        spacing_row.grid(row=r, column=1, sticky="ew", pady=(6, 0))
        ttk.Spinbox(
            spacing_row,
            from_=0,
            to=40,
            increment=1,
            textvariable=self.var_spacing,
            width=6,
        ).pack(side="left")
        ttk.Label(spacing_row, text="px").pack(side="left", padx=(4, 0))
        r += 1

        self.var_bg_color = self._track(
            tk.StringVar(value=DEFAULT_SETTINGS["bg_color"])
        )
        self._color_vars.append(self.var_bg_color)
        self._color_row(group, r, "背景颜色", self.var_bg_color)
        r += 1

        ttk.Label(group, text="背景不透明度").grid(
            row=r, column=0, sticky="w", pady=(6, 0)
        )
        self.var_bg_opacity = self._track(
            tk.StringVar(value="78")
        )
        opacity_row = ttk.Frame(group)
        opacity_row.grid(row=r, column=1, sticky="ew", pady=(6, 0))
        opacity_spin = ttk.Spinbox(
            opacity_row,
            from_=0,
            to=100,
            increment=5,
            textvariable=self.var_bg_opacity,
            width=6,
        )
        opacity_spin.pack(side="left")
        opacity_pct = ttk.Label(opacity_row, text="%")
        opacity_pct.pack(side="left", padx=(4, 0))
        opacity_hint = ttk.Label(
            opacity_row,
            text="0 = 完全透明背景（文字不透明）",
            foreground=ui_theme.MUTED,
            font=ui_theme.HINT_FONT,
        )
        opacity_hint.pack(side="left", padx=(8, 0), fill="x", expand=True)
        _bind_adaptive_wrap(
            opacity_hint,
            opacity_row,
            (opacity_spin, opacity_pct),
            padding=8,
            minimum=80,
        )
        r += 1

        ttk.Label(group, text="自动隐藏").grid(
            row=r, column=0, sticky="w", pady=(6, 0)
        )
        self.var_auto_hide = self._track(
            tk.StringVar(value=str(DEFAULT_SETTINGS["auto_hide_timeout"]))
        )
        hide_row = ttk.Frame(group)
        hide_row.grid(row=r, column=1, sticky="ew", pady=(6, 0))
        hide_spin = ttk.Spinbox(
            hide_row,
            from_=0,
            to=600,
            increment=1,
            textvariable=self.var_auto_hide,
            width=6,
        )
        hide_spin.pack(side="left")
        hide_hint = ttk.Label(hide_row, text="秒（0 = 不自动隐藏）")
        hide_hint.pack(side="left", padx=(4, 0), fill="x", expand=True)
        _bind_adaptive_wrap(
            hide_hint,
            hide_row,
            (hide_spin,),
            padding=4,
            minimum=70,
        )
        r += 1

        self.var_click_through = self._track(
            tk.BooleanVar(value=bool(DEFAULT_SETTINGS["click_through"]))
        )
        ttk.Checkbutton(
            group,
            text="鼠标穿透",
            variable=self.var_click_through,
        ).grid(row=r, column=0, columnspan=2, sticky="w", pady=(8, 0))
        click_hint = ttk.Label(
            group,
            text="开启后点击直达背后窗口，齿轮和拖动不可用，需要关闭时请在设置窗口“字幕”页取消",
            foreground=ui_theme.MUTED,
            font=ui_theme.HINT_FONT,
            justify="left",
            anchor="w",
        )
        click_hint.grid(
            row=r + 1, column=0, columnspan=2, sticky="ew", pady=(2, 0)
        )
        _bind_adaptive_wrap(
            click_hint,
            group,
            padding=24,
            minimum=100,
        )

    def _build_line_group(self, kind: str) -> None:
        default = _default_line(kind)
        title = _LINE_LABELS[kind]
        row = 1 if kind == "original" else 2
        group = ttk.LabelFrame(self, text=title, padding=8)
        group.grid(row=row, column=0, sticky="ew", pady=(8, 0))
        group.columnconfigure(1, weight=1)

        enabled = self._track(
            tk.BooleanVar(value=bool(default.get("enabled", True)))
        )
        ttk.Checkbutton(group, text="启用", variable=enabled).grid(
            row=0, column=0, columnspan=2, sticky="w"
        )

        ttk.Label(group, text="字体").grid(
            row=1, column=0, sticky="w", pady=(6, 0)
        )
        family = self._track(
            tk.StringVar(value=str(default.get("font_family", "Microsoft YaHei")))
        )
        ttk.Combobox(
            group,
            textvariable=family,
            values=self._font_families,
            width=24,
        ).grid(row=1, column=1, sticky="ew", pady=(6, 0))

        ttk.Label(group, text="字号").grid(
            row=2, column=0, sticky="w", pady=(6, 0)
        )
        size = self._track(
            tk.StringVar(value=str(default.get("font_size", 24)))
        )
        size_row = ttk.Frame(group)
        size_row.grid(row=2, column=1, sticky="ew", pady=(6, 0))
        ttk.Spinbox(
            size_row,
            from_=8,
            to=96,
            increment=1,
            textvariable=size,
            width=6,
        ).pack(side="left")
        ttk.Label(size_row, text="px").pack(side="left", padx=(4, 0))

        color = self._track(
            tk.StringVar(value=str(default.get("color", "#FFFFFF")))
        )
        self._color_vars.append(color)
        self._color_row(group, 3, "颜色", color)

        bold = self._track(
            tk.BooleanVar(value=bool(default.get("bold", False)))
        )
        ttk.Checkbutton(group, text="加粗", variable=bold).grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(8, 0)
        )

        self._line_vars[kind] = {
            "enabled": enabled,
            "family": family,
            "size": size,
            "color": color,
            "bold": bold,
        }

    # ------------------------------------------------------------ 读写
    def variables(self) -> tuple[tk.Variable, ...]:
        return tuple(self._all_vars)

    def load_settings(self, settings) -> None:
        normalized = normalize_settings(settings)
        self._base = normalized
        self.var_sentences.set(str(normalized["sentences"]))
        self.var_width.set(str(normalized["window_width"]))
        self.var_spacing.set(str(normalized["line_spacing"]))
        self.var_bg_color.set(normalized["bg_color"])
        self._loaded_opacity_raw = int(normalized["bg_opacity"])
        self._loaded_opacity_percent = round(
            self._loaded_opacity_raw / 255 * 100
        )
        self.var_bg_opacity.set(str(self._loaded_opacity_percent))
        self.var_auto_hide.set(str(normalized["auto_hide_timeout"]))
        self.var_click_through.set(bool(normalized["click_through"]))
        by_type = {line["type"]: line for line in normalized["lines"]}
        for kind, vars_map in self._line_vars.items():
            line = by_type.get(kind) or _default_line(kind)
            vars_map["enabled"].set(bool(line.get("enabled", True)))
            vars_map["family"].set(
                str(line.get("font_family", "Microsoft YaHei"))
            )
            vars_map["size"].set(str(line.get("font_size", 24)))
            vars_map["color"].set(str(line.get("color", "#FFFFFF")))
            vars_map["bold"].set(bool(line.get("bold", False)))

    def _valid_color(self, value, fallback: str) -> str:
        text = str(value or "").strip()
        if (
            len(text) == 7
            and text.startswith("#")
            and all(ch in "0123456789abcdefABCDEF" for ch in text[1:])
        ):
            return text
        return fallback

    def _collect_line(self, kind: str, old: dict) -> dict:
        vars_map = self._line_vars[kind]
        default = _default_line(kind)
        return {
            "type": kind,
            "enabled": bool(vars_map["enabled"].get()),
            "font_family": str(
                vars_map["family"].get() or "Microsoft YaHei"
            ).strip()
            or "Microsoft YaHei",
            "font_size": _safe_int(
                vars_map["size"].get(), int(old.get("font_size", 24))
            ),
            "color": self._valid_color(
                vars_map["color"].get(),
                str(old.get("color", default["color"])),
            ),
            "bold": bool(vars_map["bold"].get()),
        }

    def collect_settings(self) -> dict:
        old = normalize_settings(self._base)
        old_lines = {line["type"]: line for line in old["lines"]}
        result = dict(old)
        result["sentences"] = _safe_int(
            self.var_sentences.get(), old["sentences"]
        )
        result["window_width"] = _safe_int(
            self.var_width.get(), old["window_width"]
        )
        result["line_spacing"] = _safe_int(
            self.var_spacing.get(), old["line_spacing"]
        )
        result["bg_color"] = self._valid_color(
            self.var_bg_color.get(), old["bg_color"]
        )
        percent = max(
            0, min(100, _safe_int(self.var_bg_opacity.get(), 78))
        )
        if percent == getattr(self, "_loaded_opacity_percent", None):
            result["bg_opacity"] = getattr(
                self, "_loaded_opacity_raw", 200
            )
        else:
            result["bg_opacity"] = round(percent / 100 * 255)
        result["auto_hide_timeout"] = _safe_int(
            self.var_auto_hide.get(), old["auto_hide_timeout"]
        )
        result["click_through"] = bool(self.var_click_through.get())
        result["lines"] = [
            self._collect_line(
                "original",
                old_lines.get("original", _default_line("original")),
            ),
            self._collect_line(
                "translation",
                old_lines.get("translation", _default_line("translation")),
            ),
        ]
        return normalize_settings(result)

    def reset_defaults(self) -> None:
        current = normalize_settings(self._base)
        default = normalize_settings(DEFAULT_SETTINGS)
        for key in (
            "sentences",
            "window_width",
            "line_spacing",
            "bg_color",
            "bg_opacity",
            "auto_hide_timeout",
            "click_through",
        ):
            default[key] = DEFAULT_SETTINGS[key]
        default["enabled"] = current["enabled"]
        default["window_x"] = current["window_x"]
        default["window_y"] = current["window_y"]
        default["lines"] = [dict(line) for line in DEFAULT_LINES]
        self.load_settings(default)
        self._notify_change()
