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
SELECT_BG = "#A9CCFF"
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


def _hex_rgb(color: str) -> tuple[int, int, int]:
    text = color.lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))


def _blend_hex(
    base: tuple[int, int, int],
    overlay: tuple[int, int, int],
    coverage: float,
) -> str:
    red = base[0] * (1.0 - coverage) + overlay[0] * coverage
    green = base[1] * (1.0 - coverage) + overlay[1] * coverage
    blue = base[2] * (1.0 - coverage) + overlay[2] * coverage
    return "#%02x%02x%02x" % (
        int(round(red)),
        int(round(green)),
        int(round(blue)),
    )


def _segment_distance(
    px: float,
    py: float,
    ax: float,
    ay: float,
    bx: float,
    by: float,
) -> float:
    dx = bx - ax
    dy = by - ay
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
    t = ((px - ax) * dx + (py - ay) * dy) / length_sq
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    cx = ax + t * dx
    cy = ay + t * dy
    return ((px - cx) ** 2 + (py - cy) ** 2) ** 0.5


def _make_check_indicator(
    master: tk.Misc,
    scale: float,
    fill: str,
    border: str,
    mark: str = "",
) -> tk.PhotoImage:
    """按 DPI 绘制清晰的直角复选框指示器，对钩用超采样抗锯齿。"""
    box = max(15, int(round(15 * scale)))
    gap = max(4, int(round(4 * scale)))
    width, height = box + gap, box
    border_width = max(1, int(round(scale * 1.2)))
    bg = _hex_rgb(CONTENT_BG)
    fill_rgb = _hex_rgb(fill)
    border_rgb = _hex_rgb(border)
    rows = []
    for y in range(height):
        row = []
        for x in range(width):
            if x >= box:
                rgb = bg
            elif (
                x < border_width
                or y < border_width
                or x >= box - border_width
                or y >= box - border_width
            ):
                rgb = border_rgb
            else:
                rgb = fill_rgb
            row.append(rgb)
        rows.append(row)
    if mark:
        mark_rgb = _hex_rgb(mark)
        thickness = max(2.0, box * 0.15)
        p1 = (box * 0.20, box * 0.52)
        p2 = (box * 0.42, box * 0.74)
        p3 = (box * 0.82, box * 0.26)
        radius = thickness / 2.0
        supersample = 4
        total = supersample * supersample
        min_x = max(0, int(p1[0] - radius) - 1)
        max_x = min(box, int(p3[0] + radius) + 2)
        min_y = max(0, int(p3[1] - radius) - 1)
        max_y = min(box, int(p2[1] + radius) + 2)
        for y in range(min_y, max_y):
            row = rows[y]
            for x in range(min_x, max_x):
                hits = 0
                for sy in range(supersample):
                    py = y + (sy + 0.5) / supersample
                    for sx in range(supersample):
                        px = x + (sx + 0.5) / supersample
                        if (
                            _segment_distance(px, py, p1[0], p1[1], p2[0], p2[1])
                            <= radius
                            or _segment_distance(px, py, p2[0], p2[1], p3[0], p3[1])
                            <= radius
                        ):
                            hits += 1
                if hits:
                    row[x] = _blend_hex(row[x], mark_rgb, hits / total)
    hex_rows = [
        [
            "#%02x%02x%02x" % rgb if isinstance(rgb, tuple) else rgb
            for rgb in row
        ]
        for row in rows
    ]
    image = tk.PhotoImage(master=master, width=width, height=height)
    image.put(hex_rows)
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
    style.map(
        "App.TLabel",
        foreground=[("disabled", MUTED)],
        background=[("disabled", MAIN_BG)],
    )
    style.configure(
        "TLabel",
        background=CONTENT_BG,
        foreground=TEXT,
        font=FONT,
    )
    style.map(
        "TLabel",
        foreground=[("disabled", MUTED)],
        background=[("disabled", CONTENT_BG)],
    )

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


def _hint_icon_image(master: tk.Misc) -> tk.PhotoImage:
    try:
        root = master.winfo_toplevel()
    except Exception:
        root = master
    cached = getattr(root, "_ui_theme_hint_icon", None)
    if cached is not None:
        return cached
    size = 16
    gap = 6
    width = size + gap
    supersample = 3
    total = supersample * supersample
    bg = _hex_rgb(INFO_BG)
    blue = _hex_rgb(ACCENT)
    white = (255, 255, 255)
    rows = []
    for y in range(size):
        row = []
        for x in range(width):
            if x >= size:
                row.append(INFO_BG)
                continue
            r = g = b = 0
            for sy in range(supersample):
                py = y + (sy + 0.5) / supersample
                for sx in range(supersample):
                    px = x + (sx + 0.5) / supersample
                    dist = ((px - 8.0) ** 2 + (py - 8.0) ** 2) ** 0.5
                    if dist <= 7.1:
                        color = blue
                        if (
                            (7.1 <= px <= 8.9 and 4.0 <= py <= 9.4)
                            or ((px - 8.0) ** 2 + (py - 11.3) ** 2) ** 0.5 <= 1.05
                        ):
                            color = white
                    else:
                        color = bg
                    r += color[0]
                    g += color[1]
                    b += color[2]
            row.append(
                "#%02x%02x%02x"
                % (
                    int(round(r / total)),
                    int(round(g / total)),
                    int(round(b / total)),
                )
            )
        rows.append(row)
    image = tk.PhotoImage(master=master, width=width, height=size)
    image.put(rows)
    try:
        setattr(root, "_ui_theme_hint_icon", image)
    except Exception:
        pass
    return image


class HintBox(tk.Label):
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
        self._pad = pad
        self._icon_image = _hint_icon_image(parent)
        super().__init__(
            parent,
            text=text,
            image=self._icon_image,
            compound="left",
            bg=INFO_BG,
            fg=color,
            font=HINT_FONT,
            justify="left",
            anchor="w",
            wraplength=4000,
            bd=0,
            padx=10,
            pady=4,
            highlightthickness=1,
            highlightbackground=INFO_BORDER,
            highlightcolor=INFO_BORDER,
            **kwargs,
        )
        self.bind("<Configure>", self._on_configure)
        self._set_text(text)

    def _on_configure(self, event) -> None:
        wrap = max(240, int(event.width) - max(44, self._pad + 16))
        self.configure(wraplength=wrap)

    def _set_text(self, text) -> None:
        value = "" if text is None else str(text)
        if value:
            super().configure(
                text=value,
                image=self._icon_image,
                padx=10,
                pady=4,
                highlightthickness=1,
            )
        else:
            super().configure(
                text="",
                image="",
                padx=0,
                pady=0,
                highlightthickness=0,
            )

    def configure(self, cnf=None, **kw):
        if cnf is not None and not isinstance(cnf, dict):
            return super().configure(cnf, **kw)
        options = dict(cnf or {})
        options.update(kw)
        if "text" in options:
            self._set_text(options.pop("text"))
        if options:
            return super().configure(**options)
        return None

    config = configure
