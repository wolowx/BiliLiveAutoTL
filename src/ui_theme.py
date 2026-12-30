# -*- coding: utf-8 -*-
"""设置窗口的浅色极简主题与统一说明信息框。

只负责视觉样式，不包含业务逻辑。
"""

from __future__ import annotations

import functools
import tkinter as tk
import tkinter.font as tkfont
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


def _wrap_font(master: tk.Misc, font_spec):
    """按根窗口缓存测量字体与单字像素宽度，避免每次缩放都反复调用 Tk。"""
    if hasattr(font_spec, "measure"):
        font = font_spec
    else:
        try:
            root = master.winfo_toplevel()
        except Exception:
            root = master
        cache = getattr(root, "_ui_theme_wrap_fonts", None)
        if cache is None:
            cache = {}
            try:
                setattr(root, "_ui_theme_wrap_fonts", cache)
            except Exception:
                pass
        key = repr(font_spec)
        font = cache.get(key)
        if font is None:
            font = tkfont.Font(root=master, font=font_spec)
            cache[key] = font
    widths = getattr(font, "_ui_theme_char_widths", None)
    if widths is None:
        widths = {}
        try:
            setattr(font, "_ui_theme_char_widths", widths)
        except Exception:
            pass
    return font, widths


def wrap_text_pixels(
    text: str, master: tk.Misc, font_spec, max_width: int
) -> str:
    """按像素宽度逐字换行，避免 Tk Label 只在空格处断行造成的一行大片空白。"""
    raw = str(text or "")
    if max_width <= 0 or not raw:
        return raw
    font, widths = _wrap_font(master, font_spec)

    def char_width(ch: str) -> int:
        width = widths.get(ch)
        if width is None:
            width = int(font.measure(ch))
            widths[ch] = width
        return width

    lines: list[str] = []
    for paragraph in raw.split("\n"):
        if not paragraph:
            lines.append("")
            continue
        current: list[str] = []
        current_width = 0
        for ch in paragraph:
            w = char_width(ch)
            if current and current_width + w > max_width:
                lines.append("".join(current).rstrip())
                if ch == " ":
                    current = []
                    current_width = 0
                else:
                    current = [ch]
                    current_width = w
            else:
                current.append(ch)
                current_width += w
        lines.append("".join(current).rstrip())
    return "\n".join(lines)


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


def _segment_distance_sq(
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
    if length_sq == 0.0:
        ddx = px - ax
        ddy = py - ay
        return ddx * ddx + ddy * ddy
    t = ((px - ax) * dx + (py - ay) * dy) / length_sq
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    ddx = px - (ax + t * dx)
    ddy = py - (ay + t * dy)
    return ddx * ddx + ddy * ddy


@functools.lru_cache(maxsize=32)
def _check_indicator_data(
    box: int,
    gap: int,
    border_width: int,
    fill: str,
    border: str,
    mark: str,
) -> tuple[int, int, str]:
    """预计算复选框 Tcl 像素块字符串并缓存，避免重复做超采样浮点运算。"""
    width, height = box + gap, box
    bg_hex = CONTENT_BG.lower()
    fill_hex = fill.lower()
    border_hex = border.lower()

    if not mark:
        border_line = "{" + " ".join([border_hex] * box + [bg_hex] * gap) + "}"
        inner_width = max(0, box - 2 * border_width)
        inner_tokens = (
            [border_hex] * border_width
            + [fill_hex] * inner_width
            + [border_hex] * border_width
            + [bg_hex] * gap
        )
        inner_line = "{" + " ".join(inner_tokens) + "}"
        lines = (
            [border_line] * border_width
            + [inner_line] * inner_width
            + [border_line] * border_width
        )
        return width, height, " ".join(lines)

    fill_rgb = _hex_rgb(fill)
    border_rgb = _hex_rgb(border)
    mark_rgb = _hex_rgb(mark)
    rows: list[list[str | tuple[int, int, int]]] = []
    for y in range(height):
        is_border_y = y < border_width or y >= box - border_width
        row: list[str | tuple[int, int, int]] = []
        for x in range(width):
            if x >= box:
                row.append(bg_hex)
            elif is_border_y or x < border_width or x >= box - border_width:
                row.append(border_rgb)
            else:
                row.append(fill_rgb)
        rows.append(row)

    thickness = max(2.0, box * 0.15)
    p1x, p1y = box * 0.20, box * 0.52
    p2x, p2y = box * 0.42, box * 0.74
    p3x, p3y = box * 0.82, box * 0.26
    radius = thickness / 2.0
    radius_sq = radius * radius
    # 像素中心离折线超过 radius + 0.72 时整格必不命中，跳过 16 次子采样
    cull_sq = (radius + 0.72) ** 2
    supersample = 4
    inv_ss = 1.0 / supersample
    inv_total = 1.0 / (supersample * supersample)
    offsets = tuple((i + 0.5) * inv_ss for i in range(supersample))

    min_x = max(0, int(p1x - radius) - 1)
    max_x = min(box, int(p3x + radius) + 2)
    min_y = max(0, int(p3y - radius) - 1)
    max_y = min(box, int(p2y + radius) + 2)

    for y in range(min_y, max_y):
        row = rows[y]
        cy = y + 0.5
        for x in range(min_x, max_x):
            cx = x + 0.5
            if (
                _segment_distance_sq(cx, cy, p1x, p1y, p2x, p2y) > cull_sq
                and _segment_distance_sq(cx, cy, p2x, p2y, p3x, p3y) > cull_sq
            ):
                continue
            hits = 0
            for oy in offsets:
                py = y + oy
                for ox in offsets:
                    px = x + ox
                    if (
                        _segment_distance_sq(px, py, p1x, p1y, p2x, p2y)
                        <= radius_sq
                        or _segment_distance_sq(px, py, p2x, p2y, p3x, p3y)
                        <= radius_sq
                    ):
                        hits += 1
            if hits:
                base_cell = row[x]
                base_rgb = (
                    base_cell
                    if isinstance(base_cell, tuple)
                    else _hex_rgb(base_cell)
                )
                row[x] = _blend_hex(base_rgb, mark_rgb, hits * inv_total)

    tcl_lines = [
        "{"
        + " ".join(
            "#%02x%02x%02x" % cell if isinstance(cell, tuple) else cell
            for cell in row
        )
        + "}"
        for row in rows
    ]
    return width, height, " ".join(tcl_lines)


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
    border_width = max(1, int(round(scale * 1.2)))
    width, height, tcl_data = _check_indicator_data(
        box, gap, border_width, fill, border, mark
    )
    image = tk.PhotoImage(master=master, width=width, height=height)
    image.put(tcl_data)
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
        # 绑定在根窗口上保持引用，随根窗口销毁自动释放，避免跨实例内存累积。
        try:
            root = master.winfo_toplevel()
        except Exception:
            root = master
        try:
            setattr(root, "_ui_theme_check_images", images)
        except Exception:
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


@functools.lru_cache(maxsize=4)
def _hint_icon_data() -> tuple[int, int, str]:
    size = 16
    gap = 6
    width = size + gap
    supersample = 3
    total = supersample * supersample
    bg = _hex_rgb(INFO_BG)
    bg_hex = INFO_BG.lower()
    blue = _hex_rgb(ACCENT)
    white = (255, 255, 255)
    r_outer_sq = 7.1 * 7.1
    r_dot_sq = 1.05 * 1.05
    offsets = tuple((i + 0.5) / supersample for i in range(supersample))

    tcl_rows = []
    for y in range(size):
        row = []
        cy_dist_sq = (y + 0.5 - 8.0) ** 2
        for x in range(width):
            if x >= size:
                row.append(bg_hex)
                continue
            # 圆外空白角直接跳过子采样
            if (x + 0.5 - 8.0) ** 2 + cy_dist_sq > 66.0:
                row.append(bg_hex)
                continue
            r = g = b = 0
            for oy in offsets:
                py = y + oy
                dy = py - 8.0
                dy_dot = py - 11.3
                for ox in offsets:
                    px = x + ox
                    dx = px - 8.0
                    if dx * dx + dy * dy <= r_outer_sq:
                        if (
                            (7.1 <= px <= 8.9 and 4.0 <= py <= 9.4)
                            or (dx * dx + dy_dot * dy_dot <= r_dot_sq)
                        ):
                            color = white
                        else:
                            color = blue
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
        tcl_rows.append("{" + " ".join(row) + "}")
    return width, size, " ".join(tcl_rows)


def _hint_icon_image(master: tk.Misc) -> tk.PhotoImage:
    try:
        root = master.winfo_toplevel()
    except Exception:
        root = master
    cached = getattr(root, "_ui_theme_hint_icon", None)
    if cached is not None:
        return cached
    width, size, tcl_data = _hint_icon_data()
    image = tk.PhotoImage(master=master, width=width, height=size)
    image.put(tcl_data)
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
        self._last_wrap = 4000
        value = "" if text is None else str(text)
        self._raw_text = value
        has_text = bool(value)
        self._icon_image = _hint_icon_image(parent) if has_text else None
        super().__init__(
            parent,
            text=value,
            image=self._icon_image if has_text else "",
            compound="left",
            bg=INFO_BG,
            fg=color,
            font=HINT_FONT,
            justify="left",
            anchor="w",
            wraplength=4000,
            bd=0,
            padx=10 if has_text else 0,
            pady=4 if has_text else 0,
            highlightthickness=1 if has_text else 0,
            highlightbackground=INFO_BORDER,
            highlightcolor=INFO_BORDER,
            **kwargs,
        )
        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, event) -> None:
        width = int(event.width)
        if width <= 1:
            return
        wrap = max(120, width - max(44, self._pad + 16))
        if abs(wrap - self._last_wrap) >= 2:
            self._last_wrap = wrap
            if self._raw_text:
                displayed = wrap_text_pixels(
                    self._raw_text, self, HINT_FONT, wrap
                )
                super().configure(text=displayed, wraplength=wrap)
            else:
                super().configure(wraplength=wrap)

    def _set_text(self, text) -> None:
        value = "" if text is None else str(text)
        self._raw_text = value
        if value:
            if self._icon_image is None:
                self._icon_image = _hint_icon_image(self.master)
            if self.winfo_ismapped() and self.winfo_width() > 1:
                wrap = max(
                    120,
                    int(self.winfo_width()) - max(44, self._pad + 16),
                )
            else:
                wrap = 4000
            self._last_wrap = wrap
            displayed = wrap_text_pixels(value, self, HINT_FONT, wrap)
            super().configure(
                text=displayed,
                wraplength=wrap,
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
        if "wraplength" in options:
            try:
                self._last_wrap = int(options.pop("wraplength"))
            except (TypeError, ValueError):
                options.pop("wraplength", None)
        if options:
            return super().configure(**options)
        return None

    config = configure
