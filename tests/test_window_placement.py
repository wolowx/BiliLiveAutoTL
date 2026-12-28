# -*- coding: utf-8 -*-
import json
import os

import pytest

from src.window_placement import (
    Monitor,
    load_placements,
    parse_tk_geometry,
    placement_from_rect,
    resolve_placement,
    save_placement,
    start_console_tracker,
)

PRIMARY = Monitor(
    r"\\.\DISPLAY2", (0, 0, 1920, 1080), (0, 0, 1920, 1040), True
)
SECOND = Monitor(
    r"\\.\DISPLAY1", (1920, 0, 3840, 1080), (1920, 0, 3840, 1040), False
)


def saved(monitor=SECOND, rect=(2000, 100, 930, 930)):
    x, y, width, height = rect
    return {
        "monitor_device": monitor.device,
        "monitor_rect": list(monitor.rect),
        "monitor_work": list(monitor.work),
        "primary": monitor.primary,
        "x": x,
        "y": y,
        "width": width,
        "height": height,
    }


def test_resolve_keeps_same_monitor_rect():
    monitor, rect = resolve_placement(
        saved(), [PRIMARY, SECOND], (930, 930)
    )
    assert monitor is SECOND
    assert rect == (2000, 100, 930, 930)


def test_resolve_falls_back_when_monitor_missing():
    data = saved()
    data["monitor_device"] = r"\\.\DISPLAY9"
    monitor, rect = resolve_placement(data, [PRIMARY], (930, 930))
    assert monitor is PRIMARY
    assert rect[2] == 930 and rect[3] == 930
    assert rect[0] >= PRIMARY.work[0] and rect[1] >= PRIMARY.work[1]
    assert rect[0] + rect[2] <= PRIMARY.work[2]
    assert rect[1] + rect[3] <= PRIMARY.work[3]


def test_resolve_falls_back_when_resolution_changed():
    data = saved()
    data["monitor_rect"] = [1920, 0, 3000, 1080]
    monitor, _rect = resolve_placement(data, [PRIMARY, SECOND], (930, 930))
    assert monitor is PRIMARY


def test_resolve_falls_back_when_window_outside_work_area():
    data = saved(rect=(3500, 100, 930, 930))
    monitor, rect = resolve_placement(data, [PRIMARY, SECOND], (930, 930))
    assert monitor is PRIMARY
    assert rect[0] + rect[2] <= PRIMARY.work[2]


def test_resolve_clamps_oversized_window_to_primary():
    data = saved(rect=(2000, 0, 3000, 2000))
    monitor, rect = resolve_placement(data, [PRIMARY, SECOND], (3000, 2000))
    assert monitor is PRIMARY
    assert rect[2] <= 1920
    assert rect[3] <= 1040
    assert rect[0] + rect[2] <= PRIMARY.work[2]
    assert rect[1] + rect[3] <= PRIMARY.work[3]


def test_resolve_supports_negative_monitor_coordinates():
    left = Monitor(
        r"\\.\DISPLAY3",
        (-1920, 0, 0, 1080),
        (-1920, 0, 0, 1040),
        False,
    )
    data = saved(monitor=left, rect=(-1800, 100, 930, 930))
    monitor, rect = resolve_placement(data, [PRIMARY, left], (930, 930))
    assert monitor is left
    assert rect == (-1800, 100, 930, 930)


def test_placement_from_rect_uses_overlapping_monitor():
    data = placement_from_rect((2000, 100, 930, 930), [PRIMARY, SECOND])
    assert data["monitor_device"] == SECOND.device
    assert data["monitor_rect"] == list(SECOND.rect)


def test_save_placement_keeps_other_keys(tmp_path):
    path = tmp_path / "窗口位置.json"
    save_placement(path, "gui", {"x": 1})
    save_placement(path, "console", {"x": 2})
    data = load_placements(path)
    assert data["version"] == 1
    assert data["gui"] == {"x": 1}
    assert data["console"] == {"x": 2}


def test_load_placements_handles_missing_or_bad_json(tmp_path):
    path = tmp_path / "窗口位置.json"
    assert load_placements(path) == {}
    path.write_text("not json", encoding="utf-8")
    assert load_placements(path) == {}
    path.write_text(json.dumps([1, 2, 3]), encoding="utf-8")
    assert load_placements(path) == {}


def test_parse_tk_geometry_positive_and_negative():
    assert parse_tk_geometry("930x930+100+200") == (100, 200, 930, 930)
    assert parse_tk_geometry("930x930-100+200") == (-100, 200, 930, 930)
    assert parse_tk_geometry("1x1+0+0") == (0, 0, 1, 1)
    assert parse_tk_geometry("bad") is None


def test_console_tracker_disabled_without_env(tmp_path):
    assert start_console_tracker(tmp_path, enabled=False) is None


def test_load_window_rect_uses_saved_monitor(tmp_path, monkeypatch):
    import src.window_placement as module

    path = tmp_path / "窗口位置.json"
    save_placement(path, "gui", saved())
    monkeypatch.setattr(
        module, "enumerate_monitors", lambda: [PRIMARY, SECOND]
    )
    assert module.load_window_rect(path, "gui", (930, 930)) == (
        2000,
        100,
        930,
        930,
    )


def test_load_window_rect_returns_none_without_saved(tmp_path):
    from src.window_placement import load_window_rect

    assert load_window_rect(tmp_path / "窗口位置.json", "gui", (930, 930)) is None


def test_console_tracker_disabled_by_default(monkeypatch, tmp_path):
    monkeypatch.delenv("DANMAKUBOT_WINDOW", raising=False)
    assert start_console_tracker(tmp_path) is None


def test_console_tracker_returns_none_without_console(monkeypatch, tmp_path):
    import src.window_placement as module

    monkeypatch.setenv("DANMAKUBOT_WINDOW", "1")
    monkeypatch.setattr(module, "get_console_window", lambda: 0)
    assert module.start_console_tracker(tmp_path) is None


def test_resolve_without_saved_keeps_default():
    assert resolve_placement(None, [PRIMARY], (930, 930)) is None
    assert resolve_placement({}, [], (930, 930)) is None


def test_hidden_console_startup_info_requires_saved(tmp_path):
    from src.window_placement import hidden_console_startup_info, placement_path

    assert hidden_console_startup_info(tmp_path) is None
    save_placement(
        placement_path(tmp_path),
        "console",
        saved(monitor=PRIMARY, rect=(100, 100, 800, 600)),
    )
    info = hidden_console_startup_info(tmp_path)
    if os.name != "nt":
        assert info is None
    else:
        assert info is not None
        assert info.dwFlags & 0x00000001
        assert info.wShowWindow == 0


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_console_tracker_shows_window(monkeypatch, tmp_path):
    import src.window_placement as module

    monkeypatch.setenv("DANMAKUBOT_WINDOW", "1")
    monkeypatch.setattr(module, "get_console_window", lambda: 123)
    monkeypatch.setattr(
        module, "get_window_rect", lambda _hwnd: (100, 100, 800, 600)
    )
    monkeypatch.setattr(module, "is_window_minimized", lambda _hwnd: False)
    monkeypatch.setattr(module, "enumerate_monitors", lambda: [PRIMARY])
    monkeypatch.setattr(module, "_save_window", lambda *args, **kwargs: None)
    showed = []
    monkeypatch.setattr(
        module,
        "show_window",
        lambda hwnd, show=True: showed.append((hwnd, show)) or True,
    )

    thread = module.start_console_tracker(tmp_path, enabled=True)

    assert thread is not None
    assert showed == [(123, True)]


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_console_tracker_enables_dpi_first(monkeypatch, tmp_path):
    import src.window_placement as module

    calls = []
    monkeypatch.setattr(
        module, "enable_dpi_awareness", lambda: calls.append("dpi")
    )
    monkeypatch.setattr(
        module, "get_console_window", lambda: calls.append("hwnd") or 0
    )
    assert module.start_console_tracker(tmp_path, enabled=True) is None
    assert calls == ["dpi", "hwnd"]


def test_resolve_keeps_maximized_window_on_its_monitor():
    """最大化窗口的 GetWindowRect 会比工作区大一圈，不能因此回退主屏。"""
    data = saved(rect=(1910, -10, 1940, 1060))
    data["maximized"] = True
    monitor, rect = resolve_placement(data, [PRIMARY, SECOND], (900, 600))
    assert monitor is SECOND
    assert rect == (1920, 0, 1920, 1040)


def test_placement_from_rect_records_maximized_flag():
    data = placement_from_rect(
        (1920, 0, 1920, 1040), [PRIMARY, SECOND], maximized=True
    )
    assert data["maximized"] is True
    normal = placement_from_rect((1920, 0, 1920, 1040), [PRIMARY, SECOND])
    assert normal["maximized"] is False


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_console_tracker_maximizes_after_restore(monkeypatch, tmp_path):
    import src.window_placement as module
    from src.window_placement import placement_path

    data = saved(monitor=PRIMARY, rect=(100, 100, 800, 600))
    data["maximized"] = True
    save_placement(placement_path(tmp_path), "console", data)

    monkeypatch.setenv("DANMAKUBOT_WINDOW", "1")
    monkeypatch.setattr(module, "get_console_window", lambda: 123)
    monkeypatch.setattr(
        module, "get_window_rect", lambda _hwnd: (100, 100, 800, 600)
    )
    monkeypatch.setattr(module, "is_window_minimized", lambda _hwnd: False)
    monkeypatch.setattr(module, "is_window_maximized", lambda _hwnd: True)
    monkeypatch.setattr(
        module, "get_window_normal_rect", lambda _hwnd: (100, 100, 800, 600)
    )
    monkeypatch.setattr(module, "enumerate_monitors", lambda: [PRIMARY])
    monkeypatch.setattr(module, "_save_window", lambda *args, **kwargs: None)

    calls = []
    monkeypatch.setattr(
        module,
        "set_window_rect",
        lambda hwnd, rect: calls.append(("move", hwnd, rect)) or True,
    )
    monkeypatch.setattr(
        module,
        "maximize_window",
        lambda hwnd: calls.append(("maximize", hwnd)) or True,
    )
    monkeypatch.setattr(
        module,
        "show_window",
        lambda hwnd, show=True: calls.append(("show", hwnd, show)) or True,
    )

    module.start_console_tracker(tmp_path, enabled=True)

    assert calls[:2] == [
        ("move", 123, (100, 100, 800, 600)),
        ("maximize", 123),
    ]
    assert calls[-1] == ("show", 123, True)


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_console_tracker_saves_normal_rect_when_maximized(monkeypatch, tmp_path):
    import src.window_placement as module

    monkeypatch.setenv("DANMAKUBOT_WINDOW", "1")
    monkeypatch.setattr(module, "get_console_window", lambda: 123)
    monkeypatch.setattr(
        module, "get_window_rect", lambda _hwnd: (2550, -14, 1940, 1040)
    )
    monkeypatch.setattr(module, "is_window_minimized", lambda _hwnd: False)
    monkeypatch.setattr(module, "is_window_maximized", lambda _hwnd: True)
    monkeypatch.setattr(
        module, "get_window_normal_rect", lambda _hwnd: (2544, 56, 1940, 1040)
    )
    monkeypatch.setattr(module, "enumerate_monitors", lambda: [PRIMARY])
    monkeypatch.setattr(module, "show_window", lambda *a, **k: True)

    saved_calls = []
    monkeypatch.setattr(
        module,
        "_save_window",
        lambda path, key, rect, monitors=None, **kwargs: saved_calls.append(
            (rect, kwargs)
        ),
    )

    module.start_console_tracker(tmp_path, enabled=True)

    assert saved_calls
    assert saved_calls[0][0] == (2544, 56, 1940, 1040)
    assert saved_calls[0][1].get("maximized") is True


def test_hidden_console_startup_info_custom_key(tmp_path):
    from src.window_placement import (
        SYSTEM_AUDIO_CONSOLE_KEY,
        hidden_console_startup_info,
        placement_path,
    )

    save_placement(
        placement_path(tmp_path),
        SYSTEM_AUDIO_CONSOLE_KEY,
        saved(monitor=PRIMARY, rect=(100, 100, 800, 600)),
    )
    assert hidden_console_startup_info(tmp_path) is None
    info = hidden_console_startup_info(
        tmp_path, key=SYSTEM_AUDIO_CONSOLE_KEY
    )
    if os.name != "nt":
        assert info is None
    else:
        assert info is not None
        assert info.dwFlags & 0x00000001
        assert info.wShowWindow == 0


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_console_tracker_custom_key_restores_and_saves(monkeypatch, tmp_path):
    import src.window_placement as module

    data = saved(monitor=SECOND, rect=(2000, 100, 930, 930))
    data["maximized"] = False
    save_placement(
        module.placement_path(tmp_path),
        module.SYSTEM_AUDIO_CONSOLE_KEY,
        data,
    )
    monkeypatch.setattr(module, "get_console_window", lambda: 321)
    monkeypatch.setattr(
        module, "get_window_rect", lambda _hwnd: (100, 100, 800, 600)
    )
    monkeypatch.setattr(module, "is_window_minimized", lambda _hwnd: False)
    monkeypatch.setattr(module, "is_window_maximized", lambda _hwnd: False)
    monkeypatch.setattr(
        module, "enumerate_monitors", lambda: [PRIMARY, SECOND]
    )
    calls = []
    monkeypatch.setattr(
        module,
        "set_window_rect",
        lambda hwnd, rect: calls.append(("move", hwnd, rect)) or True,
    )
    monkeypatch.setattr(
        module,
        "show_window",
        lambda hwnd, show=True: calls.append(("show", hwnd, show)) or True,
    )
    save_calls = []
    monkeypatch.setattr(
        module,
        "_save_window",
        lambda path, key, rect, monitors=None, **kwargs: save_calls.append(
            (key, rect, kwargs)
        ),
    )
    module.start_console_tracker(
        tmp_path,
        enabled=True,
        key=module.SYSTEM_AUDIO_CONSOLE_KEY,
    )
    assert ("move", 321, (2000, 100, 930, 930)) in calls
    assert calls[-1] == ("show", 321, True)
    assert save_calls and save_calls[0][0] == "console_test"
