# -*- coding: utf-8 -*-
import pytest

tkinter = pytest.importorskip("tkinter")
from tkinter import ttk


def test_theme_palette_matches_design():
    from src import ui_theme

    assert ui_theme.MAIN_BG == "#EDF1F7"
    assert ui_theme.CONTENT_BG == "#FAFBFD"
    assert ui_theme.FIELD_BG == "#FFFFFF"
    assert ui_theme.TEXT == "#252A34"
    assert ui_theme.MUTED == "#858D9A"
    assert ui_theme.ACCENT == "#3478F6"
    assert ui_theme.BORDER == "#DCE3ED"
    assert ui_theme.INPUT_BORDER == "#9EABBE"
    assert ui_theme.HOVER_BG == "#EDF3FF"
    assert ui_theme.INFO_BG == "#EDF5FF"
    assert ui_theme.INFO_BORDER == "#C9DFFF"
    assert ui_theme.INFO_TEXT == "#526B89"
    assert ui_theme.SELECT_BG == "#A9CCFF"


def test_apply_theme_uses_clam_and_palette():
    from src import ui_theme

    root = tkinter.Tk()
    root.withdraw()
    try:
        ui_theme.apply_theme(root)
        style = ttk.Style(root)
        assert style.theme_use() == "clam"
        assert style.lookup("TFrame", "background") == ui_theme.CONTENT_BG
        assert style.lookup("App.TFrame", "background") == ui_theme.MAIN_BG
        assert style.lookup("TLabel", "foreground") == ui_theme.TEXT
        assert style.lookup("TLabel", "background", ("disabled",)) == ui_theme.CONTENT_BG
        assert style.lookup("App.TLabel", "background", ("disabled",)) == ui_theme.MAIN_BG
        assert style.lookup("Primary.TButton", "background") == ui_theme.ACCENT
        assert style.lookup("TEntry", "fieldbackground") == ui_theme.FIELD_BG
        assert style.configure(".", "selectbackground") == ui_theme.SELECT_BG
        text = tkinter.Text(root)
        assert text.cget("selectbackground") == ui_theme.SELECT_BG
        scale = ui_theme._dpi_scale(root)
        expected_arrow = max(13, int(round(11 * scale)))
        assert int(style.lookup("TSpinbox", "arrowsize")) == expected_arrow
        assert int(style.lookup("TCombobox", "arrowsize")) == expected_arrow
        assert style.lookup("TLabelframe", "bordercolor") == ui_theme.BORDER
        assert style.lookup("TNotebook.Tab", "foreground", ("selected",)) == ui_theme.TAB_SELECTED_FG
        assert "bold" in str(style.lookup("TNotebook.Tab", "font"))
        assert style.lookup("Vertical.TScrollbar", "troughcolor") == ui_theme.CONTENT_BG
        assert root.cget("background") == ui_theme.MAIN_BG
    finally:
        root.destroy()


def test_hint_box_renders_and_updates_dynamically():
    from src import ui_theme

    root = tkinter.Tk()
    root.withdraw()
    try:
        box = ui_theme.HintBox(root, text="说明文字")
        box.pack()
        assert box.cget("background") == ui_theme.INFO_BG
        assert box.cget("text") == "说明文字"
        assert box.cget("foreground") == ui_theme.INFO_TEXT
        assert str(box.cget("image"))
        assert int(box.cget("highlightthickness")) == 1

        box.configure(foreground="#b26a00")
        assert box.cget("foreground") == "#b26a00"

        box.configure(text="")
        assert box.cget("text") == ""
        assert int(box.cget("highlightthickness")) == 0

        box.configure(text="恢复显示")
        assert int(box.cget("highlightthickness")) == 1
        assert box.cget("text") == "恢复显示"
    finally:
        root.destroy()


def test_check_indicator_and_hint_icon_cache_reuse():
    from src import ui_theme

    ui_theme._check_indicator_data.cache_clear()
    root = tkinter.Tk()
    root.withdraw()
    try:
        ui_theme.apply_theme(root)
        info1 = ui_theme._check_indicator_data.cache_info()
        assert info1.currsize >= 2

        _ = ui_theme.HintBox(root, text="第一条")
        _ = ui_theme.HintBox(root, text="")
        assert ui_theme._hint_icon_data.cache_info().currsize >= 1
        box = ui_theme.HintBox(root, text="测试防抖")
        assert int(box.cget("highlightthickness")) == 1
        assert str(box.cget("image"))
        empty = ui_theme.HintBox(root, text="")
        assert not str(empty.cget("image"))
    finally:
        root.destroy()
