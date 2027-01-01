# -*- coding: utf-8 -*-
import json
import subprocess
import threading
import time
from pathlib import Path

from src import desktop_subtitle as ds


def test_defaults_enabled_off(tmp_path):
    settings = ds.load_settings(tmp_path)
    assert settings["enabled"] is False
    assert settings["sentences"] == 1
    assert settings["window_width"] == 1000
    assert [line["type"] for line in settings["lines"]] == [
        "original",
        "translation",
    ]
    assert settings["window_x"] is None
    assert settings["window_y"] is None


def test_normalize_clamps_invalid_values(tmp_path):
    settings = ds.normalize_settings(
        {
            "enabled": 1,
            "sentences": 99,
            "window_width": 20,
            "line_spacing": -5,
            "bg_color": "red",
            "bg_opacity": 999,
            "auto_hide_timeout": -3,
            "window_x": "abc",
            "window_y": 120.5,
            "lines": [
                {
                    "type": "original",
                    "font_size": 2,
                    "color": "#abc",
                },
                {"type": "unknown"},
            ],
        }
    )
    assert settings["enabled"] is True
    assert settings["sentences"] == 5
    assert settings["window_width"] == 200
    assert settings["line_spacing"] == 0
    assert settings["bg_color"] == "#000000"
    assert settings["bg_opacity"] == 255
    assert settings["auto_hide_timeout"] == 0
    assert settings["window_x"] is None
    assert settings["window_y"] == 120
    assert len(settings["lines"]) == 1
    assert settings["lines"][0]["font_size"] == 8
    assert settings["lines"][0]["color"] == "#FFFFFF"


def test_set_enabled_and_position_roundtrip(tmp_path):
    path = ds.subtitle_path(tmp_path)
    assert path == tmp_path / "data" / "桌面字幕.json"
    ds.set_enabled(tmp_path, True)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["enabled"] is True
    assert ds.load_settings(tmp_path)["enabled"] is True

    ds.update_position(tmp_path, 321, 654)
    settings = ds.load_settings(tmp_path)
    assert settings["window_x"] == 321
    assert settings["window_y"] == 654
    assert settings["enabled"] is True

    ds.set_enabled(tmp_path, False)
    assert ds.load_settings(tmp_path)["window_x"] == 321


def test_build_display_texts_respects_order_and_sentences():
    settings = ds.normalize_settings(
        {
            "sentences": 2,
            "lines": [
                {"type": "translation", "enabled": True},
                {"type": "original", "enabled": False},
                {"type": "original", "enabled": True},
            ],
        }
    )
    sentences = [("一", "甲"), ("二", "乙"), ("三", "丙")]
    assert ds.build_display_texts(settings, sentences) == [
        ("translation", "乙 | 丙"),
        ("original", "二 | 三"),
    ]
    settings["lines"][1]["enabled"] = True
    settings["lines"][2]["enabled"] = False
    assert ds.build_display_texts(settings, sentences) == [
        ("translation", "乙 | 丙"),
        ("original", "二 | 三"),
    ]


class _FakeStdin:
    def __init__(self, proc):
        self.proc = proc
        self.data = b""
        self.closed = False
        self.lock = threading.Lock()

    def write(self, data):
        with self.lock:
            self.data += data

    def flush(self):
        return None

    def close(self):
        self.closed = True
        if self.proc.returncode is None:
            self.proc.returncode = 0


class _FakeProc:
    def __init__(self):
        self.returncode = None
        self.terminated = False
        self.stdin = _FakeStdin(self)

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if self.returncode is None:
            raise subprocess.TimeoutExpired("fake", timeout)
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.returncode = -9


def _lines(proc):
    return [
        json.loads(line)
        for line in proc.stdin.data.decode("utf-8").splitlines()
        if line.strip()
    ]


def _wait_type(proc, kind, timeout=2.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        lines = _lines(proc)
        for item in lines:
            if item.get("type") == kind:
                return item
        time.sleep(0.01)
    raise AssertionError(f"missing {kind}: {_lines(proc)}")


def test_host_prewarms_and_shows_pushes_stops(tmp_path):
    calls = []
    procs = []

    def fake_popen(cmd, **kwargs):
        calls.append((cmd, kwargs))
        proc = _FakeProc()
        procs.append(proc)
        return proc

    host = ds.SubtitleHost(
        tmp_path,
        script_path=tmp_path / "desktop_subtitle.py",
        python_exe="pythonw.exe",
        popen=fake_popen,
    )
    host.start()
    assert len(calls) == 1
    cmd, kwargs = calls[0]
    assert cmd == [
        "pythonw.exe",
        str(tmp_path / "desktop_subtitle.py"),
        "--base-dir",
        str(tmp_path),
    ]
    assert kwargs["stdin"] is subprocess.PIPE
    assert kwargs["cwd"] == str(tmp_path)
    assert host.running is True
    assert host.poll() is False
    assert not any(item.get("type") == "show" for item in _lines(procs[0]))
    assert _wait_type(procs[0], "settings")["settings"]["enabled"] is False

    ds.set_enabled(tmp_path, True)
    assert host.poll() is True
    _wait_type(procs[0], "show")

    assert host.push("テスト", "测试") is True
    text_payload = _wait_type(procs[0], "text")
    assert text_payload == {
        "type": "text",
        "original": "テスト",
        "translation": "测试",
    }

    ds.set_enabled(tmp_path, False)
    assert host.poll() is False
    assert host.running is True  # 预热窗口保持隐藏，不退出
    _wait_type(procs[0], "hide")
    assert host.push("a", "b") is True

    host.stop()
    assert host.running is False
    assert procs[0].stdin.closed is True
    assert ds.load_settings(tmp_path)["enabled"] is False
    assert host.poll() is False


def test_host_start_resets_stale_enabled_and_stop_closes(tmp_path):
    procs = []

    def fake_popen(cmd, **kwargs):
        proc = _FakeProc()
        procs.append(proc)
        return proc

    ds.set_enabled(tmp_path, True)
    host = ds.SubtitleHost(
        tmp_path,
        script_path=tmp_path / "fake.py",
        python_exe="pythonw.exe",
        popen=fake_popen,
    )
    host.start()
    assert ds.load_settings(tmp_path)["enabled"] is False
    assert len(procs) == 1
    assert host.poll() is False
    ds.set_enabled(tmp_path, True)
    assert host.poll() is True
    host.stop()
    assert host.running is False
    assert procs[0].stdin.closed is True
    assert ds.load_settings(tmp_path)["enabled"] is False


def test_host_restarts_after_child_exits_and_replays_last_text(tmp_path):
    procs = []

    def fake_popen(cmd, **kwargs):
        proc = _FakeProc()
        procs.append(proc)
        return proc

    host = ds.SubtitleHost(
        tmp_path,
        script_path=tmp_path / "fake.py",
        python_exe="pythonw.exe",
        popen=fake_popen,
    )
    host.start()
    ds.set_enabled(tmp_path, True)
    assert host.poll() is True
    host.push("前", "前译")
    _wait_type(procs[0], "text")
    procs[0].returncode = 1
    assert host.poll() is True
    assert len(procs) == 2
    replayed = _wait_type(procs[1], "text")
    assert replayed["translation"] == "前译"
    _wait_type(procs[1], "show")
    host.stop()


def test_subtitle_window_placeholder_gear_settings_apply(tmp_path, monkeypatch):
    import pytest

    tkinter = pytest.importorskip("tkinter")
    from tools import desktop_subtitle as win_mod

    monkeypatch.setattr(win_mod.SubtitleWindow, "_setup_input", lambda self: None)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    win = win_mod.SubtitleWindow(root, tmp_path)
    try:
        win._x, win._y = -3000, -3000
        win.show()
        root.update()
        assert win._shown is True
        assert str(win._frame.cget("cursor")) == "crosshair"
        assert all(
            str(label.cget("cursor")) == "crosshair"
            for label in win._labels
        )
        assert str(win._settings_button.cget("cursor")) == "hand2"
        assert str(win._close_button.cget("cursor")) == "hand2"
        assert win._close_button.cget("text") == "✕"
        side = max(
            int(win._settings_button.winfo_reqwidth()),
            int(win._close_button.winfo_reqwidth()),
        )
        assert int(win._labels[0].cget("wraplength")) <= max(
            120, 1000 - 36 - 2 * (side + 8)
        )
        assert win._labels[0].pack_info().get("pady") == 4
        assert [label.cget("text") for label in win._labels] == [
            "",
            "等待译文…",
        ]
        win.add_sentence("テスト", "测试")
        root.update()
        assert [label.cget("text") for label in win._labels] == [
            "テスト",
            "测试",
        ]

        win._open_settings()
        settings_win = win._settings_window
        assert settings_win is not None
        settings_win.geometry("+10000+10000")
        root.update()
        panel = win._settings_panel
        assert panel is not None
        panel.var_bg_color.set("#223344")
        panel.var_bg_opacity.set("50")
        panel.var_sentences.set("2")

        def find_button(widget, text):
            try:
                if str(widget.cget("text")) == text:
                    return widget
            except Exception:
                pass
            for child in widget.winfo_children():
                found = find_button(child, text)
                if found is not None:
                    return found
            return None

        apply_button = find_button(settings_win, "应用")
        assert apply_button is not None
        apply_button.invoke()
        root.update()
        saved = ds.load_settings(tmp_path)
        assert saved["bg_color"] == "#223344"
        assert saved["bg_opacity"] == round(50 / 100 * 255)
        assert saved["sentences"] == 2
        assert saved["enabled"] is True
        assert win._shown is True
        assert [label.cget("text") for label in win._labels] == [
            "テスト",
            "测试",
        ]

        win._close_button.invoke()
        root.update()
        assert win._shown is False
        assert ds.load_settings(tmp_path)["enabled"] is False

        win.show()
        root.update()
        assert win._shown is True
        win.hide()
        root.update()
        assert win._shown is False
    finally:
        win.close()


def test_subtitle_settings_panel_wraps_hints_when_narrow(tmp_path):
    import pytest

    tkinter = pytest.importorskip("tkinter")
    from src.desktop_subtitle_ui import SubtitleSettingsPanel

    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.geometry("360x700+10000+10000")
    panel = SubtitleSettingsPanel(root, settings=ds.load_settings(tmp_path))
    panel.pack(fill="both", expand=True)
    root.update()
    found = []

    def walk(widget):
        try:
            text = str(widget.cget("text"))
        except Exception:
            text = ""
        if "开启后点击直达背后窗口" in text:
            found.append((widget, text))
        for child in widget.winfo_children():
            walk(child)

    walk(panel)
    capture = [
        (text, int(widget.cget("wraplength"))) for widget, text in found
    ]
    root.destroy()
    assert capture
    text, wraplength = capture[0]
    assert "\n" in text
    assert wraplength <= 360


def test_standalone_subtitle_settings_wheel_scrolls_without_changing_values(
    tmp_path, monkeypatch
):
    import pytest

    tkinter = pytest.importorskip("tkinter")
    ttk = pytest.importorskip("tkinter.ttk")
    from tools import desktop_subtitle as win_mod

    monkeypatch.setattr(win_mod.SubtitleWindow, "_setup_input", lambda self: None)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    win = win_mod.SubtitleWindow(root, tmp_path)
    try:
        win._open_settings()
        settings_win = win._settings_window
        settings_win.geometry("520x420+10000+10000")
        root.update()

        def find_all(widget, cls):
            found = []
            if widget.winfo_class() == cls:
                found.append(widget)
            for child in widget.winfo_children():
                found.extend(find_all(child, cls))
            return found

        canvas = find_all(settings_win, "Canvas")[0]
        labels = find_all(settings_win, "TLabel")
        panel = win._settings_panel
        spin = next(
            item
            for item in find_all(settings_win, "TSpinbox")
            if str(item.cget("textvariable"))
            == str(panel.var_sentences)
        )
        before_view = canvas.yview()
        labels[0].event_generate("<MouseWheel>", delta=-120)
        root.update()
        after_view = canvas.yview()
        assert after_view[0] > before_view[0]

        before_value = panel.var_sentences.get()
        view_before_spin = canvas.yview()
        spin.event_generate("<MouseWheel>", delta=-120)
        root.update()
        assert panel.var_sentences.get() == before_value
        assert canvas.yview()[0] > view_before_spin[0]
    finally:
        win.close()


def test_ensure_subtitle_period_fixed_regardless_of_settings():
    assert ds.ensure_subtitle_period("测试") == "测试。"
    assert ds.ensure_subtitle_period("测试。") == "测试。"
    assert ds.ensure_subtitle_period("好的！") == "好的！"
    assert ds.ensure_subtitle_period("你好? ") == "你好?"
    assert ds.ensure_subtitle_period("等等…") == "等等…"
    assert ds.ensure_subtitle_period("") == ""
