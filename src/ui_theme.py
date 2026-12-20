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

MAIN_BG = "#F7F8FA"
CONTENT_BG = "#FFFFFF"
TEXT = "#252A34"
MUTED = "#858D9A"
ACCENT = "#3478F6"
BORDER = "#E5E8EF"
HOVER_BG = "#EDF3FF"
INFO_BG = "#EDF5FF"
INFO_BORDER = "#C9DFFF"
INFO_TEXT = "#526B89"

DISABLED_BG = "#F2F4F8"
READONLY_BG = "#F7F8FA"
SELECT_BG = "#D6E6FF"
PRESSED_BG = "#DCE9FF"
ACCENT_ACTIVE = "#2F6EE6"
ACCENT_PRESSED = "#2A64D8"
ACCENT_DISABLED = "#A9C6FB"
SCROLLBAR_BG = "#D5DAE3"
SCROLLBAR_ACTIVE = "#C7CED9"
SCROLLBAR_PRESSED = "#B8C1CF"
SCROLLBAR_DISABLED = "#E8EBF1"
TAB_BG = "#EEF1F6"



def _make_check_indicator(master: tk.Misc, fill: str, border: str, mark: str = "") -> tk.PhotoImage:
    """绘制直角复选框指示器图片（18x14，左侧 14x14 为方框，右侧留白）。"""
    width, height = 18, 14
    image = tk.PhotoImage(master=master, width=width, height=height)
    image.put(CONTENT_BG, to=(0, 0, width, height))
    image.put(border, to=(0, 0, 14, 14))
    image.put(fill, to=(1, 1, 13, 13))
    if mark:
        pixels = [
            (3, 7), (3, 8),
            (4, 8), (4, 9),
            (5, 9), (5, 10),
            (6, 10), (6, 11),
            (7, 9), (7, 10),
            (8, 8), (8, 9),
            (9, 7), (9, 8),
            (10, 6), (10, 7),
            (11, 5), (11, 6),
            (12, 4), (12, 5),
        ]
        for x, y in pixels:
            if 1 <= x < 13 and 1 <= y < 13:
                image.put(mark, to=(x, y, x + 1, y + 1))
    return image


def _configure_checkbutton_indicator(style: ttk.Style) -> None:
    name = "Theme.Checkbutton.indicator"
    if name not in style.element_names():
        master = style.master
        images = {
            "unchecked": _make_check_indicator(master, CONTENT_BG, BORDER),
            "unchecked_active": _make_check_indicator(
                master, HOVER_BG, ACCENT
            ),
            "unchecked_disabled": _make_check_indicator(
                master, DISABLED_BG, BORDER
            ),
            "checked": _make_check_indicator(
                master, ACCENT, ACCENT, "#FFFFFF"
            ),
            "checked_active": _make_check_indicator(
                master, ACCENT_ACTIVE, ACCENT_ACTIVE, "#FFFFFF"
            ),
            "checked_disabled": _make_check_indicator(
                master, ACCENT_DISABLED, ACCENT_DISABLED, "#FFFFFF"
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

def _configure_ttk(style: ttk.Style) -> None:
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
        background=CONTENT_BG,
        foreground=TEXT,
        bordercolor=BORDER,
        lightcolor=CONTENT_BG,
        darkcolor=CONTENT_BG,
        focuscolor=ACCENT,
        focusthickness=1,
        relief="flat",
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
            ("focus", ACCENT),
            ("active", "#B9D2FF"),
        ],
        lightcolor=[
            ("disabled", DISABLED_BG),
            ("pressed", PRESSED_BG),
            ("active", HOVER_BG),
        ],
        darkcolor=[
            ("disabled", DISABLED_BG),
            ("pressed", PRESSED_BG),
            ("active", HOVER_BG),
        ],
    )
    style.configure(
        "Primary.TButton",
        background=ACCENT,
        foreground="#FFFFFF",
        bordercolor=ACCENT,
        lightcolor=ACCENT,
        darkcolor=ACCENT,
        focuscolor="#FFFFFF",
        focusthickness=1,
        relief="flat",
        borderwidth=1,
        padding=(12, 4),
        width=0,
        anchor="center",
        font=FONT,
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
            ("focus", "#1F56C4"),
            ("active", ACCENT_ACTIVE),
        ],
        lightcolor=[
            ("disabled", ACCENT_DISABLED),
            ("pressed", ACCENT_PRESSED),
            ("active", ACCENT_ACTIVE),
        ],
        darkcolor=[
            ("disabled", ACCENT_DISABLED),
            ("pressed", ACCENT_PRESSED),
            ("active", ACCENT_ACTIVE),
        ],
    )

    style.configure(
        "TEntry",
        fieldbackground=CONTENT_BG,
        foreground=TEXT,
        bordercolor=BORDER,
        lightcolor=BORDER,
        darkcolor=BORDER,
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
        bordercolor=[("focus", ACCENT)],
        lightcolor=[("focus", ACCENT)],
    )

    style.configure(
        "TCombobox",
        fieldbackground=CONTENT_BG,
        background=CONTENT_BG,
        foreground=TEXT,
        bordercolor=BORDER,
        lightcolor=BORDER,
        darkcolor=BORDER,
        arrowcolor=TEXT,
        arrowsize=12,
        insertcolor=ACCENT,
        padding=(6, 3),
    )
    style.map(
        "TCombobox",
        fieldbackground=[
            ("disabled", DISABLED_BG),
            ("readonly", CONTENT_BG),
        ],
        foreground=[
            ("disabled", MUTED),
            ("readonly", "focus", TEXT),
            ("readonly", TEXT),
        ],
        selectbackground=[("readonly", CONTENT_BG)],
        selectforeground=[("readonly", TEXT)],
        background=[
            ("disabled", DISABLED_BG),
            ("pressed", HOVER_BG),
            ("active", HOVER_BG),
        ],
        bordercolor=[("focus", ACCENT)],
        lightcolor=[("focus", ACCENT)],
        arrowcolor=[("disabled", MUTED), ("active", ACCENT)],
    )

    style.configure(
        "TSpinbox",
        fieldbackground=CONTENT_BG,
        background=CONTENT_BG,
        foreground=TEXT,
        bordercolor=BORDER,
        lightcolor=BORDER,
        darkcolor=BORDER,
        arrowcolor=TEXT,
        arrowsize=10,
        insertcolor=ACCENT,
        padding=(6, 3, 18, 3),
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
        bordercolor=[("focus", ACCENT)],
        lightcolor=[("focus", ACCENT)],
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
    _configure_checkbutton_indicator(style)

    style.configure(
        "TNotebook",
        background=MAIN_BG,
        borderwidth=0,
        tabmargins=(0, 0, 0, 0),
    )
    style.configure(
        "TNotebook.Tab",
        background=TAB_BG,
        foreground=MUTED,
        padding=(14, 6),
        borderwidth=0,
        bordercolor=BORDER,
        lightcolor=TAB_BG,
        darkcolor=BORDER,
        font=FONT,
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", CONTENT_BG), ("active", HOVER_BG)],
        foreground=[("selected", ACCENT), ("active", TEXT)],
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
        foreground=TEXT,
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
    root.option_add("*Text.background", CONTENT_BG)
    root.option_add("*Text.foreground", TEXT)
    root.option_add("*Text.insertBackground", ACCENT)
    root.option_add("*Text.selectBackground", SELECT_BG)
    root.option_add("*Text.selectForeground", TEXT)
    root.option_add("*Text.highlightThickness", 1)
    root.option_add("*Text.highlightBackground", BORDER)
    root.option_add("*Text.highlightColor", ACCENT)
    root.option_add("*Text.borderWidth", 0)
    root.option_add("*Text.relief", "flat")

    root.option_add("*TCombobox*Listbox.background", CONTENT_BG)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", "#FFFFFF")
    root.option_add("*TCombobox*Listbox.font", FONT)


def apply_theme(master: tk.Misc) -> ttk.Style:
    """在创建控件前调用：切换 clam 主题并写入统一配色。"""
    style = ttk.Style(master)
    style.theme_use("clam")
    _configure_ttk(style)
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
