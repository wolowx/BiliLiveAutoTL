# -*- coding: utf-8 -*-
import json
import shutil
from pathlib import Path

import pytest

tkinter = pytest.importorskip("tkinter")

from tools.settings_gui import SettingsApp

ROOT = Path(__file__).resolve().parents[1]


def prepare(tmp_path):
    shutil.copy(ROOT / "config.example.json", tmp_path / "config.example.json")
    shutil.copy(
        ROOT / "用户设置.example.ini", tmp_path / "用户设置.example.ini"
    )
    shutil.copy(ROOT / "提示词.example.txt", tmp_path / "提示词.example.txt")


def test_settings_app_loads_example_files(tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert app.var_room.get() == "21399689"
        assert app.var_dry.get() is True
        assert app.var_energy.get() == pytest.approx(5.0)
        assert app.var_context.get() == "3"
        assert "日语直播同传翻译" in app.prompt_text.get("1.0", "end-1c")
        assert app.var_api_key.get() == ""
    finally:
        root.destroy()


def test_settings_app_loads_literal_prompt(tmp_path):
    prepare(tmp_path)
    (tmp_path / "用户设置.ini").write_text(
        "[翻译]\n提示词 = 直接写的提示词\n", encoding="utf-8"
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert (
            app.prompt_text.get("1.0", "end-1c") == "直接写的提示词"
        )
        assert app.prompt_is_literal is True
    finally:
        root.destroy()


def test_settings_app_loads_percent_sign(tmp_path):
    prepare(tmp_path)
    (tmp_path / "用户设置.ini").write_text(
        "[识别]\n能量阈值百分比 = 7%\n", encoding="utf-8"
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert app.var_energy.get() == pytest.approx(7.0)
    finally:
        root.destroy()


def test_settings_app_save_writes_real_files(tmp_path, monkeypatch):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()

    def fail_error(*args, **kwargs):
        raise AssertionError(args)

    monkeypatch.setattr(
        "tools.settings_gui.messagebox.askyesno",
        lambda *args, **kwargs: True,
    )
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.askyesnocancel",
        lambda *args, **kwargs: True,
    )
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.showinfo",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.showerror", fail_error
    )

    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.var_dry.set(False)
        app.var_room.set("24481463")
        app.var_energy.set(7.5)
        app.var_context.set("5")
        app.prompt_text.delete("1.0", "end")
        app.prompt_text.insert("1.0", "新的提示词")
        app.glossary_text.delete("1.0", "end")
        app.glossary_text.insert("1.0", "ミラ => Milu\n")
        app.var_api_key.set("sk-new")
        app.save()
    finally:
        root.destroy()

    ini_text = (tmp_path / "用户设置.ini").read_text(encoding="utf-8")
    assert "试运行 = 否" in ini_text
    assert "直播间号 = 24481463" in ini_text
    assert "能量阈值百分比 = 7.5" in ini_text
    assert "上下文轮数 = 5" in ini_text
    assert "提示词 = @提示词.txt" in ini_text
    assert (
        tmp_path / "提示词.txt"
    ).read_text(encoding="utf-8") == "新的提示词"
    assert (
        tmp_path / "24481463术语表.txt"
    ).read_text(encoding="utf-8") == "ミラ => Milu\n"
    data = json.loads(
        (tmp_path / "config.json").read_text(encoding="utf-8")
    )
    assert data["translation"]["api_key"] == "sk-new"
