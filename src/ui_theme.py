# -*- coding: utf-8 -*-
"""设置窗口的浅色极简主题与统一说明信息框。

只负责视觉样式，不包含业务逻辑。
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

FONT_FAMILY = "Microsoft YaHei UI"
FONT = (FONT_FAMILY, 10)
HINT_FONT = (FONT_FAMILY, 9)

MAIN_BG = "#EDF1F7"
CONTENT_BG = "#FAFBFD"
FIELD_BG = "#FFFFFF"
TEXT = "#252A34"
MUTED = "#858D9A"
ACCENT = "#3478F6"
BORDER = "#DCE3ED"
INPUT_BORDER = "#9EABBE"
CONTROL_BORDER = "#B5C1D3"
HOVER_BG = "#EDF3FF"
INFO_BG = "#EDF5FF"
INFO_BORDER = "#C9DFFF"
INFO_TEXT = "#526B89"
CHECK_BORDER = "#8F9AAC"
TAB_FG = "#3F4B5E"
TAB_SELECTED_FG = "#1F5FD6"
TAB_FONT = (FONT_FAMILY, 10, "bold")

DISABLED_BG = "#F1F4F9"
READONLY_BG = "#F4F7FB"
SELECT_BG = "#D6E6FF"
PRESSED_BG = "#DCE9FF"
ACCENT_ACTIVE = "#2F6EE6"
ACCENT_PRESSED = "#2A64D8"
ACCENT_DISABLED = "#A9C6FB"
SCROLLBAR_BG = "#D5DAE3"
SCROLLBAR_ACTIVE = "#C7CED9"
SCROLLBAR_PRESSED = "#B8C1CF"
SCROLLBAR_DISABLED = "#E8EBF1"
TAB_BG = "#E4EAF3"



def _dpi_scale(master: tk.Misc) -> float:
    try:
        pixels = float(master.winfo_fpixels("1i"))
    except Exception:
        return 1.0
    return max(1.0, pixels / 96.0)


def _make_check_indicator(
    master: tk.Misc,
    scale: float,
    fill: str,
    border: str,
    mark: str = "",
) -> tk.PhotoImage:
    """按 DPI 绘制清晰的直角复选框指示器，右侧带间距留白。"""
    box = max(15, int(round(15 * scale)))
    gap = max(4, int(round(4 * scale)))
    width, height = box + gap, box
    border_width = max(1, int(round(scale * 1.2)))
    image = tk.PhotoImage(master=master, width=width, height=height)
    image.put(CONTENT_BG, to=(0, 0, width, height))
    image.put(border, to=(0, 0, box, box))
    image.put(
        fill,
        to=(border_width, border_width, box - border_width, box - border_width),
    )
    if mark:
        thickness = max(2, int(round(2 * scale)))

        def stamp_line(x0: float, y0: float, x1: float, y1: float) -> None:
            steps = max(abs(x1 - x0), abs(y1 - y0), 1)
            for index in range(int(round(steps)) + 1):
                ratio = index / steps
                x = x0 + (x1 - x0) * ratio
                y = y0 + (y1 - y0) * ratio
                xa = int(round(x - thickness / 2.0))
                ya = int(round(y - thickness / 2.0))
                xa = max(border_width, xa)
                ya = max(border_width, ya)
                xb = min(box - border_width, xa + thickness)
                yb = min(box - border_width, ya + thickness)
                if xb > xa and yb > ya:
                    image.put(mark, to=(xa, ya, xb, yb))

        p1 = (box * 0.22, box * 0.54)
        p2 = (box * 0.42, box * 0.75)
        p3 = (box * 0.80, box * 0.27)
        stamp_line(p1[0], p1[1], p2[0], p2[1])
        stamp_line(p2[0], p2[1], p3[0], p3[1])
    return image


def _configure_checkbutton_indicator(style: ttk.Style, scale: float) -> None:
    name = "Theme.Checkbutton.indicator"
    if name not in style.element_names():
        master = style.master

        def make(fill: str, border: str, mark: str = "") -> tk.PhotoImage:
            return _make_check_indicator(master, scale, fill, border, mark)

        images = {
            "unchecked": make(FIELD_BG, CHECK_BORDER),
            "unchecked_active": make(HOVER_BG, ACCENT),
            "unchecked_disabled": make(DISABLED_BG, CONTROL_BORDER),
            "checked": make(ACCENT, ACCENT, "#FFFFFF"),
            "checked_active": make(
                ACCENT_ACTIVE, ACCENT_ACTIVE, "#FFFFFF"
            ),
            "checked_disabled": make(
                ACCENT_DISABLED, ACCENT_DISABLED, "#FFFFFF"
            ),
        }
        # 图片需要保持引用，避免被垃圾回收后 Tcl 找不到 image。
        _CHECK_IMAGES.append(images)
        style.element_create(
            name,
            "image",
            images["unchecked"],
            ("disabled", "selected", images["checked_disabled"]),
            ("disabled", images["unchecked_disabled"]),
            ("selected", "pressed", images["checked_active"]),
            ("selected", "active", images["checked_active"]),
            ("selected", images["checked"]),
            ("pressed", images["unchecked_active"]),
            ("active", images["unchecked_active"]),
            border=0,
            sticky="",
        )
    style.layout(
        "TCheckbutton",
        [
            (
                "Checkbutton.padding",
                {
                    "sticky": "nswe",
                    "children": [
                        (name, {"side": "left", "sticky": ""}),
                        (
                            "Checkbutton.focus",
                            {
                                "side": "left",
                                "sticky": "w",
                                "children": [
                                    ("Checkbutton.label", {"sticky": "nswe"})
                                ],
                            },
                        ),
                    ],
                },
            )
        ],
    )


_CHECK_IMAGES: list[dict] = []


def _configure_ttk(style: ttk.Style, scale: float = 1.0) -> None:
    arrow = max(13, int(round(11 * scale)))
    style.configure(
        ".",
        background=CONTENT_BG,
        foreground=TEXT,
        font=FONT,
        bordercolor=BORDER,
        troughcolor=BORDER,
        focuscolor=ACCENT,
        selectbackground=SELECT_BG,
        selectforeground=TEXT,
    )

    style.configure("App.TFrame", background=MAIN_BG)
    style.configure("TFrame", background=CONTENT_BG)
    style.configure(
        "App.TLabel",
        background=MAIN_BG,
        foreground=MUTED,
        font=FONT,
    )
    style.configure(
        "TLabel",
        background=CONTENT_BG,
        foreground=TEXT,
        font=FONT,
    )
    style.map("TLabel", foreground=[("disabled", MUTED)])

    # 普通按钮：白底细灰边；主按钮：蓝底白字。
    style.configure(
        "TButton",
        background=FIELD_BG,
        foreground=TEXT,
        bordercolor=CONTROL_BORDER,
        lightcolor=CONTROL_BORDER,
        darkcolor=CONTROL_BORDER,
        focuscolor=ACCENT,
        focusthickness=1,
        relief="solid",
        borderwidth=1,
        padding=(12, 4),
        width=0,
        anchor="center",
        font=FONT,
    )
    style.map(
        "TButton",
        background=[
            ("disabled", DISABLED_BG),
            ("pressed", PRESSED_BG),
            ("active", HOVER_BG),
        ],
        foreground=[("disabled", MUTED)],
        bordercolor=[
            ("disabled", BORDER),
            ("pressed", ACCENT_PRESSED),
            ("focus", ACCENT),
            ("active", "#7FA8F7"),
        ],
        lightcolor=[
            ("disabled", BORDER),
            ("pressed", ACCENT_PRESSED),
            ("focus", ACCENT),
            ("active", "#7FA8F7"),
        ],
        darkcolor=[
            ("disabled", BORDER),
            ("pressed", ACCENT_PRESSED),
            ("focus", ACCENT),
            ("active", "#7FA8F7"),
        ],
    )
    style.configure(
        "Primary.TButton",
        background=ACCENT,
        foreground="#FFFFFF",
        bordercolor=ACCENT_PRESSED,
        lightcolor=ACCENT_PRESSED,
        darkcolor=ACCENT_PRESSED,
        focuscolor="#FFFFFF",
        focusthickness=1,
        relief="solid",
        borderwidth=1,
        padding=(12, 4),
        width=0,
        anchor="center",
        font=(FONT_FAMILY, 10, "bold"),
    )
    style.map(
        "Primary.TButton",
        background=[
            ("disabled", ACCENT_DISABLED),
            ("pressed", ACCENT_PRESSED),
            ("active", ACCENT_ACTIVE),
        ],
        foreground=[("disabled", "#FFFFFF")],
        bordercolor=[
            ("disabled", ACCENT_DISABLED),
            ("pressed", ACCENT_PRESSED),
            ("focus", "#1F56C4"),
            ("active", ACCENT_ACTIVE),
        ],
        lightcolor=[
            ("disabled", ACCENT_DISABLED),
            ("pressed", ACCENT_PRESSED),
            ("focus", "#1F56C4"),
            ("active", ACCENT_ACTIVE),
        ],
        darkcolor=[
            ("disabled", ACCENT_DISABLED),
            ("pressed", ACCENT_PRESSED),
            ("focus", "#1F56C4"),
            ("active", ACCENT_ACTIVE),
        ],
    )

    style.configure(
        "TEntry",
        fieldbackground=FIELD_BG,
        foreground=TEXT,
        bordercolor=INPUT_BORDER,
        lightcolor=INPUT_BORDER,
        darkcolor=INPUT_BORDER,
        insertcolor=ACCENT,
        padding=(6, 3),
    )
    style.map(
        "TEntry",
        fieldbackground=[
            ("disabled", DISABLED_BG),
            ("readonly", READONLY_BG),
        ],
        foreground=[("disabled", MUTED)],
        bordercolor=[("disabled", BORDER), ("focus", ACCENT)],
        lightcolor=[("disabled", BORDER), ("focus", ACCENT)],
    )

    style.configure(
        "TCombobox",
        fieldbackground=FIELD_BG,
        background=FIELD_BG,
        foreground=TEXT,
        bordercolor=INPUT_BORDER,
        lightcolor=INPUT_BORDER,
        darkcolor=INPUT_BORDER,
        arrowcolor=TEXT,
        arrowsize=arrow,
        insertcolor=ACCENT,
        padding=(6, 3),
    )
    style.map(
        "TCombobox",
        fieldbackground=[
            ("disabled", DISABLED_BG),
            ("readonly", FIELD_BG),
        ],
        foreground=[
            ("disabled", MUTED),
            ("readonly", "focus", TEXT),
            ("readonly", TEXT),
        ],
        selectbackground=[("readonly", FIELD_BG)],
        selectforeground=[("readonly", TEXT)],
        background=[
            ("disabled", DISABLED_BG),
            ("pressed", HOVER_BG),
            ("active", HOVER_BG),
        ],
        bordercolor=[("disabled", BORDER), ("focus", ACCENT)],
        lightcolor=[("disabled", BORDER), ("focus", ACCENT)],
        arrowcolor=[("disabled", MUTED), ("active", ACCENT)],
    )

    style.configure(
        "TSpinbox",
        fieldbackground=FIELD_BG,
        background=FIELD_BG,
        foreground=TEXT,
        bordercolor=INPUT_BORDER,
        lightcolor=INPUT_BORDER,
        darkcolor=INPUT_BORDER,
        arrowcolor=TEXT,
        arrowsize=arrow,
        insertcolor=ACCENT,
        padding=(6, 3, arrow + 7, 3),
    )
    style.map(
        "TSpinbox",
        fieldbackground=[
            ("disabled", DISABLED_BG),
            ("readonly", READONLY_BG),
        ],
        foreground=[("disabled", MUTED)],
        background=[
            ("disabled", DISABLED_BG),
            ("pressed", HOVER_BG),
            ("active", HOVER_BG),
        ],
        bordercolor=[("disabled", BORDER), ("focus", ACCENT)],
        lightcolor=[("disabled", BORDER), ("focus", ACCENT)],
        arrowcolor=[("disabled", MUTED), ("active", ACCENT)],
    )

    style.configure(
        "TCheckbutton",
        background=CONTENT_BG,
        foreground=TEXT,
        font=FONT,
        padding=2,
    )
    style.map(
        "TCheckbutton",
        background=[("active", CONTENT_BG)],
        foreground=[("disabled", MUTED)],
    )
    _configure_checkbutton_indicator(style, scale)

    style.configure(
        "TNotebook",
        background=MAIN_BG,
        borderwidth=0,
        tabmargins=(0, 0, 0, 0),
    )
    style.configure(
        "TNotebook.Tab",
        background=TAB_BG,
        foreground=TAB_FG,
        padding=(14, 6),
        borderwidth=0,
        bordercolor=BORDER,
        lightcolor=TAB_BG,
        darkcolor=BORDER,
        font=TAB_FONT,
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", CONTENT_BG), ("active", HOVER_BG)],
        foreground=[("selected", TAB_SELECTED_FG), ("active", TEXT)],
        lightcolor=[("selected", CONTENT_BG), ("active", HOVER_BG)],
        padding=[("selected", (14, 6))],
    )

    style.configure(
        "TLabelframe",
        background=CONTENT_BG,
        bordercolor=BORDER,
        lightcolor=BORDER,
        darkcolor=BORDER,
        relief="solid",
        borderwidth=1,
        labelmargins=(0, 0, 0, 4),
    )
    style.configure(
        "TLabelframe.Label",
        background=CONTENT_BG,
        foreground=TAB_SELECTED_FG,
        font=(FONT_FAMILY, 10, "bold"),
    )

    for orientation in ("Vertical", "Horizontal"):
        name = f"{orientation}.TScrollbar"
        style.configure(
            name,
            background=SCROLLBAR_BG,
            troughcolor=CONTENT_BG,
            bordercolor=CONTENT_BG,
            lightcolor=SCROLLBAR_BG,
            darkcolor=SCROLLBAR_BG,
            arrowcolor=MUTED,
            gripcount=0,
            arrowsize=10,
        )
        style.map(
            name,
            background=[
                ("disabled", SCROLLBAR_DISABLED),
                ("pressed", SCROLLBAR_PRESSED),
                ("active", SCROLLBAR_ACTIVE),
            ],
            lightcolor=[
                ("disabled", SCROLLBAR_DISABLED),
                ("pressed", SCROLLBAR_PRESSED),
                ("active", SCROLLBAR_ACTIVE),
            ],
            darkcolor=[
                ("disabled", SCROLLBAR_DISABLED),
                ("pressed", SCROLLBAR_PRESSED),
                ("active", SCROLLBAR_ACTIVE),
            ],
        )
    style.layout(
        "Vertical.TScrollbar",
        [
            (
                "Vertical.Scrollbar.trough",
                {
                    "sticky": "ns",
                    "children": [
                        (
                            "Vertical.Scrollbar.thumb",
                            {"expand": "1", "sticky": "nswe"},
                        )
                    ],
                },
            )
        ],
    )
    style.layout(
        "Horizontal.TScrollbar",
        [
            (
                "Horizontal.Scrollbar.trough",
                {
                    "sticky": "ew",
                    "children": [
                        (
                            "Horizontal.Scrollbar.thumb",
                            {"expand": "1", "sticky": "nswe"},
                        )
                    ],
                },
            )
        ],
    )

    style.configure(
        "TProgressbar",
        background=ACCENT,
        troughcolor=BORDER,
        bordercolor=BORDER,
        lightcolor=ACCENT,
        darkcolor=ACCENT,
        thickness=10,
    )
    style.map("TProgressbar", background=[("disabled", ACCENT_DISABLED)])

    style.configure(
        "TScale",
        background=ACCENT,
        troughcolor=BORDER,
        bordercolor=BORDER,
        lightcolor=ACCENT,
        darkcolor=ACCENT,
    )
    style.map(
        "TScale",
        background=[
            ("disabled", ACCENT_DISABLED),
            ("active", ACCENT_ACTIVE),
        ],
    )
    style.configure(
        "Horizontal.TScale",
        background=ACCENT,
        troughcolor=BORDER,
        bordercolor=BORDER,
        lightcolor=ACCENT,
        darkcolor=ACCENT,
    )
    style.map(
        "Horizontal.TScale",
        background=[
            ("disabled", ACCENT_DISABLED),
            ("active", ACCENT_ACTIVE),
        ],
    )


def _configure_classic(root: tk.Misc) -> None:
    root.option_add("*Text.background", FIELD_BG)
    root.option_add("*Text.foreground", TEXT)
    root.option_add("*Text.insertBackground", ACCENT)
    root.option_add("*Text.selectBackground", SELECT_BG)
    root.option_add("*Text.selectForeground", TEXT)
    root.option_add("*Text.highlightThickness", 1)
    root.option_add("*Text.highlightBackground", CONTROL_BORDER)
    root.option_add("*Text.highlightColor", ACCENT)
    root.option_add("*Text.borderWidth", 0)
    root.option_add("*Text.relief", "flat")

    root.option_add("*TCombobox*Listbox.background", FIELD_BG)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", "#FFFFFF")
    root.option_add("*TCombobox*Listbox.font", FONT)
    root.option_add("*TCombobox*Listbox.borderWidth", 1)
    root.option_add("*TCombobox*Listbox.relief", "solid")
    root.option_add("*TCombobox*Listbox.highlightThickness", 1)
    root.option_add("*TCombobox*Listbox.highlightBackground", INPUT_BORDER)
    root.option_add("*TCombobox*Listbox.highlightColor", ACCENT)


def apply_theme(master: tk.Misc) -> ttk.Style:
    """在创建控件前调用：切换 clam 主题并写入统一配色。"""
    style = ttk.Style(master)
    style.theme_use("clam")
    _configure_ttk(style, _dpi_scale(master))
    _configure_classic(master)
    try:
        root = master.winfo_toplevel()
        root.configure(bg=MAIN_BG)
    except tk.TclError:
        pass
    except AttributeError:
        pass
    if isinstance(master, tk.Tk):
        master.configure(bg=MAIN_BG)
    return style


class HintBox(tk.Frame):
    """浅蓝色直角说明信息框：左侧蓝色感叹号，右侧自动换行文字。"""

    def __init__(
        self,
        parent: tk.Misc,
        text: str = "",
        *,
        color: str = INFO_TEXT,
        pad: int = 26,
        **kwargs,
    ) -> None:
        super().__init__(
            parent,
            bg=INFO_BG,
            bd=0,
            highlightthickness=1,
            highlightbackground=INFO_BORDER,
            highlightcolor=INFO_BORDER,
            **kwargs,
        )
        self._pad = pad
        self._has_text = False
        self.icon = tk.Canvas(
            self,
            width=16,
            height=16,
            bg=INFO_BG,
            bd=0,
            highlightthickness=0,
            takefocus=False,
        )
        self.icon.create_oval(1, 1, 15, 15, fill=ACCENT, outline=ACCENT)
        self.icon.create_text(
            8,
            8,
            text="!",
            fill="#FFFFFF",
            font=(FONT_FAMILY, 8, "bold"),
        )
        self.label = tk.Label(
            self,
            text=text,
            bg=INFO_BG,
            fg=color,
            font=HINT_FONT,
            justify="left",
            anchor="w",
            wraplength=4000,
            bd=0,
            padx=0,
            pady=0,
        )
        self.icon.grid(row=0, column=0, padx=(8, 0), pady=4)
        self.label.grid(row=0, column=1, sticky="w", padx=(6, 10), pady=4)
        self.columnconfigure(1, weight=1)
        self.bind("<Configure>", self._on_configure)
        self._set_text(text)

    def _on_configure(self, event) -> None:
        wrap = max(240, int(event.width) - max(44, self._pad + 16))
        self.label.configure(wraplength=wrap)

    def _set_text(self, text) -> None:
        value = "" if text is None else str(text)
        has_text = bool(value)
        if has_text:
            self.label.configure(text=value)
            if not self._has_text:
                self.icon.grid()
                self.label.grid()
                super().configure(highlightthickness=1)
            self._has_text = True
            return
        self.label.configure(text="")
        if self._has_text or self.icon.winfo_manager() or self.label.winfo_manager():
            self.icon.grid_remove()
            self.label.grid_remove()
            super().configure(highlightthickness=0)
        self._has_text = False

    def configure(self, cnf=None, **kw):
        if cnf is not None and not isinstance(cnf, dict):
            return super().configure(cnf, **kw)
        options = dict(cnf or {})
        options.update(kw)
        if "text" in options:
            self._set_text(options.pop("text"))
        color_keys = [
            key for key in ("foreground", "fg", "color") if key in options
        ]
        if color_keys:
            color = options[color_keys[-1]]
            for key in color_keys:
                options.pop(key, None)
            self.label.configure(fg=color)
        if options:
            return super().configure(**options)
        return None

    config = configure

    def cget(self, key):
        if key == "text":
            return self.label.cget("text")
        if key in ("foreground", "fg"):
            return self.label.cget("fg")
        return super().cget(key)

    def __getitem__(self, key):
        return self.cget(key)
