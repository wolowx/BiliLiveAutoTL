# -*- coding: utf-8 -*-
import json
import shutil
import sys
import time
from pathlib import Path

import pytest

tkinter = pytest.importorskip("tkinter")

from src.model_schemes import load_scheme_store
from src.secret_store import read_scheme_key
from tools import settings_gui as gui_mod
from tools.settings_gui import SettingsApp
from src import ui_theme

ROOT = Path(__file__).resolve().parents[1]


def prepare(tmp_path, *, room="24481463"):
    shutil.copy(ROOT / "config.example.json", tmp_path / "config.example.json")
    shutil.copy(
        ROOT / "用户设置.example.ini", tmp_path / "用户设置.example.ini"
    )
    shutil.copy(ROOT / "提示词.example.txt", tmp_path / "提示词.example.txt")
    if room is not None:
        text = (ROOT / "用户设置.example.ini").read_text(encoding="utf-8")
        text = text.replace("直播间号 = 21399689", f"直播间号 = {room}")
        (tmp_path / "用户设置.ini").write_text(text, encoding="utf-8")


def _seed_local_ollama(tmp_path, context_turns=13, temperature=0.3):
    from src.model_schemes import add_local_scheme, ensure_scheme_store

    shutil.copy(ROOT / "models.json", tmp_path / "models.json")
    ensure_scheme_store(tmp_path)
    scheme, _created = add_local_scheme(tmp_path, "qwen3:8b")
    store = load_scheme_store(tmp_path)
    schemes = []
    for item in store["schemes"]:
        if item["id"] == scheme["id"]:
            item = dict(item)
            item["context_turns"] = context_turns
            item["temperature"] = temperature
        schemes.append(item)
    from src.model_schemes import save_scheme_store

    save_scheme_store(
        tmp_path,
        {"version": 2, "active": store["active"], "schemes": schemes},
    )
    return scheme["name"]


def _widget_texts(widget):
    texts = []
    try:
        text = widget.cget("text")
    except (tkinter.TclError, AttributeError):
        text = ""
    if text:
        texts.append(str(text))
    for child in widget.winfo_children():
        texts.extend(_widget_texts(child))
    return texts


def _scroll_tab(app, title):
    outer = None
    for tab_id in app.notebook.tabs():
        if app.notebook.tab(tab_id, "text") == title:
            outer = app.nametowidget(tab_id)
            break
    assert outer is not None
    for canvas, tab in app._scroll_targets:
        if canvas.master is outer:
            return canvas, tab
    raise AssertionError(f"页签没有滚动条：{title}")


def test_settings_app_loads_example_files(tmp_path):
    prepare(tmp_path, room=None)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert app.var_room.get() == "21399689"
        assert app.var_dry.get() is True
        assert app.var_preload_asr.get() is False
        assert app.var_stay_after_live.get() is True
        assert app.var_shutdown_after_live.get() is False
        assert app.var_wait_minutes.get() == "1440"
        assert app.var_poll_seconds.get() == "20"
        assert app.var_energy.get() == "10"
        assert app.var_gain_db.get() == "6"
        assert app.var_vad_mode.get() == gui_mod._MODE_ADAPTIVE
        assert app.var_margin_db.get() == "6"
        assert app.var_floor_dbfs.get() == "-55"
        assert app.var_max_speech.get() == "8"
        assert app.var_silence.get() == "0.8"
        assert app.var_probe_seconds.get() == "300"
        assert app.var_context.get() == "10"
        assert app.var_temperature.get() == "0.3"
        assert app.var_api_base.get() == "https://api.deepseek.com"
        assert app.var_scheme.get() == "DeepSeek"
        assert app.var_scheme_name.get() == "DeepSeek"
        assert app._scheme_type_value() == "openai"
        assert len(app.schemes) == 3
        example = (tmp_path / "提示词.example.txt").read_text(
            encoding="utf-8"
        )
        assert app.prompt_text.get("1.0", "end-1c").strip() == (
            example.strip()
        )
        assert app.var_api_key.get() == ""
        assert "未配置" in app.account_text.get()
    finally:
        root.destroy()


def test_components_tab_has_buttons(tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        titles = [
            app.notebook.tab(tab, "text") for tab in app.notebook.tabs()
        ]
        assert "组件" in titles
        texts = _widget_texts(app)
        for label in (
            "刷新状态",
            "检查 ffmpeg 更新",
            "安装 ASR 运行时（CUDA）",
            "安装 ASR 运行时（CPU）",
            "下载 ASR 模型",
            "安装 Python 3.12",
            "安装 Ollama 本体",
            "删除Ollama",
            "刷新推荐模型",
            "下载所选本地模型",
            "删除下载的模型",
            "下载并配置千问模型",
            "删除千问模型",
        ):
            assert label in texts
        assert any(
            "大小约52G，需32G内存+8G显存及以上" in text
            for text in texts
        )
        for title in (
            "ffmpeg（必须）",
            "语音识别 ASR（必须）",
            "Python 3.12（必须）",
        ):
            assert title in texts
        assert not any("；" in text for text in texts)
        assert any("CUDA 版需要 NVIDIA 显卡" in text for text in texts)
    finally:
        root.destroy()


def test_danmaku_repeat_guard_controls_and_save_hot_reload(
    monkeypatch, tmp_path
):
    prepare(tmp_path)
    shutil.copy(
        ROOT / "config.example.json", tmp_path / "config.json"
    )
    monkeypatch.setattr(
        gui_mod.messagebox, "askyesno", lambda *a, **k: True
    )
    monkeypatch.setattr(
        gui_mod.messagebox, "showinfo", lambda *a, **k: None
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        texts = _widget_texts(app)
        assert "重复译文拦截" in texts
        assert "启用" in texts

        app.var_dry.set(False)
        app.var_repeat_max.set("3")
        app.var_repeat_reset.set("4")
        app.save(quiet=True)
        assert app._collect() == app.original
    finally:
        root.destroy()

    data = json.loads(
        (tmp_path / "data" / "热更新.json").read_text(encoding="utf-8")
    )
    values = data["values"]
    assert values["dry_run"] is False
    assert values["danmaku"]["repeat_guard_max_consecutive"] == 3
    assert values["danmaku"]["repeat_guard_reset_after"] == 4
    assert values["translation"]["context_turns"] >= 0

    config = json.loads(
        (tmp_path / "config.json").read_text(encoding="utf-8")
    )
    assert config["danmaku"]["repeat_guard_max_consecutive"] == 3
    assert config["danmaku"]["repeat_guard_reset_after"] == 4


def test_change_hint_distinguishes_hot_and_restart(
    monkeypatch, tmp_path
):
    prepare(tmp_path)
    monkeypatch.setattr(
        gui_mod.messagebox, "askyesno", lambda *a, **k: True
    )
    monkeypatch.setattr(
        gui_mod.messagebox, "showinfo", lambda *a, **k: None
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        monkeypatch.setattr(app, "_bot_running", lambda: True)

        app.var_interval_min.set("1.5")
        app._update_change_hint()
        assert "点应用后生效" in app.status.cget("text")

        app.var_room.set("21399689")
        app._update_change_hint()
        assert "需关闭机器人重启生效" in app.status.cget("text")

        app.var_room.set("24481463")
        app._update_change_hint()
        assert "点应用后生效" in app.status.cget("text")

        monkeypatch.setattr(app, "_bot_running", lambda: False)
        app._update_change_hint()
        assert app.status.cget("text") == ""
    finally:
        root.destroy()


def test_components_status_has_scrollbar(tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert app.comp_status.cget("yscrollcommand")
    finally:
        root.destroy()


def test_refresh_components_ignores_stale_asr_paths(tmp_path):
    prepare(tmp_path)
    cfg = json.loads(
        (tmp_path / "config.example.json").read_text(encoding="utf-8")
    )
    stale = tmp_path / "stale-LiveTranslate"
    cfg["asr"]["python_path"] = str(stale / "python.exe")
    cfg["asr"]["model_path"] = str(stale / "model")
    (tmp_path / "config.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8"
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app._refresh_components()
        text = app.comp_status.get("1.0", "end-1c")
        assert "stale-LiveTranslate" not in text
        assert "asr-venv" in text
        assert "iic--SenseVoiceSmall" in text
    finally:
        root.destroy()


def test_refresh_components_detects_bundled_python(tmp_path):
    prepare(tmp_path)
    bundled = tmp_path / "python" / "python.exe"
    bundled.parent.mkdir(parents=True)
    bundled.write_bytes(b"")
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app._refresh_components()
        text = app.comp_status.get("1.0", "end-1c")
        assert "Python 3.12：已安装" in text
        assert str(bundled) in text
    finally:
        root.destroy()


def test_ffmpeg_check_update_prompts_and_runs_install(monkeypatch, tmp_path):
    prepare(tmp_path)
    shutil.copy(ROOT / "config.example.json", tmp_path / "config.json")
    manifest = {
        "version": 1,
        "ffmpeg": {
            "latest": "9.1.0",
            "released": "2026-12-20",
            "url": "https://example.com/ffmpeg.exe",
            "mirror": "https://mirror.example/ffmpeg.exe",
            "sha256": "a" * 64,
            "size": 2 * 1024 * 1024,
            "archive": "zip",
        },
    }
    (tmp_path / "components.json").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )
    monkeypatch.setattr(gui_mod, "resolve_ffmpeg", lambda cfg: "ffmpeg.exe")
    monkeypatch.setattr(
        gui_mod, "ffmpeg_version", lambda path: "ffmpeg version 9.0.2"
    )
    asked = []
    monkeypatch.setattr(
        gui_mod.messagebox,
        "askyesno",
        lambda title, message, **kwargs: asked.append(
            (title, message, kwargs)
        )
        or True,
    )
    monkeypatch.setattr(
        gui_mod.messagebox, "showinfo", lambda *args, **kwargs: None
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        started = []
        monkeypatch.setattr(
            app,
            "_run_component_cli",
            lambda script, *args, **kwargs: started.append(
                (script, args, kwargs)
            ),
        )
        app._check_ffmpeg()
        assert asked
        assert "9.1.0" in asked[0][1]
        assert "是否自动下载并安装" in asked[0][1]
        assert started
        script, args, kwargs = started[0]
        assert script == "components.py"
        assert list(args) == [
            "install",
            "--url",
            "https://example.com/ffmpeg.exe",
            "--version",
            "9.1.0",
            "--mirror",
            "https://mirror.example/ffmpeg.exe",
            "--sha256",
            "a" * 64,
            "--size",
            str(2 * 1024 * 1024),
            "--archive",
            "zip",
        ]
        assert callable(kwargs["on_done"])
    finally:
        root.destroy()


def test_ffmpeg_check_update_cancel_and_missing_url(monkeypatch, tmp_path):
    prepare(tmp_path)
    shutil.copy(ROOT / "config.example.json", tmp_path / "config.json")
    manifest = {
        "version": 1,
        "ffmpeg": {
            "latest": "9.1.0",
            "url": "https://example.com/ffmpeg.exe",
        },
    }
    (tmp_path / "components.json").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )
    monkeypatch.setattr(gui_mod, "resolve_ffmpeg", lambda cfg: "ffmpeg.exe")
    monkeypatch.setattr(
        gui_mod, "ffmpeg_version", lambda path: "ffmpeg version 9.0.2"
    )
    original_merged = gui_mod.load_manifest_merged
    monkeypatch.setattr(
        gui_mod,
        "load_manifest_merged",
        lambda path, fallback=None: original_merged(
            path, tmp_path / "missing-example.json"
        ),
    )
    infos = []
    monkeypatch.setattr(
        gui_mod.messagebox,
        "showinfo",
        lambda title, message, **kwargs: infos.append(message),
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        started = []
        monkeypatch.setattr(
            app,
            "_run_component_cli",
            lambda *args, **kwargs: started.append((args, kwargs)),
        )
        monkeypatch.setattr(
            gui_mod.messagebox, "askyesno", lambda *args, **kwargs: False
        )
        app._check_ffmpeg()
        assert started == []

        manifest["ffmpeg"]["url"] = ""
        (tmp_path / "components.json").write_text(
            json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
        )
        app._check_ffmpeg()
        assert started == []
        assert any("没有下载地址" in message for message in infos)

        manifest["ffmpeg"].update(latest="9.0.2", url="https://example.com/ffmpeg.exe")
        (tmp_path / "components.json").write_text(
            json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
        )
        app._check_ffmpeg()
        assert started == []
        assert any("已是最新" in message for message in infos)
    finally:
        root.destroy()


def test_install_asr_skips_existing_external_environment(
    monkeypatch, tmp_path
):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        monkeypatch.setattr(
            gui_mod,
            "asr_install_state",
            lambda *_args, **_kwargs: {
                "managed": False,
                "external": True,
                "needs_install": False,
                "python": r"E:\LiveTranslate\.venv\Scripts\python.exe",
                "flavor": "",
            },
        )
        monkeypatch.setattr(
            gui_mod.messagebox, "askyesno", lambda *a, **k: False
        )
        calls = []
        app._run_component_cli = lambda *a: calls.append(a)
        app._install_asr("cuda")
        assert calls == []
    finally:
        root.destroy()


def test_install_ollama_skips_existing(monkeypatch, tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        monkeypatch.setattr(
            gui_mod, "find_ollama", lambda *_args: r"E:\Ollama\ollama.exe"
        )
        monkeypatch.setattr(
            gui_mod.messagebox, "askyesno", lambda *a, **k: False
        )
        calls = []
        app._run_component_cli = lambda *a: calls.append(a)
        app._install_ollama()
        assert calls == []
    finally:
        root.destroy()


def test_download_asr_model_skips_when_installed(monkeypatch, tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        monkeypatch.setattr(
            gui_mod,
            "asr_model_status",
            lambda _path: {
                "installed": True,
                "path": "model",
                "snapshot": "snapshot",
                "size_bytes": 100,
            },
        )
        monkeypatch.setattr(
            gui_mod.messagebox, "askyesno", lambda *a, **k: False
        )
        calls = []
        app._run_component_cli = lambda *a: calls.append(a)
        app._download_asr_model()
        assert calls == []
    finally:
        root.destroy()


def test_download_asr_model_starts_component_without_runtime(
    monkeypatch, tmp_path
):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        monkeypatch.setattr(
            gui_mod.messagebox, "askyesno", lambda *a, **k: True
        )
        calls = []
        monkeypatch.setattr(
            app,
            "_run_component_cli",
            lambda *args, **kwargs: calls.append((args, kwargs)),
        )
        app._download_asr_model()
        assert calls
        assert calls[0][0][:2] == ("asr_setup.py", "download-model")
        assert callable(calls[0][1]["on_done"])
    finally:
        root.destroy()


def test_install_python_skips_when_system_python_exists(
    monkeypatch, tmp_path
):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        monkeypatch.setattr(
            gui_mod,
            "python_status",
            lambda _root: {"installed": False, "path": "", "version": ""},
        )
        monkeypatch.setattr(
            gui_mod, "find_python312", lambda _root: ["py", "-3.12"]
        )
        messages = []
        monkeypatch.setattr(
            gui_mod.messagebox,
            "showinfo",
            lambda title, message, **kwargs: messages.append(title),
        )
        calls = []
        app._run_component_cli = lambda *a: calls.append(a)
        app._install_python()
        assert calls == []
        assert messages == ["不需要安装"]
    finally:
        root.destroy()


def test_download_ollama_model_skips_when_installed(monkeypatch, tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.comp_model.set("qwen3:8b")
        monkeypatch.setattr(
            gui_mod, "find_ollama", lambda *_args: "ollama.exe"
        )
        monkeypatch.setattr(gui_mod, "ollama_running", lambda: True)
        monkeypatch.setattr(
            gui_mod, "installed_models", lambda _exe: ["qwen3:8b"]
        )
        monkeypatch.setattr(
            gui_mod.messagebox, "askyesno", lambda *a, **k: False
        )
        calls = []
        app._run_component_cli = lambda *a: calls.append(a)
        app._download_selected_model()
        assert calls == []
    finally:
        root.destroy()


def test_download_ollama_model_registers_local_scheme(monkeypatch, tmp_path):
    prepare(tmp_path)
    shutil.copy(ROOT / "models.json", tmp_path / "models.json")
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.comp_model.set("qwen3:8b")
        monkeypatch.setattr(
            gui_mod, "find_ollama", lambda *_args: "ollama.exe"
        )
        monkeypatch.setattr(gui_mod, "ollama_running", lambda: False)
        monkeypatch.setattr(
            gui_mod.messagebox, "askyesno", lambda *a, **k: True
        )
        infos = []
        monkeypatch.setattr(
            gui_mod.messagebox,
            "showinfo",
            lambda title, message, **kwargs: infos.append((title, message)),
        )
        monkeypatch.setattr(
            gui_mod.messagebox, "showwarning", lambda *a, **k: None
        )
        calls = []

        def fake_cli(script, *args, **kwargs):
            calls.append((script, args, kwargs))
            return None

        app._run_component_cli = fake_cli
        app._download_selected_model()

        assert len(calls) == 1
        script, args, kwargs = calls[0]
        assert script == "ollama_setup.py"
        assert args == ("pull", "--model", "qwen3:8b")
        assert "自动在“翻译”页新增" in kwargs["message"]
        kwargs["on_done"](0)

        scheme = next(
            item for item in app.schemes if item.get("model") == "qwen3:8b"
        )
        assert scheme["name"] == "本地 Qwen3 8B"
        assert scheme["type"] == "ollama"
        assert "本地 Qwen3 8B" in app.scheme_combo.cget("values")
        assert "已自动添加翻译方案" in app.status.cget("text")
        assert any(
            title == "下载完成" and "已下载成功" in message
            for title, message in infos
        )

        app._load_scheme_into_ui(scheme["id"])
        assert app.var_api_base.get() == gui_mod.LOCAL_API_BASE
        assert "下载本地模型后会自动新增方案" in app.profile_hint.cget(
            "text"
        )
        assert any(
            "下载完成后会自动在“翻译”页新增对应方案" in text
            for text in _widget_texts(app)
        )
        from src.model_schemes import load_scheme_store

        disk = load_scheme_store(tmp_path)
        assert any(
            item["model"] == "qwen3:8b" for item in disk["schemes"]
        )
    finally:
        root.destroy()


def test_settings_app_switch_scheme_switches_all_fields(tmp_path):
    prepare(tmp_path)
    local_name = _seed_local_ollama(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert app.var_scheme.get() == "DeepSeek"
        assert "disabled" not in app.temperature_spin.state()
        assert "disabled" not in app.show_key_check.state()

        app.var_scheme.set(local_name)
        app._on_scheme_selected()
        assert app.var_scheme_name.get() == local_name
        assert app._scheme_type_value() == "ollama"
        assert app.var_api_base.get() == "http://127.0.0.1:11434/v1"
        assert app.var_model.get() == "qwen3:8b"
        assert app.var_context.get() == "13"
        assert "disabled" not in app.temperature_spin.state()
        assert "disabled" in app.show_key_check.state()
        assert "disabled" in app.clear_key_button.state()
        assert "disabled" in app.proxy_entry.state()

        app.var_context.set("6")
        app.var_temperature.set("0.2")
        app.var_scheme.set("DeepSeek")
        app._on_scheme_selected()
        assert app.var_context.get() == "10"
        assert app.var_temperature.get() == "0.3"
        app.var_scheme.set(local_name)
        app._on_scheme_selected()
        assert app.var_context.get() == "6"
        assert app.var_temperature.get() == "0.2"

        app.var_scheme.set("自定义（OpenAI 兼容）")
        app._on_scheme_selected()
        assert app._scheme_type_value() == "openai"
        assert app.var_model.get() == "gpt-4o-mini"
        assert app.var_api_base.get() == "https://api.openai.com/v1"
        assert "disabled" not in app.temperature_spin.state()
        assert "disabled" not in app.proxy_entry.state()
        assert "disabled" not in app.show_key_check.state()
    finally:
        root.destroy()


def test_settings_app_exposes_model_behavior_options(tmp_path):
    prepare(tmp_path)
    local_name = _seed_local_ollama(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert app.var_thinking.get() == gui_mod._THINKING_LABELS["deepseek"]
        assert app.var_streaming.get() is True
        assert app.var_json_response.get() is False
        assert app.var_no_system_role.get() is False

        app.var_scheme.set("自定义（OpenAI 兼容）")
        app._on_scheme_selected()
        assert app.var_thinking.get() == gui_mod._THINKING_LABELS["auto"]

        app.var_scheme.set(local_name)
        app._on_scheme_selected()
        assert app.var_thinking.get() == gui_mod._THINKING_LABELS["off"]
        assert "disabled" in app.thinking_combo.state()
        assert "disabled" not in app.temperature_spin.state()
    finally:
        root.destroy()


def test_settings_app_saves_model_behavior_fields(tmp_path, monkeypatch):
    prepare(tmp_path)
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.askyesno",
        lambda *args, **kwargs: True,
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.var_scheme.set("自定义（OpenAI 兼容）")
        app._on_scheme_selected()
        app.var_thinking.set(gui_mod._THINKING_LABELS["qwen"])
        app.var_streaming.set(False)
        app.var_json_response.set(True)
        app.var_no_system_role.set(True)
        app.save(quiet=True)
    finally:
        root.destroy()

    store = load_scheme_store(tmp_path)
    custom = next(
        item for item in store["schemes"] if item["id"] == "custom"
    )
    assert custom["thinking_style"] == "qwen"
    assert custom["streaming"] is False
    assert custom["json_response"] is True
    assert custom["no_system_role"] is True


def test_settings_app_translation_tab_rows_do_not_overlap(tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        root.update_idletasks()
        _canvas, translation_tab = _scroll_tab(app, "翻译")
        prompt_frame = app.prompt_text.master
        prompt_row = int(prompt_frame.grid_info()["row"])
        for child in translation_tab.winfo_children():
            if child is prompt_frame or not child.grid_info():
                continue
            assert int(child.grid_info()["row"]) != prompt_row
    finally:
        root.destroy()


def test_scroll_wheel_over_value_widgets_does_not_change_them(tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.var_scheme.set("自定义（OpenAI 兼容）")
        app._on_scheme_selected()
        type_before = app.var_scheme_type.get()
        thinking_before = app.var_thinking.get()
        context_before = app.var_context.get()
        temperature_before = app.var_temperature.get()
        app.scheme_type_combo.event_generate("<MouseWheel>", delta=-120)
        app.thinking_combo.event_generate("<MouseWheel>", delta=-120)
        app.context_spin.event_generate("<MouseWheel>", delta=-120)
        app.temperature_spin.event_generate("<MouseWheel>", delta=-120)
        root.update()
        assert app.var_scheme_type.get() == type_before
        assert app.var_thinking.get() == thinking_before
        assert app.var_context.get() == context_before
        assert app.var_temperature.get() == temperature_before
    finally:
        root.destroy()


def test_settings_app_switch_back_without_edits_is_not_dirty(tmp_path):
    prepare(tmp_path)
    local_name = _seed_local_ollama(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        original = app._collect()
        app.var_scheme.set(local_name)
        app._on_scheme_selected()
        app.var_scheme.set("DeepSeek")
        app._on_scheme_selected()
        assert app._collect() == original
    finally:
        root.destroy()


def test_settings_app_local_scheme_can_set_temperature_without_key(
    tmp_path, monkeypatch
):
    prepare(tmp_path)
    local_name = _seed_local_ollama(tmp_path)
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.askyesno",
        lambda *args, **kwargs: True,
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.var_scheme.set(local_name)
        app._on_scheme_selected()
        app.var_context.set("5")
        app.var_temperature.set("0.15")
        app.var_api_key.set("")
        app.save(quiet=True)
    finally:
        root.destroy()
    store = load_scheme_store(tmp_path)
    local = next(
        item
        for item in store["schemes"]
        if item["type"] == "ollama" and item["model"] == "qwen3:8b"
    )
    assert local["context_turns"] == 5
    assert local["temperature"] == pytest.approx(0.15)
    ini_text = (tmp_path / "用户设置.ini").read_text(encoding="utf-8")
    assert f"翻译方案 = {local_name}" in ini_text


def test_settings_app_custom_scheme_saves_key_encrypted(
    tmp_path, monkeypatch
):
    prepare(tmp_path)
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.askyesno",
        lambda *args, **kwargs: True,
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.var_scheme.set("自定义（OpenAI 兼容）")
        app._on_scheme_selected()
        app.var_model.set("my-model")
        app.var_api_base.set("https://example.com/v1")
        app.var_proxy.set("http://127.0.0.1:1080")
        app.var_temperature.set("0.2")
        app.var_api_key.set("custom-test-key")
        app.save(quiet=True)
    finally:
        root.destroy()

    store = load_scheme_store(tmp_path)
    custom = next(
        item for item in store["schemes"] if item["id"] == "custom"
    )
    assert store["active"] == "custom"
    assert custom["model"] == "my-model"
    assert custom["api_base"] == "https://example.com/v1"
    assert custom["proxy"] == "http://127.0.0.1:1080"
    assert custom["temperature"] == pytest.approx(0.2)
    assert read_scheme_key(tmp_path, "custom") == "custom-test-key"
    config = json.loads(
        (tmp_path / "config.json").read_text(encoding="utf-8")
    )
    assert config["translation"].get("api_key") == ""
    ini_text = (tmp_path / "用户设置.ini").read_text(encoding="utf-8")
    assert "翻译方案 = 自定义（OpenAI 兼容）" in ini_text


def test_settings_app_save_as_new_scheme(tmp_path, monkeypatch):
    prepare(tmp_path)
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.askyesno",
        lambda *args, **kwargs: True,
    )
    monkeypatch.setattr(
        "tools.settings_gui.simpledialog.askstring",
        lambda *args, **kwargs: "我的新方案",
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.var_scheme.set("自定义（OpenAI 兼容）")
        app._on_scheme_selected()
        app.var_model.set("new-model")
        app.var_api_base.set("https://new.example/v1")
        app.var_api_key.set("new-key")
        before = len(app.schemes)
        app.save_as_scheme()
        assert len(app.schemes) == before + 1
        assert app.var_scheme_name.get() == "我的新方案"
        assert app._scheme_type_value() == "openai"
        assert app.var_model.get() == "new-model"
        app.save(quiet=True)
    finally:
        root.destroy()

    store = load_scheme_store(tmp_path)
    created = next(
        item for item in store["schemes"] if item["name"] == "我的新方案"
    )
    assert store["active"] == created["id"]
    assert created["model"] == "new-model"
    assert read_scheme_key(tmp_path, created["id"]) == "new-key"


def test_settings_app_delete_scheme(tmp_path, monkeypatch):
    prepare(tmp_path)
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.askyesno",
        lambda *args, **kwargs: True,
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.var_scheme.set("自定义（OpenAI 兼容）")
        app._on_scheme_selected()
        before = len(app.schemes)
        app.delete_scheme()
        assert len(app.schemes) == before - 1
        assert app.var_scheme_name.get() != "自定义（OpenAI 兼容）"
        app.save(quiet=True)
    finally:
        root.destroy()

    store = load_scheme_store(tmp_path)
    assert all(item["id"] != "custom" for item in store["schemes"])


def test_glossary_hint_mentions_romaji(tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        texts = _widget_texts(app)
        hints = [text for text in texts if "日文可写罗马音" in text]
        assert hints
        assert not any("换房间号后保存" in text for text in texts)
        assert not any("# 开头的行是注释" in text for text in texts)
    finally:
        root.destroy()


def test_settings_app_room_combo_lists_history_and_glossaries(tmp_path):
    prepare(tmp_path)
    (tmp_path / "24481463术语表.txt").write_text("a", encoding="utf-8")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "直播间历史.json").write_text(
        "[22748536]", encoding="utf-8"
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        values = list(app.room_combo.cget("values"))
        assert "24481463" in values
        assert "22748536" in values
    finally:
        root.destroy()


def _prepare_delete_room_case(tmp_path):
    prepare(tmp_path)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "直播间历史.json").write_text(
        "[24481463, 22748536]", encoding="utf-8"
    )
    (data_dir / "音频配置.json").write_text(
        json.dumps(
            {
                "24481463": {"gain_db": 6},
                "22748536": {"gain_db": 11},
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "24481463术语表.txt").write_text(
        "A => 甲", encoding="utf-8"
    )
    (tmp_path / "22748536术语表.txt").write_text(
        "B => 乙", encoding="utf-8"
    )
    (tmp_path / "24481463不翻译台词.txt").write_text(
        "1回じゃ終わらないよ", encoding="utf-8"
    )
    (tmp_path / "22748536不翻译台词.txt").write_text(
        "スキル", encoding="utf-8"
    )
    repeat_dir = data_dir / "自动跳过记录"
    repeat_dir.mkdir()
    for room in (24481463, 22748536):
        (repeat_dir / f"{room}.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "room_id": room,
                    "entries": [],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    return data_dir


def test_delete_history_room_removes_related_config(
    tmp_path, monkeypatch
):
    data_dir = _prepare_delete_room_case(tmp_path)
    asked = []
    monkeypatch.setattr(
        gui_mod.messagebox,
        "askyesno",
        lambda title, msg, **kwargs: asked.append(msg) or True,
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert app.delete_room_button.cget("text") == "删除"
        assert app.delete_room_button.pack_info()["side"] == "right"
        app.delete_history_room()
        assert any("确定删除历史直播间 24481463" in msg for msg in asked)
        assert "24481463术语表.txt" in asked[0]
        assert "自动跳过记录" in asked[0]
        assert app.var_room.get() == "22748536"
        assert app.glossary_room_id == 22748536
        assert app.glossary_text.get("1.0", "end-1c") == "B => 乙"
        assert app.skip_text.get("1.0", "end-1c") == "スキル"
        assert app.skip_room_id == 22748536
        assert "24481463" not in list(app.room_combo.cget("values"))
        assert app.room_history == [22748536]
    finally:
        root.destroy()

    history = json.loads(
        (data_dir / "直播间历史.json").read_text(encoding="utf-8")
    )
    assert history == [22748536]
    profiles = json.loads(
        (data_dir / "音频配置.json").read_text(encoding="utf-8")
    )
    assert set(profiles) == {"22748536"}
    assert not (tmp_path / "24481463术语表.txt").exists()
    assert (tmp_path / "22748536术语表.txt").exists()
    assert not (tmp_path / "24481463不翻译台词.txt").exists()
    assert (tmp_path / "22748536不翻译台词.txt").exists()
    assert not (data_dir / "自动跳过记录" / "24481463.json").exists()
    assert (data_dir / "自动跳过记录" / "22748536.json").exists()


def test_component_install_done_shows_success_prompts(tmp_path, monkeypatch):
    prepare(tmp_path)
    infos = []
    warnings = []
    monkeypatch.setattr(
        gui_mod.messagebox,
        "showinfo",
        lambda title, message, **kwargs: infos.append((title, message)),
    )
    monkeypatch.setattr(
        gui_mod.messagebox,
        "showwarning",
        lambda title, message, **kwargs: warnings.append((title, message)),
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app._refresh_components = lambda: None
        monkeypatch.setattr(
            gui_mod,
            "python_status",
            lambda _root: {"installed": True, "path": r"C:\py\python.exe"},
        )
        app._ffmpeg_update_done(0)
        app._asr_runtime_install_done(0)
        app._asr_model_download_done(0)
        app._python_install_done(0)
        app._ollama_install_done(0)
        assert warnings == []
        messages = "\n".join(message for _title, message in infos)
        assert "ffmpeg 已更新成功" in messages
        assert "ASR 运行时已安装成功" in messages
        assert "ASR 模型已下载成功" in messages
        assert "Python 3.12 已安装成功" in messages
        assert "Ollama 本体已安装成功" in messages
    finally:
        root.destroy()


def test_delete_history_room_cancel_keeps_everything(tmp_path, monkeypatch):
    data_dir = _prepare_delete_room_case(tmp_path)
    monkeypatch.setattr(
        gui_mod.messagebox, "askyesno", lambda *a, **k: False
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.delete_history_room()
        assert app.var_room.get() == "24481463"
    finally:
        root.destroy()
    assert json.loads(
        (data_dir / "直播间历史.json").read_text(encoding="utf-8")
    ) == [24481463, 22748536]
    assert (tmp_path / "24481463术语表.txt").exists()
    assert (tmp_path / "24481463不翻译台词.txt").exists()
    assert (data_dir / "自动跳过记录" / "24481463.json").exists()
    profiles = json.loads(
        (data_dir / "音频配置.json").read_text(encoding="utf-8")
    )
    assert set(profiles) == {"24481463", "22748536"}


def test_delete_history_room_requires_history_selection(
    tmp_path, monkeypatch
):
    _prepare_delete_room_case(tmp_path)
    infos = []
    monkeypatch.setattr(
        gui_mod.messagebox,
        "showinfo",
        lambda title, msg, **kwargs: infos.append(msg),
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.var_room.set("99999999")
        app.delete_history_room()
        assert infos and "请先从下拉列表选择" in infos[0]
    finally:
        root.destroy()


def test_delete_last_history_room_clears_room_input(
    tmp_path, monkeypatch
):
    prepare(tmp_path)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "直播间历史.json").write_text(
        "[24481463]", encoding="utf-8"
    )
    (tmp_path / "24481463术语表.txt").write_text(
        "A => 甲", encoding="utf-8"
    )
    (tmp_path / "24481463不翻译台词.txt").write_text(
        "1回じゃ終わらないよ", encoding="utf-8"
    )
    monkeypatch.setattr(
        gui_mod.messagebox, "askyesno", lambda *a, **k: True
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.delete_history_room()
        assert app.var_room.get() == ""
        assert app.glossary_room_id == 0
        assert app.glossary_text.get("1.0", "end-1c") == ""
        assert app.skip_room_id == 0
        assert app.skip_text.get("1.0", "end-1c") == ""
        assert app.room_history == []
        assert list(app.room_combo.cget("values")) == []
    finally:
        root.destroy()
    assert json.loads(
        (data_dir / "直播间历史.json").read_text(encoding="utf-8")
    ) == []
    assert not (tmp_path / "24481463术语表.txt").exists()
    assert not (tmp_path / "24481463不翻译台词.txt").exists()


def test_settings_app_switching_room_auto_loads_glossary(tmp_path):
    prepare(tmp_path)
    (tmp_path / "24481463术语表.txt").write_text(
        "旧房间 => 旧", encoding="utf-8"
    )
    (tmp_path / "21399689术语表.txt").write_text(
        "新房间 => 新", encoding="utf-8"
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert app.glossary_text.get("1.0", "end-1c") == "旧房间 => 旧"

        app.glossary_text.delete("1.0", "end")
        app.glossary_text.insert("1.0", "旧房间 => 改过")
        app.var_room.set("21399689")
        app._apply_room_change()
        assert app.glossary_room_id == 21399689
        assert app.glossary_text.get("1.0", "end-1c") == "新房间 => 新"

        app.var_room.set("24481463")
        app._apply_room_change()
        assert app.glossary_room_id == 24481463
        assert app.glossary_text.get("1.0", "end-1c") == "旧房间 => 改过"
    finally:
        root.destroy()


def test_settings_app_loads_skip_defaults_and_manual_list(tmp_path):
    prepare(tmp_path)
    (tmp_path / "24481463不翻译台词.txt").write_text(
        "1回じゃ終わらないよ\n含:石火\n", encoding="utf-8"
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        titles = [
            app.notebook.tab(tab, "text") for tab in app.notebook.tabs()
        ]
        assert "过滤" in titles
        assert app.var_skip_enabled.get() is True
        assert app.var_skip_session_only.get() is False
        assert app.var_skip_threshold.get() == "3"
        assert app.var_skip_min_len.get() == "6"
        assert app.var_skip_similarity.get() == "0.9"
        assert not hasattr(app, "var_skip_auto")
        assert not hasattr(app, "var_skip_log")
        texts = _widget_texts(app)
        assert any("按本次直播累计" in text for text in texts)
        assert all("自动跳过重复台词" != text.strip() for text in texts)
        assert all("记录跳过日志" not in text for text in texts)
        assert app.skip_room_id == 24481463
        assert app.skip_text.get("1.0", "end-1c") == (
            "1回じゃ終わらないよ\n含:石火\n"
        )
        assert "24481463不翻译台词.txt" in app.skip_label.cget("text")
    finally:
        root.destroy()


def test_settings_app_switching_room_auto_loads_skip_list(tmp_path):
    prepare(tmp_path)
    (tmp_path / "24481463不翻译台词.txt").write_text(
        "旧台词", encoding="utf-8"
    )
    (tmp_path / "21399689不翻译台词.txt").write_text(
        "新台词", encoding="utf-8"
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert app.skip_text.get("1.0", "end-1c") == "旧台词"

        app.skip_text.delete("1.0", "end")
        app.skip_text.insert("1.0", "旧台词改过")
        app.var_room.set("21399689")
        app._apply_room_change()
        assert app.skip_room_id == 21399689
        assert app.skip_text.get("1.0", "end-1c") == "新台词"

        app.var_room.set("24481463")
        app._apply_room_change()
        assert app.skip_room_id == 24481463
        assert app.skip_text.get("1.0", "end-1c") == "旧台词改过"
    finally:
        root.destroy()


def test_settings_app_saves_skip_settings_and_manual_list(
    tmp_path, monkeypatch
):
    prepare(tmp_path)
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.askyesno",
        lambda *args, **kwargs: True,
    )
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.showinfo",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.showerror",
        lambda *args, **kwargs: None,
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.var_skip_enabled.set(False)
        app.var_skip_session_only.set(True)
        app.var_skip_threshold.set("5")
        app.var_skip_min_len.set("4")
        app.var_skip_similarity.set("0.85")
        app.skip_text.delete("1.0", "end")
        app.skip_text.insert("1.0", "含:石火\n!ありがとう\n")
        app.save(quiet=True)
        hot = json.loads(
            (tmp_path / "data" / "热更新.json").read_text(encoding="utf-8")
        )
    finally:
        root.destroy()

    ini_text = (tmp_path / "用户设置.ini").read_text(encoding="utf-8")
    assert "启用台词过滤 = 否" in ini_text
    assert "按本次直播累计 = 是" in ini_text
    assert "重复台词阈值 = 5" in ini_text
    assert "跳过最短字数 = 4" in ini_text
    assert "跳过相似度阈值 = 0.85" in ini_text
    assert "记录跳过日志" not in ini_text
    data = json.loads(
        (tmp_path / "config.json").read_text(encoding="utf-8")
    )
    assert data["skip_lines"] == {
        "enabled": False,
        "auto_detect": False,
        "repeat_threshold": 5,
        "min_length": 4,
        "similarity_threshold": 0.85,
        "log_skipped": True,
        "session_only": True,
    }
    assert (tmp_path / "24481463不翻译台词.txt").read_text(
        encoding="utf-8"
    ) == "含:石火\n!ありがとう\n"
    assert hot["values"]["skip_lines"] == {
        "enabled": False,
        "auto_detect": False,
        "repeat_threshold": 5,
        "min_length": 4,
        "similarity_threshold": 0.85,
        "log_skipped": True,
        "session_only": True,
    }


def test_settings_app_switching_room_loads_audio_profile(tmp_path):
    prepare(tmp_path)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "音频配置.json").write_text(
        json.dumps(
            {
                "21399689": {
                    "gain_db": 12,
                    "vad_mode": "fixed",
                    "noise_margin_db": 7,
                    "absolute_floor_dbfs": -50,
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert app.var_gain_db.get() == "6"
        app.var_room.set("21399689")
        app._apply_room_change()
        assert app.var_gain_db.get() == "12"
        assert app.var_vad_mode.get() == gui_mod._MODE_FIXED
        assert app.var_margin_db.get() == "7"
        assert app.var_floor_dbfs.get() == "-50"
        assert "音频配置" in app.status.cget("text")

        app.var_room.set("24481463")
        app._apply_room_change()
        assert app.var_gain_db.get() == "6"
        assert app.var_vad_mode.get() == gui_mod._MODE_ADAPTIVE
        assert app.var_margin_db.get() == "6"
    finally:
        root.destroy()


def test_settings_app_update_button_on_top_and_vad_controls_grayed(tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        root.update_idletasks()

        assert app.update_button.master is app.banner_controls
        assert app.version_label.master is app.banner_controls
        assert app.banner_controls.master is app.banner_row
        assert int(app.banner_row.grid_info()["row"]) == 0
        assert int(app.notebook.grid_info()["row"]) > 0
        assert str(app.banner_row.cget("bg")) == "#e8f5e9"
        app.var_dry.set(False)
        root.update_idletasks()
        assert str(app.banner_row.cget("bg")) == "#ffebee"
        assert str(app.banner_controls.cget("bg")) == "#ffebee"
        assert str(app.version_label.cget("bg")) == "#ffebee"
        assert int(app.mode_frame.grid_info()["row"]) < int(
            app.audio_frame.grid_info()["row"]
        )

        app.var_vad_mode.set(gui_mod._MODE_FIXED)
        root.update_idletasks()
        for widget in (
            app.margin_spin,
            app.margin_label,
            app.margin_unit,
            app.floor_spin,
            app.floor_label,
            app.floor_unit,
        ):
            assert "disabled" in widget.state()
        assert str(app.adaptive_hint.cget("foreground")) == ui_theme.MUTED
        assert "disabled" not in app.adaptive_frame.state()
        assert "disabled" not in app.energy_spin.state()

        app.var_vad_mode.set(gui_mod._MODE_ADAPTIVE)
        root.update_idletasks()
        assert "disabled" not in app.margin_spin.state()
        assert "disabled" not in app.floor_spin.state()
        assert str(app.adaptive_hint.cget("foreground")) == ui_theme.INFO_TEXT
        assert "disabled" in app.energy_spin.state()
    finally:
        root.destroy()


def test_settings_app_vad_tab_has_scrollbar(tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        root.update_idletasks()
        assert app._scroll_targets
        for title in ("运行", "弹幕", "识别", "过滤"):
            canvas, _tab = _scroll_tab(app, title)
            assert canvas.cget("yscrollcommand")
            assert canvas.bbox("all") is not None
    finally:
        root.destroy()


def test_repeat_guard_groups_wrap_adaptively(tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        root.update_idletasks()
        groups = app.repeat_groups
        assert len(groups) == 3

        class Event:
            def __init__(self, width):
                self.width = width

        app._reflow_repeat_groups(Event(10000))
        assert [int(group.grid_info()["row"]) for group in groups] == [0, 0, 0]

        app._reflow_repeat_groups(Event(10))
        assert [int(group.grid_info()["row"]) for group in groups] == [0, 1, 2]
    finally:
        root.destroy()


def test_settings_app_explains_send_interval_and_segmentation(tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        root.update_idletasks()
        texts = " ".join(_widget_texts(app))
        assert "不是译文产生频率" in texts
        assert "最长一句" in texts
        assert "句末停顿" in texts
        assert "越小译文越快" in texts
        assert "不重新录制" in texts
    finally:
        root.destroy()


def test_settings_app_segmentation_controls_are_on_danmaku_tab(tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        root.update_idletasks()
        _canvas, danmaku_tab = _scroll_tab(app, "弹幕")
        _canvas, vad_tab = _scroll_tab(app, "识别")
        danmaku_texts = " ".join(_widget_texts(danmaku_tab))
        vad_texts = " ".join(_widget_texts(vad_tab))
        assert "最长一句" in danmaku_texts
        assert "句末停顿" in danmaku_texts
        assert "最长一句" not in vad_texts
        assert "句末停顿" not in vad_texts
    finally:
        root.destroy()


def test_settings_app_loads_preload_setting(tmp_path):
    prepare(tmp_path)
    (tmp_path / "用户设置.ini").write_text(
        "[运行]\n提前预加载模型 = 是\n", encoding="utf-8"
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert app.var_preload_asr.get() is True
    finally:
        root.destroy()


def test_settings_app_energy_controls_round_to_integer(tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app._on_energy_scale("40.6")
        assert app.var_energy.get() == "41"
        app.var_energy.set("7.5")
        app._on_energy_spin()
        assert app.var_energy.get() == "8"
    finally:
        root.destroy()


def test_settings_app_shows_bound_account(tmp_path):
    prepare(tmp_path)
    example = tmp_path / "config.example.json"
    data = json.loads(example.read_text(encoding="utf-8"))
    data["expected_uid"] = 123
    data["expected_uname"] = "小号"
    example.write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8"
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert "小号" in app.account_text.get()
        assert "123" in app.account_text.get()
    finally:
        root.destroy()


def test_settings_app_change_account_launches_script(tmp_path, monkeypatch):
    prepare(tmp_path)
    (tmp_path / "change_account.bat").write_text(
        "@echo off\n", encoding="utf-8"
    )
    calls = []

    class FakeProc:
        returncode = 0

        def poll(self):
            return 0

    def fake_popen(args, **kwargs):
        calls.append((args, kwargs))
        return FakeProc()

    monkeypatch.setattr(gui_mod.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.askyesno",
        lambda *args, **kwargs: True,
    )
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.showinfo",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.showwarning",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.showerror",
        lambda *args, **kwargs: None,
    )

    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.change_account()
    finally:
        root.destroy()

    assert calls
    assert calls[0][0] == ["cmd.exe", "/c", "change_account.bat"]
    assert calls[0][1]["cwd"] == str(tmp_path)


def test_settings_app_measure_audio_runs_in_gui(tmp_path, monkeypatch):
    prepare(tmp_path)
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "audio_probe.py").write_text("", encoding="utf-8")
    calls = []

    class FakeProc:
        pid = 1234

        def poll(self):
            return None

    def fake_popen(args, **kwargs):
        calls.append((args, kwargs))
        return FakeProc()

    monkeypatch.setattr(gui_mod.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.askyesno",
        lambda *args, **kwargs: True,
    )
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.showerror",
        lambda *args, **kwargs: None,
    )

    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.var_probe_seconds.set("45")
        app.var_room.set("24481463")
        app.var_gain_db.set("12")
        app.measure_audio()
        assert "24481463" in app.status.cget("text")
        assert "45" in app.probe_status.cget("text")
        assert "disabled" in app.measure_button.state()
        assert "disabled" not in app.probe_cancel.state()
    finally:
        root.destroy()

    assert calls
    assert calls[0][0] == [
        sys.executable,
        str(tools / "audio_probe.py"),
        "--seconds",
        "45",
        "--room",
        "24481463",
        "--gain-db",
        "12",
        "--json",
    ]
    assert calls[0][1]["cwd"] == str(tmp_path)
    assert calls[0][1]["creationflags"] == getattr(
        gui_mod.subprocess, "CREATE_NO_WINDOW", 0
    )


def test_settings_app_applies_probe_result(tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.var_room.set("24481463")
        app._apply_probe_result(
            {
                "ok": True,
                "room_id": 24481463,
                "seconds": 60.0,
                "percentiles_dbfs": {"20": -30, "90": -12},
                "noise_floor_dbfs": -30,
                "speech_level_dbfs": -12,
                "peak_dbfs": -1,
                "recommended_gain_db": 4,
                "recommended_margin_db": 8,
                "recommended_floor_dbfs": -55,
                "gain_limited_by_peak": False,
            }
        )
        assert app.var_gain_db.get() == "4"
        assert app.var_vad_mode.get() == gui_mod._MODE_ADAPTIVE
        assert app.var_margin_db.get() == "8"
        assert app.var_floor_dbfs.get() == "-55"
        assert "已自动填入" in app.probe_text.get("1.0", "end-1c")
        assert "测量完成" in app.probe_status.cget("text")
    finally:
        root.destroy()


def test_settings_app_reads_live_audio_status(tmp_path):
    prepare(tmp_path)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "audio_status.json").write_text(
        json.dumps(
            {
                "ok": True,
                "room_id": 24481463,
                "timestamp": time.time(),
                "seconds": 60.0,
                "percentiles_dbfs": {"20": -30, "90": -12},
                "noise_floor_dbfs": -30,
                "speech_level_dbfs": -12,
                "peak_dbfs": -1,
                "recommended_gain_db": 4,
                "recommended_margin_db": 8,
                "recommended_floor_dbfs": -55,
                "gain_limited_by_peak": False,
                "current": {
                    "gain_db": 10,
                    "vad_mode": "adaptive",
                    "noise_margin_db": 5,
                    "absolute_floor_dbfs": -55,
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app._measure_live_audio()
        assert app.var_gain_db.get() == "4"
        assert app.var_margin_db.get() == "8"
        assert "已读取实时统计" in app.status.cget("text")
    finally:
        root.destroy()


def test_settings_app_live_audio_rejects_other_room(tmp_path, monkeypatch):
    prepare(tmp_path)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "audio_status.json").write_text(
        json.dumps(
            {
                "ok": True,
                "room_id": 22748536,
                "timestamp": time.time(),
                "seconds": 60.0,
                "percentiles_dbfs": {"20": -30, "90": -12},
                "noise_floor_dbfs": -30,
                "speech_level_dbfs": -12,
                "peak_dbfs": -1,
                "recommended_gain_db": 4,
                "recommended_margin_db": 8,
                "recommended_floor_dbfs": -55,
                "gain_limited_by_peak": False,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    calls = []
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.showinfo",
        lambda *args, **kwargs: calls.append(args),
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.var_room.set("21399689")
        app._measure_live_audio()
        assert calls
        assert "另一个房间" in str(calls[0])
        assert app.var_gain_db.get() == "6"
    finally:
        root.destroy()


def test_settings_app_live_audio_label_uses_actual_seconds(tmp_path):
    prepare(tmp_path)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "audio_status.json").write_text(
        json.dumps(
            {
                "ok": True,
                "room_id": 24481463,
                "timestamp": time.time(),
                "seconds": 30.0,
                "percentiles_dbfs": {"20": -30, "90": -12},
                "noise_floor_dbfs": -30,
                "speech_level_dbfs": -12,
                "peak_dbfs": -1,
                "recommended_gain_db": 4,
                "recommended_margin_db": 8,
                "recommended_floor_dbfs": -55,
                "gain_limited_by_peak": False,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app._measure_live_audio()
        text = app.probe_text.get("1.0", "end-1c")
        assert "实时统计：30.0 秒" in text
        assert "录制：30.0 秒" not in text
    finally:
        root.destroy()


def test_settings_app_live_audio_requires_enough_samples(
    tmp_path, monkeypatch
):
    prepare(tmp_path)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "audio_status.json").write_text(
        json.dumps(
            {
                "ok": True,
                "room_id": 24481463,
                "timestamp": time.time(),
                "seconds": 1.0,
                "percentiles_dbfs": {"20": -50, "90": -40},
                "noise_floor_dbfs": -50,
                "speech_level_dbfs": -40,
                "peak_dbfs": -20,
                "recommended_gain_db": 20,
                "recommended_margin_db": 5,
                "recommended_floor_dbfs": -55,
                "gain_limited_by_peak": False,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    calls = []
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.showinfo",
        lambda *args, **kwargs: calls.append(args),
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app._measure_live_audio()
        assert calls
        assert app.var_gain_db.get() == "6"
    finally:
        root.destroy()


def test_settings_app_start_bot_launches_script(tmp_path, monkeypatch):
    prepare(tmp_path)
    (tmp_path / "DanmakuBot.bat").write_text(
        "@echo off\n", encoding="utf-8"
    )
    calls = []

    class FakeProc:
        pass

    def fake_popen(args, **kwargs):
        calls.append((args, kwargs))
        return FakeProc()

    monkeypatch.setattr(gui_mod.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.showerror",
        lambda *args, **kwargs: None,
    )

    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.start_bot()
        assert "已启动" in app.status.cget("text")
    finally:
        root.destroy()

    assert calls
    assert calls[0][0] == ["cmd.exe", "/c", "DanmakuBot.bat", "--run"]
    assert calls[0][1]["cwd"] == str(tmp_path)


def test_settings_app_start_bot_saves_unsaved_changes(tmp_path, monkeypatch):
    prepare(tmp_path)
    (tmp_path / "DanmakuBot.bat").write_text(
        "@echo off\n", encoding="utf-8"
    )
    calls = []

    class FakeProc:
        pass

    def fake_popen(args, **kwargs):
        calls.append((args, kwargs))
        return FakeProc()

    monkeypatch.setattr(gui_mod.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.askyesnocancel",
        lambda *args, **kwargs: True,
    )
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.askyesno",
        lambda *args, **kwargs: True,
    )
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.showinfo",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.showerror",
        lambda *args, **kwargs: None,
    )

    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.var_room.set("24481463")
        app.start_bot()
    finally:
        root.destroy()

    ini_text = (tmp_path / "用户设置.ini").read_text(encoding="utf-8")
    assert "直播间号 = 24481463" in ini_text
    assert calls
    assert calls[0][0] == ["cmd.exe", "/c", "DanmakuBot.bat", "--run"]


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
        assert app.var_energy.get() == "7"
    finally:
        root.destroy()


def test_settings_app_rounds_energy_to_integer(tmp_path):
    prepare(tmp_path)
    (tmp_path / "用户设置.ini").write_text(
        "[识别]\n能量阈值百分比 = 40.6091\n", encoding="utf-8"
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert app.var_energy.get() == "41"
        assert "41%" in app.var_energy_text.get()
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
        app.var_preload_asr.set(True)
        app.var_stay_after_live.set(True)
        app.var_wait_minutes.set("90")
        app.var_poll_seconds.set("45")
        app.var_room.set("24481463")
        app._apply_room_change()
        app.var_energy.set("41")
        app.var_gain_db.set("10")
        app.var_vad_mode.set(gui_mod._MODE_FIXED)
        app.var_margin_db.set("6")
        app.var_floor_dbfs.set("-50")
        app.var_max_speech.set("6")
        app.var_silence.set("0.5")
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
    assert "提前预加载模型 = 是" in ini_text
    assert "结束后继续等待 = 是" in ini_text
    assert "翻译方案 = DeepSeek" in ini_text
    assert "直播间号 = 24481463" in ini_text
    assert "能量阈值百分比 = 41" in ini_text
    assert "阈值模式 = 固定" in ini_text
    assert "自适应灵敏度 = 6" in ini_text
    assert "绝对静音门限 = -50" in ini_text
    assert "最长一句 = 6" in ini_text
    assert "句末停顿 = 0.5" in ini_text
    assert "音量增益 = 10" in ini_text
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
    assert data["translation"]["api_key"] == ""
    assert read_scheme_key(tmp_path, "deepseek") == "sk-new"
    assert data["poll_interval_seconds"] == 45
    assert data["max_wait_for_live_seconds"] == 5400
    history = json.loads(
        (tmp_path / "data" / "直播间历史.json").read_text(encoding="utf-8")
    )
    assert history[0] == 24481463
    profiles = json.loads(
        (tmp_path / "data" / "音频配置.json").read_text(encoding="utf-8")
    )
    assert profiles["24481463"]["gain_db"] == 10
    assert profiles["24481463"]["vad_mode"] == "fixed"
    assert profiles["24481463"]["noise_margin_db"] == 6
    assert profiles["24481463"]["absolute_floor_dbfs"] == -50


def test_open_while_bot_running_shows_effective_gain(
    monkeypatch, tmp_path
):
    prepare(tmp_path)
    shutil.copy(ROOT / "config.example.json", tmp_path / "config.json")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "运行中设置.json").write_text(
        json.dumps(
            {
                "version": 2,
                "values": {"room_id": 24481463, "gain_db": 2},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(SettingsApp, "_bot_running", lambda self: True)
    monkeypatch.setattr(
        gui_mod.messagebox, "askyesno", lambda *a, **k: True
    )
    monkeypatch.setattr(
        gui_mod.messagebox, "showinfo", lambda *a, **k: None
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        # 文件里待生效的增益是 0，但机器人实际还在用 2。
        assert app.var_gain_db.get() == "2"

        # 只改灵敏度：没动增益，应用时保留文件中待生效的 6；
        # 应用后窗口显示刚写入的目标值，而不是继续显示运行值 2。
        app.var_margin_db.set("12")
        app.save(quiet=True)
        ini_text = (tmp_path / "用户设置.ini").read_text(encoding="utf-8")
        assert "音量增益 = 6" in ini_text
        profiles = json.loads(
            (tmp_path / "data" / "音频配置.json").read_text(encoding="utf-8")
        )
        assert profiles["24481463"]["gain_db"] == 6
        assert app.var_gain_db.get() == "6"

        # 明确改增益时以界面为准。
        app.var_gain_db.set("3")
        app.save(quiet=True)
        ini_text = (tmp_path / "用户设置.ini").read_text(encoding="utf-8")
        assert "音量增益 = 3" in ini_text
        assert app.var_gain_db.get() == "3"
    finally:
        root.destroy()


def test_running_gain_ignored_for_other_room(monkeypatch, tmp_path):
    prepare(tmp_path)
    shutil.copy(ROOT / "config.example.json", tmp_path / "config.json")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "运行中设置.json").write_text(
        json.dumps(
            {
                "version": 2,
                "values": {"room_id": 999, "gain_db": 2},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(SettingsApp, "_bot_running", lambda self: True)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert app.var_gain_db.get() == "6"
    finally:
        root.destroy()


def test_running_gain_falls_back_to_live_audio_status(
    monkeypatch, tmp_path
):
    prepare(tmp_path)
    shutil.copy(ROOT / "config.example.json", tmp_path / "config.json")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    status_path = data_dir / "audio_status.json"
    status_path.write_text(
        json.dumps(
            {
                "ok": True,
                "room_id": 24481463,
                "timestamp": time.time(),
                "current": {"gain_db": 2.0},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(SettingsApp, "_bot_running", lambda self: True)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert app.var_gain_db.get() == "2"
    finally:
        root.destroy()

    # 状态文件过期（例如机器人已停止但锁还没释放）时不回填。
    status_path.write_text(
        json.dumps(
            {
                "ok": True,
                "room_id": 24481463,
                "timestamp": time.time() - 60,
                "current": {"gain_db": 2.0},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert app.var_gain_db.get() == "6"
    finally:
        root.destroy()


def test_running_snapshot_shows_effective_values_and_preserves_pending(
    monkeypatch, tmp_path
):
    prepare(tmp_path)
    shutil.copy(ROOT / "config.example.json", tmp_path / "config.json")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "运行中设置.json").write_text(
        json.dumps(
            {
                "version": 2,
                "values": {
                    "room_id": 24481463,
                    "preload_asr": True,
                    "gain_db": 2,
                    "translation": {
                        "scheme_id": "deepseek",
                        "scheme_name": "DeepSeek",
                        "scheme_type": "openai",
                        "model": "old-model",
                        "api_base": "https://api.deepseek.com",
                        "proxy": "",
                        "temperature": 0.7,
                        "context_turns": 5,
                        "thinking_style": "auto",
                        "streaming": True,
                        "json_response": False,
                        "no_system_role": False,
                    },
                    "prompt": "旧提示词",
                    "glossary": "ミラ Milu",
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(SettingsApp, "_bot_running", lambda self: True)
    monkeypatch.setattr(
        gui_mod.messagebox, "askyesno", lambda *a, **k: True
    )
    monkeypatch.setattr(
        gui_mod.messagebox, "showinfo", lambda *a, **k: None
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        # 显示的都是在机器人里真正生效的值。
        assert app.var_gain_db.get() == "2"
        assert app.var_preload_asr.get() is True
        assert app.var_model.get() == "old-model"
        assert app.var_temperature.get() == "0.7"
        assert app.var_context.get() == "5"
        assert app.prompt_text.get("1.0", "end-1c") == "旧提示词"
        assert app.glossary_text.get("1.0", "end-1c") == "ミラ Milu"

        # 不改这些字段直接点“应用”：文件里待重启的目标值保持不变。
        app.save(quiet=True)
        ini_text = (tmp_path / "用户设置.ini").read_text(encoding="utf-8")
        assert "音量增益 = 6" in ini_text
        assert "提前预加载模型 = 否" in ini_text
        assert "翻译方案 = DeepSeek" in ini_text
        prompt_file = tmp_path / "提示词.txt"
        example = (tmp_path / "提示词.example.txt").read_text(
            encoding="utf-8"
        )
        assert prompt_file.read_text(encoding="utf-8").strip() == (
            example.strip()
        )
        assert not (tmp_path / "21399689术语表.txt").exists()
        store = load_scheme_store(tmp_path)
        deepseek = next(
            item for item in store["schemes"] if item["id"] == "deepseek"
        )
        assert deepseek["model"] == "deepseek-flash"
        assert float(deepseek["temperature"]) == 0.3
        # 应用后窗口显示刚写入的目标值；重新打开且机器人仍在运行时
        # 才会再次显示运行值（见下方回归测试）。
        assert app.var_gain_db.get() == "6"
        assert app.var_preload_asr.get() is False
        assert app.var_model.get() == "deepseek-flash"

        # 明确改模型：以窗口为准写入目标值。
        app.var_model.set("new-model")
        app.save(quiet=True)
        assert app.var_model.get() == "new-model"
        store = load_scheme_store(tmp_path)
        deepseek = next(
            item for item in store["schemes"] if item["id"] == "deepseek"
        )
        assert deepseek["model"] == "new-model"
    finally:
        root.destroy()


def test_save_restart_param_while_running_shows_saved_value_until_reopen(
    monkeypatch, tmp_path
):
    prepare(tmp_path)
    shutil.copy(ROOT / "config.example.json", tmp_path / "config.json")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "运行中设置.json").write_text(
        json.dumps(
            {
                "version": 2,
                "values": {
                    "room_id": 24481463,
                    "preload_asr": False,
                    "gain_db": 6,
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    running = {"value": True}
    monkeypatch.setattr(
        SettingsApp, "_bot_running", lambda self: running["value"]
    )
    monkeypatch.setattr(
        gui_mod.messagebox, "askyesno", lambda *a, **k: True
    )
    monkeypatch.setattr(
        gui_mod.messagebox, "showinfo", lambda *a, **k: None
    )

    def make_app():
        root = tkinter.Tk()
        root.withdraw()
        app = SettingsApp(root, base_dir=tmp_path)
        return root, app

    try:
        root, app = make_app()
        assert app.var_gain_db.get() == "6"
        assert app.var_preload_asr.get() is False

        app.var_gain_db.set("10")
        app.var_preload_asr.set(True)
        app.save(quiet=True)
        # 应用后立即显示刚写入的新值，而不是回退到机器人正在使用的旧值。
        assert app.var_gain_db.get() == "10"
        assert app.var_preload_asr.get() is True
        ini_text = (tmp_path / "用户设置.ini").read_text(encoding="utf-8")
        assert "音量增益 = 10" in ini_text
        assert "提前预加载模型 = 是" in ini_text
        root.destroy()

        # 机器人未关闭时重新打开设置：显示正在运行的旧值。
        root, reopened = make_app()
        assert reopened.var_gain_db.get() == "6"
        assert reopened.var_preload_asr.get() is False
        root.destroy()

        # 关闭机器人后再打开设置：显示已应用的新值。
        running["value"] = False
        root, after_stop = make_app()
        assert after_stop.var_gain_db.get() == "10"
        assert after_stop.var_preload_asr.get() is True
        root.destroy()
    finally:
        try:
            root.destroy()
        except Exception:
            pass


def test_switching_scheme_leaves_running_view(monkeypatch, tmp_path):
    prepare(tmp_path)
    shutil.copy(ROOT / "config.example.json", tmp_path / "config.json")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "运行中设置.json").write_text(
        json.dumps(
            {
                "version": 2,
                "values": {
                    "room_id": 24481463,
                    "preload_asr": True,
                    "gain_db": 2,
                    "translation": {
                        "scheme_id": "deepseek",
                        "scheme_name": "DeepSeek",
                        "scheme_type": "openai",
                        "model": "old-model",
                        "api_base": "https://api.deepseek.com",
                        "proxy": "",
                        "temperature": 0.7,
                        "context_turns": 5,
                        "thinking_style": "auto",
                        "streaming": True,
                        "json_response": False,
                        "no_system_role": False,
                    },
                    "prompt": "旧提示词",
                    "glossary": "ミラ Milu",
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(SettingsApp, "_bot_running", lambda self: True)
    monkeypatch.setattr(
        gui_mod.messagebox, "askyesno", lambda *a, **k: True
    )
    monkeypatch.setattr(
        gui_mod.messagebox, "showinfo", lambda *a, **k: None
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert app.var_model.get() == "old-model"
        app.var_scheme.set("Gemini")
        app._on_scheme_selected()
        # 换方案时回到文件里的目标值，而不是运行值。
        assert app.var_gain_db.get() == "6"
        assert app.var_preload_asr.get() is False
        assert app.var_model.get() == "gemini-3.5-flash"
        app.save(quiet=True)
        store = load_scheme_store(tmp_path)
        assert store["active"] == "gemini"
        deepseek = next(
            item for item in store["schemes"] if item["id"] == "deepseek"
        )
        # 运行值没有写回 DeepSeek 方案的目标值。
        assert deepseek["model"] == "deepseek-flash"
    finally:
        root.destroy()


def test_gui_window_placement_saves(tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.load_ok = True
        app._last_normal_rect = (123, 234, 800, 700)
        app._save_window_placement()
        data = json.loads(
            (tmp_path / "data" / "窗口位置.json").read_text(
                encoding="utf-8"
            )
        )
        gui = data["gui"]
        assert (gui["x"], gui["y"]) == (123, 234)
        assert (gui["width"], gui["height"]) == (800, 700)
        assert gui["monitor_device"]
    finally:
        root.destroy()


def test_check_updates_opens_release_page(monkeypatch):
    import webbrowser

    opened = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url))
    gui_mod.open_release_page()
    assert opened == [gui_mod.RELEASES_URL]


def test_settings_app_applies_clam_theme_without_overriding_banner(tmp_path):
    from tkinter import ttk

    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        root.update_idletasks()
        assert ttk.Style(root).theme_use() == "clam"
        assert str(app.cget("style")) == "App.TFrame"
        assert str(app.banner_row.cget("bg")) == "#e8f5e9"
        app.var_dry.set(False)
        root.update_idletasks()
        assert str(app.banner_row.cget("bg")) == "#ffebee"
        assert str(app.banner.cget("fg")) == "#b71c1c"
        assert isinstance(app.adaptive_hint, ui_theme.HintBox)
    finally:
        root.destroy()


def test_update_check_result_offers_download_and_opens_release_page(
    monkeypatch, tmp_path
):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        opened = []
        confirms = []
        monkeypatch.setattr(
            gui_mod, "open_release_page", lambda: opened.append(True)
        )
        monkeypatch.setattr(
            app,
            "_confirm_update_download",
            lambda current, latest: confirms.append((current, latest)) or True,
        )
        app._finish_update_check(
            (
                "ok",
                {
                    "current": "1.0.4",
                    "latest": "1.0.5",
                    "update_available": True,
                    "url": gui_mod.RELEASES_URL,
                },
            )
        )
        assert confirms == [("1.0.4", "1.0.5")]
        assert opened == [True]
    finally:
        root.destroy()


def test_update_check_cancel_does_not_open_release_page(monkeypatch, tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        opened = []
        monkeypatch.setattr(
            gui_mod, "open_release_page", lambda: opened.append(True)
        )
        monkeypatch.setattr(
            app, "_confirm_update_download", lambda current, latest: False
        )
        app._finish_update_check(
            (
                "ok",
                {
                    "current": "1.0.4",
                    "latest": "1.0.5",
                    "update_available": True,
                    "url": gui_mod.RELEASES_URL,
                },
            )
        )
        assert opened == []
    finally:
        root.destroy()


def test_update_check_up_to_date_shows_info(monkeypatch, tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        infos = []
        monkeypatch.setattr(
            gui_mod.messagebox,
            "showinfo",
            lambda title, message, **kwargs: infos.append((title, message)),
        )
        app._finish_update_check(
            (
                "ok",
                {
                    "current": "1.0.4",
                    "latest": "1.0.4",
                    "update_available": False,
                    "url": gui_mod.RELEASES_URL,
                },
            )
        )
        assert infos
        assert "1.0.4" in infos[0][1]
    finally:
        root.destroy()


def test_update_check_error_offers_manual_release_page(
    monkeypatch, tmp_path
):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        opened = []
        monkeypatch.setattr(
            gui_mod, "open_release_page", lambda: opened.append(True)
        )
        monkeypatch.setattr(
            gui_mod.messagebox,
            "askyesno",
            lambda *args, **kwargs: True,
        )
        app._finish_update_check(("error", "网络不可用"))
        assert opened == [True]
    finally:
        root.destroy()


def test_run_update_check_reports_result_and_error(monkeypatch, tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        result = {
            "current": "1.0.4",
            "latest": "1.0.5",
            "update_available": True,
            "url": gui_mod.RELEASES_URL,
        }
        monkeypatch.setattr(
            gui_mod, "check_for_update", lambda current: result
        )
        finished = []
        monkeypatch.setattr(
            app, "_finish_update_check", lambda outcome: finished.append(outcome)
        )
        app._run_update_check()
        assert finished == [("ok", result)]

        def fail(current):
            raise gui_mod.UpdateCheckError("连不上")

        monkeypatch.setattr(gui_mod, "check_for_update", fail)
        app._run_update_check()
        assert finished[-1] == ("error", "连不上")
    finally:
        root.destroy()


def test_second_gui_lock_is_rejected(tmp_path):
    from src.lock import SingleInstanceLock

    first = SingleInstanceLock(tmp_path / "data" / "gui.lock")
    second = SingleInstanceLock(tmp_path / "data" / "gui.lock")
    assert first.acquire() is True
    try:
        assert second.acquire() is False
    finally:
        first.release()


def test_settings_app_shutdown_after_live_is_exclusive_and_saves(
    monkeypatch, tmp_path
):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert app.var_shutdown_after_live.get() is False
        assert app.var_stay_after_live.get() is True

        app.var_shutdown_after_live.set(True)
        app._on_shutdown_after_live_toggled()
        assert app.var_stay_after_live.get() is False
        assert app.var_shutdown_after_live.get() is True

        app.var_stay_after_live.set(True)
        app._on_stay_after_live_toggled()
        assert app.var_shutdown_after_live.get() is False
        assert app.var_stay_after_live.get() is True

        app.var_shutdown_after_live.set(True)
        app._on_shutdown_after_live_toggled()
        monkeypatch.setattr(
            "tools.settings_gui.messagebox.askyesno",
            lambda *args, **kwargs: True,
        )
        monkeypatch.setattr(
            "tools.settings_gui.messagebox.showinfo",
            lambda *args, **kwargs: None,
        )
        monkeypatch.setattr(
            "tools.settings_gui.messagebox.showerror",
            lambda *args, **kwargs: None,
        )
        app.var_room.set("24481463")
        app.save()
    finally:
        root.destroy()

    ini_text = (tmp_path / "用户设置.ini").read_text(encoding="utf-8")
    assert "下播后关机 = 是" in ini_text
    assert "结束后继续等待 = 否" in ini_text
    hot = json.loads(
        (tmp_path / "data" / "热更新.json").read_text(encoding="utf-8")
    )
    assert hot["values"]["shutdown_after_live"] is True
    assert hot["values"]["keep_waiting"] is False


def test_qwen_download_blocks_when_hardware_insufficient(
    tmp_path, monkeypatch
):
    prepare(tmp_path)
    warnings = []
    monkeypatch.setattr(
        gui_mod,
        "check_qwen4_hardware",
        lambda *_a, **_k: {
            "ok": False,
            "problems": ["内存不足：需要 32GB 及以上，当前约 16.0GB"],
        },
    )
    monkeypatch.setattr(
        gui_mod.messagebox,
        "showwarning",
        lambda title, message, **kwargs: warnings.append((title, message)),
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        calls = []
        app._run_component_cli = lambda *a, **k: calls.append((a, k))
        app._download_qwen_model()
        assert calls == []
        assert warnings
        assert warnings[0][0] == "配置不符合要求"
        assert "内存不足" in warnings[0][1]
    finally:
        root.destroy()


def test_qwen_download_blocks_when_no_disk_enough(tmp_path, monkeypatch):
    prepare(tmp_path)
    warnings = []
    monkeypatch.setattr(
        gui_mod,
        "check_qwen4_hardware",
        lambda *_a, **_k: {"ok": True, "problems": []},
    )
    monkeypatch.setattr(
        gui_mod,
        "qwen4_status",
        lambda *_a, **_k: {"installed": False, "install_dir": ""},
    )
    monkeypatch.setattr(
        gui_mod,
        "choose_qwen4_install_dir",
        lambda *_a, **_k: {
            "ok": False,
            "path": tmp_path / "data" / "qwen4",
            "free_bytes": 0,
            "fallback": False,
        },
    )
    monkeypatch.setattr(
        gui_mod.messagebox,
        "showwarning",
        lambda title, message, **kwargs: warnings.append((title, message)),
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        calls = []
        app._run_component_cli = lambda *a, **k: calls.append((a, k))
        app._download_qwen_model()
        assert calls == []
        assert warnings and warnings[0][0] == "磁盘空间不足"
    finally:
        root.destroy()


def test_qwen_download_configures_without_save(tmp_path, monkeypatch):
    prepare(tmp_path)
    install_dir = tmp_path / "data" / "qwen4"
    infos = []
    warnings = []
    monkeypatch.setattr(
        gui_mod,
        "check_qwen4_hardware",
        lambda *_a, **_k: {"ok": True, "problems": []},
    )
    monkeypatch.setattr(
        gui_mod,
        "qwen4_status",
        lambda *_a, **_k: {
            "installed": False,
            "exists": False,
            "install_dir": str(install_dir),
            "configured": False,
            "size_bytes": 0,
            "scheme": None,
            "scheme_active": False,
        },
    )
    monkeypatch.setattr(
        gui_mod,
        "choose_qwen4_install_dir",
        lambda *_a, **_k: {
            "ok": True,
            "path": install_dir,
            "free_bytes": 200 * 1024 ** 3,
            "fallback": False,
        },
    )
    monkeypatch.setattr(
        gui_mod.messagebox, "askyesno", lambda *a, **k: True
    )
    monkeypatch.setattr(
        gui_mod.messagebox,
        "showinfo",
        lambda title, message, **kwargs: infos.append((title, message)),
    )
    monkeypatch.setattr(
        gui_mod.messagebox,
        "showwarning",
        lambda title, message, **kwargs: warnings.append((title, message)),
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        calls = []

        def fake_cli(script, *args, **kwargs):
            calls.append((script, args, kwargs))
            return None

        app._run_component_cli = fake_cli
        app._download_qwen_model()
        assert len(calls) == 1
        script, args, kwargs = calls[0]
        assert script == "qwen_setup.py"
        assert args[:2] == (
            "install",
            "--base-dir",
        )
        assert "--install-dir" in args
        assert str(install_dir) in args
        assert "进度" in kwargs["message"]
        kwargs["on_done"](0)

        assert not warnings
        assert any(title == "下载并配置完成" for title, _ in infos)
        success = next(
            message for title, message in infos if title == "下载并配置完成"
        )
        assert "无需再点击“应用”" in success
        store = load_scheme_store(tmp_path)
        assert store["active"] == gui_mod.QWEN4_SCHEME_ID
        assert app.var_scheme.get() == gui_mod.QWEN4_SCHEME_NAME
        assert app._collect() == app.original
        cfg = json.loads(
            (tmp_path / "config.json").read_text(encoding="utf-8")
        )
        assert cfg["strata"]["enabled"] is True
        assert cfg["strata"]["install_dir"] == str(install_dir.resolve())
    finally:
        root.destroy()


def test_delete_qwen_model_removes_files_scheme_and_config(
    tmp_path, monkeypatch
):
    prepare(tmp_path)
    install_dir = tmp_path / "data" / "qwen4"
    install_dir.mkdir(parents=True)
    (install_dir / "qwen4-install.json").write_text("{}", encoding="utf-8")
    (install_dir / "model.bin").write_bytes(b"x" * 100)
    gui_mod.configure_qwen4(tmp_path, install_dir)
    infos = []
    monkeypatch.setattr(
        gui_mod.messagebox, "askyesno", lambda *a, **k: True
    )
    monkeypatch.setattr(
        gui_mod.messagebox,
        "showinfo",
        lambda title, message, **kwargs: infos.append((title, message)),
    )
    monkeypatch.setattr(
        gui_mod.messagebox,
        "showwarning",
        lambda *a, **kwargs: None,
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert app.var_scheme.get() == gui_mod.QWEN4_SCHEME_NAME
        app._bot_running = lambda: False
        app._refresh_components = lambda: None
        app._delete_qwen_model()
        assert not install_dir.exists()
        store = load_scheme_store(tmp_path)
        assert all(
            item["id"] != gui_mod.QWEN4_SCHEME_ID
            for item in store["schemes"]
        )
        assert app.var_scheme.get() != gui_mod.QWEN4_SCHEME_NAME
        cfg = json.loads(
            (tmp_path / "config.json").read_text(encoding="utf-8")
        )
        assert "strata" not in cfg
        assert app._collect() == app.original
        assert any(title == "删除完成" for title, _ in infos)
    finally:
        root.destroy()


def test_delete_ollama_removes_managed_runtime(tmp_path, monkeypatch):
    prepare(tmp_path)
    runtime = tmp_path / "data" / "runtime" / "ollama"
    exe = runtime / "0.40.21" / "ollama.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"x" * 100)
    infos = []
    monkeypatch.setattr(
        gui_mod.messagebox, "askyesno", lambda *a, **k: True
    )
    monkeypatch.setattr(
        gui_mod.messagebox,
        "showinfo",
        lambda title, message, **kwargs: infos.append((title, message)),
    )
    monkeypatch.setattr(gui_mod, "find_ollama", lambda *_a, **_k: None)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        cfg = json.loads(
            (tmp_path / "config.json").read_text(encoding="utf-8")
        )
        cfg["translation"]["ollama_exe"] = str(exe)
        (tmp_path / "config.json").write_text(
            json.dumps(cfg, ensure_ascii=False), encoding="utf-8"
        )
        app._refresh_components = lambda: None
        app._delete_ollama()
        assert not runtime.exists()
        updated = json.loads(
            (tmp_path / "config.json").read_text(encoding="utf-8")
        )
        assert updated["translation"]["ollama_exe"] == ""
        assert any(title == "删除完成" for title, _ in infos)
    finally:
        root.destroy()


def test_delete_ollama_models_removes_downloaded_files(
    tmp_path, monkeypatch
):
    prepare(tmp_path)
    models = tmp_path / "data" / "ollama" / "models"
    blob = models / "blobs" / "abc"
    blob.parent.mkdir(parents=True)
    blob.write_bytes(b"m" * 100)
    infos = []
    monkeypatch.setattr(
        gui_mod.messagebox, "askyesno", lambda *a, **k: True
    )
    monkeypatch.setattr(
        gui_mod.messagebox,
        "showinfo",
        lambda title, message, **kwargs: infos.append((title, message)),
    )
    monkeypatch.setattr(gui_mod, "ollama_running", lambda: False)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app._refresh_components = lambda: None
        app._delete_ollama_models()
        assert not models.exists()
        assert any(title == "删除完成" for title, _ in infos)
    finally:
        root.destroy()


def test_settings_app_saves_voice_filter_and_clears_room_voiceprint(
    tmp_path, monkeypatch
):
    import numpy as np

    prepare(tmp_path)
    vp_dir = tmp_path / "data" / "voiceprints"
    vp_dir.mkdir(parents=True)
    np.savez(
        vp_dir / "24481463.npz",
        raw=np.ones(4, dtype=np.float32),
        denoised=np.ones(4, dtype=np.float32),
    )
    monkeypatch.setattr(gui_mod.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(gui_mod.messagebox, "showinfo", lambda *a, **k: None)
    monkeypatch.setattr(gui_mod.messagebox, "showerror", lambda *a, **k: None)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert "已建库" in app.var_vp_status.get()
        app.var_vocal_sep.set(True)
        app.var_voiceprint.set(True)
        app.var_vp_threshold.set("0.52")
        app.save(quiet=True)
        assert app._collect() == app.original
        app._clear_current_voiceprint()
        assert "未采集" in app.var_vp_status.get()
    finally:
        root.destroy()
    ini_text = (tmp_path / "用户设置.ini").read_text(encoding="utf-8")
    assert "启用人声分离 = 是" in ini_text
    assert "启用声纹过滤 = 是" in ini_text
    assert "声纹相似度阈值 = 0.52" in ini_text
    cfg = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert cfg["voice_filter"]["enable_vocal_separation"] is True
    assert cfg["voice_filter"]["enable_voiceprint"] is True
    assert cfg["voice_filter"]["similarity_threshold"] == pytest.approx(0.52)
    assert not (vp_dir / "24481463.npz").exists()


def test_settings_app_has_voice_filter_controls(
    tmp_path, monkeypatch
):
    prepare(tmp_path)
    monkeypatch.setattr(
        gui_mod,
        "voice_filter_ready",
        lambda base_dir, require_loopback=False: (True, ""),
    )
    monkeypatch.setattr(
        gui_mod, "system_audio_ready", lambda: (True, "")
    )
    monkeypatch.setattr(gui_mod, "list_output_devices", lambda: [])
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        root.update_idletasks()
        texts = _widget_texts(app)
        for label in (
            "启用人声分离",
            "降噪音频送入识别",
            "启用主播声纹过滤",
            "声纹相似度阈值",
            "从当前直播间采集",
            "录制电脑声音（录播/切片）",
            "清除声纹",
            "取消采集",
            "系统声音试译",
            "开始系统声音试译",
            "刷新设备",
            "翻译前过滤",
        ):
            assert label in texts
        assert "系统声音试译（独立控制台窗口）" not in texts
        assert "翻译前过滤（省 token）" not in texts
        assert not any("；" in text for text in texts)
    finally:
        root.destroy()


def test_filter_tab_voice_panel_above_manual_and_wraps_when_narrow(
    tmp_path, monkeypatch
):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert int(app.vp_frame.grid_info()["row"]) < int(
            app.manual_frame.grid_info()["row"]
        )
        assert int(app.enroll_hint.cget("wraplength") or 0) > 0
        assert int(app.vp_status_label.cget("wraplength") or 0) > 0
        assert str(app.enroll_hint.cget("justify")) == "left"
        assert str(app.vp_status_label.cget("justify")) == "left"
        # 窄宽度下按钮排成两行，清除声纹按钮不会被裁切
        monkeypatch.setattr(
            app.enroll_btns, "winfo_width", lambda: 200
        )
        app._layout_enroll_buttons()
        assert int(app.btn_enroll_live.grid_info()["row"]) == 0
        assert int(app.btn_enroll_sys.grid_info()["row"]) == 0
        assert int(app.btn_clear_vp.grid_info()["row"]) == 1
    finally:
        root.destroy()


def test_start_system_audio_test_opens_new_console_window(
    tmp_path, monkeypatch
):
    prepare(tmp_path)
    (tmp_path / "系统声音试译.bat").write_text(
        "@echo off\n", encoding="utf-8"
    )
    calls = []

    class FakeProc:
        def __init__(self, cmd, **kwargs):
            self.cmd = cmd
            self.kwargs = kwargs
            self.pid = 4321
            calls.append(self)

        def poll(self):
            return None

    infos = []
    monkeypatch.setattr(gui_mod, "system_audio_ready", lambda: (True, ""))
    monkeypatch.setattr(gui_mod, "list_output_devices", lambda: [])
    monkeypatch.setattr(gui_mod.subprocess, "Popen", FakeProc)
    monkeypatch.setattr(
        gui_mod.messagebox,
        "showinfo",
        lambda title, message, **kwargs: infos.append((title, message)),
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app._bot_running = lambda: False
        app._test_audio_device_map = {
            "系统默认输出（自动跟随）": "",
            "耳机 (Y370 Stereo)": "耳机 (Y370 Stereo)",
        }
        app.var_test_audio_device.set("耳机 (Y370 Stereo)")
        app._start_system_audio_test()
        assert len(calls) == 1
        proc = calls[0]
        assert proc.cmd[:3] == [
            "cmd.exe",
            "/c",
            "系统声音试译.bat",
        ]
        assert "--base-dir" in proc.cmd
        assert str(tmp_path) in proc.cmd
        assert "--device" in proc.cmd
        assert "耳机 (Y370 Stereo)" in proc.cmd
        assert proc.kwargs["cwd"] == str(tmp_path)
        assert proc.kwargs["creationflags"] & getattr(
            gui_mod.subprocess, "CREATE_NEW_CONSOLE", 0x10
        )
        assert "stdout" not in proc.kwargs
        assert "控制台窗口" in app.var_test_audio_status.get()
        assert "控制台窗口" in app.status.cget("text")
        # 再次点击只提示窗口已打开，不重复启动
        app._start_system_audio_test()
        assert len(calls) == 1
        assert any(title == "试译窗口已打开" for title, _ in infos)
    finally:
        root.destroy()


def test_deferred_tabs_fast_startup_and_on_demand_realization(
    tmp_path, monkeypatch
):
    prepare(tmp_path)
    (tmp_path / "24481463术语表.txt").write_text("ミラ => Milu", encoding="utf-8")
    (tmp_path / "24481463不翻译台词.txt").write_text("含:石火", encoding="utf-8")
    monkeypatch.setattr(gui_mod.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(gui_mod.messagebox, "showinfo", lambda *a, **k: None)
    monkeypatch.setattr(gui_mod.messagebox, "showerror", lambda *a, **k: None)

    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path, defer_tabs=True)
        # 1. 首屏启动时仅构建了“运行”页，后 7 个页签均处于待构建状态，但 8 个页签标题齐全
        titles = [app.notebook.tab(t, "text") for t in app.notebook.tabs()]
        assert titles == ["运行", "弹幕", "识别", "翻译", "组件", "术语表", "过滤", "字幕"]
        assert len(app._pending_tabs) == 7
        assert app._defer_tab_job is None
        assert not hasattr(app, "glossary_text")
        # 未修改任何值时 _collect() 与 original 严格一致（不会误报“未应用”）
        assert app._collect() == app.original

        # 2. 用户立刻点击尚未构建的“术语表”页签时，按需即时构建并填入已加载文本
        app.notebook.select(5)
        app._on_notebook_tab_changed()
        assert hasattr(app, "glossary_text")
        assert app.glossary_text.get("1.0", "end-1c") == "ミラ => Milu"
        assert len(app._pending_tabs) == 6
        assert app._collect() == app.original

        # 3. 即使仍有页签未构建完，直接点“应用”也能完整落盘不丢数据
        app.var_interval_min.set("1.5")
        app.save(quiet=True)
        assert (tmp_path / "24481463不翻译台词.txt").read_text(
            encoding="utf-8"
        ) == "含:石火"

        # 4. 手动补齐剩余页签后，状态依然保持干净无脏标记
        while app._pending_tabs:
            app._build_next_deferred_tab()
        assert hasattr(app, "skip_text")
        assert app.skip_text.get("1.0", "end-1c") == "含:石火"
        assert app._collect() == app.original
    finally:
        root.destroy()


def test_deferred_tabs_build_only_when_clicked(tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path, defer_tabs=True)
        assert app._defer_tab_job is None
        assert len(app._pending_tabs) == 7
        # 不点击页签时，不进行任何后台构建
        root.update()
        assert len(app._pending_tabs) == 7
        assert not hasattr(app, "prompt_text")
        # 真实点击“翻译”页后，由 NotebookTabChanged 事件即时构建
        app.notebook.select(3)
        root.update()
        assert hasattr(app, "prompt_text")
        assert len(app._pending_tabs) == 6
        assert app._collect() == app.original
    finally:
        root.destroy()


def test_update_change_hint_only_probes_bot_after_change(tmp_path, monkeypatch):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        calls = []

        def fake_bot_running():
            calls.append(1)
            return False

        monkeypatch.setattr(app, "_bot_running", fake_bot_running)
        app._update_change_hint()
        # 没有任何未应用改动时，不应去碰 data/bot.lock
        assert calls == []
    finally:
        root.destroy()


def test_settings_gui_top_level_import_stays_light():
    import subprocess

    code = (
        "import sys; import tools.settings_gui; "
        "print(int('src.asr_setup' in sys.modules), "
        "int('src.components' in sys.modules), "
        "int('src.system_audio' in sys.modules), "
        "int('numpy' in sys.modules))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip().split() == ["0", "0", "0", "0"]


def test_system_audio_device_refresh_is_not_blocking_startup(
    tmp_path, monkeypatch
):
    import threading

    prepare(tmp_path)
    called = []
    release = threading.Event()

    def slow_list():
        called.append(threading.current_thread().name)
        release.wait(2)
        return ["耳机 (测试)"]

    monkeypatch.setattr(gui_mod, "list_output_devices", slow_list)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        # 构建首屏不应同步枚举音频设备
        assert called == []
        started = time.perf_counter()
        app._start_system_audio_devices_refresh()
        # 枚举在后台线程执行，主线程不会被 2 秒的阻塞拖住
        assert time.perf_counter() - started < 0.5
        release.set()
        deadline = time.time() + 3
        while "耳机 (测试)" not in app.test_audio_device_combo.cget("values"):
            root.update()
            assert time.time() < deadline
            time.sleep(0.02)
        assert called
        assert called[0] != threading.main_thread().name
        assert app._test_audio_device_map["耳机 (测试)"] == "耳机 (测试)"
    finally:
        release.set()
        root.destroy()


def test_settings_app_multiple_glossaries_edit_enable_and_save(
    tmp_path, monkeypatch
):
    prepare(tmp_path)
    monkeypatch.setattr(
        gui_mod.messagebox, "askyesno", lambda *a, **k: True
    )
    monkeypatch.setattr(
        gui_mod.messagebox, "showinfo", lambda *a, **k: None
    )
    monkeypatch.setattr(
        gui_mod.messagebox, "showerror", lambda *a, **k: None
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        app.glossary_text.insert("1.0", "ミラ => Milu\n")

        monkeypatch.setattr(
            gui_mod.simpledialog, "askstring", lambda *a, **k: "原神"
        )
        app._add_glossary()
        assert app._glossary_selected == "原神"
        assert app.glossary_text.get("1.0", "end-1c") == ""
        app.glossary_text.insert("1.0", "旅人 => 旅行者\n")

        monkeypatch.setattr(
            gui_mod.simpledialog, "askstring", lambda *a, **k: "星穹铁道"
        )
        app._add_glossary()
        app.glossary_text.insert("1.0", "開拓者 => 开拓者\n")
        # 关闭“星穹铁道”，其余两个保持启用
        app.var_glossary_enabled.set(False)
        app._on_glossary_enabled_toggle()

        collected = app._collect()
        assert "ミラ => Milu" in collected["glossary"]
        assert "旅人 => 旅行者" in collected["glossary"]
        assert "開拓者" not in collected["glossary"]
        assert collected["glossary"] != app.original["glossary"]

        # 切到第一个术语表时编辑区显示对应内容
        app.glossary_listbox.selection_clear(0, "end")
        app.glossary_listbox.selection_set(0)
        app._on_glossary_select()
        assert app._glossary_selected == "常用术语"
        assert app.glossary_text.get("1.0", "end-1c") == "ミラ => Milu\n"

        app.save(quiet=True)
    finally:
        root.destroy()

    from src import glossaries as gl

    entries = gl.load_glossaries(tmp_path, 24481463)
    assert [e["name"] for e in entries] == ["常用术语", "原神", "星穹铁道"]
    assert [e["enabled"] for e in entries] == [True, True, False]
    assert (tmp_path / "24481463术语表.txt").read_text(
        encoding="utf-8"
    ) == "ミラ => Milu\n"


def test_settings_app_delete_glossary(tmp_path, monkeypatch):
    prepare(tmp_path)
    from src import glossaries as gl

    gl.save_glossaries(
        tmp_path,
        24481463,
        [
            {"name": "常用术语", "enabled": True, "content": "ミラ => Milu"},
            {"name": "原神", "enabled": True, "content": "旅人 => 旅行者"},
        ],
    )
    monkeypatch.setattr(
        gui_mod.messagebox, "askyesno", lambda *a, **k: True
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert len(app._glossaries) == 2
        # 选中并删除“原神”
        app.glossary_listbox.selection_clear(0, "end")
        app.glossary_listbox.selection_set(1)
        app._on_glossary_select()
        assert app._glossary_selected == "原神"
        app._delete_glossary()
        assert [e["name"] for e in app._glossaries] == ["常用术语"]
        assert app._glossary_selected == "常用术语"
        assert "ミラ => Milu" in app.glossary_text.get("1.0", "end-1c")
        app.save(quiet=True)
    finally:
        root.destroy()
    entries = gl.load_glossaries(tmp_path, 24481463)
    assert [e["name"] for e in entries] == ["常用术语"]


def test_glossary_guide_spec_and_wrapping_setup(tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        texts = _widget_texts(app)
        assert any(
            "日文可写罗马音" in text and "启用" in text and "注释" in text
            for text in texts
        )
        # 初始换行宽度应足够完整显示一行，而不是一创建就被压窄
        assert int(app.room_hint.cget("wraplength") or 0) >= 1000
        assert int(app.test_audio_status_label.cget("wraplength") or 0) >= 1000
        assert int(app.glossary_spec_hint.cget("wraplength") or 0) >= 1000
        # 分组标题用可换行 LabelWidget，初始保持单行完整宽度
        vp_frame = app.vp_frame
        title_name = str(vp_frame.cget("labelwidget"))
        assert title_name
        title_label = root.nametowidget(title_name)
        assert title_label.cget("text") == "主播音色与人声过滤（防 BGM / 游戏 NPC / 唱歌）"
        assert int(title_label.cget("wraplength") or 0) >= 1000
        from tkinter import font as _tkfont
        _f = _tkfont.Font(root=root, font=title_label.cget("font"))
        assert _f.actual("weight") == "bold"
        # 模拟容器变窄：自适应换行宽度应下降
        app.room_hint._adaptive_wrap_update(
            type("Event", (), {"width": 320})()
        )
        assert int(app.room_hint.cget("wraplength")) <= 320
        assert int(app.room_hint.cget("wraplength")) > 0
    finally:
        root.destroy()


def test_settings_app_rename_glossary(tmp_path, monkeypatch):
    prepare(tmp_path)
    from src import glossaries as gl

    gl.save_glossaries(
        tmp_path,
        24481463,
        [
            {"name": "常用术语", "enabled": True, "content": "ミラ => Milu"},
            {"name": "原神", "enabled": True, "content": "旅人 => 旅行者"},
        ],
    )
    warnings = []
    monkeypatch.setattr(
        gui_mod.messagebox, "askyesno", lambda *a, **k: True
    )
    monkeypatch.setattr(
        gui_mod.messagebox, "showwarning",
        lambda title, msg, **k: warnings.append((title, msg)),
    )
    calls = []

    def fake_askstring(title, prompt, **kwargs):
        calls.append(kwargs.get("initialvalue"))
        return "常用术语改名"

    monkeypatch.setattr(gui_mod.simpledialog, "askstring", fake_askstring)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert app._glossary_selected == "常用术语"
        app._rename_glossary()
        assert calls == ["常用术语"]
        assert app._glossary_selected == "常用术语改名"
        assert [e["name"] for e in app._glossaries] == [
            "常用术语改名",
            "原神",
        ]
        assert app.glossary_text.get("1.0", "end-1c") == "ミラ => Milu"
        assert "常用术语改名" in app.glossary_listbox.get(0, "end")[0]
        # 改成已存在的名称会被拒绝
        monkeypatch.setattr(
            gui_mod.simpledialog, "askstring", lambda *a, **k: "原神"
        )
        app._rename_glossary()
        assert warnings
        assert [e["name"] for e in app._glossaries] == [
            "常用术语改名",
            "原神",
        ]
        app.save(quiet=True)
    finally:
        root.destroy()
    entries = gl.load_glossaries(tmp_path, 24481463)
    assert [e["name"] for e in entries] == ["常用术语改名", "原神"]
    assert entries[0]["content"] == "ミラ => Milu"


def test_settings_uses_apply_text_and_concise_manual_skip_guide(tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        texts = _widget_texts(app)
        assert not any(text.strip() == "保存" for text in texts)
        assert any(text.strip() == "应用" for text in texts)
        guide = next(
            text
            for text in texts
            if "普通行整句跳过" in text and "白名单" in text
        )
        assert guide.startswith("格式：")
        assert "格式如下" not in guide
        assert "匹配：" in guide
        assert "注释：" in guide
    finally:
        root.destroy()


def _find_button_by_text(widget, text):
    try:
        current = str(widget.cget("text"))
    except (tkinter.TclError, AttributeError):
        current = ""
    if current == text:
        return widget
    for child in widget.winfo_children():
        found = _find_button_by_text(child, text)
        if found is not None:
            return found
    return None


def test_subtitle_button_requires_runtime_before_toggle(tmp_path, monkeypatch):
    prepare(tmp_path)
    prompts = []
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.showinfo",
        lambda *args, **kwargs: prompts.append((args, kwargs)),
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        button = app.subtitle_button
        assert button.cget("text") == "字幕"
        start_button = _find_button_by_text(app, "启动")
        assert start_button is not None
        assert _find_button_by_text(app, "启动机器人") is None
        assert int(button.grid_info()["column"]) < int(
            start_button.grid_info()["column"]
        )
        assert str(button.cget("style")) == "TButton"
        assert not (tmp_path / "data" / "桌面字幕.json").exists()

        button.invoke()
        assert len(prompts) == 1
        prompt_text = prompts[0][0][1]
        assert "系统声音试译" in prompt_text
        assert "未登录" in prompt_text
        assert not (tmp_path / "data" / "桌面字幕.json").exists()
        assert str(button.cget("style")) == "TButton"
    finally:
        root.destroy()


def test_subtitle_button_toggles_solid_and_hollow_when_running(
    tmp_path, monkeypatch
):
    prepare(tmp_path)
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.showinfo",
        lambda *args, **kwargs: None,
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        monkeypatch.setattr(
            app, "_subtitle_runtime_running", lambda: True
        )
        button = app.subtitle_button
        button.invoke()
        data = json.loads(
            (tmp_path / "data" / "桌面字幕.json").read_text(
                encoding="utf-8"
            )
        )
        assert data["enabled"] is True
        assert str(button.cget("style")) == "Primary.TButton"
        assert "已开启" in app.status.cget("text")

        button.invoke()
        data = json.loads(
            (tmp_path / "data" / "桌面字幕.json").read_text(
                encoding="utf-8"
            )
        )
        assert data["enabled"] is False
        assert str(button.cget("style")) == "TButton"
        assert "已关闭" in app.status.cget("text")
    finally:
        root.destroy()


def test_subtitle_button_hollow_when_runtime_stopped_even_if_flag_set(
    tmp_path, monkeypatch
):
    prepare(tmp_path)
    from src.desktop_subtitle import set_enabled

    set_enabled(tmp_path, True)
    prompts = []
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.showinfo",
        lambda *args, **kwargs: prompts.append(args),
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert str(app.subtitle_button.cget("style")) == "TButton"
        app.subtitle_button.invoke()
        assert len(prompts) == 1
        data = json.loads(
            (tmp_path / "data" / "桌面字幕.json").read_text(
                encoding="utf-8"
            )
        )
        assert data["enabled"] is False
    finally:
        root.destroy()


def test_subtitle_runtime_detects_system_audio_lock(tmp_path):
    prepare(tmp_path)
    from src.lock import SingleInstanceLock

    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        lock_path = tmp_path / "data" / "system_audio_test.lock"
        assert app._subtitle_runtime_running() is False
        lock = SingleInstanceLock(lock_path)
        assert lock.acquire() is True
        try:
            assert app._subtitle_runtime_running() is True
        finally:
            lock.release()
        assert app._subtitle_runtime_running() is False
    finally:
        root.destroy()


def test_subtitle_settings_tab_defaults_and_save_preserves_runtime(
    tmp_path, monkeypatch
):
    prepare(tmp_path)
    from src import desktop_subtitle as ds

    ds.save_settings(
        tmp_path,
        {
            **ds.DEFAULT_SETTINGS,
            "enabled": True,
            "window_x": 123,
            "window_y": 456,
        },
    )
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.showinfo",
        lambda *a, **k: None,
    )
    monkeypatch.setattr(
        "tools.settings_gui.messagebox.askyesno",
        lambda *a, **k: True,
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        idx = [
            app.notebook.tab(t, "text") for t in app.notebook.tabs()
        ].index("字幕")
        app.notebook.select(idx)
        app._on_notebook_tab_changed()
        assert hasattr(app, "subtitle_panel")
        panel = app.subtitle_panel
        assert panel.var_sentences.get() == "1"
        assert panel.var_width.get() == "1000"
        assert panel.var_spacing.get() == "8"
        assert panel.var_bg_color.get() == "#000000"
        assert panel.var_bg_opacity.get() == "78"
        assert panel.var_auto_hide.get() == "0"
        assert panel.var_click_through.get() is False
        assert panel._line_vars["original"]["size"].get() == "24"
        assert panel._line_vars["original"]["color"].get() == "#FFFFFF"
        assert panel._line_vars["original"]["bold"].get() is False
        assert panel._line_vars["translation"]["size"].get() == "28"
        assert panel._line_vars["translation"]["color"].get() == "#FFD700"
        assert panel._line_vars["translation"]["bold"].get() is True
        texts = _widget_texts(app)
        for label in (
            "窗口",
            "原文行",
            "译文行",
            "背景颜色",
            "背景不透明度",
            "鼠标穿透",
            "恢复默认样式",
        ):
            assert label in texts

        panel.var_sentences.set("2")
        panel.var_width.set("1200")
        panel.var_bg_color.set("#112233")
        panel.var_bg_opacity.set("50")
        panel._line_vars["translation"]["size"].set("30")
        panel._line_vars["translation"]["bold"].set(False)
        panel._line_vars["original"]["enabled"].set(False)
        assert app._collect() != app.original
        assert "subtitle" in app._collect()

        app.save(quiet=True)
        assert app._collect() == app.original
    finally:
        root.destroy()
    saved = ds.load_settings(tmp_path)
    assert saved["enabled"] is True
    assert saved["window_x"] == 123
    assert saved["window_y"] == 456
    assert saved["sentences"] == 2
    assert saved["window_width"] == 1200
    assert saved["bg_color"] == "#112233"
    assert saved["bg_opacity"] == round(50 / 100 * 255)
    lines = {line["type"]: line for line in saved["lines"]}
    assert lines["translation"]["font_size"] == 30
    assert lines["translation"]["bold"] is False
    assert lines["original"]["enabled"] is False


def test_subtitle_panel_reset_defaults_keeps_enabled_and_position(tmp_path):
    prepare(tmp_path)
    from src import desktop_subtitle as ds

    ds.save_settings(
        tmp_path,
        {
            **ds.DEFAULT_SETTINGS,
            "enabled": True,
            "window_x": 10,
            "window_y": 20,
            "sentences": 4,
            "window_width": 600,
            "bg_color": "#123456",
            "lines": [
                {
                    **ds.DEFAULT_LINES[0],
                    "font_size": 12,
                    "bold": True,
                },
                {**ds.DEFAULT_LINES[1], "enabled": False},
            ],
        },
    )
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        idx = [
            app.notebook.tab(t, "text") for t in app.notebook.tabs()
        ].index("字幕")
        app.notebook.select(idx)
        app._on_notebook_tab_changed()
        panel = app.subtitle_panel
        panel.reset_defaults()
        collected = panel.collect_settings()
        assert collected["enabled"] is True
        assert collected["window_x"] == 10
        assert collected["window_y"] == 20
        assert collected["sentences"] == 1
        assert collected["window_width"] == 1000
        assert collected["bg_color"] == "#000000"
        assert collected["bg_opacity"] == 200
        lines = {line["type"]: line for line in collected["lines"]}
        assert lines["original"]["font_size"] == 24
        assert lines["original"]["bold"] is False
        assert lines["translation"]["bold"] is True
        assert lines["translation"]["enabled"] is True
    finally:
        root.destroy()


def test_subtitle_runtime_toggle_does_not_mark_form_dirty(tmp_path):
    prepare(tmp_path)
    from src.desktop_subtitle import set_enabled

    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        idx = [
            app.notebook.tab(t, "text") for t in app.notebook.tabs()
        ].index("字幕")
        app.notebook.select(idx)
        app._on_notebook_tab_changed()
        set_enabled(tmp_path, True)
        assert app._collect() == app.original
    finally:
        root.destroy()


def test_audio_test_start_button_is_solid_primary(tmp_path):
    prepare(tmp_path)
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = SettingsApp(root, base_dir=tmp_path)
        assert (
            str(app.btn_audio_test_start.cget("style")) == "Primary.TButton"
        )
    finally:
        root.destroy()
