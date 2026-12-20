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
        assert style.lookup("Primary.TButton", "background") == ui_theme.ACCENT
        assert style.lookup("TEntry", "fieldbackground") == ui_theme.FIELD_BG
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
        assert box.label.cget("background") == ui_theme.INFO_BG
        assert box.label.cget("foreground") == ui_theme.INFO_TEXT
        assert box.icon.winfo_exists()
        assert box.label.grid_info() != {}

        box.configure(foreground="#b26a00")
        assert box.cget("foreground") == "#b26a00"
        assert box.label.cget("foreground") == "#b26a00"

        box.configure(text="")
        assert box.label.grid_info() == {}
        assert int(box.cget("highlightthickness")) == 0

        box.configure(text="恢复显示")
        assert box.label.grid_info() != {}
        assert int(box.cget("highlightthickness")) == 1
        assert box.cget("text") == "恢复显示"
    finally:
        root.destroy()
