# -*- coding: utf-8 -*-
"""BiliLiveAutoTL 设置窗口。

双击 DanmakuBot.bat 启动；只读写真实配置文件，不碰 .example 模板。
"""

from __future__ import annotations

import copy
import importlib
import json
import math
import os
import queue
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import ui_theme  # noqa: E402
from src.app_info import (  # noqa: E402
    RELEASES_URL,
    UpdateCheckError,
    check_for_update,
    read_version,
    version_label,
)
from src.audio_profile import (  # noqa: E402
    delete_profile,
    load_profile,
    save_profile,
)
from src.config import DEFAULTS  # noqa: E402
from src.window_placement import (  # noqa: E402
    SYSTEM_AUDIO_CONSOLE_KEY,
    enumerate_monitors,
    hidden_console_startup_info,
    load_window_rect,
    parse_tk_geometry,
    placement_from_rect,
    placement_path,
    save_placement,
)
from src.dpapi import DpapiError  # noqa: E402
from src.desktop_subtitle import (  # noqa: E402
    load_settings as load_desktop_subtitle,
    normalize_settings as normalize_desktop_subtitle,
    save_settings as save_desktop_subtitle,
    set_enabled as set_desktop_subtitle_enabled,
)
from src.hot_reload import hot_path, write_hot  # noqa: E402
from src.lock import SingleInstanceLock  # noqa: E402
from src.model_schemes import (  # noqa: E402
    DEFAULT_LOCAL_MODEL,
    LOCAL_API_BASE,
    SchemeError,
    add_local_scheme,
    ensure_scheme_store,
    load_scheme_store,
    new_scheme_id,
    normalize_scheme,
    save_scheme_store,
    scheme_key,
    validate_scheme,
)
from src.room_history import (  # noqa: E402
    MAX_HISTORY,
    add_room,
    history_path,
    load_history,
    normalize_rooms,
    remove_room,
    rooms_from_glossaries,
)
from src.running_state import read_running_state  # noqa: E402
from src.secret_store import write_scheme_key  # noqa: E402
from src.settings_store import (  # noqa: E402
    SettingsError,
    ensure_file,
    parse_settings,
    prompt_path,
    prompt_value,
    read_account,
    read_ini,
    read_repeat_guard,
    read_text,
    read_timeouts,
    update_ini,
    write_api_key,
    write_repeat_guard,
    write_skip_lines,
    write_text,
    write_timeouts,
    write_voice_filter,
)
from src.glossaries import (  # noqa: E402
    DEFAULT_GLOSSARY_NAME,
    combine_enabled,
    delete_glossaries,
    has_glossary_data,
    legacy_path as glossary_legacy_path,
    load_glossaries,
    normalize_entries,
    save_glossaries,
    store_path as glossary_store_path,
    validate_glossary_name,
)
from src.skip_lines import (  # noqa: E402
    delete_repeat_state,
    repeat_state_path,
)

# 首屏不需要的重型模块/符号：只有真正打开组件页或执行对应操作时才导入，
# 避免启动时加载 httpx、numpy、urllib、asyncio 等拖慢设置窗口。
_LAZY_IMPORTS: dict[str, tuple[str, str]] = {
    # src.asr_setup
    "asr_install_state": ("src.asr_setup", "asr_install_state"),
    "asr_model_path": ("src.asr_setup", "asr_model_path"),
    "asr_model_status": ("src.asr_setup", "asr_model_status"),
    "asr_runtime_info": ("src.asr_setup", "asr_runtime_info"),
    "detect_nvidia_gpus": ("src.asr_setup", "detect_nvidia_gpus"),
    "update_config_asr_paths": ("src.asr_setup", "update_config_asr_paths"),
    # src.components
    "check_ffmpeg_update": ("src.components", "check_ffmpeg_update"),
    "load_manifest_merged": ("src.components", "load_manifest_merged"),
    "managed_ffmpeg": ("src.components", "managed_ffmpeg"),
    # src.ollama_setup
    "DEFAULT_MODELS_DIR": ("src.ollama_setup", "DEFAULT_MODELS_DIR"),
    "find_ollama": ("src.ollama_setup", "find_ollama"),
    "hardware_info": ("src.ollama_setup", "hardware_info"),
    "installed_models": ("src.ollama_setup", "installed_models"),
    "load_model_catalog": ("src.ollama_setup", "load_model_catalog"),
    "ollama_models_dirs": ("src.ollama_setup", "ollama_models_dirs"),
    "ollama_running": ("src.ollama_setup", "ollama_running"),
    "ollama_version": ("src.ollama_setup", "ollama_version"),
    "recommend_models": ("src.ollama_setup", "recommend_models"),
    "remove_managed_ollama": ("src.ollama_setup", "remove_managed_ollama"),
    "remove_ollama_models": ("src.ollama_setup", "remove_ollama_models"),
    "runtime_dir": ("src.ollama_setup", "runtime_dir"),
    "update_config_ollama": ("src.ollama_setup", "update_config_ollama"),
    # src.qwen_setup
    "QWEN4_API_BASE": ("src.qwen_setup", "QWEN4_API_BASE"),
    "QWEN4_MODEL_ID": ("src.qwen_setup", "QWEN4_MODEL_ID"),
    "QWEN4_REQUIRED_FREE_BYTES": ("src.qwen_setup", "QWEN4_REQUIRED_FREE_BYTES"),
    "QWEN4_SCHEME_ID": ("src.qwen_setup", "QWEN4_SCHEME_ID"),
    "QWEN4_SCHEME_NAME": ("src.qwen_setup", "QWEN4_SCHEME_NAME"),
    "check_qwen4_hardware": ("src.qwen_setup", "check_qwen4_hardware"),
    "choose_qwen4_install_dir": ("src.qwen_setup", "choose_qwen4_install_dir"),
    "configure_qwen4": ("src.qwen_setup", "configure_qwen4"),
    "directory_size": ("src.qwen_setup", "directory_size"),
    "qwen4_status": ("src.qwen_setup", "qwen4_status"),
    "remove_qwen4": ("src.qwen_setup", "remove_qwen4"),
    # src.python_runtime
    "find_python312": ("src.python_runtime", "find_python312"),
    "python_status": ("src.python_runtime", "python_status"),
    # src.stream_source
    "ffmpeg_version": ("src.stream_source", "ffmpeg_version"),
    "resolve_ffmpeg": ("src.stream_source", "resolve_ffmpeg"),
    # src.system_audio / src.voice_filter / src.voiceprint_enroll
    "list_output_devices": ("src.system_audio", "list_output_devices"),
    "system_audio_ready": ("src.system_audio", "system_audio_ready"),
    "voice_filter_ready": ("src.voice_filter", "voice_filter_ready"),
    "delete_voiceprint": ("src.voiceprint_enroll", "delete_voiceprint"),
    "voiceprint_info": ("src.voiceprint_enroll", "voiceprint_info"),
}

_COMPONENT_LAZY_KEYS = (
    "asr_install_state",
    "asr_model_path",
    "asr_model_status",
    "asr_runtime_info",
    "detect_nvidia_gpus",
    "update_config_asr_paths",
    "check_ffmpeg_update",
    "load_manifest_merged",
    "managed_ffmpeg",
    "DEFAULT_MODELS_DIR",
    "find_ollama",
    "hardware_info",
    "installed_models",
    "load_model_catalog",
    "ollama_models_dirs",
    "ollama_running",
    "ollama_version",
    "recommend_models",
    "remove_managed_ollama",
    "remove_ollama_models",
    "runtime_dir",
    "update_config_ollama",
    "QWEN4_API_BASE",
    "QWEN4_MODEL_ID",
    "QWEN4_REQUIRED_FREE_BYTES",
    "QWEN4_SCHEME_ID",
    "QWEN4_SCHEME_NAME",
    "check_qwen4_hardware",
    "choose_qwen4_install_dir",
    "configure_qwen4",
    "directory_size",
    "qwen4_status",
    "remove_qwen4",
    "find_python312",
    "python_status",
    "ffmpeg_version",
    "resolve_ffmpeg",
)

_SYSTEM_AUDIO_LAZY_KEYS = ("list_output_devices", "system_audio_ready")
_VOICE_LAZY_KEYS = (
    "voice_filter_ready",
    "delete_voiceprint",
    "voiceprint_info",
)


def __getattr__(name: str):
    target = _LAZY_IMPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod_name, attr_name = target
    value = getattr(importlib.import_module(mod_name), attr_name)
    globals()[name] = value
    return value


def _ensure_lazy_imports(keys) -> None:
    g = globals()
    for key in keys:
        if key not in g:
            mod_name, attr_name = _LAZY_IMPORTS[key]
            g[key] = getattr(importlib.import_module(mod_name), attr_name)


def _ensure_component_imports() -> None:
    """首次进入组件页刷新/操作或检查千问方案前，将延迟符号载入 globals()。"""
    _ensure_lazy_imports(_COMPONENT_LAZY_KEYS)


def _ensure_system_audio_imports() -> None:
    _ensure_lazy_imports(_SYSTEM_AUDIO_LAZY_KEYS)


def _ensure_voice_imports() -> None:
    _ensure_lazy_imports(_VOICE_LAZY_KEYS)


_GLOSSARY_SPEC_TEXT = (
    "格式：每行一条“日文 => 中文”或“日文 中文”，中文写在右侧。"
    "日文可写罗马音、假名或汉字。\n"
    "注释：以 # 开头的行为注释，空行忽略。\n"
    "多术语表：不同游戏或场景分别新建术语表，勾选“启用当前术语表”后生效，"
    "可同时启用多个，按列表顺序合并加入提示词。"
)

_TRUE = {"是", "true", "1", "yes", "on", "开"}
_FALSE = {"否", "false", "0", "no", "off", "关"}
_FONT = ("Microsoft YaHei UI", 10)
_HINT_FONT = ("Microsoft YaHei UI", 9)
_MODE_ADAPTIVE = "自适应（推荐）"
_MODE_FIXED = "固定百分比"
_MODE_LABELS = {"adaptive": _MODE_ADAPTIVE, "fixed": _MODE_FIXED}
_LABEL_MODES = {label: mode for mode, label in _MODE_LABELS.items()}
_FIXED_MODE_TEXT = {"固定", "fixed", "百分比", "percent"}
_SCHEME_TYPE_LABELS = {
    "openai": "OpenAI 兼容（云端/自建）",
    "ollama": "本地 Ollama",
}
_LABEL_SCHEME_TYPES = {
    label: kind for kind, label in _SCHEME_TYPE_LABELS.items()
}
_THINKING_LABELS = {
    "auto": "自动识别供应商（推荐）",
    "deepseek": "DeepSeek 风格（DeepSeek/火山/GLM）",
    "qwen": "千问风格（百炼/硅基流动）",
    "vllm": "vLLM 风格（自部署）",
    "openai": "reasoning_effort=none（OpenAI/Grok）",
    "off": "不发送（模型本身不思考）",
}
_LABEL_THINKING = {
    label: style for style, label in _THINKING_LABELS.items()
}


def _hint_label(
    parent: tk.Misc,
    text: str = "",
    *,
    color: str | None = None,
    pad: int = 26,
    **kwargs,
) -> ui_theme.HintBox:
    """统一说明文字：浅蓝直角信息框，宽度跟随父容器自动换行。"""
    return ui_theme.HintBox(
        parent,
        text=text,
        color=ui_theme.INFO_TEXT if color is None else color,
        pad=pad,
        **kwargs,
    )


def _inline_hint(parent: tk.Misc, text: str, **kwargs) -> ttk.Label:
    """跟在控件右侧的小号灰色说明文字（不带括号、不加框）。"""
    kwargs.setdefault("wraplength", 4000)
    kwargs.setdefault("justify", "left")
    return ttk.Label(
        parent,
        text=text,
        foreground=ui_theme.MUTED,
        font=_HINT_FONT,
        **kwargs,
    )


def _label_font_spec(label: ttk.Label):
    try:
        spec = label.cget("font")
    except tk.TclError:
        spec = ""
    if spec:
        return spec
    style_name = ""
    try:
        style_name = str(label.cget("style") or "")
    except tk.TclError:
        pass
    try:
        spec = ttk.Style(label).lookup(style_name or "TLabel", "font")
    except tk.TclError:
        spec = ""
    return spec or _FONT


def _render_adaptive_label(label: ttk.Label, text=None, **kwargs) -> None:
    if text is not None:
        label._wrap_raw_text = str(text or "")
    raw = str(getattr(label, "_wrap_raw_text", "") or "")
    wrap = int(getattr(label, "_wrap_width", 0) or 0)
    font_spec = getattr(label, "_wrap_font_spec", None) or _label_font_spec(
        label
    )
    options = dict(kwargs)
    if wrap > 1:
        options["text"] = ui_theme.wrap_text_pixels(
            raw, label, font_spec, wrap
        )
        options["wraplength"] = wrap
    else:
        options["text"] = raw
        options["wraplength"] = 4000
    try:
        label.configure(**options)
    except tk.TclError:
        pass


def _set_adaptive_label_text(label: ttk.Label, text, **kwargs) -> None:
    if hasattr(label, "_wrap_raw_text"):
        _render_adaptive_label(label, str(text or ""), **kwargs)
    else:
        try:
            label.configure(text=str(text or ""), **kwargs)
        except tk.TclError:
            pass


def _bind_adaptive_wrap(
    label: ttk.Label,
    container: tk.Misc,
    siblings=(),
    *,
    minimum: int = 80,
    padding: int = 16,
    textvar=None,
) -> None:
    """容器宽度变化时按像素手动换行，先完整单行显示，窄窗口再折行。"""
    siblings = tuple(siblings)
    last_width = [0]
    label._wrap_font_spec = _label_font_spec(label)
    label._wrap_width = 0
    if textvar is not None:
        try:
            label.configure(textvariable="")
        except tk.TclError:
            pass
        label._wrap_raw_text = str(textvar.get())

        def on_var_change(*_args) -> None:
            _render_adaptive_label(label, str(textvar.get()))

        textvar.trace_add("write", on_var_change)
    else:
        try:
            label._wrap_raw_text = str(label.cget("text") or "")
        except tk.TclError:
            label._wrap_raw_text = ""
    try:
        label.configure(text=label._wrap_raw_text, wraplength=4000)
    except tk.TclError:
        pass

    def update(event=None) -> None:
        try:
            width = (
                int(event.width)
                if event is not None
                else int(container.winfo_width())
            )
            if width <= 1 or abs(width - last_width[0]) < 4:
                return
            last_width[0] = width
            used = padding + sum(
                max(1, int(widget.winfo_reqwidth())) for widget in siblings
            )
            wrap = max(minimum, width - used)
            if int(getattr(label, "_wrap_width", 0) or 0) != wrap:
                label._wrap_width = wrap
                _render_adaptive_label(label)
        except (tk.TclError, ValueError):
            return

    label._adaptive_wrap_update = update
    container.bind("<Configure>", update, add="+")
    try:
        container.after_idle(update)
    except (tk.TclError, AttributeError):
        pass


def _titled_frame(parent: tk.Misc, text: str = "", *, padding: int = 8):
    """分组框：标题加粗并支持按像素折行，宽窗口单行显示，窄窗口自动换行。"""
    frame = ttk.LabelFrame(parent, padding=padding)
    title_font = (ui_theme.FONT_FAMILY, 10, "bold")
    title = ttk.Label(
        frame,
        text=text,
        font=title_font,
        foreground=ui_theme.TEXT,
        anchor="w",
        justify="left",
        wraplength=4000,
    )
    frame.configure(labelwidget=title)
    frame._title_label = title
    title._wrap_font_spec = title_font
    title._wrap_raw_text = str(text or "")
    frame._title_wrap_width = 0
    last_width = [0]

    def update(event=None) -> None:
        try:
            width = (
                int(event.width)
                if event is not None
                else int(frame.winfo_width())
            )
            if width <= 4 or abs(width - last_width[0]) < 4:
                return
            last_width[0] = width
            wrap = max(120, width - 2 * padding - 8)
            if frame._title_wrap_width != wrap:
                frame._title_wrap_width = wrap
                displayed = ui_theme.wrap_text_pixels(
                    title._wrap_raw_text, title, title_font, wrap
                )
                title.configure(text=displayed, wraplength=wrap)
        except (tk.TclError, ValueError):
            return

    frame._title_wrap_update = update
    frame.bind("<Configure>", update, add="+")
    try:
        frame.after_idle(update)
    except (tk.TclError, AttributeError):
        pass
    return frame


def _parse_bool(value, default: bool = True) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value or "").strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    return default


def _safe_float(value, default: float) -> float:
    text = str(value).strip()
    if text.endswith(("%", "％")):
        text = text[:-1].strip()
    try:
        number = float(text)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return number


def _fmt_number(value: float) -> str:
    return f"{value:g}"


def _round_percent(value: float) -> int:
    return int(math.floor(float(value) + 0.5))


def _enable_dpi_awareness() -> None:
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass


def open_release_page() -> None:
    webbrowser.open(RELEASES_URL)


def _set_window_icon(root: tk.Tk, base_dir: Path = ROOT) -> None:
    icon = Path(base_dir) / "assets" / "app.ico"
    if not icon.exists():
        return
    try:
        root.iconbitmap(default=str(icon))
    except tk.TclError:
        pass


class SettingsApp(ttk.Frame):
    def __init__(
        self, master, base_dir: Path = ROOT, *, defer_tabs: bool = False
    ):
        super().__init__(master, padding=12)
        self.root = master
        ui_theme.apply_theme(self.root)
        self.configure(style="App.TFrame")
        self.base_dir = Path(base_dir)
        self._defer_tabs = bool(defer_tabs)
        self._pending_tabs: list[tuple[tk.Widget, bool, object]] = []
        self._defer_tab_job = None
        self._frame_bg = (
            ttk.Style(self).lookup("TFrame", "background")
            or ui_theme.CONTENT_BG
        )
        self._prompt_buf = ""
        self._glossary_buf = ""
        self._skip_buf = ""
        self.ini_path = self.base_dir / "用户设置.ini"
        self.config_path = self.base_dir / "config.json"
        self.prompt_path = self.base_dir / "提示词.txt"
        self.glossary_path = self.base_dir / "术语表.txt"
        self.glossary_room_id = 0
        self.glossary_drafts: dict[int, list[dict]] = {}
        self._glossaries: list[dict] = []
        self._glossary_selected = ""
        self.skip_room_id = 0
        self.skip_path = self.base_dir / "0不翻译台词.txt"
        self.skip_drafts: dict[int, str] = {}
        self.global_audio: dict[str, str] = {}
        self.history_path = history_path(self.base_dir)
        self.audio_status_path = self.base_dir / "data" / "audio_status.json"
        self.room_history: list[int] = []
        self.room_switch_job = None
        self.loading = False
        self._scroll_targets: list[tuple[tk.Canvas, ttk.Frame]] = []
        self.prompt_is_literal = False
        self.original: dict = {}
        self.load_ok = False
        self.login_process = None
        self.bot_process = None
        self.probe_process = None
        self.probe_job = None
        self.probe_started = 0.0
        self.probe_seconds = 0
        self.enroll_process = None
        self.enroll_queue: queue.Queue = queue.Queue()
        self.enroll_job = None
        self.audio_test_process = None
        self._test_audio_device_map: dict[str, str] = {}
        self._audio_devices_queue: queue.Queue = queue.Queue()
        self._audio_devices_job = None
        self._audio_devices_start_job = None
        self._audio_devices_loading = False
        self._vp_status_queue: queue.Queue = queue.Queue()
        self._vp_status_job = None
        self._vp_status_start_job = None
        self._vp_status_token = 0
        self._change_hint_job = None
        self._change_hint_active = False
        self._poll_hint_timer = None
        self._placement_path = placement_path(self.base_dir)
        self._placement_job = None
        self._last_normal_rect = None
        self.root.bind(
            "<Configure>", self._on_window_configure, add="+"
        )
        # 机器人运行时显示实际生效的值；应用时未改动的字段仍保留文件里的目标值。
        self._running_view = False
        self._applying_running = False
        self._pending_view: dict | None = None
        self._displayed_view: dict | None = None
        self._overridden_keys: set[str] = set()
        self._running_translation = False
        self._pending_schemes: list | None = None
        self._pending_keys: dict | None = None
        self._pending_active = ""
        self._update_check_running = False

        try:
            self.option_add("*Font", _FONT)
        except tk.TclError:
            pass

        self._build_variables()
        self._build_ui()
        self.pack(fill="both", expand=True)
        self.load()
        self._bind_change_hints()
        # 非首屏页签只在用户首次点击时构建，避免窗口显示后在后台抢主线程。
        self._change_hint_job = None
        self._poll_hint_timer = self.after(3000, self._poll_change_hint)

    # ---------------------------------------------------------------- 变量
    def _build_variables(self) -> None:
        danmaku = DEFAULTS["danmaku"]
        self.var_room = tk.StringVar(value=str(DEFAULTS["room_id"]))
        self.var_dry = tk.BooleanVar(value=bool(DEFAULTS["dry_run"]))
        self.var_preload_asr = tk.BooleanVar(
            value=bool(DEFAULTS["preload_asr"])
        )
        self.var_stay_after_live = tk.BooleanVar(
            value=bool(DEFAULTS["keep_waiting"])
        )
        self.var_shutdown_after_live = tk.BooleanVar(
            value=bool(DEFAULTS["shutdown_after_live"])
        )
        self.var_wait_minutes = tk.StringVar(
            value=str(DEFAULTS["max_wait_for_live_seconds"] // 60)
        )
        self.var_poll_seconds = tk.StringVar(
            value=str(DEFAULTS["poll_interval_seconds"])
        )
        self.var_interval_min = tk.StringVar(
            value=_fmt_number(danmaku["send_interval_min_seconds"])
        )
        self.var_interval_max = tk.StringVar(
            value=_fmt_number(danmaku["send_interval_max_seconds"])
        )
        self.var_prefix = tk.StringVar(value=danmaku["prefix"])
        self.var_suffix = tk.StringVar(value=danmaku["suffix"])
        self.var_max_len = tk.StringVar(value=str(danmaku["max_length"]))
        self.var_min_len = tk.StringVar(value=str(danmaku["min_length"]))
        self.var_strip = tk.BooleanVar(value=bool(danmaku["strip_period"]))
        self.var_repeat_enabled = tk.BooleanVar(
            value=bool(danmaku.get("repeat_guard_enabled", True))
        )
        self.var_repeat_min_len = tk.StringVar(
            value=str(danmaku.get("repeat_guard_min_length", 6))
        )
        self.var_repeat_max = tk.StringVar(
            value=str(danmaku.get("repeat_guard_max_consecutive", 2))
        )
        self.var_repeat_reset = tk.StringVar(
            value=str(danmaku.get("repeat_guard_reset_after", 3))
        )
        skip = DEFAULTS["skip_lines"]
        self.var_skip_enabled = tk.BooleanVar(
            value=bool(skip.get("enabled", True))
        )
        self.var_skip_session_only = tk.BooleanVar(
            value=bool(skip.get("session_only", False))
        )
        self.var_skip_threshold = tk.StringVar(
            value=str(skip.get("repeat_threshold", 3))
        )
        self.var_skip_min_len = tk.StringVar(
            value=str(skip.get("min_length", 6))
        )
        self.var_skip_similarity = tk.StringVar(
            value=_fmt_number(skip.get("similarity_threshold", 0.9))
        )
        vf = DEFAULTS["voice_filter"]
        self.var_vocal_sep = tk.BooleanVar(
            value=bool(vf.get("enable_vocal_separation", False))
        )
        self.var_feed_denoised = tk.BooleanVar(
            value=bool(vf.get("feed_denoised_to_asr", False))
        )
        self.var_voiceprint = tk.BooleanVar(
            value=bool(vf.get("enable_voiceprint", False))
        )
        self.var_vp_threshold = tk.StringVar(
            value=_fmt_number(vf.get("similarity_threshold", 0.48))
        )
        self.var_vp_short_relax = tk.StringVar(
            value=_fmt_number(vf.get("short_threshold_relax", 0.06))
        )
        self.var_enroll_seconds = tk.StringVar(value="15")
        self.var_vp_status = tk.StringVar(value="声纹档案：读取中...")
        self.var_glossary_enabled = tk.BooleanVar(value=True)
        self.var_test_audio_device = tk.StringVar(
            value="系统默认输出（自动跟随）"
        )
        self.var_test_audio_status = tk.StringVar(
            value="未启动（试译会在独立控制台窗口显示实时日志）"
        )
        self.var_energy = tk.StringVar(
            value=str(
                _round_percent(DEFAULTS["vad"]["energy_threshold"] * 100.0)
            )
        )
        self.var_energy_text = tk.StringVar(value="当前：5%")
        self.var_gain_db = tk.StringVar(
            value=_fmt_number(DEFAULTS["audio"]["gain_db"])
        )
        self.var_probe_seconds = tk.StringVar(value="300")
        self.var_vad_mode = tk.StringVar(value=_MODE_ADAPTIVE)
        self.var_margin_db = tk.StringVar(
            value=_fmt_number(DEFAULTS["vad"]["noise_margin_db"])
        )
        self.var_floor_dbfs = tk.StringVar(
            value=_fmt_number(DEFAULTS["vad"]["absolute_floor_dbfs"])
        )
        self.var_max_speech = tk.StringVar(
            value=_fmt_number(DEFAULTS["vad"]["max_speech_seconds"])
        )
        self.var_silence = tk.StringVar(
            value=_fmt_number(DEFAULTS["vad"]["silence_seconds"])
        )
        self.schemes: list[dict] = []
        self.scheme_keys: dict[str, str] = {}
        self._active_scheme_id = ""
        self._original_scheme_ids: set[str] = set()
        self._switching_scheme = False
        self.var_scheme = tk.StringVar(value="")
        self.var_scheme_name = tk.StringVar(value="")
        self.var_scheme_type = tk.StringVar(
            value=_SCHEME_TYPE_LABELS["openai"]
        )
        self.var_model = tk.StringVar(
            value=str(DEFAULTS["translation"]["model"])
        )
        self.var_api_base = tk.StringVar(
            value=str(DEFAULTS["translation"]["api_base"])
        )
        self.var_proxy = tk.StringVar(value="")
        self.var_context = tk.StringVar(
            value=str(DEFAULTS["translation"]["context_turns"])
        )
        self.var_temperature = tk.StringVar(
            value=_fmt_number(DEFAULTS["translation"]["temperature"])
        )
        self.var_thinking = tk.StringVar(value=_THINKING_LABELS["auto"])
        self.var_streaming = tk.BooleanVar(value=True)
        self.var_json_response = tk.BooleanVar(value=False)
        self.var_no_system_role = tk.BooleanVar(value=False)
        self.var_api_key = tk.StringVar(value="")
        self.var_show_key = tk.BooleanVar(value=False)
        self.account_text = tk.StringVar(value="读取中…")

    # ---------------------------------------------------------------- 界面
    def _build_ui(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        self.banner_row = tk.Frame(self)
        self.banner_row.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.banner_row.columnconfigure(0, weight=1)
        self.banner = tk.Label(
            self.banner_row,
            text="",
            anchor="w",
            padx=12,
            pady=8,
            font=("Microsoft YaHei UI", 10, "bold"),
        )
        self.banner.grid(row=0, column=0, sticky="ew")
        self.banner_controls = tk.Frame(self.banner_row)
        self.banner_controls.grid(
            row=0, column=1, sticky="e", padx=(0, 10)
        )
        self.version_label = tk.Label(
            self.banner_controls,
            text=version_label(self.base_dir),
            fg="#555",
            font=_HINT_FONT,
        )
        self.version_label.pack(side="left", padx=(0, 8))
        self.update_button = ttk.Button(
            self.banner_controls,
            text="检查更新",
            command=self.check_updates,
        )
        self.update_button.pack(side="left")

        self.notebook = ttk.Notebook(self)
        self.notebook.grid(row=1, column=0, sticky="nsew")

        # 第 1 页“运行”始终同步构建，保证窗口弹出瞬间首屏完整可用
        self._register_tab("运行", self._build_run_tab, scrollable=True, immediate=True)
        self._register_tab("弹幕", self._build_danmaku_tab, scrollable=True)
        self._register_tab("识别", self._build_vad_tab, scrollable=True)
        self._register_tab("翻译", self._build_translation_tab, scrollable=True)
        self._register_tab("组件", self._build_components_tab, scrollable=True)
        self._register_tab("术语表", self._build_glossary_tab, scrollable=False)
        self._register_tab("过滤", self._build_skip_tab, scrollable=True)
        self._register_tab("字幕", self._build_subtitle_tab, scrollable=True)
        self.notebook.bind(
            "<<NotebookTabChanged>>", self._on_notebook_tab_changed, add="+"
        )
        self._bind_scroll_wheels()

        bottom = ttk.Frame(self, style="App.TFrame")
        bottom.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        bottom.columnconfigure(0, weight=1)
        self.status = ttk.Label(bottom, text="", style="App.TLabel")
        self.status.grid(row=0, column=0, sticky="w")
        self.subtitle_button = ttk.Button(
            bottom,
            text="字幕",
            command=self._on_desktop_subtitle_click,
        )
        self.subtitle_button.grid(row=0, column=1, padx=(8, 4))
        ttk.Button(
            bottom,
            text="启动",
            command=self.start_bot,
            style="Primary.TButton",
        ).grid(row=0, column=2, padx=(8, 4))
        ttk.Button(bottom, text="应用", command=self.save).grid(
            row=0, column=3, padx=(8, 4)
        )
        ttk.Button(bottom, text="取消", command=self.on_close).grid(
            row=0, column=4
        )
        self._subtitle_active = False
        self._sync_subtitle_button()

        self.var_dry.trace_add("write", lambda *_: self._update_banner())
        self.var_energy.trace_add("write", lambda *_: self._update_energy_label())
        self.var_vad_mode.trace_add(
            "write", lambda *_: self._update_vad_controls()
        )
        self.var_room.trace_add("write", lambda *_: self._on_room_changed())
        self._update_banner()
        self._update_energy_label()

    def _register_tab(
        self,
        title: str,
        builder,
        *,
        scrollable: bool = False,
        immediate: bool = False,
    ) -> None:
        outer = ttk.Frame(self.notebook)
        self.notebook.add(outer, text=title)
        if immediate or not self._defer_tabs:
            self._realize_tab(outer, scrollable, builder)
        else:
            self._pending_tabs.append((outer, scrollable, builder))

    def _prepare_tab_body(
        self, outer: ttk.Frame, scrollable: bool
    ) -> ttk.Frame:
        if not scrollable:
            outer.configure(padding=12)
            return outer

        outer.columnconfigure(0, weight=1)
        outer.rowconfigure(0, weight=1)
        canvas = tk.Canvas(
            outer,
            borderwidth=0,
            highlightthickness=0,
            takefocus=False,
            background=self._frame_bg,
        )
        scrollbar = ttk.Scrollbar(
            outer, orient="vertical", command=canvas.yview
        )
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")

        tab = ttk.Frame(canvas, padding=12)
        window = canvas.create_window((0, 0), window=tab, anchor="nw")
        last_width = [0]

        def sync_scrollregion(_event=None) -> None:
            bbox = canvas.bbox("all")
            if bbox:
                canvas.configure(scrollregion=bbox)

        def resize_inner(event) -> None:
            w = int(event.width)
            if w > 1 and w != last_width[0]:
                last_width[0] = w
                canvas.itemconfigure(window, width=w)

        tab.bind("<Configure>", sync_scrollregion)
        canvas.bind("<Configure>", resize_inner)
        self._scroll_targets.append((canvas, tab))
        return tab

    def _realize_tab(self, outer: ttk.Frame, scrollable: bool, builder) -> None:
        prev_loading = self.loading
        self.loading = True
        try:
            body = self._prepare_tab_body(outer, scrollable)
            builder(body)
        finally:
            self.loading = prev_loading

    def _build_next_deferred_tab(self) -> None:
        self._defer_tab_job = None
        if not self._pending_tabs:
            return
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        outer, scrollable, builder = self._pending_tabs.pop(0)
        self._realize_tab(outer, scrollable, builder)

    def _on_notebook_tab_changed(self, _event=None) -> None:
        if not self._pending_tabs:
            return
        try:
            selected = self.notebook.select()
            if not selected:
                return
            current_outer = self.nametowidget(selected)
        except tk.TclError:
            return
        for idx, (outer, scrollable, builder) in enumerate(self._pending_tabs):
            if outer is current_outer:
                self._pending_tabs.pop(idx)
                self._realize_tab(outer, scrollable, builder)
                break

    def _find_enclosing_canvas(self, widget) -> tk.Canvas | None:
        if not self._scroll_targets or widget is None:
            return None
        canvas_map = {tab: canvas for canvas, tab in self._scroll_targets}
        direct_canvases = {canvas for canvas, _tab in self._scroll_targets}
        cur = widget
        while cur is not None:
            if cur in direct_canvases:
                return cur
            if cur in canvas_map:
                return canvas_map[cur]
            cur = getattr(cur, "master", None)
        return None

    def _scroll_canvas_for_event(self, event) -> bool:
        canvas = self._find_enclosing_canvas(getattr(event, "widget", None))
        if canvas is None or canvas.yview() == (0.0, 1.0):
            return False
        step = int(-event.delta / 120) if event.delta else 0
        if step == 0:
            step = -1 if event.delta > 0 else 1
        canvas.yview_scroll(step, "units")
        return True

    def _bind_scroll_wheels(self) -> None:
        """用 3 条顶层/类级绑定替代 200+ 子控件递归绑定，且天然兼容延迟加载页签。"""
        top = self.winfo_toplevel()
        try:
            top._settings_app = self
        except Exception:
            pass

        def on_value_widget_wheel(event):
            # 拦截 TCombobox / TSpinbox 默认滚轮改值行为，改为滚动所在页签
            app = getattr(top, "_settings_app", None)
            if app is None:
                return None
            if app._find_enclosing_canvas(getattr(event, "widget", None)) is not None:
                app._scroll_canvas_for_event(event)
                return "break"
            return None

        def on_top_wheel(event):
            app = getattr(top, "_settings_app", None)
            if app is None:
                return None
            widget = getattr(event, "widget", None)
            if isinstance(widget, tk.Text) and widget.yview() != (0.0, 1.0):
                return
            app._scroll_canvas_for_event(event)

        top.bind_class("TCombobox", "<MouseWheel>", on_value_widget_wheel)
        top.bind_class("TSpinbox", "<MouseWheel>", on_value_widget_wheel)
        top.bind("<MouseWheel>", on_top_wheel, add="+")

    def _build_run_tab(self, tab: ttk.Frame) -> None:
        tab.columnconfigure(1, weight=1)
        ttk.Label(tab, text="直播间号").grid(
            row=0, column=0, sticky="w", pady=6
        )
        room_frame = ttk.Frame(tab)
        room_frame.grid(row=0, column=1, sticky="ew", pady=6)
        self.room_combo = ttk.Combobox(
            room_frame,
            textvariable=self.var_room,
            width=18,
            values=[],
        )
        self.room_combo.pack(side="left")
        self.room_combo.bind(
            "<<ComboboxSelected>>", lambda _event: self._select_room_now()
        )
        self.room_hint = ttk.Label(
            room_frame,
            text="可直接输入，或下拉选择用过的直播间",
            foreground=ui_theme.MUTED,
            font=_HINT_FONT,
        )
        self.delete_room_button = ttk.Button(
            room_frame,
            text="删除",
            command=self.delete_history_room,
        )
        self.delete_room_button.pack(side="right")
        self.room_hint.pack(
            side="left", padx=6, fill="x", expand=True
        )
        _bind_adaptive_wrap(
            self.room_hint,
            room_frame,
            (self.room_combo, self.delete_room_button),
            minimum=80,
            padding=30,
        )
        dry_row = ttk.Frame(tab)
        dry_row.grid(row=1, column=0, columnspan=2, sticky="ew", pady=6)
        dry_check = ttk.Checkbutton(
            dry_row,
            text="试运行",
            variable=self.var_dry,
        )
        dry_check.pack(side="left")
        dry_hint = _inline_hint(dry_row, "只翻译，不发弹幕")
        dry_hint.pack(side="left", padx=(8, 0), fill="x", expand=True)
        _bind_adaptive_wrap(
            dry_hint, dry_row, (dry_check,), minimum=80, padding=12
        )

        audio_test_frame = _titled_frame(
            tab, text="系统声音试译", padding=8
        )
        audio_test_frame.grid(
            row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0)
        )
        audio_test_frame.columnconfigure(1, weight=1)
        ttk.Label(audio_test_frame, text="输出设备").grid(
            row=0, column=0, sticky="w"
        )
        audio_device_row = ttk.Frame(audio_test_frame)
        audio_device_row.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        audio_device_row.columnconfigure(0, weight=1)
        self.test_audio_device_combo = ttk.Combobox(
            audio_device_row,
            textvariable=self.var_test_audio_device,
            state="readonly",
            values=["系统默认输出（自动跟随）"],
        )
        self.test_audio_device_combo.grid(row=0, column=0, sticky="ew")
        ttk.Button(
            audio_device_row,
            text="刷新设备",
            command=self._start_system_audio_devices_refresh,
        ).grid(row=0, column=1, padx=(6, 0))
        audio_test_buttons = ttk.Frame(audio_test_frame)
        audio_test_buttons.grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(6, 0)
        )
        self.btn_audio_test_start = ttk.Button(
            audio_test_buttons,
            text="开始系统声音试译",
            command=self._start_system_audio_test,
            style="Primary.TButton",
        )
        self.btn_audio_test_start.pack(side="left")
        self.test_audio_status_label = ttk.Label(
            audio_test_frame,
            foreground=ui_theme.MUTED,
            font=_HINT_FONT,
            justify="left",
        )
        self.test_audio_status_label.grid(
            row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0)
        )
        _bind_adaptive_wrap(
            self.test_audio_status_label,
            audio_test_frame,
            (),
            minimum=140,
            padding=20,
            textvar=self.var_test_audio_status,
        )
        _hint_label(
            audio_test_frame,
            "不用开播、不登录账号、不发送弹幕。点击开始后会在一个新的控制台窗口实时显示原文和译文，"
            "播放直播录播、切片或网页声音即可测试，关闭该窗口或按 Ctrl+C 停止。",
        ).grid(row=3, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        self._audio_devices_start_job = self.after(
            300, self._start_system_audio_devices_refresh
        )

        wait_frame = _titled_frame(tab, text="等待开播", padding=8)
        wait_frame.grid(
            row=3, column=0, columnspan=2, sticky="ew", pady=(12, 0)
        )
        wait_frame.columnconfigure(3, weight=1)
        ttk.Label(wait_frame, text="最长等待").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Spinbox(
            wait_frame,
            from_=1,
            to=1440,
            increment=10,
            textvariable=self.var_wait_minutes,
            width=8,
        ).grid(row=0, column=1, padx=(8, 4))
        ttk.Label(wait_frame, text="分钟").grid(
            row=0, column=2, sticky="w"
        )
        ttk.Label(wait_frame, text="状态轮询间隔").grid(
            row=1, column=0, sticky="w", pady=(4, 0)
        )
        ttk.Spinbox(
            wait_frame,
            from_=5,
            to=600,
            increment=5,
            textvariable=self.var_poll_seconds,
            width=8,
        ).grid(row=1, column=1, padx=(8, 4), pady=(4, 0))
        ttk.Label(wait_frame, text="秒").grid(
            row=1, column=2, sticky="w", pady=(4, 0)
        )
        preload_row = ttk.Frame(wait_frame)
        preload_row.grid(
            row=2, column=0, columnspan=4, sticky="ew", pady=(6, 0)
        )
        preload_check = ttk.Checkbutton(
            preload_row,
            text="提前预加载 ASR 模型",
            variable=self.var_preload_asr,
        )
        preload_check.pack(side="left")
        preload_hint = _inline_hint(
            preload_row, "等待开播时占显存，开播即可翻译"
        )
        preload_hint.pack(side="left", padx=(8, 0), fill="x", expand=True)
        _bind_adaptive_wrap(
            preload_hint, preload_row, (preload_check,), minimum=100, padding=12
        )
        stay_row = ttk.Frame(wait_frame)
        stay_row.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(6, 0))
        stay_check = ttk.Checkbutton(
            stay_row,
            text="直播结束后继续等待下次开播",
            variable=self.var_stay_after_live,
            command=self._on_stay_after_live_toggled,
        )
        stay_check.pack(side="left")
        stay_hint = _inline_hint(
            stay_row, "ASR 会先结束，最多等上面设置的时长"
        )
        stay_hint.pack(side="left", padx=(8, 0), fill="x", expand=True)
        _bind_adaptive_wrap(
            stay_hint, stay_row, (stay_check,), minimum=100, padding=12
        )
        shutdown_row = ttk.Frame(wait_frame)
        shutdown_row.grid(
            row=4, column=0, columnspan=4, sticky="ew", pady=(6, 0)
        )
        shutdown_check = ttk.Checkbutton(
            shutdown_row,
            text="直播结束后自动关机",
            variable=self.var_shutdown_after_live,
            command=self._on_shutdown_after_live_toggled,
        )
        shutdown_check.pack(side="left")
        shutdown_hint = _inline_hint(
            shutdown_row, "清理完成后 30 秒关机"
        )
        shutdown_hint.pack(side="left", padx=(8, 0), fill="x", expand=True)
        _bind_adaptive_wrap(
            shutdown_hint, shutdown_row, (shutdown_check,), minimum=100, padding=12
        )
        _hint_label(
            wait_frame,
            "最长等待从点击“启动”或上一场结束后开始算。"
            "默认 120 分钟。轮询间隔默认 30 秒。"
            "不勾选预加载时，开播后才加载模型，等待期间更省显存。"
            "“继续等待下次开播”和“下播后自动关机”只能选一个。",
        ).grid(row=5, column=0, columnspan=4, sticky="ew", pady=(4, 0))

        account = _titled_frame(tab, text="发送账号", padding=8)
        account.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(12, 0))
        account.columnconfigure(0, weight=1)
        ttk.Label(account, textvariable=self.account_text).grid(
            row=0, column=0, sticky="w"
        )
        account_buttons = ttk.Frame(account)
        account_buttons.grid(row=0, column=1, sticky="e")
        ttk.Button(
            account_buttons,
            text="更换账号（扫码）",
            command=self.change_account,
        ).pack(side="left", padx=(0, 6))
        ttk.Button(
            account_buttons,
            text="刷新",
            command=self.refresh_account,
        ).pack(side="left")
        _hint_label(
            account,
            "更换账号会删除当前凭据并打开扫码窗口。"
            "请先关闭正在运行的 DanmakuBot.bat。",
        ).grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))

        _hint_label(
            tab,
            "真实发送前建议先用试运行确认译文。"
            "应用后点击底部“启动”即可运行。",
        ).grid(row=5, column=0, columnspan=2, sticky="ew", pady=(12, 0))

    def _build_danmaku_tab(self, tab: ttk.Frame) -> None:
        tab.columnconfigure(1, weight=1)

        ttk.Label(tab, text="发送间隔（秒）").grid(
            row=0, column=0, sticky="w", pady=6
        )
        interval = ttk.Frame(tab)
        interval.grid(row=0, column=1, sticky="w", pady=6)
        ttk.Entry(interval, textvariable=self.var_interval_min, width=8).pack(
            side="left"
        )
        ttk.Label(interval, text=" ~ ").pack(side="left")
        ttk.Entry(interval, textvariable=self.var_interval_max, width=8).pack(
            side="left"
        )
        ttk.Label(interval, text="随机", foreground=ui_theme.MUTED, font=_HINT_FONT).pack(
            side="left", padx=6
        )
        _hint_label(
            tab,
            "这是相邻两条弹幕的最小间隔，不是译文产生频率。"
            "译文快慢主要看下方“断句速度”的“最长一句/句末停顿”。",
        ).grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 4))

        cut_frame = _titled_frame(
            tab, text="断句速度（影响译文快慢）", padding=8
        )
        cut_frame.grid(
            row=2, column=0, columnspan=2, sticky="ew", pady=(4, 6)
        )
        cut_frame.columnconfigure(2, weight=1)
        ttk.Label(cut_frame, text="最长一句").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Spinbox(
            cut_frame,
            from_=2,
            to=30,
            increment=1,
            textvariable=self.var_max_speech,
            width=8,
        ).grid(row=0, column=1, padx=(8, 4))
        ttk.Label(cut_frame, text="秒").grid(row=0, column=2, sticky="w")
        ttk.Label(cut_frame, text="句末停顿").grid(
            row=1, column=0, sticky="w", pady=(4, 0)
        )
        ttk.Spinbox(
            cut_frame,
            from_=0.1,
            to=3.0,
            increment=0.1,
            textvariable=self.var_silence,
            width=8,
        ).grid(row=1, column=1, padx=(8, 4), pady=(4, 0))
        ttk.Label(cut_frame, text="秒").grid(
            row=1, column=2, sticky="w", pady=(4, 0)
        )
        _hint_label(
            cut_frame,
            "连续说话时最多攒这么久就切句。越小译文越快，但断句越多"
            "（默认 9 秒，想更快可试 5~6 秒）。",
        ).grid(row=2, column=0, columnspan=3, sticky="ew", pady=(4, 0))
        _hint_label(
            cut_frame,
            "说完后停顿多久算一句结束。越小越快，但太短容易把一句话切开"
            "（默认 0.8 秒，可试 0.5~0.6 秒）。",
        ).grid(row=3, column=0, columnspan=3, sticky="ew", pady=(4, 0))

        ttk.Label(tab, text="弹幕前后符号").grid(
            row=3, column=0, sticky="w", pady=6
        )
        symbols = ttk.Frame(tab)
        symbols.grid(row=3, column=1, sticky="w", pady=6)
        ttk.Entry(symbols, textvariable=self.var_prefix, width=6).pack(
            side="left"
        )
        ttk.Label(symbols, text=" 译文 ").pack(side="left")
        ttk.Entry(symbols, textvariable=self.var_suffix, width=6).pack(
            side="left"
        )
        ttk.Label(symbols, text="留空 = 不加", foreground=ui_theme.MUTED, font=_HINT_FONT).pack(
            side="left", padx=6
        )

        ttk.Label(tab, text="字数限制").grid(
            row=4, column=0, sticky="w", pady=6
        )
        lengths = ttk.Frame(tab)
        lengths.grid(row=4, column=1, sticky="ew", pady=6)
        min_label = ttk.Label(lengths, text="最少")
        min_label.pack(side="left")
        min_spin = ttk.Spinbox(
            lengths, from_=1, to=40, textvariable=self.var_min_len, width=5
        )
        min_spin.pack(side="left", padx=(4, 10))
        max_label = ttk.Label(lengths, text="最多")
        max_label.pack(side="left")
        max_spin = ttk.Spinbox(
            lengths, from_=1, to=40, textvariable=self.var_max_len, width=5
        )
        max_spin.pack(side="left", padx=4)
        length_hint = ttk.Label(
            lengths,
            text="B站上限 40，含前后缀",
            foreground=ui_theme.MUTED,
            font=_HINT_FONT,
        )
        length_hint.pack(side="left", padx=6, fill="x", expand=True)
        _bind_adaptive_wrap(
            length_hint,
            lengths,
            (min_label, min_spin, max_label, max_spin),
            minimum=90,
            padding=20,
        )

        ttk.Checkbutton(
            tab,
            text="删除译文末尾的句号",
            variable=self.var_strip,
        ).grid(row=5, column=0, columnspan=2, sticky="w", pady=6)

        repeat_frame = _titled_frame(
            tab, text="重复译文拦截", padding=8
        )
        repeat_frame.grid(
            row=6, column=0, columnspan=2, sticky="ew", pady=(6, 0)
        )
        repeat_frame.columnconfigure(0, weight=1)
        ttk.Checkbutton(
            repeat_frame,
            text="启用",
            variable=self.var_repeat_enabled,
        ).grid(row=0, column=0, sticky="w")
        self.repeat_row = ttk.Frame(repeat_frame)
        self.repeat_row.grid(row=1, column=0, sticky="ew", pady=(6, 0))

        min_group = ttk.Frame(self.repeat_row)
        ttk.Label(min_group, text="最少字数").pack(side="left")
        ttk.Spinbox(
            min_group,
            from_=1,
            to=40,
            textvariable=self.var_repeat_min_len,
            width=5,
        ).pack(side="left", padx=(4, 0))

        max_group = ttk.Frame(self.repeat_row)
        ttk.Label(max_group, text="允许连续发送").pack(side="left")
        ttk.Spinbox(
            max_group,
            from_=1,
            to=20,
            textvariable=self.var_repeat_max,
            width=5,
        ).pack(side="left", padx=(4, 4))
        ttk.Label(max_group, text="次").pack(side="left")

        reset_group = ttk.Frame(self.repeat_row)
        ttk.Label(reset_group, text="连续拦截").pack(side="left")
        ttk.Spinbox(
            reset_group,
            from_=1,
            to=20,
            textvariable=self.var_repeat_reset,
            width=5,
        ).pack(side="left", padx=(4, 4))
        ttk.Label(reset_group, text="次后清空上下文").pack(side="left")

        self.repeat_groups = [min_group, max_group, reset_group]
        self._repeat_layout_sig = None
        self.repeat_row.bind(
            "<Configure>", self._reflow_repeat_groups, add="+"
        )
        self._reflow_repeat_groups()

        self.repeat_hint = _hint_label(
            repeat_frame,
            "同一句译文连续出现时，超过允许次数就不再发送，并弹系统通知。"
            "只对达到最少字数的译文生效。",
        )
        self.repeat_hint.grid(row=2, column=0, sticky="ew", pady=(6, 0))

    def _reflow_repeat_groups(self, event=None) -> None:
        """窗口变窄时把重复译文拦截的控件组自动换到下一行。"""
        row = getattr(self, "repeat_row", None)
        if row is None or not hasattr(self, "repeat_groups"):
            return
        if event is not None:
            width = int(event.width)
        else:
            width = int(row.winfo_width())
        groups = self.repeat_groups
        gap = 16
        if width <= 1:
            width = sum(
                max(1, int(group.winfo_reqwidth())) for group in groups
            ) + gap * max(0, len(groups) - 1)
        positions = []
        line = 0
        col = 0
        used = 0
        for group in groups:
            item_width = max(1, int(group.winfo_reqwidth()))
            extra = gap if col > 0 else 0
            if col > 0 and used + extra + item_width > width:
                line += 1
                col = 0
                used = 0
                extra = 0
            positions.append((line, col))
            used += extra + item_width
            col += 1
        signature = tuple(positions)
        if signature == self._repeat_layout_sig:
            return
        self._repeat_layout_sig = signature
        last_col = max(col for _line, col in positions)
        for group, (line, col) in zip(groups, positions):
            padx = (0, gap) if col < last_col else (0, 0)
            group.grid(row=line, column=col, sticky="w", padx=padx)

    def _build_vad_tab(self, tab: ttk.Frame) -> None:
        tab.columnconfigure(0, weight=1)

        self.mode_frame = _titled_frame(
            tab, text="检测方式（能量检测）", padding=8
        )
        self.mode_frame.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.mode_frame.columnconfigure(0, weight=1)
        mode_row = ttk.Frame(self.mode_frame)
        mode_row.grid(row=0, column=0, sticky="ew")
        ttk.Label(mode_row, text="阈值模式").pack(side="left")
        ttk.Combobox(
            mode_row,
            textvariable=self.var_vad_mode,
            values=[_MODE_ADAPTIVE, _MODE_FIXED],
            state="readonly",
            width=18,
        ).pack(side="left", padx=(8, 0))
        self.vad_mode_hint = ttk.Label(
            mode_row, text="", foreground=ui_theme.MUTED, font=_HINT_FONT
        )
        self.vad_mode_hint.pack(side="left", padx=8)
        _hint_label(
            self.mode_frame,
            "自适应推荐，适合有游戏 BGM 的直播。"
            "固定百分比跨直播间可能需要重新调。",
        ).grid(row=1, column=0, sticky="ew", pady=(6, 0))

        self.audio_frame = _titled_frame(tab, text="音频输入", padding=8)
        self.audio_frame.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        audio_frame = self.audio_frame
        audio_frame.columnconfigure(2, weight=1)
        ttk.Label(audio_frame, text="音量增益").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Spinbox(
            audio_frame,
            from_=-30,
            to=30,
            increment=1,
            textvariable=self.var_gain_db,
            width=8,
        ).grid(row=0, column=1, padx=(8, 4))
        ttk.Label(audio_frame, text="dB").grid(row=0, column=2, sticky="w")
        _hint_label(
            audio_frame,
            "原始流通常比播放器听到的声音小。可试 10（约 3 倍），"
            "自带限幅防削波。0 = 不放大。",
        ).grid(row=1, column=0, columnspan=3, sticky="ew", pady=(4, 0))
        measure_frame = ttk.Frame(audio_frame)
        measure_frame.grid(
            row=2, column=0, columnspan=3, sticky="w", pady=(6, 0)
        )
        ttk.Label(measure_frame, text="测量时长").pack(side="left")
        ttk.Spinbox(
            measure_frame,
            from_=10,
            to=300,
            increment=5,
            textvariable=self.var_probe_seconds,
            width=8,
        ).pack(side="left", padx=(8, 4))
        ttk.Label(measure_frame, text="秒").pack(side="left")
        self.measure_button = ttk.Button(
            measure_frame,
            text="测量当前直播间音量",
            command=self.measure_audio,
        )
        self.measure_button.pack(side="left", padx=(12, 0))
        _hint_label(
            audio_frame,
            "机器人未运行时默认录 300 秒，可改 10~300 秒。时间越长越稳。\n"
            "机器人正在运行时直接读取最近 60 秒实时统计，立即出结果，"
            "不重新录制，也不会中断翻译。",
        ).grid(row=3, column=0, columnspan=3, sticky="ew", pady=(4, 0))

        result_frame = _titled_frame(tab, text="测量结果", padding=8)
        result_frame.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        result_frame.columnconfigure(0, weight=1)
        result_top = ttk.Frame(result_frame)
        result_top.grid(row=0, column=0, sticky="ew")
        result_top.columnconfigure(0, weight=1)
        self.probe_progress = ttk.Progressbar(
            result_top, mode="determinate", maximum=100
        )
        self.probe_progress.grid(row=0, column=0, sticky="ew")
        self.probe_cancel = ttk.Button(
            result_top,
            text="取消测量",
            command=self.cancel_probe,
            state="disabled",
        )
        self.probe_cancel.grid(row=0, column=1, padx=(8, 0))
        self.probe_status = ttk.Label(
            result_frame, text="尚未测量", foreground=ui_theme.MUTED, font=_HINT_FONT
        )
        self.probe_status.grid(row=1, column=0, sticky="w", pady=(4, 0))
        probe_text_frame = ttk.Frame(result_frame)
        probe_text_frame.grid(
            row=2, column=0, sticky="nsew", pady=(4, 0)
        )
        probe_text_frame.columnconfigure(0, weight=1)
        probe_text_frame.rowconfigure(0, weight=1)
        self.probe_text = tk.Text(
            probe_text_frame,
            height=8,
            wrap="word",
            font=_FONT,
            state="disabled",
        )
        self.probe_text.grid(row=0, column=0, sticky="nsew")
        probe_text_scroll = ttk.Scrollbar(
            probe_text_frame,
            orient="vertical",
            command=self.probe_text.yview,
        )
        probe_text_scroll.grid(row=0, column=1, sticky="ns")
        self.probe_text.configure(yscrollcommand=probe_text_scroll.set)
        self._set_probe_result(
            "点击上方“测量当前直播间音量”开始。\n"
            "测量完成后，建议的增益/模式/灵敏度/门限会自动填入下方设置，"
            "点“应用”后生效。"
        )

        self.adaptive_frame = _titled_frame(
            tab, text="自适应（跟随底噪）", padding=8
        )
        self.adaptive_frame.grid(row=3, column=0, sticky="ew", pady=4)
        self.adaptive_frame.columnconfigure(2, weight=1)
        self.margin_label = ttk.Label(
            self.adaptive_frame, text="灵敏度（高于底噪）"
        )
        self.margin_label.grid(row=0, column=0, sticky="w")
        self.margin_spin = ttk.Spinbox(
            self.adaptive_frame,
            from_=0,
            to=30,
            increment=1,
            textvariable=self.var_margin_db,
            width=8,
        )
        self.margin_spin.grid(row=0, column=1, padx=(8, 4))
        self.margin_unit = ttk.Label(self.adaptive_frame, text="dB")
        self.margin_unit.grid(row=0, column=2, sticky="w")
        self.floor_label = ttk.Label(
            self.adaptive_frame, text="绝对静音门限"
        )
        self.floor_label.grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.floor_spin = ttk.Spinbox(
            self.adaptive_frame,
            from_=-90,
            to=-20,
            increment=1,
            textvariable=self.var_floor_dbfs,
            width=8,
        )
        self.floor_spin.grid(row=1, column=1, padx=(8, 4), pady=(4, 0))
        self.floor_unit = ttk.Label(self.adaptive_frame, text="dBFS")
        self.floor_unit.grid(row=1, column=2, sticky="w", pady=(4, 0))
        self.adaptive_hint = _hint_label(
            self.adaptive_frame,
            "5 = 高于底噪 5 dB 触发。越大越不灵敏。"
            "换直播间通常不用重调。BGM 和人声一样响时能量检测无解。",
        )
        self.adaptive_hint.grid(
            row=2, column=0, columnspan=3, sticky="ew", pady=(4, 0)
        )

        self.fixed_frame = _titled_frame(
            tab, text="固定百分比（旧模式）", padding=8
        )
        self.fixed_frame.grid(row=4, column=0, sticky="ew", pady=4)
        self.fixed_frame.columnconfigure(0, weight=1)
        scale_frame = ttk.Frame(self.fixed_frame)
        scale_frame.grid(row=0, column=0, sticky="ew")
        scale_frame.columnconfigure(0, weight=1)
        self.energy_scale = ttk.Scale(
            scale_frame,
            from_=0,
            to=100,
            variable=self.var_energy,
            orient="horizontal",
            command=self._on_energy_scale,
        )
        self.energy_scale.grid(row=0, column=0, sticky="ew")
        self.energy_spin = ttk.Spinbox(
            scale_frame,
            from_=0,
            to=100,
            increment=1,
            textvariable=self.var_energy,
            width=8,
            command=self._on_energy_spin,
        )
        self.energy_spin.grid(row=0, column=1, padx=(8, 0))
        ttk.Label(self.fixed_frame, textvariable=self.var_energy_text).grid(
            row=1, column=0, sticky="w", pady=(4, 0)
        )
        _hint_label(
            self.fixed_frame,
            "5 = 5%（整数）。越大越不灵敏。"
            "固定模式跨直播间可能需要重新调，建议优先用自适应。",
        ).grid(row=2, column=0, sticky="ew", pady=(4, 0))
        self._update_vad_controls()

    def _build_translation_tab(self, tab: ttk.Frame) -> None:
        tab.columnconfigure(1, weight=1)

        ttk.Label(tab, text="翻译方案").grid(
            row=0, column=0, sticky="w", pady=4
        )
        scheme_frame = ttk.Frame(tab)
        scheme_frame.grid(row=0, column=1, sticky="ew", pady=4)
        scheme_frame.columnconfigure(0, weight=1)
        self.scheme_combo = ttk.Combobox(
            scheme_frame,
            textvariable=self.var_scheme,
            values=[],
            state="readonly",
            width=28,
        )
        self.scheme_combo.grid(row=0, column=0, sticky="w")
        self.scheme_combo.bind(
            "<<ComboboxSelected>>", lambda _event: self._on_scheme_selected()
        )
        ttk.Button(
            scheme_frame, text="另存为新方案", command=self.save_as_scheme
        ).grid(row=0, column=1, padx=(8, 0))
        ttk.Button(
            scheme_frame, text="删除方案", command=self.delete_scheme
        ).grid(row=0, column=2, padx=(6, 0))
        self.profile_hint = _hint_label(tab)
        self.profile_hint.grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(0, 4)
        )

        ttk.Label(tab, text="方案名称").grid(
            row=2, column=0, sticky="w", pady=4
        )
        self.scheme_name_entry = ttk.Entry(
            tab, textvariable=self.var_scheme_name, width=52
        )
        self.scheme_name_entry.grid(row=2, column=1, sticky="ew", pady=4)

        ttk.Label(tab, text="类型").grid(
            row=3, column=0, sticky="w", pady=4
        )
        self.scheme_type_combo = ttk.Combobox(
            tab,
            textvariable=self.var_scheme_type,
            values=list(_LABEL_SCHEME_TYPES),
            state="readonly",
            width=28,
        )
        self.scheme_type_combo.grid(row=3, column=1, sticky="w", pady=4)
        self.scheme_type_combo.bind(
            "<<ComboboxSelected>>",
            lambda _event: self._on_scheme_type_changed(),
        )

        ttk.Label(tab, text="模型名称").grid(
            row=4, column=0, sticky="w", pady=4
        )
        self.model_entry = ttk.Entry(
            tab, textvariable=self.var_model, width=52
        )
        self.model_entry.grid(row=4, column=1, sticky="ew", pady=4)

        ttk.Label(tab, text="API 地址").grid(
            row=5, column=0, sticky="w", pady=4
        )
        self.api_base_entry = ttk.Entry(
            tab, textvariable=self.var_api_base, width=52
        )
        self.api_base_entry.grid(row=5, column=1, sticky="ew", pady=4)

        ttk.Label(tab, text="代理").grid(
            row=6, column=0, sticky="w", pady=4
        )
        proxy_frame = ttk.Frame(tab)
        proxy_frame.grid(row=6, column=1, sticky="ew", pady=4)
        proxy_frame.columnconfigure(0, weight=1)
        self.proxy_entry = ttk.Entry(
            proxy_frame, textvariable=self.var_proxy
        )
        self.proxy_entry.grid(row=0, column=0, sticky="ew")
        ttk.Label(
            proxy_frame,
            text="留空 = 直连，填了才走代理",
            foreground=ui_theme.MUTED,
            font=_HINT_FONT,
        ).grid(row=0, column=1, padx=(6, 0))

        ttk.Label(tab, text="上下文轮数").grid(
            row=7, column=0, sticky="w", pady=4
        )
        context = ttk.Frame(tab)
        context.grid(row=7, column=1, sticky="w", pady=4)
        self.context_spin = ttk.Spinbox(
            context, from_=0, to=20, textvariable=self.var_context, width=8
        )
        self.context_spin.pack(side="left")
        ttk.Label(
            context, text="0 = 不带上下文", foreground=ui_theme.MUTED, font=_HINT_FONT
        ).pack(side="left", padx=6)

        ttk.Label(tab, text="温度").grid(
            row=8, column=0, sticky="w", pady=4
        )
        temp_frame = ttk.Frame(tab)
        temp_frame.grid(row=8, column=1, sticky="w", pady=4)
        self.temperature_spin = ttk.Spinbox(
            temp_frame,
            from_=0,
            to=2,
            increment=0.1,
            textvariable=self.var_temperature,
            width=8,
        )
        self.temperature_spin.pack(side="left")
        ttk.Label(
            temp_frame,
            text="0~2，所有方案都可调，越低越稳定",
            foreground=ui_theme.MUTED,
            font=_HINT_FONT,
        ).pack(side="left", padx=6)

        ttk.Label(tab, text="禁用思考").grid(
            row=9, column=0, sticky="w", pady=4
        )
        thinking_frame = ttk.Frame(tab)
        thinking_frame.grid(row=9, column=1, sticky="ew", pady=4)
        thinking_frame.columnconfigure(0, weight=1)
        self.thinking_combo = ttk.Combobox(
            thinking_frame,
            textvariable=self.var_thinking,
            values=list(_LABEL_THINKING),
            state="readonly",
            width=38,
        )
        self.thinking_combo.grid(row=0, column=0, sticky="w")
        ttk.Label(
            thinking_frame,
            text="选错可能被 API 忽略，自动按地址/模型识别",
            foreground=ui_theme.MUTED,
            font=_HINT_FONT,
        ).grid(row=0, column=1, padx=(6, 0), sticky="w")

        ttk.Label(tab, text="模型行为").grid(
            row=10, column=0, sticky="nw", pady=4
        )
        behavior_frame = ttk.Frame(tab)
        behavior_frame.grid(row=10, column=1, sticky="w", pady=4)
        self.streaming_check = ttk.Checkbutton(
            behavior_frame, text="流式传输", variable=self.var_streaming
        )
        self.streaming_check.pack(side="left")
        self.json_response_check = ttk.Checkbutton(
            behavior_frame,
            text="结构化 JSON",
            variable=self.var_json_response,
        )
        self.json_response_check.pack(side="left", padx=(12, 0))
        self.no_system_role_check = ttk.Checkbutton(
            behavior_frame,
            text="无 system 角色",
            variable=self.var_no_system_role,
        )
        self.no_system_role_check.pack(side="left", padx=(12, 0))

        ttk.Label(tab, text="API Key").grid(
            row=11, column=0, sticky="w", pady=4
        )
        key_frame = ttk.Frame(tab)
        key_frame.grid(row=11, column=1, sticky="ew", pady=4)
        key_frame.columnconfigure(0, weight=1)
        self.key_entry = ttk.Entry(
            key_frame, textvariable=self.var_api_key, show="*"
        )
        self.key_entry.grid(row=0, column=0, sticky="ew")
        self.show_key_check = ttk.Checkbutton(
            key_frame,
            text="显示",
            variable=self.var_show_key,
            command=self._toggle_key,
        )
        self.show_key_check.grid(row=0, column=1, padx=6)
        self.clear_key_button = ttk.Button(
            key_frame, text="清除", command=self._clear_key
        )
        self.clear_key_button.grid(row=0, column=2)
        _hint_label(
            tab,
            "所有云端方案的 API Key 都用 Windows 加密存储。"
            "本地 Ollama 不需要 Key。",
        ).grid(row=12, column=0, columnspan=2, sticky="ew", pady=(0, 8))

        prompt_frame = _titled_frame(tab, text="提示词", padding=8)
        prompt_frame.grid(row=13, column=0, columnspan=2, sticky="nsew")
        prompt_frame.columnconfigure(0, weight=1)
        prompt_frame.rowconfigure(1, weight=1)
        header = ttk.Frame(prompt_frame)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        header.columnconfigure(0, weight=1)
        self.prompt_label = ttk.Label(header, text="")
        self.prompt_label.grid(row=0, column=0, sticky="ew")
        restore_prompt_button = ttk.Button(
            header, text="恢复默认", command=self._restore_prompt
        )
        restore_prompt_button.grid(row=0, column=1, padx=(8, 0))
        _bind_adaptive_wrap(
            self.prompt_label,
            header,
            (restore_prompt_button,),
            minimum=100,
            padding=12,
        )
        self.prompt_text = tk.Text(
            prompt_frame, wrap="word", height=10, undo=True, font=_FONT
        )
        self.prompt_text.grid(row=1, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(
            prompt_frame, orient="vertical", command=self.prompt_text.yview
        )
        scroll.grid(row=1, column=1, sticky="ns")
        self.prompt_text.configure(yscrollcommand=scroll.set)
        self.prompt_text.insert("1.0", self._prompt_buf)
        self.prompt_text.edit_modified(False)
        if not getattr(self.prompt_text, "_hint_bound", False):
            self.prompt_text.bind(
                "<<Modified>>", self._on_change_text_modified, add="+"
            )
            self.prompt_text._hint_bound = True
        self._refresh_scheme_choices()
        self.key_entry.configure(show="" if self.var_show_key.get() else "*")
        self._update_prompt_label()
        self._update_scheme_controls()

    # ---------------------------------------------------------------- 组件
    def _build_components_tab(self, tab: ttk.Frame) -> None:
        tab.columnconfigure(0, weight=1)

        self.comp_title = ttk.Label(
            tab,
            text="组件管理",
            font=("Microsoft YaHei UI", 11, "bold"),
        )
        self.comp_title.grid(row=0, column=0, sticky="ew")
        _bind_adaptive_wrap(
            self.comp_title, tab, (), minimum=120, padding=24
        )
        _hint_label(
            tab,
            "ffmpeg、Python、ASR 运行时/模型、Ollama 本体和模型、千问本地模型都可以在这里查看和安装。"
            "安装或下载会在新窗口显示进度。",
        ).grid(row=1, column=0, sticky="ew", pady=(4, 8))

        status_frame = _titled_frame(tab, text="当前状态", padding=8)
        status_frame.grid(row=2, column=0, sticky="ew")
        status_frame.columnconfigure(0, weight=1)
        self.comp_status = tk.Text(
            status_frame,
            height=13,
            wrap="word",
            font=("Consolas", 9),
        )
        self.comp_status.grid(row=0, column=0, sticky="nsew")
        status_scroll = ttk.Scrollbar(
            status_frame, orient="vertical", command=self.comp_status.yview
        )
        status_scroll.grid(row=0, column=1, sticky="ns")
        self.comp_status.configure(
            state="disabled", yscrollcommand=status_scroll.set
        )

        def status_wheel(event):
            step = int(-event.delta / 120) if event.delta else 0
            if step == 0:
                step = -1 if event.delta > 0 else 1
            self.comp_status.yview_scroll(step, "units")
            return "break"

        self.comp_status.bind("<MouseWheel>", status_wheel)
        ttk.Button(
            status_frame, text="刷新状态", command=self._refresh_components
        ).grid(row=1, column=0, sticky="w", pady=(6, 0))

        ffmpeg_frame = _titled_frame(tab, text="ffmpeg（必须）", padding=8)
        ffmpeg_frame.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        ffmpeg_frame.columnconfigure(0, weight=1)
        ttk.Button(
            ffmpeg_frame,
            text="检查 ffmpeg 更新",
            command=self._check_ffmpeg,
        ).grid(row=0, column=0, sticky="w")
        _hint_label(
            ffmpeg_frame,
            "更新ffmpeg，将自动下载更新。推荐经常断流时更新。",
        ).grid(row=1, column=0, sticky="ew", pady=(6, 0))

        asr_frame = _titled_frame(
            tab, text="语音识别 ASR（必须）", padding=8
        )
        asr_frame.grid(row=4, column=0, sticky="ew", pady=(8, 0))
        asr_frame.columnconfigure(0, weight=1)
        asr_buttons = ttk.Frame(asr_frame)
        asr_buttons.grid(row=0, column=0, sticky="w")
        ttk.Button(
            asr_buttons,
            text="安装 ASR 运行时（CUDA）",
            command=lambda: self._install_asr("cuda"),
        ).pack(side="left")
        ttk.Button(
            asr_buttons,
            text="安装 ASR 运行时（CPU）",
            command=lambda: self._install_asr("cpu"),
        ).pack(side="left", padx=(8, 0))
        ttk.Button(
            asr_buttons,
            text="使用现有 ASR 环境...",
            command=self._use_existing_asr,
        ).pack(side="left", padx=(8, 0))
        ttk.Button(
            asr_frame,
            text="下载 ASR 模型",
            command=self._download_asr_model,
        ).grid(row=1, column=0, sticky="w", pady=(6, 0))
        _hint_label(
            asr_frame,
            "CUDA 版需要 NVIDIA 显卡。没有 NVIDIA 显卡就用 CPU 版。"
            "运行环境 CUDA 约 5GB、CPU 约 1GB，语音模型约 897MB。",
        ).grid(row=2, column=0, sticky="ew", pady=(6, 0))

        python_frame = _titled_frame(
            tab, text="Python 3.12（必须）", padding=8
        )
        python_frame.grid(row=5, column=0, sticky="ew", pady=(8, 0))
        python_frame.columnconfigure(0, weight=1)
        ttk.Button(
            python_frame,
            text="安装 Python 3.12",
            command=self._install_python,
        ).grid(row=0, column=0, sticky="w")
        _hint_label(
            python_frame,
            "只在系统没有 Python 3.12 时需要。安装到 data/runtime/python312。",
        ).grid(row=1, column=0, sticky="ew", pady=(6, 0))

        ollama_frame = _titled_frame(
            tab, text="本地翻译 Ollama（可选）", padding=8
        )
        ollama_frame.grid(row=6, column=0, sticky="ew", pady=(8, 0))
        ollama_frame.columnconfigure(0, weight=1)

        self.comp_ollama = ttk.Label(
            ollama_frame, text="Ollama 本体：点击“刷新状态”查看"
        )
        self.comp_ollama.grid(row=0, column=0, sticky="w")
        ollama_buttons = ttk.Frame(ollama_frame)
        ollama_buttons.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        ttk.Button(
            ollama_buttons,
            text="删除Ollama",
            command=self._delete_ollama,
        ).pack(side="right")
        ttk.Button(
            ollama_buttons,
            text="安装 Ollama 本体",
            command=self._install_ollama,
        ).pack(side="left")
        ttk.Button(
            ollama_buttons,
            text="使用现有 Ollama...",
            command=self._use_existing_ollama,
        ).pack(side="left", padx=(8, 0))
        _hint_label(
            ollama_frame,
            "可选组件。绿色版解压到 data/runtime/ollama，不写注册表、不需要管理员。"
            "不装也能用云端翻译。",
        ).grid(row=2, column=0, sticky="ew", pady=(6, 0))

        model_row = ttk.Frame(ollama_frame)
        model_row.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        model_row.columnconfigure(1, weight=1)
        ttk.Label(model_row, text="推荐模型").grid(
            row=0, column=0, sticky="w", padx=(0, 8)
        )
        self.comp_model = tk.StringVar(value="")
        self.comp_model_box = ttk.Combobox(
            model_row,
            textvariable=self.comp_model,
            state="readonly",
            width=44,
        )
        self.comp_model_box.grid(row=0, column=1, sticky="ew")
        model_buttons = ttk.Frame(ollama_frame)
        model_buttons.grid(row=4, column=0, sticky="ew", pady=(6, 0))
        ttk.Button(
            model_buttons,
            text="删除下载的模型",
            command=self._delete_ollama_models,
        ).pack(side="right")
        ttk.Button(
            model_buttons,
            text="刷新推荐模型",
            command=self._refresh_component_models,
        ).pack(side="left")
        ttk.Button(
            model_buttons,
            text="下载所选本地模型",
            command=self._download_selected_model,
        ).pack(side="left", padx=(8, 0))
        _hint_label(
            ollama_frame,
            "按本机显存和内存推荐。模型下载到 data/ollama/models。"
            "下载完成后会自动在“翻译”页新增对应方案。",
        ).grid(row=5, column=0, sticky="ew", pady=(6, 0))

        qwen_frame = _titled_frame(
            tab, text="千问本地模型 Qwen4-35B-A3B（可选）", padding=8
        )
        qwen_frame.grid(row=7, column=0, sticky="ew", pady=(8, 0))
        qwen_frame.columnconfigure(0, weight=1)
        self.comp_qwen = ttk.Label(
            qwen_frame, text="千问模型：点击“刷新状态”查看"
        )
        self.comp_qwen.grid(row=0, column=0, sticky="w")
        qwen_buttons = ttk.Frame(qwen_frame)
        qwen_buttons.grid(row=1, column=0, sticky="w", pady=(6, 0))
        ttk.Button(
            qwen_buttons,
            text="下载并配置千问模型",
            command=self._download_qwen_model,
        ).pack(side="left")
        ttk.Button(
            qwen_buttons,
            text="删除千问模型",
            command=self._delete_qwen_model,
        ).pack(side="left", padx=(8, 0))
        _hint_label(
            qwen_frame,
            "大小约52G，需32G内存+8G显存及以上。"
            "下载完成后自动配置为当前翻译方案，无需再点“应用”，启动时自动启动模型。",
        ).grid(row=2, column=0, sticky="ew", pady=(6, 0))

    def _component_cfg(self) -> dict:
        try:
            return json.loads(self.config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _set_component_text(self, text: str) -> None:
        self.comp_status.configure(state="normal")
        self.comp_status.delete("1.0", "end")
        self.comp_status.insert("1.0", text)
        self.comp_status.configure(state="disabled")

    def _refresh_components(self) -> None:
        _ensure_component_imports()
        cfg = self._component_cfg()
        lines = []

        try:
            path = resolve_ffmpeg(cfg)
            lines.append(f"ffmpeg：{path}")
            lines.append(f"  {ffmpeg_version(path)}")
        except Exception as exc:
            lines.append(f"ffmpeg：未找到（{exc}）")
        managed = managed_ffmpeg()
        if managed:
            lines.append(f"  项目管理版本：{managed}")

        python = python_status(self.base_dir)
        lines.append("")
        lines.append(
            "Python 3.12："
            + ("已安装" if python["installed"] else "未安装（可用系统 Python）")
        )
        lines.append(f"  {python['path']}")
        if python["version"]:
            lines.append(f"  {python['version']}")

        runtime = asr_runtime_info(self.base_dir, cfg)
        if runtime["source"] == "managed":
            runtime_label = "已安装"
        elif runtime["source"] == "external":
            runtime_label = "使用现有环境"
        else:
            runtime_label = "未安装"
        lines.append("")
        lines.append("ASR 运行时：" + runtime_label)
        lines.append(f"  {runtime['python']}")
        if runtime["flavor"]:
            lines.append(f"  类型：{runtime['flavor']}")

        model = asr_model_status(asr_model_path(self.base_dir, cfg))
        lines.append(
            "ASR 模型："
            + ("已安装" if model["installed"] else "未安装")
        )
        lines.append(f"  {model['path']}")
        if model["installed"]:
            lines.append(f"  {model['size_bytes'] / (1024 * 1024):.0f} MB")

        gpus = detect_nvidia_gpus()
        lines.append("")
        lines.append("显卡：" + ("、".join(gpus) if gpus else "未检测到 NVIDIA 显卡"))

        exe = find_ollama(cfg, self.base_dir)
        if exe:
            try:
                version = ollama_version(exe) or "版本未知"
            except Exception:
                version = "版本未知"
            body = f"Ollama 本体：已找到（{version}）"
            lines.append("")
            lines.append(body)
            lines.append(f"  {exe}")
        else:
            body = "Ollama 本体：未安装（可选）"
            lines.append("")
            lines.append(body)
        if exe:
            if ollama_running():
                models = installed_models(exe)
                lines.append(
                    "  已安装模型：" + ("、".join(models) if models else "无")
                )
            else:
                lines.append("  未运行（启动后可查看模型）")
        lines.append(f"  模型目录：{DEFAULT_MODELS_DIR}")

        try:
            self.comp_ollama.configure(text=body)
        except Exception:
            pass

        try:
            qstatus = qwen4_status(self.base_dir, cfg)
        except Exception as exc:
            qstatus = None
            lines.append("")
            lines.append(f"千问本地模型：检测失败（{exc}）")
            qlabel = "千问模型：检测失败"
        else:
            scheme = qstatus.get("scheme")
            lines.append("")
            if qstatus["installed"]:
                size_gb = qstatus["size_bytes"] / (1024 ** 3)
                lines.append(f"千问本地模型：已安装（{size_gb:.1f}GB）")
                lines.append(f"  路径：{qstatus['install_dir']}")
                lines.append(
                    "  自动启动："
                    + (
                        "已配置"
                        if qstatus["configured"]
                        else "未配置（点击“下载并配置千问模型”可修复）"
                    )
                )
                if scheme:
                    suffix = (
                        "（当前方案）"
                        if qstatus["scheme_active"]
                        else "（未选中）"
                    )
                    lines.append(
                        f"  翻译方案：{scheme.get('name')}{suffix}"
                    )
                if qstatus["configured"]:
                    qlabel = "千问模型：已安装，已配置自动启动"
                else:
                    qlabel = "千问模型：已安装，自动启动未配置"
            elif qstatus["exists"]:
                lines.append("千问本地模型：未安装完整")
                lines.append(f"  路径：{qstatus['install_dir']}")
                qlabel = "千问模型：文件不完整"
            else:
                lines.append("千问本地模型：未安装（可选，约52G）")
                qlabel = "千问模型：未安装"
        try:
            self.comp_qwen.configure(text=qlabel)
        except Exception:
            pass
        self._set_component_text("\n".join(lines))

    def _check_ffmpeg(self) -> None:
        _ensure_component_imports()
        cfg = self._component_cfg()
        manifest_path = self.base_dir / "components.json"
        if not manifest_path.is_file():
            manifest_path = ROOT / "components.example.json"
        try:
            manifest = load_manifest_merged(
                manifest_path, ROOT / "components.example.json"
            )
            path = resolve_ffmpeg(cfg)
            current = ffmpeg_version(path)
            result = check_ffmpeg_update(current, manifest)
        except Exception as exc:
            messagebox.showerror("检查失败", str(exc), parent=self)
            return
        if not result["update_available"]:
            messagebox.showinfo(
                "ffmpeg 更新",
                f"当前已是最新：{result['latest']}",
                parent=self,
            )
            return
        url = str(result.get("url") or "").strip()
        mirror = str(result.get("mirror") or "").strip()
        primary = url or mirror
        if not primary:
            messagebox.showinfo(
                "ffmpeg 更新",
                f"当前：{result['current'] or '未知'}\n"
                f"最新：{result['latest']}\n\n"
                "发现新版本，但 components.json 里还没有下载地址，无法自动更新。",
                parent=self,
            )
            return
        size = int(result.get("size") or 0)
        size_text = (
            f"\n大小：约 {size / (1024 * 1024):.1f} MB" if size > 0 else ""
        )
        message = (
            f"当前：{result['current'] or '未知'}\n"
            f"最新：{result['latest']}{size_text}\n\n"
            "发现新版本，是否自动下载并安装？\n"
            "更新成功后会保留当前版本作为备用，"
            "下载或安装失败会继续使用当前版本。"
        )
        if not messagebox.askyesno(
            "发现 ffmpeg 新版本",
            message,
            parent=self,
            default=messagebox.NO,
        ):
            return
        args = ["install", "--url", primary, "--version", result["latest"]]
        if url and mirror and mirror != url:
            args.extend(["--mirror", mirror])
        sha256 = str(result.get("sha256") or "").strip()
        if sha256:
            args.extend(["--sha256", sha256])
        if size > 0:
            args.extend(["--size", str(size)])
        archive = str(result.get("archive") or "").strip().lower()
        if archive:
            args.extend(["--archive", archive])
        self._run_component_cli(
            "components.py",
            *args,
            on_done=self._ffmpeg_update_done,
            message=(
                "已在新窗口开始下载并安装新版本 ffmpeg，"
                "失败时会继续使用当前版本。"
            ),
        )

    def _ffmpeg_update_done(self, code: int) -> None:
        try:
            self._refresh_components()
        except Exception:
            pass
        if code == 0:
            self.status.configure(
                text="ffmpeg 更新完成，新版本将在下次启动时生效"
            )
            messagebox.showinfo(
                "更新完成",
                "ffmpeg 已更新成功，新版本将在下次启动时生效。",
                parent=self,
            )
            return
        self.status.configure(text="ffmpeg 更新失败，已继续使用当前版本")
        messagebox.showwarning(
            "ffmpeg 更新失败",
            "下载或安装失败，已继续使用当前版本。请查看命令窗口中的错误信息。",
            parent=self,
        )

    # ---------------------------------------------------------------- 检查更新
    def check_updates(self) -> None:
        if self._update_check_running:
            return
        self._update_check_running = True
        try:
            self.update_button.state(["disabled"])
        except tk.TclError:
            pass
        current = read_version(self.base_dir)
        outcomes: queue.Queue = queue.Queue()

        def worker() -> None:
            outcomes.put(self._compute_update_check(current))

        threading.Thread(
            target=worker, daemon=True, name="update-check"
        ).start()
        self._poll_update_check(outcomes)

    def _compute_update_check(self, current: str) -> tuple[str, object]:
        try:
            result = check_for_update(current)
        except Exception as exc:
            return ("error", str(exc))
        return ("ok", result)

    def _poll_update_check(self, outcomes: queue.Queue) -> None:
        try:
            outcome = outcomes.get_nowait()
        except queue.Empty:
            try:
                self.after(100, lambda: self._poll_update_check(outcomes))
            except tk.TclError:
                pass
            return
        self._finish_update_check(outcome)

    def _run_update_check(self) -> None:
        current = read_version(self.base_dir)
        self._finish_update_check(self._compute_update_check(current))

    def _finish_update_check(self, outcome: tuple[str, object]) -> None:
        self._update_check_running = False
        try:
            self.update_button.state(["!disabled"])
        except tk.TclError:
            pass
        kind, payload = outcome
        if kind == "error":
            if messagebox.askyesno(
                "检查更新失败",
                f"无法检查更新：{payload}\n\n"
                "是否打开项目发布页手动查看？",
                parent=self,
            ):
                open_release_page()
            return
        result = payload if isinstance(payload, dict) else {}
        current = str(result.get("current") or "")
        latest = str(result.get("latest") or "")
        if result.get("update_available"):
            if self._confirm_update_download(current, latest):
                open_release_page()
            return
        messagebox.showinfo(
            "检查更新",
            f"当前已是最新版本：{current}",
            parent=self,
        )

    def _confirm_update_download(self, current: str, latest: str) -> bool:
        dialog = tk.Toplevel(self)
        dialog.title("发现新版本")
        dialog.transient(self.winfo_toplevel())
        dialog.resizable(False, False)
        dialog.configure(bg=ui_theme.CONTENT_BG)
        dialog.withdraw()
        result = {"download": False}

        body = tk.Frame(dialog, bg=ui_theme.CONTENT_BG, padx=20, pady=16)
        body.pack(fill="both", expand=True)
        tk.Label(
            body,
            text="发现新版本",
            font=(ui_theme.FONT_FAMILY, 11, "bold"),
            bg=ui_theme.CONTENT_BG,
            fg=ui_theme.TEXT,
        ).pack(anchor="w")
        tk.Label(
            body,
            text=(
                f"当前版本：{current}\n"
                f"最新版本：{latest}\n\n"
                "是否前往项目发布页下载新版本？"
            ),
            font=_FONT,
            bg=ui_theme.CONTENT_BG,
            fg=ui_theme.TEXT,
            justify="left",
        ).pack(anchor="w", pady=(8, 14))
        buttons = tk.Frame(body, bg=ui_theme.CONTENT_BG)
        buttons.pack(anchor="e")

        def choose(value: bool) -> None:
            result["download"] = value
            dialog.destroy()

        ttk.Button(
            buttons, text="取消", command=lambda: choose(False)
        ).pack(side="right")
        ttk.Button(
            buttons,
            text="去下载",
            style="Primary.TButton",
            command=lambda: choose(True),
        ).pack(side="right", padx=(0, 8))

        dialog.protocol("WM_DELETE_WINDOW", lambda: choose(False))
        dialog.bind("<Escape>", lambda _event: choose(False))
        dialog.bind("<Return>", lambda _event: choose(True))
        dialog.update_idletasks()
        try:
            parent = self.winfo_toplevel()
            x = parent.winfo_rootx() + max(
                0, (parent.winfo_width() - dialog.winfo_reqwidth()) // 2
            )
            y = parent.winfo_rooty() + max(
                0, (parent.winfo_height() - dialog.winfo_reqheight()) // 2
            )
            dialog.geometry(f"+{x}+{y}")
        except tk.TclError:
            pass
        dialog.deiconify()
        dialog.grab_set()
        self.wait_window(dialog)
        return result["download"]

    def _install_asr(self, flavor: str) -> None:
        _ensure_component_imports()
        cfg = self._component_cfg()
        state = asr_install_state(self.base_dir, cfg)
        size = "约 5GB" if flavor == "cuda" else "约 1GB"
        if state["managed"]:
            if not messagebox.askyesno(
                "ASR 已安装",
                f"项目内 ASR 运行时已安装（{state['flavor'] or '未知'}）。\n"
                f"仍要重新安装（{size}）吗？",
                parent=self,
                default=messagebox.NO,
            ):
                return
        elif state["external"]:
            if not messagebox.askyesno(
                "已有 ASR 环境",
                f"检测到已有 ASR 环境：\n{state['python']}\n\n"
                f"仍要下载安装项目内运行时（{size}）吗？",
                parent=self,
                default=messagebox.NO,
            ):
                return
        elif not messagebox.askyesno(
            "安装 ASR 运行时",
            f"将下载 {size}，继续吗？",
            parent=self,
            default=messagebox.NO,
        ):
            return
        self._run_component_cli(
            "asr_setup.py",
            "install",
            "--flavor",
            flavor,
            on_done=self._asr_runtime_install_done,
            message="已在新窗口开始安装 ASR 运行时，完成后会提示。",
        )

    def _asr_runtime_install_done(self, code: int) -> None:
        try:
            self._refresh_components()
        except Exception:
            pass
        if code == 0:
            self.status.configure(text="ASR 运行时安装完成")
            messagebox.showinfo(
                "安装完成",
                "ASR 运行时已安装成功。",
                parent=self,
            )
            return
        self.status.configure(text="ASR 运行时安装失败")
        messagebox.showwarning(
            "ASR 运行时安装失败",
            "安装失败，请查看命令窗口中的错误信息。",
            parent=self,
        )

    def _download_asr_model(self) -> None:
        _ensure_component_imports()
        cfg = self._component_cfg()
        model_path = asr_model_path(self.base_dir, cfg)
        status = asr_model_status(model_path)
        if status["installed"]:
            size = status["size_bytes"] / (1024 * 1024)
            if not messagebox.askyesno(
                "ASR 模型已安装",
                f"已安装（约 {size:.0f} MB）：\n{status['path']}\n\n"
                "仍要重新下载（约 897MB）吗？",
                parent=self,
                default=messagebox.NO,
            ):
                return
        elif not messagebox.askyesno(
            "下载 ASR 模型",
            "将下载 SenseVoiceSmall（约 897MB），继续吗？",
            parent=self,
            default=messagebox.NO,
        ):
            return
        self._run_component_cli(
            "asr_setup.py",
            "download-model",
            on_done=self._asr_model_download_done,
            message="已在新窗口开始下载 ASR 模型，完成后会自动写入配置。",
        )

    def _asr_model_download_done(self, code: int) -> None:
        try:
            self._refresh_components()
        except Exception:
            pass
        if code == 0:
            self.status.configure(text="ASR 模型下载完成，配置已更新")
            messagebox.showinfo(
                "下载完成",
                "ASR 模型已下载成功，配置已更新。",
                parent=self,
            )
            return
        self.status.configure(text="ASR 模型下载失败")
        messagebox.showwarning(
            "ASR 模型下载失败",
            "模型下载失败，请查看命令窗口中的错误信息，或稍后重试。",
            parent=self,
        )

    def _install_python(self) -> None:
        _ensure_component_imports()
        status = python_status(self.base_dir)
        if status["installed"]:
            detail = status["version"] or "版本未知"
            messagebox.showinfo(
                "Python 已安装",
                f"项目 Python 已安装：\n{detail}\n{status['path']}",
                parent=self,
            )
            return
        candidate = find_python312(self.base_dir)
        if candidate:
            messagebox.showinfo(
                "不需要安装",
                f"系统已有 Python 3.12：\n{' '.join(candidate)}\n\n"
                "不需要再下载项目 Python。",
                parent=self,
            )
            return
        if not messagebox.askyesno(
            "安装 Python 3.12",
            "将下载官方 Python 3.12 安装包（约 25MB），继续吗？",
            parent=self,
            default=messagebox.NO,
        ):
            return
        self._run_component_cli(
            "python_setup.py",
            "install",
            on_done=self._python_install_done,
            message="已在新窗口开始安装 Python 3.12，完成后会提示。",
        )

    def _python_install_done(self, code: int) -> None:
        _ensure_component_imports()
        try:
            self._refresh_components()
        except Exception:
            pass
        if code == 0:
            self.status.configure(text="Python 3.12 安装完成")
            detail = ""
            try:
                status = python_status(self.base_dir)
            except Exception:
                status = {}
            if status.get("installed") and status.get("path"):
                detail = f"\n{status['path']}"
            messagebox.showinfo(
                "安装完成",
                f"Python 3.12 已安装成功。{detail}",
                parent=self,
            )
            return
        self.status.configure(text="Python 3.12 安装失败")
        messagebox.showwarning(
            "Python 安装失败",
            "安装失败，请查看命令窗口中的错误信息。",
            parent=self,
        )

    def _install_ollama(self) -> None:
        _ensure_component_imports()
        cfg = self._component_cfg()
        exe = find_ollama(cfg, self.base_dir)
        if exe:
            if not messagebox.askyesno(
                "Ollama 已存在",
                f"已找到 Ollama：\n{exe}\n\n"
                "仍要下载绿色版到项目目录（约 1.7GB）吗？",
                parent=self,
                default=messagebox.NO,
            ):
                return
        elif not messagebox.askyesno(
            "安装 Ollama 本体",
            "将下载官方绿色版（约 1.7GB），解压到 data/runtime/ollama。\n"
            "不需要管理员权限，继续吗？",
            parent=self,
            default=messagebox.NO,
        ):
            return
        self._run_component_cli(
            "ollama_setup.py",
            "install",
            on_done=self._ollama_install_done,
            message="已在新窗口开始安装 Ollama 本体，完成后会提示。",
        )

    def _ollama_install_done(self, code: int) -> None:
        try:
            self._refresh_components()
        except Exception:
            pass
        if code == 0:
            self.status.configure(text="Ollama 本体安装完成")
            messagebox.showinfo(
                "安装完成",
                "Ollama 本体已安装成功。",
                parent=self,
            )
            return
        self.status.configure(text="Ollama 本体安装失败")
        messagebox.showwarning(
            "Ollama 安装失败",
            "安装失败，请查看命令窗口中的错误信息。",
            parent=self,
        )

    def _refresh_component_models(self) -> None:
        _ensure_component_imports()
        try:
            catalog = load_model_catalog(ROOT / "models.json")
            hardware = hardware_info(self.base_dir)
            items = recommend_models(catalog, hardware)
        except Exception as exc:
            messagebox.showerror("读取模型清单失败", str(exc), parent=self)
            return
        usable = [item["id"] for item in items if item["level"] != "不适合"]
        self.comp_model_box.configure(values=usable)
        if usable and self.comp_model.get() not in usable:
            self.comp_model.set(usable[0])
        if not usable:
            messagebox.showwarning(
                "没有合适模型", "当前硬件没有可用的本地模型。", parent=self
            )

    def _download_selected_model(self) -> None:
        _ensure_component_imports()
        model = self.comp_model.get().strip()
        if not model:
            messagebox.showwarning(
                "未选择模型", "请先点“刷新推荐模型”并选择一个。", parent=self
            )
            return
        cfg = self._component_cfg()
        exe = find_ollama(cfg, self.base_dir)
        if exe and ollama_running():
            if model in installed_models(exe):
                if not messagebox.askyesno(
                    "本地模型已安装",
                    f"{model} 已安装。\n仍要重新下载/更新吗？",
                    parent=self,
                    default=messagebox.NO,
                ):
                    return
        if not messagebox.askyesno(
            "下载本地模型",
            f"将下载 {model}，继续吗？",
            parent=self,
            default=messagebox.NO,
        ):
            return
        self._run_component_cli(
            "ollama_setup.py",
            "pull",
            "--model",
            model,
            on_done=lambda code: self._local_model_downloaded(model, code),
            message=(
                "已在新窗口开始下载，完成后会自动在“翻译”页新增对应方案。"
            ),
        )

    def _use_existing_asr(self) -> None:
        _ensure_component_imports()
        path = filedialog.askopenfilename(
            parent=self,
            title="选择 ASR 环境的 python.exe",
            filetypes=[("Python", "python.exe"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            update_config_asr_paths(self.config_path, python_path=Path(path))
        except Exception as exc:
            messagebox.showerror("应用失败", str(exc), parent=self)
            return
        self._refresh_components()
        messagebox.showinfo("已切换", "已写入 config.json。", parent=self)

    def _use_existing_ollama(self) -> None:
        _ensure_component_imports()
        path = filedialog.askopenfilename(
            parent=self,
            title="选择 ollama.exe",
            filetypes=[("Ollama", "ollama.exe"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            update_config_ollama(self.config_path, exe=Path(path))
        except Exception as exc:
            messagebox.showerror("应用失败", str(exc), parent=self)
            return
        self._refresh_components()
        messagebox.showinfo("已切换", "已写入 config.json。", parent=self)

    def _delete_ollama(self) -> None:
        _ensure_component_imports()
        base = self.base_dir
        managed = runtime_dir(base)
        if not managed.exists():
            exe = find_ollama(self._component_cfg(), base)
            if exe:
                messagebox.showwarning(
                    "不会删除外部 Ollama",
                    f"当前使用的是现有 Ollama：\n{exe}\n\n"
                    "为避免误删系统或其他目录的 Ollama，本功能只删除"
                    "本程序下载安装到 data/runtime/ollama 的绿色版。",
                    parent=self,
                )
            else:
                messagebox.showinfo(
                    "未安装 Ollama",
                    "没有找到由本程序安装的 Ollama 本体。",
                    parent=self,
                )
            return
        if self._bot_running():
            messagebox.showwarning(
                "请先关闭机器人",
                "机器人正在运行，请先关闭机器人后再删除 Ollama 本体。",
                parent=self,
            )
            return
        size_gb = directory_size(managed) / (1024 ** 3)
        if not messagebox.askyesno(
            "删除 Ollama",
            f"将删除本程序安装的 Ollama 本体（约 {size_gb:.1f}GB）：\n"
            f"{managed}\n\n不会删除已下载的模型。确定删除吗？",
            parent=self,
            default=messagebox.NO,
        ):
            return
        try:
            result = remove_managed_ollama(base, self.config_path)
        except OSError as exc:
            messagebox.showerror(
                "删除失败",
                "Ollama 本体删除失败，可能文件正在使用。\n"
                "请先关闭机器人并退出 Ollama 后重试。\n\n"
                f"{exc}",
                parent=self,
            )
            return
        except Exception as exc:
            messagebox.showerror("删除失败", str(exc), parent=self)
            return
        self._refresh_components()
        if not result["removed"]:
            messagebox.showwarning(
                "删除失败",
                "没有删除任何 Ollama 文件，请稍后重试。",
                parent=self,
            )
            return
        extra = ""
        remaining = find_ollama(self._component_cfg(), base)
        if remaining:
            extra = f"\n\n仍检测到其他 Ollama：\n{remaining}"
        self.status.configure(text="Ollama 本体已删除")
        messagebox.showinfo(
            "删除完成",
            "Ollama 本体已删除"
            f"（释放 {result['bytes_freed'] / (1024 ** 3):.1f}GB）。"
            f"{extra}",
            parent=self,
        )

    def _delete_ollama_models(self) -> None:
        _ensure_component_imports()
        base = self.base_dir
        cfg = self._component_cfg()
        dirs = [item for item in ollama_models_dirs(base, cfg) if item.exists()]
        if not dirs:
            messagebox.showinfo(
                "没有下载的模型",
                "没有找到本程序下载的 Ollama 模型文件。",
                parent=self,
            )
            return
        total = sum(directory_size(item) for item in dirs)
        if total <= 0:
            messagebox.showinfo(
                "没有下载的模型",
                "模型目录为空，没有可删除的模型文件。",
                parent=self,
            )
            return
        if self._bot_running() or ollama_running():
            messagebox.showwarning(
                "Ollama 正在运行",
                "请先关闭机器人并退出 Ollama 后再删除模型，"
                "避免模型文件被占用。",
                parent=self,
            )
            return
        listing = "\n".join(f"  {item}" for item in dirs)
        if not messagebox.askyesno(
            "删除下载的模型",
            f"将删除以下本地模型文件（共约 {total / (1024 ** 3):.1f}GB）：\n"
            f"{listing}\n\n"
            "不会删除 Ollama 本体和翻译方案。确定删除吗？",
            parent=self,
            default=messagebox.NO,
        ):
            return
        try:
            result = remove_ollama_models(base, cfg)
        except OSError as exc:
            messagebox.showerror(
                "删除失败",
                "模型文件删除失败，可能正在被 Ollama 使用。\n"
                "请先关闭机器人和 Ollama 后重试。\n\n"
                f"{exc}",
                parent=self,
            )
            return
        except Exception as exc:
            messagebox.showerror("删除失败", str(exc), parent=self)
            return
        self._refresh_components()
        if not result["removed"]:
            messagebox.showwarning(
                "删除失败",
                "没有删除任何模型文件，请稍后重试。",
                parent=self,
            )
            return
        self.status.configure(text="已删除下载的 Ollama 模型")
        messagebox.showinfo(
            "删除完成",
            "已删除下载的本地模型"
            f"（释放 {result['bytes_freed'] / (1024 ** 3):.1f}GB）。\n"
            "Ollama 本体和翻译方案没有删除。",
            parent=self,
        )

    @staticmethod
    def _is_qwen_scheme(item: dict) -> bool:
        _ensure_component_imports()
        scheme_id = str(item.get("id") or "")
        if scheme_id in (QWEN4_SCHEME_ID, "qwen4-local-test"):
            return True
        return (
            str(item.get("api_base") or "").rstrip("/")
            == QWEN4_API_BASE.rstrip("/")
            and str(item.get("model") or "").strip() == QWEN4_MODEL_ID
        )

    def _sync_after_qwen_change(
        self, *, clean: bool, removing: bool = False
    ) -> None:
        if not self.load_ok:
            return
        if clean:
            self.load(apply_running=False)
            return
        self._sync_current_scheme()
        try:
            disk = load_scheme_store(self.base_dir)
        except Exception:
            disk = None
        if not disk:
            return
        disk_qwen = next(
            (
                dict(item)
                for item in disk["schemes"]
                if self._is_qwen_scheme(item)
            ),
            None,
        )
        kept = [
            item for item in self.schemes if not self._is_qwen_scheme(item)
        ]
        if not removing and disk_qwen is not None:
            ui_item = self._scheme_for_ui(disk_qwen)
            disk_id = str(ui_item.get("id") or "")
            kept = [
                item
                for item in kept
                if str(item.get("id") or "") != disk_id
            ]
            kept.append(ui_item)
            self.scheme_keys[disk_id] = scheme_key(self.base_dir, disk_qwen)
        self.schemes = kept
        if not self.schemes:
            self.schemes = [
                self._scheme_for_ui(dict(item)) for item in disk["schemes"]
            ]
            for item in disk["schemes"]:
                if self._is_qwen_scheme(item):
                    self.scheme_keys[str(item["id"])] = scheme_key(
                        self.base_dir, item
                    )
        active = str(disk.get("active") or "")
        if not any(
            str(item.get("id") or "") == active for item in self.schemes
        ):
            active = (
                str(self.schemes[0].get("id") or "") if self.schemes else ""
            )
        if active:
            self._refresh_scheme_choices()
            self._active_scheme_id = active
            self._load_scheme_into_ui(active)

    def _download_qwen_model(self) -> None:
        _ensure_component_imports()
        try:
            check = check_qwen4_hardware(self.base_dir)
        except Exception as exc:
            messagebox.showerror("硬件检测失败", str(exc), parent=self)
            return
        if not check["ok"]:
            messagebox.showwarning(
                "配置不符合要求",
                "本机配置不满足千问模型运行要求：\n"
                + "\n".join(f"  - {item}" for item in check["problems"])
                + "\n\n需要 32GB 内存 + 8GB 显存及以上。",
                parent=self,
            )
            return
        status = qwen4_status(self.base_dir, self._component_cfg())
        if status["installed"] and status["install_dir"]:
            install_dir = Path(status["install_dir"])
            detail = (
                f"检测到千问模型已安装：\n{install_dir}\n\n"
                "仍要重新下载/修复并重新配置吗？"
            )
        else:
            choice = choose_qwen4_install_dir(self.base_dir)
            if not choice["ok"]:
                messagebox.showwarning(
                    "磁盘空间不足",
                    "当前所有磁盘的剩余空间都不够下载千问模型。\n"
                    "大小约52G，至少需要约 "
                    f"{QWEN4_REQUIRED_FREE_BYTES / (1024 ** 3):.0f}GB 可用空间。\n\n"
                    "请清理磁盘或准备空间足够的磁盘后重试。",
                    parent=self,
                )
                return
            install_dir = Path(choice["path"])
            detail = (
                "将下载并配置千问本地模型 Qwen4-35B-A3B（约52G）。\n\n"
                f"安装目录：\n{install_dir}\n"
            )
            if choice["fallback"]:
                detail += (
                    "（项目所在磁盘空间不足，已自动选择空间足够的磁盘，"
                    f"剩余 {choice['free_bytes'] / (1024 ** 3):.1f}GB）\n"
                )
            detail += (
                "\n下载完成后会自动写入配置并切换为当前翻译方案，"
                "无需再点“应用”。继续吗？"
            )
        if not messagebox.askyesno(
            "下载并配置千问模型",
            detail,
            parent=self,
            default=messagebox.NO,
        ):
            return
        self._run_component_cli(
            "qwen_setup.py",
            "install",
            "--base-dir",
            str(self.base_dir),
            "--install-dir",
            str(install_dir),
            "--skip-hardware-check",
            on_done=lambda code: self._qwen_download_done(install_dir, code),
            message=(
                "已在新窗口开始下载千问模型，窗口里会显示进度，"
                "完成后会自动配置并提示。"
            ),
        )

    def _qwen_download_done(self, install_dir: Path, code: int) -> None:
        _ensure_component_imports()
        try:
            self._refresh_components()
        except Exception:
            pass
        if code != 0:
            self.status.configure(text="千问模型下载或配置失败")
            messagebox.showwarning(
                "下载或配置失败",
                "千问模型下载或配置失败，请查看下载窗口中的错误信息。\n"
                "已下载的文件会保留，再次点击“下载并配置千问模型”可继续。",
                parent=self,
            )
            return
        was_dirty = bool(self.load_ok and self._collect() != self.original)
        try:
            scheme = configure_qwen4(
                self.base_dir, install_dir, activate=True
            )
        except Exception as exc:
            self.status.configure(text="千问模型已下载，但写入配置失败")
            messagebox.showwarning(
                "配置失败",
                f"模型已下载，但写入机器人配置失败：\n{exc}",
                parent=self,
            )
            try:
                self._refresh_components()
            except Exception:
                pass
            return
        try:
            self._sync_after_qwen_change(clean=not was_dirty, removing=False)
        except Exception:
            pass
        try:
            self._refresh_components()
        except Exception:
            pass
        self.status.configure(text="千问模型已下载并配置，可直接启动")
        messagebox.showinfo(
            "下载并配置完成",
            f"千问本地模型已下载并配置为当前翻译方案“{scheme['name']}”。\n\n"
            "无需再点击“应用”，直接点击“启动”即可，"
            "机器人会自动启动该模型。",
            parent=self,
        )

    def _delete_qwen_model(self) -> None:
        _ensure_component_imports()
        cfg = self._component_cfg()
        status = qwen4_status(self.base_dir, cfg)
        has_config = isinstance(cfg.get("strata"), dict) or bool(
            status.get("scheme")
        )
        if not status["exists"] and not has_config:
            messagebox.showinfo(
                "未安装千问模型",
                "没有找到已下载的千问模型或相关配置。",
                parent=self,
            )
            return
        if self._bot_running():
            messagebox.showwarning(
                "请先关闭机器人",
                "机器人正在运行，请先关闭机器人后再删除千问模型。",
                parent=self,
            )
            return
        size_text = (
            f"（约 {status['size_bytes'] / (1024 ** 3):.1f}GB）"
            if status["size_bytes"]
            else ""
        )
        target = status["install_dir"] or "未找到安装目录"
        if not messagebox.askyesno(
            "删除千问模型",
            f"将删除千问本地模型文件{size_text}以及自动配置"
            f"（翻译方案和自动启动配置）：\n{target}\n\n"
            "删除后无法恢复，确定删除吗？",
            parent=self,
            default=messagebox.NO,
        ):
            return
        was_dirty = bool(self.load_ok and self._collect() != self.original)
        try:
            result = remove_qwen4(self.base_dir)
        except Exception as exc:
            messagebox.showerror("删除失败", str(exc), parent=self)
            return
        try:
            self._sync_after_qwen_change(clean=not was_dirty, removing=True)
        except Exception:
            pass
        try:
            self._refresh_components()
        except Exception:
            pass
        if result.get("delete_error"):
            self.status.configure(text="千问配置已删除，但模型文件未删完")
            messagebox.showwarning(
                "模型文件未完全删除",
                "已删除翻译方案和自动启动配置，但模型文件删除失败：\n"
                f"{result['delete_error']}\n\n"
                "请先关闭占用文件的程序后手动删除：\n"
                f"{result['install_dir']}",
                parent=self,
            )
            return
        if result["deleted"]:
            detail = (
                f"已删除千问模型文件{size_text}及自动配置"
                f"（释放 {result['bytes_freed'] / (1024 ** 3):.1f}GB）。"
            )
        elif result["removed_schemes"] or has_config:
            detail = "已删除千问模型的翻译方案和自动启动配置。"
        else:
            detail = "没有找到可删除的千问模型文件或配置。"
        self.status.configure(text="千问模型及配置已删除")
        messagebox.showinfo("删除完成", detail, parent=self)

    def _console_python(self) -> str:
        exe = Path(sys.executable)
        if exe.name.lower() == "pythonw.exe":
            candidate = exe.with_name("python.exe")
            if candidate.is_file():
                return str(candidate)
        return str(exe)

    def _run_component_cli(
        self,
        script: str,
        *args: str,
        on_done=None,
        message: str | None = None,
    ):
        cmd = [self._console_python(), str(ROOT / "tools" / script), *args]
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(
                subprocess, "CREATE_NEW_CONSOLE", 0
            )
        try:
            proc = subprocess.Popen(cmd, cwd=str(ROOT), **kwargs)
        except Exception as exc:
            messagebox.showerror("启动失败", str(exc), parent=self)
            return None
        if on_done is not None:
            self._watch_component_proc(proc, on_done)
        messagebox.showinfo(
            "已开始",
            message or "已在新窗口开始，完成后回到这里点“刷新状态”。",
            parent=self,
        )
        return proc

    def _watch_component_proc(
        self, proc, on_done, interval_ms: int = 1000
    ) -> None:
        def poll() -> None:
            try:
                if not self.winfo_exists():
                    return
            except tk.TclError:
                return
            code = proc.poll()
            if code is None:
                self.after(interval_ms, poll)
                return
            on_done(code)

        self.after(interval_ms, poll)

    def _find_local_scheme(self, model: str) -> dict | None:
        for item in self.schemes:
            if (
                str(item.get("type") or "").lower() == "ollama"
                and str(item.get("model") or "").strip() == model
            ):
                return item
        return None

    @staticmethod
    def _scheme_for_ui(scheme: dict) -> dict:
        item = dict(scheme)
        item["temperature"] = _fmt_number(
            _safe_float(item.get("temperature"), 0.3)
        )
        item["context_turns"] = str(item.get("context_turns", 3))
        return item

    def _add_pending_scheme(self, scheme: dict) -> None:
        if self._pending_schemes is None:
            return
        scheme_id = str(scheme.get("id") or "")
        if any(
            str(item.get("id") or "") == scheme_id
            for item in self._pending_schemes
        ):
            return
        self._pending_schemes.append(dict(scheme))
        if self._pending_keys is not None:
            self._pending_keys[scheme_id] = ""

    def _local_model_downloaded(self, model: str, code: int) -> None:
        try:
            self._refresh_components()
        except Exception:
            pass
        if code != 0:
            self.status.configure(
                text="本地模型下载失败，请查看下载窗口中的错误信息"
            )
            messagebox.showwarning(
                "下载失败",
                f"本地模型 {model} 下载失败，请查看下载窗口中的错误信息。",
                parent=self,
            )
            return
        if not self.load_ok:
            return
        self._sync_current_scheme()
        scheme = self._find_local_scheme(model)
        added = False
        if scheme is None:
            try:
                disk_scheme, _created = add_local_scheme(
                    self.base_dir, model
                )
            except Exception as exc:
                self.status.configure(
                    text=f"本地模型已下载，但自动添加翻译方案失败：{exc}"
                )
                messagebox.showwarning(
                    "下载完成",
                    f"本地模型 {model} 已下载成功，"
                    f"但自动添加翻译方案失败：{exc}",
                    parent=self,
                )
                return
            scheme = self._scheme_for_ui(disk_scheme)
            self.schemes.append(scheme)
            self.scheme_keys[str(scheme["id"])] = ""
            self._add_pending_scheme(scheme)
            self._refresh_scheme_choices()
            added = True
        name = str(scheme.get("name") or model)
        if added:
            self.status.configure(
                text=f"已自动添加翻译方案“{name}”，可在“翻译”页选择并应用"
            )
            messagebox.showinfo(
                "下载完成",
                f"本地模型 {model} 已下载成功，已自动添加翻译方案"
                f"“{name}”，可在“翻译”页选择并应用。",
                parent=self,
            )
        else:
            self.status.configure(
                text=f"本地模型已下载，翻译方案“{name}”已存在"
            )
            messagebox.showinfo(
                "下载完成",
                f"本地模型 {model} 已下载成功，翻译方案“{name}”已存在。",
                parent=self,
            )

    def _build_glossary_tab(self, tab: ttk.Frame) -> None:
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(4, weight=1)

        self.glossary_label = ttk.Label(tab, text="")
        self.glossary_label.grid(row=0, column=0, sticky="ew")
        _bind_adaptive_wrap(
            self.glossary_label, tab, (), minimum=160, padding=24
        )
        self.glossary_spec_hint = _hint_label(tab, _GLOSSARY_SPEC_TEXT)
        self.glossary_spec_hint.grid(
            row=1, column=0, sticky="ew", pady=(4, 6)
        )

        list_frame = _titled_frame(
            tab,
            text="该房间的术语表（勾选启用，可同时启用多个）",
            padding=8,
        )
        list_frame.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        list_frame.columnconfigure(0, weight=1)
        list_row = ttk.Frame(list_frame)
        list_row.grid(row=0, column=0, sticky="ew")
        list_row.columnconfigure(0, weight=1)
        self.glossary_listbox = tk.Listbox(
            list_row,
            height=4,
            exportselection=False,
            activestyle="none",
            font=_FONT,
            bg=ui_theme.FIELD_BG,
            fg=ui_theme.TEXT,
            selectbackground=ui_theme.SELECT_BG,
            selectforeground=ui_theme.TEXT,
            highlightthickness=1,
            highlightbackground=ui_theme.INPUT_BORDER,
            highlightcolor=ui_theme.ACCENT,
            relief="flat",
            bd=0,
        )
        self.glossary_listbox.grid(row=0, column=0, sticky="ew")
        list_scroll = ttk.Scrollbar(
            list_row, orient="vertical", command=self.glossary_listbox.yview
        )
        list_scroll.grid(row=0, column=1, sticky="ns")
        self.glossary_listbox.configure(yscrollcommand=list_scroll.set)
        self.glossary_listbox.bind(
            "<<ListboxSelect>>", self._on_glossary_select
        )

        controls = ttk.Frame(list_frame)
        controls.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        controls.columnconfigure(1, weight=1)
        self.glossary_enabled_check = ttk.Checkbutton(
            controls,
            text="启用当前术语表",
            variable=self.var_glossary_enabled,
            command=self._on_glossary_enabled_toggle,
        )
        self.glossary_enabled_check.grid(row=0, column=0, sticky="w")
        self.glossary_enabled_summary = ttk.Label(
            controls,
            text="",
            foreground=ui_theme.MUTED,
            font=_HINT_FONT,
            justify="left",
            anchor="w",
        )
        self.glossary_enabled_summary.grid(
            row=0, column=1, sticky="ew", padx=(8, 0)
        )
        _bind_adaptive_wrap(
            self.glossary_enabled_summary,
            controls,
            (self.glossary_enabled_check,),
            minimum=100,
            padding=20,
        )
        glossary_buttons = ttk.Frame(list_frame)
        glossary_buttons.grid(row=2, column=0, sticky="w", pady=(6, 0))
        self.btn_glossary_add = ttk.Button(
            glossary_buttons, text="新增术语表", command=self._add_glossary
        )
        self.btn_glossary_add.pack(side="left")
        self.btn_glossary_rename = ttk.Button(
            glossary_buttons,
            text="重命名当前术语表",
            command=self._rename_glossary,
        )
        self.btn_glossary_rename.pack(side="left", padx=(8, 0))
        self.btn_glossary_delete = ttk.Button(
            glossary_buttons,
            text="删除当前术语表",
            command=self._delete_glossary,
        )
        self.btn_glossary_delete.pack(side="left", padx=(8, 0))

        self.glossary_hint = _hint_label(tab, color="#b26a00")
        self.glossary_hint.grid(
            row=3, column=0, sticky="ew", pady=(0, 4)
        )

        text_frame = ttk.Frame(tab)
        text_frame.grid(row=4, column=0, sticky="nsew")
        text_frame.columnconfigure(0, weight=1)
        text_frame.rowconfigure(0, weight=1)
        self.glossary_text = tk.Text(
            text_frame, wrap="word", height=14, undo=True, font=_FONT
        )
        self.glossary_text.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(
            text_frame, orient="vertical", command=self.glossary_text.yview
        )
        scroll.grid(row=0, column=1, sticky="ns")
        self.glossary_text.configure(yscrollcommand=scroll.set)
        self.glossary_text.insert("1.0", self._glossary_buf)
        self.glossary_text.edit_modified(False)
        if not getattr(self.glossary_text, "_hint_bound", False):
            self.glossary_text.bind(
                "<<Modified>>", self._on_change_text_modified, add="+"
            )
            self.glossary_text._hint_bound = True
        self._refresh_glossary_ui()
        self._update_glossary_label()
        self._update_glossary_hint()

    def _selected_glossary(self) -> dict | None:
        for entry in self._glossaries:
            if entry.get("name") == self._glossary_selected:
                return entry
        return None

    def _sync_editor_to_selected(self) -> None:
        entry = self._selected_glossary()
        if entry is not None:
            entry["content"] = self._get_glossary_text()

    def _current_glossaries(self) -> list[dict]:
        text = self._get_glossary_text()
        result: list[dict] = []
        for entry in self._glossaries:
            item = {
                "name": str(entry.get("name") or ""),
                "enabled": bool(entry.get("enabled", True)),
                "content": str(entry.get("content") or ""),
            }
            if item["name"] == self._glossary_selected:
                item["content"] = text
            result.append(item)
        return result

    def _set_glossaries(
        self, entries, selected: str | None = None
    ) -> None:
        normalized = normalize_entries(entries)
        self._glossaries = normalized
        names = [item["name"] for item in normalized]
        if not names:
            self._glossary_selected = ""
            self._set_glossary_text("")
        else:
            if selected not in names:
                selected = names[0]
            self._glossary_selected = str(selected)
            entry = self._selected_glossary()
            self._set_glossary_text("" if entry is None else entry["content"])
        self._refresh_glossary_ui()
        self._update_glossary_label()

    def _refresh_glossary_ui(self) -> None:
        listbox = getattr(self, "glossary_listbox", None)
        if listbox is None:
            return
        try:
            listbox.delete(0, "end")
            for entry in self._glossaries:
                marker = "[启用] " if entry.get("enabled", True) else "[未启用] "
                listbox.insert("end", marker + str(entry.get("name") or ""))
            names = [item["name"] for item in self._glossaries]
            if self._glossary_selected in names:
                index = names.index(self._glossary_selected)
                listbox.selection_set(index)
                listbox.see(index)
            entry = self._selected_glossary()
            self.var_glossary_enabled.set(
                bool(entry.get("enabled", True)) if entry else False
            )
            has_entries = bool(self._glossaries)
            for widget in (
                getattr(self, "glossary_enabled_check", None),
                getattr(self, "btn_glossary_rename", None),
                getattr(self, "btn_glossary_delete", None),
            ):
                if widget is not None:
                    widget.state(["!disabled"] if has_entries else ["disabled"])
            if hasattr(self, "glossary_text"):
                self.glossary_text.configure(
                    state="normal" if has_entries else "disabled"
                )
            names_on = [
                str(item.get("name") or "")
                for item in self._glossaries
                if item.get("enabled", True)
            ]
            summary = getattr(self, "glossary_enabled_summary", None)
            if summary is not None:
                summary_text = (
                    "已启用：" + "、".join(names_on)
                    if names_on
                    else "已启用：无（不会追加任何术语）"
                )
                _set_adaptive_label_text(summary, summary_text)
        except tk.TclError:
            return

    def _on_glossary_select(self, _event=None) -> None:
        listbox = getattr(self, "glossary_listbox", None)
        if listbox is None:
            return
        selection = listbox.curselection()
        if not selection:
            return
        index = int(selection[0])
        if index < 0 or index >= len(self._glossaries):
            return
        name = self._glossaries[index]["name"]
        if name == self._glossary_selected:
            self.var_glossary_enabled.set(
                bool(self._glossaries[index].get("enabled", True))
            )
            return
        self._sync_editor_to_selected()
        self._glossary_selected = name
        self._set_glossary_text(
            str(self._glossaries[index].get("content") or "")
        )
        self.var_glossary_enabled.set(
            bool(self._glossaries[index].get("enabled", True))
        )
        self._update_glossary_label()

    def _on_glossary_enabled_toggle(self) -> None:
        if not self._glossaries:
            return
        self._sync_editor_to_selected()
        entry = self._selected_glossary()
        if entry is None:
            return
        entry["enabled"] = bool(self.var_glossary_enabled.get())
        self._refresh_glossary_ui()
        self._schedule_change_hint()

    def _add_glossary(self) -> None:
        if self.glossary_room_id <= 0:
            messagebox.showerror(
                "新增术语表", "请先填写有效的直播间号。", parent=self
            )
            return
        name = simpledialog.askstring(
            "新增术语表",
            "请输入术语表名称（例如：常用术语、原神）：",
            parent=self,
        )
        if name is None:
            return
        self._sync_editor_to_selected()
        entries = self._current_glossaries()
        try:
            valid_name = validate_glossary_name(name, entries)
        except ValueError as exc:
            messagebox.showwarning("名称无效", str(exc), parent=self)
            return
        self._glossaries.append(
            {"name": valid_name, "enabled": True, "content": ""}
        )
        self._glossary_selected = valid_name
        self._set_glossary_text("")
        self._refresh_glossary_ui()
        self._update_glossary_label()
        self._schedule_change_hint()
        self.status.configure(
            text=f"已新增术语表“{valid_name}”。点击底部“应用”后生效"
        )

    def _rename_glossary(self) -> None:
        entry = self._selected_glossary()
        if entry is None:
            return
        old_name = str(entry.get("name") or "")
        new_name = simpledialog.askstring(
            "重命名术语表",
            "请输入新的术语表名称：",
            initialvalue=old_name,
            parent=self,
        )
        if new_name is None:
            return
        self._sync_editor_to_selected()
        others = [item for item in self._glossaries if item is not entry]
        try:
            valid_name = validate_glossary_name(new_name, others)
        except ValueError as exc:
            messagebox.showwarning("名称无效", str(exc), parent=self)
            return
        if valid_name == old_name:
            return
        entry["name"] = valid_name
        self._glossary_selected = valid_name
        self._refresh_glossary_ui()
        self._update_glossary_label()
        self._schedule_change_hint()
        self.status.configure(
            text=(
                f"已将术语表“{old_name}”重命名为“{valid_name}”。"
                "点击底部“应用”后生效"
            )
        )

    def _delete_glossary(self) -> None:
        entry = self._selected_glossary()
        if entry is None:
            return
        name = entry["name"]
        if not messagebox.askyesno(
            "删除术语表",
            f"确定删除术语表“{name}”吗？\n点击底部“应用”后才会真正删除。",
            parent=self,
        ):
            return
        index = self._glossaries.index(entry)
        self._glossaries.pop(index)
        if self._glossaries:
            next_index = min(index, len(self._glossaries) - 1)
            self._glossary_selected = self._glossaries[next_index]["name"]
            self._set_glossary_text(
                str(self._glossaries[next_index].get("content") or "")
            )
        else:
            self._glossary_selected = ""
            self._set_glossary_text("")
        self._refresh_glossary_ui()
        self._update_glossary_label()
        self._schedule_change_hint()
        self.status.configure(
            text=f"已删除术语表“{name}”。点击底部“应用”后生效"
        )

    def _build_subtitle_tab(self, tab: ttk.Frame) -> None:
        from src.desktop_subtitle_ui import SubtitleSettingsPanel

        tab.columnconfigure(0, weight=1)
        _hint_label(
            tab,
            "桌面字幕的样式和窗口参数。修改后点底部“应用”保存，"
            "运行中的字幕窗口会立即更新，字幕未开启时下次开启生效。",
        ).grid(row=0, column=0, sticky="ew", pady=(0, 8))
        settings = getattr(self, "_subtitle_snapshot", None)
        if settings is None:
            settings = load_desktop_subtitle(self.base_dir)
        panel = SubtitleSettingsPanel(
            tab,
            settings=settings,
            on_change=self._schedule_change_hint,
        )
        panel.grid(row=1, column=0, sticky="ew")
        self.subtitle_panel = panel

    def _subtitle_style_settings(self) -> dict:
        panel = getattr(self, "subtitle_panel", None)
        if panel is not None:
            data = panel.collect_settings()
        else:
            data = getattr(
                self, "_subtitle_snapshot", None
            ) or load_desktop_subtitle(self.base_dir)
        normalized = normalize_desktop_subtitle(data)
        normalized["enabled"] = False
        normalized["window_x"] = None
        normalized["window_y"] = None
        return normalized

    def _build_skip_tab(self, tab: ttk.Frame) -> None:
        tab.columnconfigure(0, weight=1)
        tab.rowconfigure(2, weight=1)

        option_frame = _titled_frame(
            tab, text="翻译前过滤", padding=8
        )
        option_frame.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        option_frame.columnconfigure(1, weight=1)
        skip_enabled_row = ttk.Frame(option_frame)
        skip_enabled_row.grid(row=0, column=0, columnspan=2, sticky="ew")
        skip_enabled_check = ttk.Checkbutton(
            skip_enabled_row,
            text="启用台词过滤",
            variable=self.var_skip_enabled,
        )
        skip_enabled_check.pack(side="left")
        skip_enabled_hint = _inline_hint(
            skip_enabled_row, "命中后不调用翻译 API，自动跳过重复台词随过滤一起开启"
        )
        skip_enabled_hint.pack(
            side="left", padx=(8, 0), fill="x", expand=True
        )
        _bind_adaptive_wrap(
            skip_enabled_hint,
            skip_enabled_row,
            (skip_enabled_check,),
            minimum=140,
            padding=18,
        )
        skip_scope_row = ttk.Frame(option_frame)
        skip_scope_row.grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(4, 0)
        )
        skip_scope_check = ttk.Checkbutton(
            skip_scope_row,
            text="按本次直播累计",
            variable=self.var_skip_session_only,
        )
        skip_scope_check.pack(side="left")
        skip_scope_hint = _inline_hint(
            skip_scope_row,
            "不勾选按当前房间跨场次累计，勾选按本次直播累计",
        )
        skip_scope_hint.pack(side="left", padx=(8, 0), fill="x", expand=True)
        _bind_adaptive_wrap(
            skip_scope_hint,
            skip_scope_row,
            (skip_scope_check,),
            minimum=140,
            padding=18,
        )

        ttk.Label(option_frame, text="重复台词阈值").grid(
            row=2, column=0, sticky="w", pady=(8, 0)
        )
        threshold_row = ttk.Frame(option_frame)
        threshold_row.grid(row=2, column=1, sticky="ew", pady=(8, 0))
        threshold_spin = ttk.Spinbox(
            threshold_row,
            from_=2,
            to=20,
            increment=1,
            textvariable=self.var_skip_threshold,
            width=6,
        )
        threshold_spin.pack(side="left")
        threshold_hint = ttk.Label(
            threshold_row,
            text="同一句第 N 次起跳过，首次仍翻译，默认 3",
            foreground=ui_theme.MUTED,
            font=_HINT_FONT,
        )
        threshold_hint.pack(
            side="left", padx=6, fill="x", expand=True
        )
        _bind_adaptive_wrap(
            threshold_hint,
            threshold_row,
            (threshold_spin,),
            minimum=120,
            padding=18,
        )

        ttk.Label(option_frame, text="最短字数").grid(
            row=3, column=0, sticky="w", pady=(6, 0)
        )
        min_row = ttk.Frame(option_frame)
        min_row.grid(row=3, column=1, sticky="ew", pady=(6, 0))
        min_spin = ttk.Spinbox(
            min_row,
            from_=0,
            to=100,
            increment=1,
            textvariable=self.var_skip_min_len,
            width=6,
        )
        min_spin.pack(side="left")
        min_hint = ttk.Label(
            min_row,
            text="自动跳过只处理不少于此长度的文本，0 = 不限制，默认 6",
            foreground=ui_theme.MUTED,
            font=_HINT_FONT,
        )
        min_hint.pack(side="left", padx=6, fill="x", expand=True)
        _bind_adaptive_wrap(
            min_hint,
            min_row,
            (min_spin,),
            minimum=120,
            padding=18,
        )

        ttk.Label(option_frame, text="相似度阈值").grid(
            row=4, column=0, sticky="w", pady=(6, 0)
        )
        sim_row = ttk.Frame(option_frame)
        sim_row.grid(row=4, column=1, sticky="ew", pady=(6, 0))
        sim_spin = ttk.Spinbox(
            sim_row,
            from_=0,
            to=1,
            increment=0.05,
            textvariable=self.var_skip_similarity,
            width=6,
        )
        sim_spin.pack(side="left")
        sim_hint = ttk.Label(
            sim_row,
            text="0~1，越大越严格，0 = 只认完全一致，默认 0.90",
            foreground=ui_theme.MUTED,
            font=_HINT_FONT,
        )
        sim_hint.pack(side="left", padx=6, fill="x", expand=True)
        _bind_adaptive_wrap(
            sim_hint,
            sim_row,
            (sim_spin,),
            minimum=120,
            padding=18,
        )

        _hint_label(
            option_frame,
            "过滤在识别完成后、翻译请求前执行：命中后不扣翻译 token，"
            "不写翻译上下文。启用后会同时自动跳过重复台词。"
            "勾选“按本次直播累计”时只统计本次直播，不勾选时按当前房间跨场次累计。"
            "跳过记录固定写入日志（原文和译文）。",
        ).grid(row=5, column=0, columnspan=2, sticky="ew", pady=(4, 0))

        self.manual_frame = _titled_frame(
            tab, text="手动不翻译清单（当前房间）", padding=8
        )
        manual_frame = self.manual_frame
        manual_frame.grid(row=2, column=0, sticky="nsew", pady=(0, 8))
        manual_frame.columnconfigure(0, weight=1)
        manual_frame.rowconfigure(2, weight=1)
        self.skip_label = ttk.Label(manual_frame, text="")
        self.skip_label.grid(row=0, column=0, sticky="w")
        _hint_label(
            manual_frame,
            "格式：每行一条。普通行整句跳过，支持相似度匹配。\n"
            "匹配：含:关键词，包含该关键词即跳过。!关键词，白名单永不跳过。\n"
            "注释：以 # 开头，空行忽略。手动清单不受最短字数限制，切换直播间自动切换对应文件。",
        ).grid(row=1, column=0, sticky="ew", pady=(4, 6))
        skip_text_frame = ttk.Frame(manual_frame)
        skip_text_frame.grid(row=2, column=0, sticky="nsew")
        skip_text_frame.columnconfigure(0, weight=1)
        skip_text_frame.rowconfigure(0, weight=1)
        self.skip_text = tk.Text(
            skip_text_frame, wrap="word", height=10, undo=True, font=_FONT
        )
        self.skip_text.grid(row=0, column=0, sticky="nsew")
        skip_scroll = ttk.Scrollbar(
            skip_text_frame, orient="vertical", command=self.skip_text.yview
        )
        skip_scroll.grid(row=0, column=1, sticky="ns")
        self.skip_text.configure(yscrollcommand=skip_scroll.set)

        self.vp_frame = _titled_frame(
            tab, text="主播音色与人声过滤（防 BGM / 游戏 NPC / 唱歌）", padding=8
        )
        vp_frame = self.vp_frame
        vp_frame.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        vp_frame.columnconfigure(1, weight=1)
        sep_row = ttk.Frame(vp_frame)
        sep_row.grid(row=0, column=0, columnspan=2, sticky="ew")
        sep_chk = ttk.Checkbutton(
            sep_row, text="启用人声分离", variable=self.var_vocal_sep
        )
        sep_chk.pack(side="left")
        sep_hint = _inline_hint(
            sep_row, "断句前压低游戏 BGM 与音效，防止背景音把句子粘连拉长"
        )
        sep_hint.pack(side="left", padx=(8, 0), fill="x", expand=True)
        _bind_adaptive_wrap(sep_hint, sep_row, (sep_chk,), minimum=140)
        den_row = ttk.Frame(vp_frame)
        den_row.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        den_chk = ttk.Checkbutton(
            den_row, text="降噪音频送入识别", variable=self.var_feed_denoised
        )
        den_chk.pack(side="left")
        den_hint = _inline_hint(
            den_row,
            "仅在枪声或电音极吵导致识别乱码时勾选，日常杂谈建议关闭以保留自然原声",
        )
        den_hint.pack(side="left", padx=(8, 0), fill="x", expand=True)
        _bind_adaptive_wrap(den_hint, den_row, (den_chk,), minimum=140)
        vp_row = ttk.Frame(vp_frame)
        vp_row.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        vp_chk = ttk.Checkbutton(
            vp_row, text="启用主播声纹过滤", variable=self.var_voiceprint
        )
        vp_chk.pack(side="left")
        vp_hint = _inline_hint(
            vp_row, "只翻译音色匹配当前主播的语句，未采集声纹时自动放行"
        )
        vp_hint.pack(side="left", padx=(8, 0), fill="x", expand=True)
        _bind_adaptive_wrap(vp_hint, vp_row, (vp_chk,), minimum=140)
        ttk.Label(vp_frame, text="声纹相似度阈值").grid(
            row=3, column=0, sticky="w", pady=(8, 0)
        )
        vp_th_row = ttk.Frame(vp_frame)
        vp_th_row.grid(row=3, column=1, sticky="ew", pady=(8, 0))
        vp_th_spin = ttk.Spinbox(
            vp_th_row,
            from_=0.20,
            to=0.90,
            increment=0.02,
            textvariable=self.var_vp_threshold,
            width=6,
        )
        vp_th_spin.pack(side="left")
        vp_th_hint = _inline_hint(
            vp_th_row,
            "0.20~0.90，默认 0.48，越高越严，越低越不易误杀激动喊话",
        )
        vp_th_hint.pack(side="left", padx=(8, 0), fill="x", expand=True)
        _bind_adaptive_wrap(
            vp_th_hint, vp_th_row, (vp_th_spin,), minimum=120
        )
        ttk.Label(vp_frame, text="声纹短句放宽").grid(
            row=4, column=0, sticky="w", pady=(8, 0)
        )
        vp_relax_row = ttk.Frame(vp_frame)
        vp_relax_row.grid(row=4, column=1, sticky="ew", pady=(8, 0))
        vp_relax_spin = ttk.Spinbox(
            vp_relax_row,
            from_=0.0,
            to=0.30,
            increment=0.02,
            textvariable=self.var_vp_short_relax,
            width=6,
        )
        vp_relax_spin.pack(side="left")
        vp_relax_hint = _inline_hint(
            vp_relax_row,
            "短句（不足 2.2 秒）自动降低阈值，0 = 不放宽，默认 0.06",
        )
        vp_relax_hint.pack(side="left", padx=(8, 0), fill="x", expand=True)
        _bind_adaptive_wrap(
            vp_relax_hint, vp_relax_row, (vp_relax_spin,), minimum=120
        )
        self.vp_status_label = ttk.Label(
            vp_frame,
            font=("Microsoft YaHei UI", 9, "bold"),
            justify="left",
            anchor="w",
        )
        self.vp_status_label.grid(
            row=5, column=0, columnspan=2, sticky="ew", pady=(10, 4)
        )
        enroll_time_row = ttk.Frame(vp_frame)
        enroll_time_row.grid(
            row=6, column=0, columnspan=2, sticky="w", pady=(2, 4)
        )
        ttk.Label(enroll_time_row, text="有效人声时长").pack(side="left")
        ttk.Spinbox(
            enroll_time_row,
            from_=10,
            to=45,
            increment=5,
            textvariable=self.var_enroll_seconds,
            width=5,
        ).pack(side="left", padx=(6, 4))
        ttk.Label(enroll_time_row, text="秒").pack(side="left", padx=(0, 10))
        self.enroll_btns = ttk.Frame(vp_frame)
        self.enroll_btns.grid(
            row=7, column=0, columnspan=2, sticky="ew", pady=(2, 4)
        )
        self.btn_enroll_live = ttk.Button(
            self.enroll_btns,
            text="从当前直播间采集",
            command=lambda: self._start_voiceprint_enroll("live"),
        )
        self.btn_enroll_live.grid(
            row=0, column=0, sticky="w", padx=(0, 8)
        )
        self.btn_enroll_sys = ttk.Button(
            self.enroll_btns,
            text="录制电脑声音（录播/切片）",
            command=lambda: self._start_voiceprint_enroll("system"),
        )
        self.btn_enroll_sys.grid(
            row=0, column=1, sticky="w", padx=(0, 8)
        )
        self.btn_clear_vp = ttk.Button(
            self.enroll_btns,
            text="清除声纹",
            command=self._clear_current_voiceprint,
        )
        self.btn_clear_vp.grid(row=0, column=2, sticky="w")
        self.enroll_btns.bind(
            "<Configure>", self._layout_enroll_buttons, add="+"
        )
        enroll_prog_row = ttk.Frame(vp_frame)
        enroll_prog_row.grid(
            row=8, column=0, columnspan=2, sticky="ew", pady=(4, 0)
        )
        enroll_prog_row.columnconfigure(0, weight=1)
        self.enroll_progress = ttk.Progressbar(
            enroll_prog_row, mode="determinate", maximum=100
        )
        self.enroll_progress.grid(row=0, column=0, sticky="ew")
        self.btn_enroll_cancel = ttk.Button(
            enroll_prog_row,
            text="取消采集",
            command=self._cancel_voiceprint_enroll,
            state="disabled",
        )
        self.btn_enroll_cancel.grid(row=0, column=1, padx=(8, 0))
        self.enroll_hint = ttk.Label(
            vp_frame,
            text="尚未开始采集（主播未开播或背景太吵时，推荐打开杂谈录播或切片用“录制电脑声音”采集）",
            foreground=ui_theme.MUTED,
            font=_HINT_FONT,
            justify="left",
            anchor="w",
        )
        self.enroll_hint.grid(
            row=9, column=0, columnspan=2, sticky="ew", pady=(4, 0)
        )
        _bind_adaptive_wrap(
            self.vp_status_label,
            vp_frame,
            (),
            minimum=200,
            padding=20,
            textvar=self.var_vp_status,
        )
        _bind_adaptive_wrap(
            self.enroll_hint,
            vp_frame,
            (),
            minimum=200,
            padding=20,
        )
        self.skip_text.insert("1.0", self._skip_buf)
        self.skip_text.edit_modified(False)
        if not getattr(self.skip_text, "_hint_bound", False):
            self.skip_text.bind(
                "<<Modified>>", self._on_change_text_modified, add="+"
            )
            self.skip_text._hint_bound = True
        self._update_skip_label()

    def _layout_enroll_buttons(self, _event=None) -> None:
        """窄窗口下把声纹采集按钮换行，避免“清除声纹”被裁切。"""
        frame = getattr(self, "enroll_btns", None)
        if frame is None:
            return
        buttons = (
            self.btn_enroll_live,
            self.btn_enroll_sys,
            self.btn_clear_vp,
        )
        width = int(frame.winfo_width())
        if width <= 1:
            width = int(frame.winfo_reqwidth())
        gap = 8
        needed = sum(int(b.winfo_reqwidth()) for b in buttons) + gap * 2
        stacked = width < needed
        for button in buttons:
            button.grid_forget()
        if stacked:
            self.btn_enroll_live.grid(
                row=0, column=0, sticky="w", padx=(0, gap)
            )
            self.btn_enroll_sys.grid(
                row=0, column=1, sticky="w"
            )
            self.btn_clear_vp.grid(
                row=1, column=0, sticky="w", pady=(6, 0)
            )
        else:
            self.btn_enroll_live.grid(
                row=0, column=0, sticky="w", padx=(0, gap)
            )
            self.btn_enroll_sys.grid(
                row=0, column=1, sticky="w", padx=(0, gap)
            )
            self.btn_clear_vp.grid(row=0, column=2, sticky="w")

    # ---------------------------------------------------------------- 声纹采集
    def _apply_voiceprint_status(self, room_id: int, info: dict) -> None:
        if not isinstance(info, dict):
            self.var_vp_status.set(
                f"当前房间 {room_id or '-'} 声纹档案：读取失败"
            )
            return
        if not info.get("exists"):
            self.var_vp_status.set(
                f"当前房间 {room_id or '-'} 声纹档案：未采集（开启声纹过滤时自动放行）"
            )
            return
        sec = info.get("collected_seconds", 0.0)
        sec_text = f"，有效人声 {sec:.1f} 秒" if sec > 0 else ""
        source = info.get("source", "")
        src_text = f"，来源：{source}" if source else ""
        self.var_vp_status.set(
            f"当前房间 {room_id} 声纹档案：已建库（更新于 {info.get('updated_at', '')}{sec_text}{src_text}）"
        )

    def _cancel_vp_status_async(self) -> None:
        for attr in ("_vp_status_job", "_vp_status_start_job"):
            job = getattr(self, attr, None)
            if job is not None:
                try:
                    self.after_cancel(job)
                except tk.TclError:
                    pass
                setattr(self, attr, None)

    def _refresh_voiceprint_status(
        self, room_id: int | None = None
    ) -> None:
        if room_id is None:
            try:
                room_id = int(self.var_room.get().strip())
            except (TypeError, ValueError):
                room_id = 0
        self._vp_status_token += 1
        self._cancel_vp_status_async()
        _ensure_voice_imports()
        try:
            info = voiceprint_info(self.base_dir, room_id)
        except Exception:
            info = None
        self._apply_voiceprint_status(room_id, info)

    def _schedule_voiceprint_status(
        self, room_id: int, delay_ms: int = 250
    ) -> None:
        """延迟并在后台读取声纹档案，避免首屏启动时导入 numpy/读盘。"""
        self._vp_status_token += 1
        token = self._vp_status_token
        if self._vp_status_start_job is not None:
            try:
                self.after_cancel(self._vp_status_start_job)
            except tk.TclError:
                pass
            self._vp_status_start_job = None

        def start() -> None:
            self._vp_status_start_job = None
            if token != self._vp_status_token:
                return

            def worker() -> None:
                try:
                    _ensure_voice_imports()
                    info = voiceprint_info(self.base_dir, room_id)
                except Exception:
                    info = None
                self._vp_status_queue.put((token, room_id, info))

            threading.Thread(
                target=worker, name="voiceprint-status", daemon=True
            ).start()
            if self._vp_status_job is None:
                self._vp_status_job = self.after(
                    50, self._poll_voiceprint_status
                )

        self._vp_status_start_job = self.after(delay_ms, start)

    def _poll_voiceprint_status(self) -> None:
        self._vp_status_job = None
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        latest = None
        while True:
            try:
                item = self._vp_status_queue.get_nowait()
            except queue.Empty:
                break
            if item[0] == self._vp_status_token:
                latest = item
        if latest is not None:
            _token, room_id, info = latest
            self._apply_voiceprint_status(room_id, info)
            return
        self._vp_status_job = self.after(50, self._poll_voiceprint_status)

    def _start_voiceprint_enroll(self, source: str) -> None:
        _ensure_voice_imports()
        if (
            self.enroll_process is not None
            and self.enroll_process.poll() is None
        ):
            messagebox.showinfo(
                "正在采集",
                "声纹采集正在进行中，请稍候或点“取消采集”。",
                parent=self,
            )
            return
        try:
            room = int(self.var_room.get().strip())
            if room <= 0:
                raise ValueError
        except (TypeError, ValueError):
            messagebox.showerror(
                "直播间号", "请先填写有效的正整数直播间号。", parent=self
            )
            return
        ready, reason = voice_filter_ready(
            self.base_dir, require_loopback=(source == "system")
        )
        if not ready:
            messagebox.showerror("运行环境未就绪", reason, parent=self)
            return
        seconds = int(
            max(
                10,
                min(45, _safe_float(self.var_enroll_seconds.get(), 15)),
            )
        )
        self.var_enroll_seconds.set(str(seconds))
        gain_db = _safe_float(self.var_gain_db.get(), 0.0)
        script = self.base_dir / "tools" / "voiceprint_enroll.py"
        if not script.is_file():
            script = ROOT / "tools" / "voiceprint_enroll.py"
        if not script.is_file():
            messagebox.showerror(
                "找不到脚本", f"缺少 {script.name}", parent=self
            )
            return
        if source == "system":
            tip = (
                f"即将录制电脑扬声器或耳机正在播放的声音，为直播间 {room} 建立主播声纹档案"
                f"（攒够 {seconds} 秒有效人声自动完成）。\n\n"
                "建议：\n"
                "1. 先打开该主播无强烈 BGM、无他人连麦的杂谈录播或切片并开始播放。\n"
                "2. 采集期间暂停其他音乐或视频，避免系统提示音混入。\n\n"
                "现在开始采集吗？"
            )
        else:
            tip = (
                f"即将连接直播间 {room} 实时采集 {seconds} 秒主播有效人声。\n"
                "请确认主播当前正在开播且处于杂谈时段（若未开播请改用“录制电脑声音”）。\n\n"
                "现在开始采集吗？"
            )
        if not messagebox.askyesno("采集主播声纹", tip, parent=self):
            return
        cmd = [
            str(self._probe_python()),
            str(script),
            "--source",
            source,
            "--room",
            str(room),
            "--seconds",
            str(seconds),
            "--gain-db",
            _fmt_number(gain_db),
            "--base-dir",
            str(self.base_dir),
            "--json",
        ]
        while not self.enroll_queue.empty():
            try:
                self.enroll_queue.get_nowait()
            except queue.Empty:
                break
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(self.base_dir),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            messagebox.showerror("启动采集失败", str(exc), parent=self)
            return
        self.enroll_process = proc
        self.enroll_progress.configure(value=0)
        self.btn_enroll_live.state(["disabled"])
        self.btn_enroll_sys.state(["disabled"])
        self.btn_clear_vp.state(["disabled"])
        self.btn_enroll_cancel.state(["!disabled"])
        _set_adaptive_label_text(
            self.enroll_hint,
            "正在初始化采集器...",
            foreground=ui_theme.MUTED,
        )

        def reader() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                text = line.strip()
                if text.startswith("{"):
                    try:
                        self.enroll_queue.put(json.loads(text))
                    except ValueError:
                        pass
            proc.wait()
            self.enroll_queue.put({"type": "_eof", "rc": proc.returncode})

        threading.Thread(
            target=reader, daemon=True, name="vp-enroll"
        ).start()
        self.enroll_job = self.after(150, self._poll_voiceprint_enroll)

    def _poll_voiceprint_enroll(self) -> None:
        self.enroll_job = None
        finished = False
        while True:
            try:
                msg = self.enroll_queue.get_nowait()
            except queue.Empty:
                break
            kind = msg.get("type")
            if kind == "progress":
                col = float(msg.get("collected_sec") or 0.0)
                tgt = max(1.0, float(msg.get("target_sec") or 15.0))
                dbfs = float(msg.get("dbfs") or -60.0)
                hint = str(msg.get("hint") or "")
                self.enroll_progress.configure(
                    value=min(99.0, col / tgt * 100.0)
                )
                extra = f" | {hint}" if hint else ""
                _set_adaptive_label_text(
                    self.enroll_hint,
                    (
                        f"已采集有效人声：{col:.1f} / {tgt:.0f} 秒"
                        f"（当前电平 {dbfs:.1f} dBFS）{extra}"
                    ),
                    foreground=ui_theme.MUTED,
                )
            elif kind == "result":
                finished = True
                self._finish_voiceprint_enroll(msg)
            elif kind == "_eof" and not finished:
                finished = True
                self._finish_voiceprint_enroll(
                    {"ok": False, "error": "采集进程意外退出"}
                )
        if not finished and self.enroll_process is not None:
            self.enroll_job = self.after(
                150, self._poll_voiceprint_enroll
            )

    def _finish_voiceprint_enroll(self, msg: dict) -> None:
        self._stop_enroll()
        self.btn_enroll_live.state(["!disabled"])
        self.btn_enroll_sys.state(["!disabled"])
        self.btn_clear_vp.state(["!disabled"])
        self.btn_enroll_cancel.state(["disabled"])
        if msg.get("ok"):
            self.enroll_progress.configure(value=100)
            room = int(msg.get("room_id") or 0)
            sec = msg.get("collected_seconds")
            used = msg.get("used_segments")
            dropped = msg.get("dropped_outliers")
            self._refresh_voiceprint_status()
            _set_adaptive_label_text(
                self.enroll_hint,
                (
                    f"采集完成：有效人声 {sec} 秒"
                    f"（保留 {used} 段，自动剔除杂音 {dropped} 段）"
                ),
                foreground="#1b5e20",
            )
            self.status.configure(text=f"直播间 {room} 主播声纹采集完成")
        else:
            self.enroll_progress.configure(value=0)
            err = str(msg.get("error") or "未知错误")
            _set_adaptive_label_text(
                self.enroll_hint,
                f"采集未完成：{err}",
                foreground="#b71c1c",
            )
            messagebox.showwarning(
                "声纹采集未完成", err, parent=self
            )

    def _stop_enroll(self) -> None:
        if self.enroll_job is not None:
            try:
                self.after_cancel(self.enroll_job)
            except tk.TclError:
                pass
            self.enroll_job = None
        proc = self.enroll_process
        self.enroll_process = None
        if proc is None or proc.poll() is not None:
            return
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                    check=False,
                )
            except Exception:
                pass
        if proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    def _cancel_voiceprint_enroll(self) -> None:
        if self.enroll_process is None:
            return
        self._stop_enroll()
        self.btn_enroll_live.state(["!disabled"])
        self.btn_enroll_sys.state(["!disabled"])
        self.btn_clear_vp.state(["!disabled"])
        self.btn_enroll_cancel.state(["disabled"])
        self.enroll_progress.configure(value=0)
        _set_adaptive_label_text(
            self.enroll_hint,
            "已取消声纹采集",
            foreground=ui_theme.MUTED,
        )

    def _clear_current_voiceprint(self) -> None:
        _ensure_voice_imports()
        try:
            room = int(self.var_room.get().strip())
        except (TypeError, ValueError):
            return
        info = voiceprint_info(self.base_dir, room)
        if not info["exists"]:
            messagebox.showinfo(
                "清除声纹",
                f"当前房间 {room} 还没有采集过声纹档案。",
                parent=self,
            )
            return
        if not messagebox.askyesno(
            "清除声纹档案",
            f"确定删除直播间 {room} 的主播声纹档案吗？\n"
            "删除后在重新采集前，声纹过滤会自动放行所有语句。",
            parent=self,
        ):
            return
        delete_voiceprint(self.base_dir, room)
        self._refresh_voiceprint_status(room)
        self.status.configure(
            text=f"已清除房间 {room} 的主播声纹档案"
        )

    def _apply_system_audio_devices(self, devices) -> None:
        default_label = "系统默认输出（自动跟随）"
        current = self.var_test_audio_device.get().strip() or default_label
        values = [default_label]
        for name in devices or []:
            if name and name not in values:
                values.append(name)
        mapping = {default_label: ""}
        for name in values[1:]:
            mapping[name] = name
        self._test_audio_device_map = mapping
        combo = getattr(self, "test_audio_device_combo", None)
        if combo is not None:
            combo.configure(values=values)
        self.var_test_audio_device.set(
            current if current in values else default_label
        )

    def _refresh_system_audio_devices(self) -> None:
        _ensure_system_audio_imports()
        try:
            devices = list_output_devices()
        except Exception:
            devices = []
        self._apply_system_audio_devices(devices)

    def _start_system_audio_devices_refresh(self) -> None:
        """在后台线程枚举输出设备，避免主线程卡顿约 0.6 秒。"""
        job = getattr(self, "_audio_devices_start_job", None)
        if job is not None:
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass
            self._audio_devices_start_job = None
        if self._audio_devices_loading:
            return
        self._audio_devices_loading = True

        def worker() -> None:
            try:
                _ensure_system_audio_imports()
                devices = list_output_devices()
            except Exception:
                devices = []
            self._audio_devices_queue.put(devices)

        threading.Thread(
            target=worker, name="output-devices", daemon=True
        ).start()
        if self._audio_devices_job is None:
            self._audio_devices_job = self.after(
                50, self._poll_system_audio_devices
            )

    def _poll_system_audio_devices(self) -> None:
        self._audio_devices_job = None
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        try:
            devices = self._audio_devices_queue.get_nowait()
        except queue.Empty:
            self._audio_devices_job = self.after(
                50, self._poll_system_audio_devices
            )
            return
        self._audio_devices_loading = False
        self._apply_system_audio_devices(devices)

    def _start_system_audio_test(self) -> None:
        _ensure_system_audio_imports()
        if (
            self.audio_test_process is not None
            and self.audio_test_process.poll() is None
        ):
            messagebox.showinfo(
                "试译窗口已打开",
                "系统声音试译已在独立控制台窗口运行，请直接查看该窗口。",
                parent=self,
            )
            return
        if self._bot_running():
            messagebox.showinfo(
                "机器人运行中",
                "请先关闭当前机器人，再启动系统声音试译，避免同时加载两个 ASR 模型。",
                parent=self,
            )
            return
        if self.load_ok and self._collect() != self.original:
            answer = messagebox.askyesnocancel(
                "启动前应用",
                "有尚未应用的修改。\n\n"
                "是：应用后启动\n"
                "否：不应用，使用上次应用的设置启动\n"
                "取消：不启动",
                parent=self,
            )
            if answer is None:
                return
            if answer:
                self.save(quiet=True)
                if self._collect() != self.original:
                    return
        ready, reason = system_audio_ready()
        if not ready:
            messagebox.showerror("运行环境未就绪", reason, parent=self)
            return
        bat = self.base_dir / "系统声音试译.bat"
        if not bat.is_file():
            bat = ROOT / "系统声音试译.bat"
        if not bat.is_file():
            messagebox.showerror(
                "找不到启动脚本", f"缺少 {bat.name}", parent=self
            )
            return
        default_label = "系统默认输出（自动跟随）"
        label = (
            self.var_test_audio_device.get().strip() or default_label
        )
        device = self._test_audio_device_map.get(label, "")
        if label == default_label:
            device = ""
        cmd = [
            "cmd.exe",
            "/c",
            bat.name,
            "--base-dir",
            str(self.base_dir),
        ]
        if device:
            cmd += ["--device", device]
        env = os.environ.copy()
        env.pop("DANMAKUBOT_WINDOW", None)
        try:
            kwargs = {
                "cwd": str(bat.parent),
                "creationflags": getattr(
                    subprocess, "CREATE_NEW_CONSOLE", 0
                ),
                "env": env,
            }
            startup = hidden_console_startup_info(
                self.base_dir, key=SYSTEM_AUDIO_CONSOLE_KEY
            )
            if startup is not None:
                kwargs["startupinfo"] = startup
            proc = subprocess.Popen(cmd, **kwargs)
        except OSError as exc:
            messagebox.showerror("启动试译失败", str(exc), parent=self)
            return
        self.audio_test_process = proc
        self._reset_subtitle_for_launch()
        self.var_test_audio_status.set(
            f"已在独立控制台窗口启动（输出设备：{label}），"
            "实时日志请看新打开的黑窗口，关闭窗口或按 Ctrl+C 停止"
        )
        self.status.configure(
            text="系统声音试译已在新控制台窗口启动（只写日志，不发弹幕）"
        )

    # ---------------------------------------------------------------- 读取
    def _lock_held(self, path: Path) -> bool:
        try:
            from src.lock import SingleInstanceLock
        except Exception:
            return False
        lock = SingleInstanceLock(path)
        if not lock.acquire():
            return True
        lock.release()
        return False

    def _subtitle_runtime_running(self) -> bool:
        if self._bot_running():
            return True
        process = self.audio_test_process
        if process is not None and process.poll() is None:
            return True
        return self._lock_held(
            self.base_dir / "data" / "system_audio_test.lock"
        )

    def _apply_subtitle_button(self, active: bool) -> None:
        self._subtitle_active = bool(active)
        button = getattr(self, "subtitle_button", None)
        if button is None:
            return
        button.configure(
            style="Primary.TButton" if active else "TButton"
        )

    def _sync_subtitle_button(self) -> None:
        running = self._subtitle_runtime_running()
        enabled = bool(
            load_desktop_subtitle(self.base_dir).get("enabled", False)
        )
        self._apply_subtitle_button(running and enabled)

    def _reset_subtitle_for_launch(self) -> None:
        try:
            set_desktop_subtitle_enabled(self.base_dir, False)
        except OSError:
            pass
        self._apply_subtitle_button(False)

    def _on_desktop_subtitle_click(self) -> None:
        running = self._subtitle_runtime_running()
        current = bool(
            load_desktop_subtitle(self.base_dir).get("enabled", False)
        )
        if not running:
            if current:
                try:
                    set_desktop_subtitle_enabled(self.base_dir, False)
                except OSError:
                    pass
            self._apply_subtitle_button(False)
            messagebox.showinfo(
                "字幕",
                "字幕需要先启动后才能使用。\n"
                "请点击底部“启动”运行机器人，或在“运行”页点击"
                "“开始系统声音试译”。\n"
                "未登录 B 站小号时机器人无法启动，"
                "可先用系统声音试译使用字幕。",
                parent=self,
            )
            return
        enabled = not current
        try:
            set_desktop_subtitle_enabled(self.base_dir, enabled)
        except OSError as exc:
            messagebox.showerror(
                "字幕", f"保存字幕设置失败：{exc}", parent=self
            )
            return
        self._apply_subtitle_button(enabled)
        if enabled:
            self.status.configure(
                text="字幕已开启：原文和译文将显示在桌面字幕窗口"
            )
        else:
            self.status.configure(text="字幕已关闭")

    def load(self, *, apply_running: bool = True) -> None:
        self.loading = True
        self._cancel_room_switch()
        self.glossary_drafts = {}
        self.skip_drafts = {}
        try:
            self._load(apply_running=apply_running)
        finally:
            self.loading = False
        self._update_scheme_controls()
        if self.load_ok:
            self.original = self._collect()

    def _load(self, *, apply_running: bool = True) -> None:
        self.load_ok = False
        self._reset_running_state()
        try:
            ensure_file(
                self.ini_path, self.base_dir / "用户设置.example.ini"
            )
            ini = read_ini(self.ini_path)
        except SettingsError as exc:
            messagebox.showerror("读取设置失败", str(exc), parent=self)
            return

        try:
            ensure_file(
                self.config_path, self.base_dir / "config.example.json"
            )
        except SettingsError as exc:
            messagebox.showerror("读取配置失败", str(exc), parent=self)
            return

        run = ini.get("运行", {})
        danmaku = ini.get("弹幕", {})
        audio = ini.get("音频", {})
        vad = ini.get("识别", {})
        translation = ini.get("翻译", {})
        skip_ini = ini.get("跳过台词", {})
        skip_defaults = DEFAULTS["skip_lines"]
        vf_ini = ini.get("音色过滤", {})
        vf_defaults = DEFAULTS["voice_filter"]

        self.var_room.set(str(run.get("直播间号", DEFAULTS["room_id"])))
        self.var_dry.set(_parse_bool(run.get("试运行"), True))
        self.var_preload_asr.set(
            _parse_bool(
                run.get("提前预加载模型"), DEFAULTS["preload_asr"]
            )
        )
        keep_waiting = _parse_bool(
            run.get("结束后继续等待"), DEFAULTS["keep_waiting"]
        )
        shutdown_after_live = _parse_bool(
            run.get("下播后关机"), DEFAULTS["shutdown_after_live"]
        )
        if keep_waiting and shutdown_after_live:
            shutdown_after_live = False
        self.var_stay_after_live.set(keep_waiting)
        self.var_shutdown_after_live.set(shutdown_after_live)
        self.var_interval_min.set(
            str(
                danmaku.get(
                    "发送间隔最小",
                    _fmt_number(
                        DEFAULTS["danmaku"]["send_interval_min_seconds"]
                    ),
                )
            )
        )
        self.var_interval_max.set(
            str(
                danmaku.get(
                    "发送间隔最大",
                    _fmt_number(
                        DEFAULTS["danmaku"]["send_interval_max_seconds"]
                    ),
                )
            )
        )
        self.var_prefix.set(str(danmaku.get("前缀", DEFAULTS["danmaku"]["prefix"])))
        self.var_suffix.set(str(danmaku.get("后缀", DEFAULTS["danmaku"]["suffix"])))
        self.var_max_len.set(
            str(danmaku.get("最大字数", DEFAULTS["danmaku"]["max_length"]))
        )
        self.var_min_len.set(
            str(danmaku.get("最小字数", DEFAULTS["danmaku"]["min_length"]))
        )
        self.var_strip.set(_parse_bool(danmaku.get("删除末尾句号"), True))
        try:
            repeat = read_repeat_guard(self.config_path)
        except Exception:
            repeat = {
                "enabled": True,
                "min_length": 6,
                "max_consecutive": 2,
                "reset_after": 3,
            }
        self.var_repeat_enabled.set(bool(repeat["enabled"]))
        self.var_repeat_min_len.set(str(repeat["min_length"]))
        self.var_repeat_max.set(str(repeat["max_consecutive"]))
        self.var_repeat_reset.set(str(repeat["reset_after"]))
        self.var_skip_enabled.set(
            _parse_bool(
                skip_ini.get("启用台词过滤"), skip_defaults["enabled"]
            )
        )
        self.var_skip_session_only.set(
            _parse_bool(
                skip_ini.get("按本次直播累计"),
                skip_defaults["session_only"],
            )
        )
        skip_threshold = _safe_float(
            skip_ini.get("重复台词阈值"),
            skip_defaults["repeat_threshold"],
        )
        self.var_skip_threshold.set(str(int(round(skip_threshold))))
        skip_min_length = _safe_float(
            skip_ini.get("跳过最短字数"), skip_defaults["min_length"]
        )
        self.var_skip_min_len.set(str(int(round(skip_min_length))))
        self.var_skip_similarity.set(
            _fmt_number(
                _safe_float(
                    skip_ini.get("跳过相似度阈值"),
                    skip_defaults["similarity_threshold"],
                )
            )
        )
        self.var_vocal_sep.set(
            _parse_bool(
                vf_ini.get("启用人声分离"),
                vf_defaults["enable_vocal_separation"],
            )
        )
        self.var_feed_denoised.set(
            _parse_bool(
                vf_ini.get("降噪音频送入识别"),
                vf_defaults["feed_denoised_to_asr"],
            )
        )
        self.var_voiceprint.set(
            _parse_bool(
                vf_ini.get("启用声纹过滤"),
                vf_defaults["enable_voiceprint"],
            )
        )
        self.var_vp_threshold.set(
            _fmt_number(
                _safe_float(
                    vf_ini.get("声纹相似度阈值"),
                    vf_defaults["similarity_threshold"],
                )
            )
        )
        self.var_vp_short_relax.set(
            _fmt_number(
                _safe_float(
                    vf_ini.get("声纹短句放宽"),
                    vf_defaults["short_threshold_relax"],
                )
            )
        )
        energy_value = _safe_float(
            vad.get("能量阈值百分比"),
            DEFAULTS["vad"]["energy_threshold"] * 100.0,
        )
        self.var_energy.set(str(_round_percent(energy_value)))
        self.var_gain_db.set(
            _fmt_number(
                _safe_float(
                    audio.get("音量增益"),
                    DEFAULTS["audio"]["gain_db"],
                )
            )
        )
        self.var_vad_mode.set(
            self._vad_mode_label(
                vad.get("阈值模式", DEFAULTS["vad"]["mode"])
            )
        )
        self.var_margin_db.set(
            _fmt_number(
                _safe_float(
                    vad.get("自适应灵敏度"),
                    DEFAULTS["vad"]["noise_margin_db"],
                )
            )
        )
        self.var_floor_dbfs.set(
            _fmt_number(
                _safe_float(
                    vad.get("绝对静音门限"),
                    DEFAULTS["vad"]["absolute_floor_dbfs"],
                )
            )
        )
        self.var_max_speech.set(
            _fmt_number(
                _safe_float(
                    vad.get("最长一句"),
                    DEFAULTS["vad"]["max_speech_seconds"],
                )
            )
        )
        self.var_silence.set(
            _fmt_number(
                _safe_float(
                    vad.get("句末停顿"),
                    DEFAULTS["vad"]["silence_seconds"],
                )
            )
        )
        self._update_vad_controls()
        try:
            store = ensure_scheme_store(self.base_dir, ini=ini)
        except (SchemeError, DpapiError, OSError) as exc:
            messagebox.showerror(
                "读取翻译方案失败", str(exc), parent=self
            )
            return
        self.schemes = [dict(item) for item in store["schemes"]]
        for item in self.schemes:
            item["temperature"] = _fmt_number(
                _safe_float(item.get("temperature"), 0.3)
            )
            item["context_turns"] = str(item.get("context_turns", 3))
        self._original_scheme_ids = {
            str(item.get("id") or "") for item in self.schemes
        }
        self.scheme_keys = {
            str(item["id"]): scheme_key(self.base_dir, item)
            for item in self.schemes
        }
        active = str(store.get("active") or "")
        preferred = str(translation.get("翻译方案") or "").strip()
        if preferred:
            for item in self.schemes:
                if preferred in (item.get("name"), item.get("id")):
                    active = item["id"]
                    break
        self._active_scheme_id = active
        self._refresh_scheme_choices()
        self._load_scheme_into_ui(active)

        try:
            poll_seconds, max_wait_seconds = read_timeouts(self.config_path)
        except SettingsError as exc:
            messagebox.showerror("读取等待设置失败", str(exc), parent=self)
            poll_seconds, max_wait_seconds = 30, 7200
        self.var_poll_seconds.set(str(poll_seconds))
        self.var_wait_minutes.set(
            str(max(1, int(round(max_wait_seconds / 60.0))))
        )

        self._refresh_account()

        raw_prompt = translation.get("提示词", "@提示词.txt")
        self.prompt_is_literal = not str(raw_prompt).strip().startswith("@")
        try:
            self.prompt_path = prompt_path(self.base_dir, raw_prompt)
            if self.prompt_is_literal:
                prompt_content = str(raw_prompt)
            else:
                if self.prompt_path == self.base_dir / "提示词.txt":
                    ensure_file(
                        self.prompt_path, self.base_dir / "提示词.example.txt"
                    )
                prompt_content = read_text(self.prompt_path, "")
        except SettingsError as exc:
            messagebox.showerror("读取提示词失败", str(exc), parent=self)
            prompt_content = ""
            self.prompt_path = self.base_dir / "提示词.txt"
        self._set_prompt_text(prompt_content)
        self._update_prompt_label()

        try:
            room_id = int(self.var_room.get().strip())
        except ValueError:
            room_id = 0
        self.global_audio = {
            "gain_db": self.var_gain_db.get(),
            "vad_mode": self._vad_mode_value(),
            "noise_margin_db": self.var_margin_db.get(),
            "absolute_floor_dbfs": self.var_floor_dbfs.get(),
        }
        self._apply_audio_profile(room_id)
        self._refresh_room_history(room_id)
        self._load_glossary_room(room_id)
        self.skip_room_id = room_id
        self.skip_path = self._skip_path_for(room_id)
        try:
            skip_content = read_text(self.skip_path, "")
        except SettingsError as exc:
            messagebox.showerror("读取不翻译台词失败", str(exc), parent=self)
            skip_content = ""
        self._set_skip_text(skip_content)
        self._update_skip_label()
        if self._defer_tabs:
            self._schedule_voiceprint_status(room_id)
        else:
            self._refresh_voiceprint_status(room_id)
        if apply_running:
            self._apply_running_settings(room_id)

        self._update_banner()
        self._update_energy_label()
        self._subtitle_snapshot = load_desktop_subtitle(self.base_dir)
        panel = getattr(self, "subtitle_panel", None)
        if panel is not None:
            panel.load_settings(self._subtitle_snapshot)
        self.original = self._collect()
        self.status.configure(text="")
        self.load_ok = True

    # ---------------------------------------------------------------- 翻译方案
    def _find_scheme(self, scheme_id: str | None = None) -> dict | None:
        target = scheme_id or self._active_scheme_id
        for item in self.schemes:
            if item.get("id") == target:
                return item
        return None

    def _scheme_type_value(self) -> str:
        return _LABEL_SCHEME_TYPES.get(
            self.var_scheme_type.get(), "openai"
        )

    @staticmethod
    def _scheme_type_label(kind: str) -> str:
        return _SCHEME_TYPE_LABELS.get(kind, _SCHEME_TYPE_LABELS["openai"])

    def _refresh_scheme_choices(self) -> None:
        if hasattr(self, "scheme_combo"):
            self.scheme_combo.configure(
                values=[str(item.get("name") or "") for item in self.schemes]
            )

    def _load_scheme_into_ui(self, scheme_id: str) -> None:
        scheme = self._find_scheme(scheme_id)
        if scheme is None:
            return
        self._switching_scheme = True
        try:
            self._active_scheme_id = str(scheme["id"])
            self.var_scheme.set(str(scheme.get("name") or ""))
            self.var_scheme_name.set(str(scheme.get("name") or ""))
            self.var_scheme_type.set(
                self._scheme_type_label(str(scheme.get("type") or "openai"))
            )
            self.var_model.set(str(scheme.get("model") or ""))
            self.var_api_base.set(str(scheme.get("api_base") or ""))
            self.var_proxy.set(str(scheme.get("proxy") or ""))
            self.var_context.set(str(scheme.get("context_turns", 3)))
            self.var_temperature.set(
                _fmt_number(
                    _safe_float(scheme.get("temperature"), 0.3)
                )
            )
            thinking = str(scheme.get("thinking_style") or "auto")
            self.var_thinking.set(
                _THINKING_LABELS.get(thinking, _THINKING_LABELS["auto"])
            )
            self.var_streaming.set(bool(scheme.get("streaming", True)))
            self.var_json_response.set(
                bool(scheme.get("json_response", False))
            )
            self.var_no_system_role.set(
                bool(scheme.get("no_system_role", False))
            )
            self.var_api_key.set(
                self.scheme_keys.get(str(scheme["id"]), "")
            )
            self.var_show_key.set(False)
            if hasattr(self, "key_entry"):
                self.key_entry.configure(show="*")
        finally:
            self._switching_scheme = False
        self._update_scheme_controls()

    def _sync_current_scheme(self) -> None:
        if self.loading or self._switching_scheme or self._running_view:
            return
        scheme = self._find_scheme()
        if scheme is None:
            return
        kind = self._scheme_type_value()
        scheme["name"] = self.var_scheme_name.get().strip()
        scheme["type"] = kind
        scheme["model"] = self.var_model.get().strip()
        if kind == "ollama":
            scheme["api_base"] = LOCAL_API_BASE
            scheme["proxy"] = ""
        else:
            scheme["api_base"] = self.var_api_base.get().strip()
            scheme["proxy"] = self.var_proxy.get().strip()
            self.scheme_keys[str(scheme["id"])] = self.var_api_key.get()
        scheme["context_turns"] = self.var_context.get().strip()
        scheme["temperature"] = self.var_temperature.get().strip()
        scheme["thinking_style"] = (
            "off"
            if kind == "ollama"
            else _LABEL_THINKING.get(self.var_thinking.get(), "auto")
        )
        scheme["streaming"] = bool(self.var_streaming.get())
        scheme["json_response"] = bool(self.var_json_response.get())
        scheme["no_system_role"] = bool(self.var_no_system_role.get())

    def _on_scheme_selected(self) -> None:
        if self._switching_scheme or self.loading:
            return
        chosen = self.var_scheme.get().strip()
        target = None
        for item in self.schemes:
            if str(item.get("name") or "") == chosen:
                target = item
                break
        if target is None or target.get("id") == self._active_scheme_id:
            return
        if self._running_translation:
            self._leave_running_view(
                restore_audio=True, restore_glossary=True
            )
            target = next(
                (
                    item
                    for item in self.schemes
                    if str(item.get("name") or "") == chosen
                ),
                None,
            )
            if target is None or target.get("id") == self._active_scheme_id:
                return
        self._sync_current_scheme()
        self._load_scheme_into_ui(str(target["id"]))
        self.profile_hint.configure(text=f"已切换到方案：{target['name']}")

    def _on_scheme_type_changed(self) -> None:
        if self._switching_scheme or self.loading:
            return
        if self._scheme_type_value() == "ollama":
            self.var_api_base.set(LOCAL_API_BASE)
            self.var_proxy.set("")
            self.var_thinking.set(_THINKING_LABELS["off"])
            if not self.var_model.get().strip():
                self.var_model.set(DEFAULT_LOCAL_MODEL)
        elif self.var_thinking.get() == _THINKING_LABELS["off"]:
            self.var_thinking.set(_THINKING_LABELS["auto"])
        self._update_scheme_controls()

    def _update_scheme_controls(self) -> None:
        if not hasattr(self, "model_entry"):
            return
        local = self._scheme_type_value() == "ollama"
        self._set_widget_enabled(self.model_entry, True)
        self._set_widget_enabled(self.scheme_name_entry, True)
        self._set_widget_enabled(self.api_base_entry, not local)
        self._set_widget_enabled(self.proxy_entry, not local)
        self._set_widget_enabled(self.key_entry, not local)
        self._set_widget_enabled(self.show_key_check, not local)
        self._set_widget_enabled(self.clear_key_button, not local)
        self._set_widget_enabled(self.context_spin, True)
        self._set_widget_enabled(self.temperature_spin, True)
        if hasattr(self, "thinking_combo"):
            self._set_widget_enabled(self.thinking_combo, not local)
            if local:
                self.var_thinking.set(_THINKING_LABELS["off"])
        if local:
            self.profile_hint.configure(
                text=(
                    "本地 Ollama：启动时自动启动/停止 Ollama。"
                    "API 地址固定 127.0.0.1:11434，不需要 Key 和代理。"
                    "下载本地模型后会自动新增方案。"
                )
            )
        else:
            self.profile_hint.configure(
                text=(
                    "OpenAI 兼容方案：地址、模型、Key、温度、上下文都独立存储。"
                    "代理留空就是直连。"
                )
            )

    @staticmethod
    def _norm_newlines(text: str) -> str:
        return str(text or "").replace("\r\n", "\n").replace("\r", "\n")

    def _get_prompt_text(self) -> str:
        widget = getattr(self, "prompt_text", None)
        if widget is not None:
            return widget.get("1.0", "end-1c")
        return self._prompt_buf

    def _set_prompt_text(self, text: str) -> None:
        norm = self._norm_newlines(text)
        self._prompt_buf = norm
        widget = getattr(self, "prompt_text", None)
        if widget is not None:
            widget.delete("1.0", "end")
            widget.insert("1.0", norm)
            widget.edit_modified(False)

    def _get_glossary_text(self) -> str:
        widget = getattr(self, "glossary_text", None)
        if widget is not None:
            return widget.get("1.0", "end-1c")
        return self._glossary_buf

    def _set_glossary_text(self, text: str) -> None:
        norm = self._norm_newlines(text)
        self._glossary_buf = norm
        widget = getattr(self, "glossary_text", None)
        if widget is not None:
            state = "normal"
            try:
                state = str(widget.cget("state"))
            except tk.TclError:
                pass
            if state != "normal":
                widget.configure(state="normal")
            widget.delete("1.0", "end")
            widget.insert("1.0", norm)
            widget.edit_modified(False)
            if state != "normal":
                widget.configure(state=state)

    def _get_skip_text(self) -> str:
        widget = getattr(self, "skip_text", None)
        if widget is not None:
            return widget.get("1.0", "end-1c")
        return self._skip_buf

    def _set_skip_text(self, text: str) -> None:
        norm = self._norm_newlines(text)
        self._skip_buf = norm
        widget = getattr(self, "skip_text", None)
        if widget is not None:
            widget.delete("1.0", "end")
            widget.insert("1.0", norm)
            widget.edit_modified(False)

    def _collect(self) -> dict:
        self._sync_current_scheme()
        glossaries = self._current_glossaries()
        return {
            "room_id": self.var_room.get().strip(),
            "dry_run": bool(self.var_dry.get()),
            "preload_asr": bool(self.var_preload_asr.get()),
            "keep_waiting": bool(self.var_stay_after_live.get()),
            "shutdown_after_live": bool(
                self.var_shutdown_after_live.get()
            ),
            "wait_minutes": self.var_wait_minutes.get().strip(),
            "poll_seconds": self.var_poll_seconds.get().strip(),
            "interval_min": self.var_interval_min.get().strip(),
            "interval_max": self.var_interval_max.get().strip(),
            "prefix": self.var_prefix.get(),
            "suffix": self.var_suffix.get(),
            "max_length": self.var_max_len.get().strip(),
            "min_length": self.var_min_len.get().strip(),
            "strip_period": bool(self.var_strip.get()),
            "repeat_guard_enabled": bool(self.var_repeat_enabled.get()),
            "repeat_guard_min_length": self.var_repeat_min_len.get().strip(),
            "repeat_guard_max_consecutive": self.var_repeat_max.get().strip(),
            "repeat_guard_reset_after": self.var_repeat_reset.get().strip(),
            "skip_enabled": bool(self.var_skip_enabled.get()),
            "skip_session_only": bool(self.var_skip_session_only.get()),
            "skip_repeat_threshold": self.var_skip_threshold.get().strip(),
            "skip_min_length": self.var_skip_min_len.get().strip(),
            "skip_similarity": self.var_skip_similarity.get().strip(),
            "skip_manual": self._get_skip_text(),
            "skip_room_id": self.skip_room_id,
            "vocal_separation_enabled": bool(self.var_vocal_sep.get()),
            "feed_denoised_to_asr": bool(self.var_feed_denoised.get()),
            "voiceprint_enabled": bool(self.var_voiceprint.get()),
            "voiceprint_threshold": self.var_vp_threshold.get().strip(),
            "voiceprint_short_relax": self.var_vp_short_relax.get().strip(),
            "energy_percent": self._energy_text(),
            "gain_db": self.var_gain_db.get().strip(),
            "vad_mode": self._vad_mode_value(),
            "noise_margin_db": self.var_margin_db.get().strip(),
            "absolute_floor_dbfs": self.var_floor_dbfs.get().strip(),
            "max_speech_seconds": self.var_max_speech.get().strip(),
            "silence_seconds": self.var_silence.get().strip(),
            "scheme_id": self._active_scheme_id,
            "scheme_name": self.var_scheme_name.get().strip(),
            "scheme_type": self._scheme_type_value(),
            "scheme_display": self.var_scheme.get().strip(),
            "model": self.var_model.get().strip(),
            "api_base": self.var_api_base.get().strip(),
            "proxy": self.var_proxy.get().strip(),
            "context_turns": self.var_context.get().strip(),
            "temperature": self.var_temperature.get().strip(),
            "thinking": self.var_thinking.get(),
            "streaming": bool(self.var_streaming.get()),
            "json_response": bool(self.var_json_response.get()),
            "no_system_role": bool(self.var_no_system_role.get()),
            "api_key": self.var_api_key.get(),
            "schemes_state": json.dumps(
                self.schemes, ensure_ascii=False, sort_keys=True
            ),
            "scheme_keys_state": tuple(
                sorted(self.scheme_keys.items())
            ),
            "prompt": self._get_prompt_text(),
            "glossary": combine_enabled(glossaries),
            "glossary_entries": json.dumps(
                glossaries, ensure_ascii=False, sort_keys=True
            ),
            "glossary_room_id": self.glossary_room_id,
            "subtitle": json.dumps(
                self._subtitle_style_settings(),
                ensure_ascii=False,
                sort_keys=True,
            ),
        }

    def _energy_text(self) -> str:
        try:
            return str(_round_percent(float(self.var_energy.get())))
        except (tk.TclError, TypeError, ValueError):
            return ""

    def _on_energy_scale(self, value) -> None:
        try:
            rounded = _round_percent(float(value))
        except (TypeError, ValueError):
            return
        rounded = max(0, min(100, rounded))
        if self.var_energy.get() != str(rounded):
            self.var_energy.set(str(rounded))

    def _on_energy_spin(self) -> None:
        try:
            rounded = _round_percent(float(self.var_energy.get()))
        except (tk.TclError, TypeError, ValueError):
            return
        rounded = max(0, min(100, rounded))
        self.var_energy.set(str(rounded))

    def _vad_mode_value(self) -> str:
        return _LABEL_MODES.get(self.var_vad_mode.get(), "adaptive")

    @staticmethod
    def _vad_mode_label(raw) -> str:
        text = str(raw or "").strip().lower()
        return _MODE_FIXED if text in _FIXED_MODE_TEXT else _MODE_ADAPTIVE

    def _set_widget_enabled(self, widget, enabled: bool) -> None:
        widget.state(["!disabled"] if enabled else ["disabled"])

    def _update_vad_controls(self) -> None:
        if not hasattr(self, "margin_spin"):
            return
        adaptive = self._vad_mode_value() == "adaptive"
        for widget in (
            self.margin_label,
            self.margin_spin,
            self.margin_unit,
            self.floor_label,
            self.floor_spin,
            self.floor_unit,
        ):
            self._set_widget_enabled(widget, adaptive)
        self.adaptive_hint.configure(
            foreground=ui_theme.INFO_TEXT if adaptive else ui_theme.MUTED
        )
        # 只禁用内部控件，不禁用整个 LabelFrame，否则 clam 会用默认的
        # 米灰色禁用底色，与固定百分比模式下的浅蓝灰置灰色调不一致。
        self._set_widget_enabled(self.energy_scale, not adaptive)
        self._set_widget_enabled(self.energy_spin, not adaptive)
        self.vad_mode_hint.configure(
            text=(
                "自动跟随底噪，换直播间通常不用重调"
                if adaptive
                else "固定百分比，跨直播间可能需要重调"
            )
        )

    def _on_stay_after_live_toggled(self) -> None:
        if (
            self.var_stay_after_live.get()
            and self.var_shutdown_after_live.get()
        ):
            self.var_shutdown_after_live.set(False)

    def _on_shutdown_after_live_toggled(self) -> None:
        if (
            self.var_shutdown_after_live.get()
            and self.var_stay_after_live.get()
        ):
            self.var_stay_after_live.set(False)

    def _update_banner(self) -> None:
        if self.var_dry.get():
            text = "试运行：只翻译，不会发弹幕"
            bg, fg = "#e8f5e9", "#1b5e20"
        else:
            text = "真实发送：启动后会发弹幕"
            bg, fg = "#ffebee", "#b71c1c"
        self.banner_row.configure(bg=bg)
        self.banner_controls.configure(bg=bg)
        self.version_label.configure(bg=bg)
        self.banner.configure(text=text, bg=bg, fg=fg)

    def _update_energy_label(self) -> None:
        text = self._energy_text()
        self.var_energy_text.set(f"当前：{text}%" if text else "请输入整数")

    def _update_prompt_label(self) -> None:
        if not hasattr(self, "prompt_label"):
            return
        try:
            display = str(self.prompt_path.relative_to(self.base_dir))
        except ValueError:
            display = str(self.prompt_path)
        note = (
            "（原提示词直接写在 INI 里，应用后会迁到文件）"
            if self.prompt_is_literal
            else ""
        )
        _set_adaptive_label_text(self.prompt_label, f"文件：{display}{note}")

    def _update_glossary_label(self) -> None:
        if not hasattr(self, "glossary_label"):
            return
        room = int(self.glossary_room_id or 0)
        if room <= 0:
            _set_adaptive_label_text(
                self.glossary_label, "当前房间：未选择直播间"
            )
            return
        total = len(self._glossaries)
        enabled = sum(
            1 for item in self._glossaries if item.get("enabled", True)
        )
        selected = self._glossary_selected or "无"
        _set_adaptive_label_text(
            self.glossary_label,
            (
                f"当前房间：{room} · 正在编辑：{selected}"
                f"（共 {total} 个术语表，已启用 {enabled} 个）"
            ),
        )

    def _refresh_room_history(self, current_room: int) -> None:
        candidates = []
        if current_room > 0:
            candidates.append(current_room)
        candidates.extend(load_history(self.history_path))
        candidates.extend(rooms_from_glossaries(self.base_dir))
        self.room_history = normalize_rooms(candidates)[:MAX_HISTORY]
        self._update_room_choices()

    def _update_room_choices(self) -> None:
        combo = getattr(self, "room_combo", None)
        if combo is not None:
            combo.configure(values=[str(room) for room in self.room_history])

    def delete_history_room(self) -> None:
        """删除当前选中的历史直播间及其音频配置、术语表。"""
        _ensure_voice_imports()
        try:
            room = int(self.var_room.get().strip())
        except (TypeError, ValueError):
            room = 0
        if room <= 0 or room not in self.room_history:
            messagebox.showinfo(
                "删除历史直播间",
                "请先从下拉列表选择要删除的历史直播间。",
                parent=self,
            )
            return
        glossary_path = glossary_legacy_path(self.base_dir, room)
        glossary_store = glossary_store_path(self.base_dir, room)
        skip_path = self._skip_path_for(room)
        repeat_path = repeat_state_path(self.base_dir, room)
        details = ["直播间历史记录", "该房间的音频配置"]
        if glossary_path.exists():
            details.insert(1, f"术语表文件 {glossary_path.name}")
        if glossary_store.exists():
            details.append("该房间的术语表（可含多个场景）")
        if skip_path.exists():
            details.append(f"不翻译台词文件 {skip_path.name}")
        if repeat_path.exists():
            details.append("该房间的自动跳过记录")
        if voiceprint_info(self.base_dir, room)["exists"]:
            details.append("该房间的主播声纹档案")
        if not messagebox.askyesno(
            "删除历史直播间",
            f"确定删除历史直播间 {room} 吗？\n\n将同时删除：\n- "
            + "\n- ".join(details)
            + "\n\n删除后无法恢复。",
            parent=self,
        ):
            return
        self._cancel_room_switch()
        errors: list[str] = []
        try:
            remove_room(self.history_path, room)
        except OSError:
            errors.append("直播间历史")
        try:
            delete_profile(self.base_dir, room)
        except OSError:
            errors.append("音频配置")
        try:
            delete_glossaries(self.base_dir, room)
        except OSError:
            errors.append("术语表")
        try:
            skip_path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            errors.append("不翻译台词")
        try:
            delete_repeat_state(self.base_dir, room)
        except OSError:
            errors.append("自动跳过记录")
        try:
            delete_voiceprint(self.base_dir, room)
        except OSError:
            errors.append("主播声纹档案")

        # 已删除房间在内存里的草稿也要清掉，避免下次应用把文件写回来。
        self.glossary_drafts.pop(room, None)
        self.skip_drafts.pop(room, None)
        if self.glossary_room_id == room:
            self._load_glossary_room(0)
        elif self.glossary_room_id > 0:
            self._stash_glossary()
        if self.skip_room_id == room:
            self.skip_room_id = 0
            self._set_skip_text("")
        elif self.skip_room_id > 0:
            self._stash_skip_list()
        candidates = load_history(self.history_path)
        candidates.extend(rooms_from_glossaries(self.base_dir))
        self.room_history = normalize_rooms(candidates)[:MAX_HISTORY]
        self._update_room_choices()
        if self.room_history:
            next_room = self.room_history[0]
            self.var_room.set(str(next_room))
            self._load_glossary_room(next_room)
            self._load_skip_room(next_room)
            self._apply_audio_profile(next_room)
            self._apply_running_settings(next_room)
            self._refresh_voiceprint_status(next_room)
        else:
            self.var_room.set("")
            self._load_glossary_room(0)
            self.skip_room_id = 0
            self.skip_path = self.base_dir / "0不翻译台词.txt"
            self._update_skip_label()
            self._refresh_voiceprint_status(0)
        self._update_glossary_hint()
        if errors:
            messagebox.showwarning(
                "部分内容删除失败",
                f"删除直播间 {room} 时，以下内容未能删除：\n"
                + "\n".join(errors),
                parent=self,
            )
            self.status.configure(text=f"删除直播间 {room} 时部分失败")
        else:
            self.status.configure(text=f"已删除历史直播间 {room}")

    def _on_room_changed(self) -> None:
        if self.loading:
            return
        self._update_glossary_hint()
        self._cancel_room_switch()
        # 输入过程中不要每按一个数字就切文件，停顿后再切。
        self.room_switch_job = self.after(350, self._apply_room_change)

    def _cancel_room_switch(self) -> None:
        if self.room_switch_job is None:
            return
        try:
            self.after_cancel(self.room_switch_job)
        except tk.TclError:
            pass
        self.room_switch_job = None

    def _select_room_now(self) -> None:
        self._cancel_room_switch()
        self._apply_room_change()

    def _apply_room_change(self) -> None:
        self.room_switch_job = None
        if self.loading:
            return
        try:
            room = int(self.var_room.get().strip())
        except (TypeError, ValueError):
            self._update_glossary_hint()
            return
        if room <= 0 or room == self.glossary_room_id:
            self._update_glossary_hint()
            return
        self._stash_glossary()
        self._load_glossary_room(room)
        self._stash_skip_list()
        self._load_skip_room(room)
        if self._apply_audio_profile(room):
            self.status.configure(text=f"已载入 {room} 的音频配置")
        self._apply_running_settings(room)
        self._update_glossary_hint()
        self._refresh_voiceprint_status(room)

    def _load_glossary_room(self, room: int) -> None:
        self.glossary_room_id = int(room or 0)
        if self.glossary_room_id <= 0:
            self.glossary_path = self.base_dir / "术语表.txt"
            self._set_glossaries([])
            self._update_glossary_label()
            self._update_glossary_hint()
            return
        self.glossary_path = glossary_legacy_path(
            self.base_dir, self.glossary_room_id
        )
        if room in self.glossary_drafts:
            entries = [
                dict(item) for item in self.glossary_drafts[room]
            ]
        else:
            try:
                entries = load_glossaries(self.base_dir, self.glossary_room_id)
            except (OSError, UnicodeError) as exc:
                messagebox.showerror(
                    "读取术语表失败", str(exc), parent=self
                )
                entries = []
        self._set_glossaries(entries)
        self._update_glossary_label()
        self._update_glossary_hint()

    def _stash_glossary(self) -> None:
        if self.glossary_room_id > 0:
            self.glossary_drafts[self.glossary_room_id] = (
                self._current_glossaries()
            )

    def _skip_path_for(self, room: int) -> Path:
        return self.base_dir / f"{int(room)}不翻译台词.txt"

    def _load_skip_room(self, room: int) -> None:
        self.skip_room_id = room
        self.skip_path = self._skip_path_for(room)
        if room in self.skip_drafts:
            content = self.skip_drafts[room]
        else:
            try:
                content = read_text(self.skip_path, "")
            except SettingsError as exc:
                messagebox.showerror("读取不翻译台词失败", str(exc), parent=self)
                content = ""
        self._set_skip_text(content)
        self._update_skip_label()

    def _stash_skip_list(self) -> None:
        if self.skip_room_id > 0:
            self.skip_drafts[self.skip_room_id] = self._get_skip_text()

    def _update_skip_label(self) -> None:
        if not hasattr(self, "skip_label"):
            return
        try:
            display = str(self.skip_path.relative_to(self.base_dir))
        except ValueError:
            display = str(self.skip_path)
        self.skip_label.configure(text=f"当前编辑：{display}")

    def _apply_audio_profile(self, room: int) -> bool:
        profile = load_profile(self.base_dir, room)
        if not profile:
            # 没有该房间的配置时回到全局 INI，避免沿用上一个房间的参数。
            if self.global_audio:
                self.var_gain_db.set(self.global_audio.get("gain_db", "0"))
                self.var_vad_mode.set(
                    self._vad_mode_label(
                        self.global_audio.get("vad_mode", "adaptive")
                    )
                )
                self.var_margin_db.set(
                    self.global_audio.get("noise_margin_db", "5")
                )
                self.var_floor_dbfs.set(
                    self.global_audio.get("absolute_floor_dbfs", "-55")
                )
                self._update_vad_controls()
            return False
        if "gain_db" in profile:
            self.var_gain_db.set(
                _fmt_number(
                    _safe_float(profile["gain_db"], DEFAULTS["audio"]["gain_db"])
                )
            )
        if "vad_mode" in profile:
            self.var_vad_mode.set(
                self._vad_mode_label(profile["vad_mode"])
            )
        if "noise_margin_db" in profile:
            self.var_margin_db.set(
                _fmt_number(
                    _safe_float(
                        profile["noise_margin_db"],
                        DEFAULTS["vad"]["noise_margin_db"],
                    )
                )
            )
        if "absolute_floor_dbfs" in profile:
            self.var_floor_dbfs.set(
                _fmt_number(
                    _safe_float(
                        profile["absolute_floor_dbfs"],
                        DEFAULTS["vad"]["absolute_floor_dbfs"],
                    )
                )
            )
        self._update_vad_controls()
        return True

    # ------------------------------------------------------- 运行中的设置
    def _reset_running_state(self) -> None:
        self._running_view = False
        self._applying_running = False
        self._pending_view = None
        self._displayed_view = None
        self._overridden_keys = set()
        self._running_translation = False
        self._pending_schemes = None
        self._pending_keys = None
        self._pending_active = ""
        self._update_check_running = False

    def _running_values(self, room: int) -> dict | None:
        """优先读启动快照；旧版本机器人没有快照时读实时音频状态。"""
        data = read_running_state(self.base_dir)
        values = data.get("values") if isinstance(data, dict) else None
        if isinstance(values, dict):
            try:
                if int(values.get("room_id") or 0) == int(room):
                    return values
            except (TypeError, ValueError):
                pass
        try:
            status = json.loads(
                self.audio_status_path.read_text(encoding="utf-8-sig")
            )
        except (OSError, ValueError):
            return None
        if not isinstance(status, dict) or not status.get("ok"):
            return None
        try:
            if int(status.get("room_id") or 0) != int(room):
                return None
            if time.time() - float(status.get("timestamp", 0)) > 15:
                return None
            gain = float(status["current"]["gain_db"])
        except (KeyError, TypeError, ValueError):
            return None
        return {"room_id": int(room), "gain_db": gain}

    def _apply_running_settings(self, room: int) -> None:
        """机器人运行时，显示当前实际生效的值。

        热更新项在应用后约 1 秒内生效，窗口直接显示应用后的文件值。重启项
        （预加载、音量增益、翻译方案/类型/模型/API/代理）显示机器人本次启动
        （或最近一次热更新后）实际使用的值；文件里待重启的目标值先记下，
        应用时没有改动就继续保留，避免悄悄覆盖之前的改动。
        """
        self._leave_running_view(restore_audio=False, restore_glossary=False)
        self._reset_running_state()
        if room <= 0 or not self._bot_running():
            return
        values = self._running_values(room)
        if not isinstance(values, dict):
            return

        self._pending_view = self._collect()
        self._pending_schemes = copy.deepcopy(self.schemes)
        self._pending_keys = dict(self.scheme_keys)
        self._pending_active = self._active_scheme_id

        self._applying_running = True
        try:
            self._apply_running_restart_values(values)
        finally:
            self._applying_running = False
        if not self._overridden_keys and not self._running_translation:
            self._reset_running_state()
            return
        self._update_banner()
        self._update_energy_label()
        self._update_vad_controls()
        self._update_glossary_hint()
        self._running_view = self._running_translation
        self._displayed_view = self._collect()

    def _apply_running_restart_values(self, values: dict) -> None:
        preload = values.get("preload_asr")
        if isinstance(preload, bool) and preload != bool(
            self.var_preload_asr.get()
        ):
            self.var_preload_asr.set(preload)
            self._overridden_keys.add("preload_asr")

        gain = values.get("gain_db")
        if isinstance(gain, (int, float)) and not isinstance(gain, bool):
            text = _fmt_number(float(gain))
            if text != self.var_gain_db.get().strip():
                self.var_gain_db.set(text)
                self._overridden_keys.add("gain_db")

        translation = values.get("translation")
        if isinstance(translation, dict):
            self._apply_running_translation(values, translation)

    def _apply_running_translation(
        self, values: dict, translation: dict
    ) -> None:
        saved_scheme = str(self._active_scheme_id or "")
        saved_model = self.var_model.get().strip()
        saved_api = self.var_api_base.get().strip()
        run_scheme = str(translation.get("scheme_id") or "")
        run_model = str(translation.get("model") or "")
        run_api = str(translation.get("api_base") or "")
        scheme_match = (
            (not run_scheme or not saved_scheme or run_scheme == saved_scheme)
            and (not run_model or run_model == saved_model)
            and (not run_api or run_api == saved_api)
        )
        if scheme_match:
            # 翻译热更新已经生效：只需处理不会热更新的类型和代理。
            changed = False
            run_type = str(translation.get("scheme_type") or "")
            if run_type and run_type != self._scheme_type_value():
                self.var_scheme_type.set(self._scheme_type_label(run_type))
                changed = True
            run_proxy = str(translation.get("proxy") or "")
            if run_proxy != self.var_proxy.get().strip():
                self.var_proxy.set(run_proxy)
                changed = True
            if changed:
                self._running_translation = True
                self._update_scheme_controls()
            return

        # 方案、模型或 API 不一致：翻译热更新被跳过，整个翻译块都按运行值显示。
        if not run_scheme or self._find_scheme(run_scheme) is None:
            return
        self._apply_running_translation_block(translation, run_scheme)
        self._running_translation = True
        prompt = values.get("prompt")
        if isinstance(prompt, str):
            current = self._get_prompt_text()
            if prompt != current:
                self._set_prompt_text(prompt)
                self._overridden_keys.add("prompt")
        glossary = values.get("glossary")
        if isinstance(glossary, str):
            current = combine_enabled(self._current_glossaries())
            if glossary != current:
                self._set_glossaries(
                    [
                        {
                            "name": DEFAULT_GLOSSARY_NAME,
                            "enabled": True,
                            "content": glossary,
                        }
                    ]
                )
                self._overridden_keys.add("glossary")

    def _apply_running_translation_block(
        self, translation: dict, scheme_id: str
    ) -> None:
        self._load_scheme_into_ui(scheme_id)
        kind = str(translation.get("scheme_type") or "openai")
        self.var_scheme_type.set(self._scheme_type_label(kind))
        self.var_model.set(str(translation.get("model") or ""))
        if kind == "ollama":
            self.var_api_base.set(LOCAL_API_BASE)
            self.var_proxy.set("")
        else:
            self.var_api_base.set(str(translation.get("api_base") or ""))
            self.var_proxy.set(str(translation.get("proxy") or ""))
        context = translation.get("context_turns")
        if isinstance(context, (int, float)) and not isinstance(context, bool):
            self.var_context.set(str(int(context)))
        self.var_temperature.set(
            _fmt_number(_safe_float(translation.get("temperature"), 0.3))
        )
        thinking = str(translation.get("thinking_style") or "auto")
        self.var_thinking.set(
            _THINKING_LABELS.get(thinking, _THINKING_LABELS["auto"])
        )
        self.var_streaming.set(bool(translation.get("streaming", True)))
        self.var_json_response.set(
            bool(translation.get("json_response", False))
        )
        self.var_no_system_role.set(
            bool(translation.get("no_system_role", False))
        )
        self._update_scheme_controls()

    def _leave_running_view(
        self, *, restore_audio: bool, restore_glossary: bool
    ) -> None:
        """离开运行视图，恢复文件里的目标值（换房间或换方案时）。

        用户还没应用的改动优先保留；只有没改过的字段才回到文件里的目标值。
        """
        if not self._running_translation and not self._overridden_keys:
            self._reset_running_state()
            return
        pending = self._pending_view if isinstance(self._pending_view, dict) else {}
        displayed = (
            self._displayed_view
            if isinstance(self._displayed_view, dict)
            else {}
        )
        current = self._collect()
        translation_edited = any(
            current.get(key) != displayed.get(key)
            for key in self._TRANSLATION_VIEW_KEYS
        )
        self._applying_running = True
        try:
            if (
                "preload_asr" in self._overridden_keys
                and current.get("preload_asr")
                == displayed.get("preload_asr")
                and "preload_asr" in pending
            ):
                self.var_preload_asr.set(bool(pending["preload_asr"]))
            if (
                restore_audio
                and "gain_db" in self._overridden_keys
                and current.get("gain_db") == displayed.get("gain_db")
                and "gain_db" in pending
            ):
                self.var_gain_db.set(str(pending["gain_db"]))
            if self._running_translation and not translation_edited:
                if (
                    isinstance(pending.get("prompt"), str)
                    and current.get("prompt") == displayed.get("prompt")
                ):
                    self._set_prompt_text(pending["prompt"])
                if (
                    restore_glossary
                    and current.get("glossary") == displayed.get("glossary")
                ):
                    self._restore_pending_glossary(pending)
        finally:
            self._applying_running = False
        if (
            self._running_translation
            and self._pending_schemes is not None
            and not translation_edited
        ):
            self.schemes = copy.deepcopy(self._pending_schemes)
            self.scheme_keys = dict(self._pending_keys or {})
            self._active_scheme_id = self._pending_active
            self._switching_scheme = True
            try:
                self._load_scheme_into_ui(self._pending_active)
            finally:
                self._switching_scheme = False
        self._reset_running_state()

    def _on_scheme_view_edited(self, *_args) -> None:
        if self.loading or self._switching_scheme or self._applying_running:
            return
        self._running_view = False

    def _pending_glossary_entries(self, pending: dict) -> list[dict] | None:
        raw_entries = pending.get("glossary_entries")
        if isinstance(raw_entries, str):
            try:
                parsed = json.loads(raw_entries)
            except ValueError:
                parsed = None
            if isinstance(parsed, list):
                return normalize_entries(parsed)
        if isinstance(pending.get("glossary"), str):
            return [
                {
                    "name": DEFAULT_GLOSSARY_NAME,
                    "enabled": True,
                    "content": pending["glossary"],
                }
            ]
        return None

    def _restore_pending_glossary(self, pending: dict) -> None:
        entries = self._pending_glossary_entries(pending)
        if entries is not None:
            self._set_glossaries(entries, selected=self._glossary_selected)

    def _update_glossary_hint(self) -> None:
        if not hasattr(self, "glossary_hint"):
            return
        try:
            room = int(self.var_room.get().strip())
        except (TypeError, ValueError):
            room = 0
        if room > 0 and room != self.glossary_room_id:
            self.glossary_hint.configure(
                text=(
                    f"正在切换到直播间 {room} 的术语表。"
                    "不同房间的术语表互不影响。"
                )
            )
        else:
            self.glossary_hint.configure(text="")

    # ---------------------------------------------------------------- 账号
    def _refresh_account(self) -> None:
        try:
            uid, uname = read_account(self.config_path)
        except SettingsError:
            self.account_text.set("账号信息读取失败")
            return
        if uid or uname:
            self.account_text.set(f"{uname or '未命名'}（UID {uid}）")
        else:
            self.account_text.set("未配置（请扫码登录）")

    def refresh_account(self) -> None:
        self._refresh_account()
        self.status.configure(text="账号信息已刷新")

    def change_account(self) -> None:
        if (
            self.login_process is not None
            and self.login_process.poll() is None
        ):
            messagebox.showinfo(
                "请稍候",
                "扫码窗口已经打开，请先完成扫码。",
                parent=self,
            )
            return
        if not messagebox.askyesno(
            "更换发送账号",
            "会删除当前登录凭据，并打开扫码窗口。\n"
            "请先关闭正在运行的 DanmakuBot.bat。如果刚改过 API Key，请先应用。\n\n"
            "如果扫码取消，需要重新登录才能使用。确定继续吗？",
            parent=self,
        ):
            return
        bat = self.base_dir / "change_account.bat"
        if not bat.exists():
            messagebox.showerror(
                "找不到脚本", f"缺少 {bat.name}", parent=self
            )
            return
        try:
            self.login_process = subprocess.Popen(
                ["cmd.exe", "/c", "change_account.bat"],
                cwd=str(self.base_dir),
                creationflags=getattr(
                    subprocess, "CREATE_NEW_CONSOLE", 0
                ),
            )
        except OSError as exc:
            messagebox.showerror("启动失败", str(exc), parent=self)
            return
        self.status.configure(
            text="扫码窗口已打开。扫码完成后会自动刷新账号。"
        )
        self.after(1000, self._poll_login)

    def _poll_login(self) -> None:
        proc = self.login_process
        if proc is None:
            return
        if proc.poll() is None:
            self.after(1000, self._poll_login)
            return
        code = proc.returncode
        self.login_process = None
        self._refresh_account()
        if code == 0:
            self.status.configure(text="发送账号已更新")
            messagebox.showinfo(
                "账号已更新",
                "发送账号已更换。请重新启动（DanmakuBot.bat）生效。",
                parent=self,
            )
        else:
            self.status.configure(text="更换账号未完成")
            messagebox.showwarning(
                "更换账号未完成",
                "扫码窗口已关闭，账号可能没有更换。\n"
                "请检查黑色窗口里的提示，或重新点“更换账号（扫码）”。",
                parent=self,
            )

    def _set_probe_result(self, text: str) -> None:
        self.probe_text.configure(state="normal")
        self.probe_text.delete("1.0", "end")
        self.probe_text.insert("1.0", text)
        self.probe_text.see("1.0")
        self.probe_text.configure(state="disabled")

    def _probe_running(self) -> bool:
        proc = self.probe_process
        return proc is not None and proc.poll() is None

    @staticmethod
    def _probe_python() -> Path:
        exe = Path(sys.executable)
        if exe.name.lower() == "pythonw.exe":
            candidate = exe.with_name("python.exe")
            if candidate.exists():
                return candidate
        return exe

    @staticmethod
    def _parse_probe_json(text: str) -> dict | None:
        for line in reversed((text or "").splitlines()):
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            return data if isinstance(data, dict) else None
        return None

    def _finish_probe(
        self, text: str, *, label: str, status: str, ok: bool
    ) -> None:
        self.probe_job = None
        self.probe_process = None
        self.probe_progress.configure(value=100 if ok else 0)
        self.probe_status.configure(
            text=label,
            foreground="#1b5e20" if ok else "#b71c1c",
        )
        self._set_probe_result(text)
        self.measure_button.state(["!disabled"])
        self.probe_cancel.state(["disabled"])
        self.status.configure(text=status)

    def _stop_probe(self) -> None:
        if self.probe_job is not None:
            try:
                self.after_cancel(self.probe_job)
            except tk.TclError:
                pass
            self.probe_job = None
        proc = self.probe_process
        self.probe_process = None
        if proc is None or proc.poll() is not None:
            return
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                    check=False,
                )
            except Exception:
                pass
        if proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    def cancel_probe(self) -> None:
        if self.probe_process is None:
            return
        self._stop_probe()
        self._finish_probe(
            "已取消测量。",
            label="已取消",
            status="已取消测量",
            ok=False,
        )

    def _apply_probe_result(self, data: dict, *, live: bool = False) -> None:
        try:
            gain = float(data["recommended_gain_db"])
            margin = float(data["recommended_margin_db"])
            floor = float(data["recommended_floor_dbfs"])
        except (KeyError, TypeError, ValueError):
            self._finish_probe(
                "测量结果缺少建议值。",
                label="测量失败",
                status="测量失败",
                ok=False,
            )
            return

        p = data.get("percentiles_dbfs") or {}
        lines = [
            f"房间：{data.get('room_id', '-')}    "
            f"{'实时统计' if live else '录制'}："
            f"{float(data.get('seconds', 0)):.1f} 秒",
            f"底噪（20 分位）：{float(data.get('noise_floor_dbfs', 0)):.1f} dBFS",
            f"人声（90 分位）：{float(data.get('speech_level_dbfs', 0)):.1f} dBFS",
            f"峰值：{float(data.get('peak_dbfs', 0)):.1f} dBFS",
        ]
        selected = [
            (key, p[key])
            for key in ("10", "20", "50", "90", "99")
            if key in p
        ]
        if selected:
            lines.append(
                "电平分布：" + "  ".join(f"p{k}={v:g}" for k, v in selected)
            )
        lines += [
            "",
            (
                f"建议：音量增益 {_fmt_number(gain)} dB，阈值模式 自适应，"
                f"灵敏度 {_fmt_number(margin)} dB，"
                f"绝对静音门限 {_fmt_number(floor)} dBFS"
            ),
        ]
        if data.get("gain_limited_by_peak"):
            lines.append("注意：峰值余量不足，增益已受限，不要盲目再加。")

        try:
            current_room = int(self.var_room.get().strip())
        except (TypeError, ValueError):
            current_room = 0
        room = data.get("room_id")
        if room is not None and current_room != int(room):
            lines += ["", "测量期间房间号已改变，未自动填入。"]
            self._finish_probe(
                "\n".join(lines),
                label="测量完成",
                status="测量完成，房间已改变，未自动填入",
                ok=True,
            )
            return

        self.var_gain_db.set(_fmt_number(gain))
        self.var_vad_mode.set(_MODE_ADAPTIVE)
        self.var_margin_db.set(_fmt_number(margin))
        self.var_floor_dbfs.set(_fmt_number(floor))
        self._update_vad_controls()
        lines += ["", "已自动填入下方设置，点“应用”后生效。"]
        self._finish_probe(
            "\n".join(lines),
            label="测量完成",
            status=(
                "已读取实时统计，建议值已填入设置"
                if live
                else "测量完成，建议值已填入设置"
            ),
            ok=True,
        )

    def _poll_probe(self) -> None:
        self.probe_job = None
        proc = self.probe_process
        if proc is None:
            return
        elapsed = time.monotonic() - self.probe_started
        if proc.poll() is None:
            pct = min(
                99.0,
                elapsed / max(self.probe_seconds, 1) * 100.0,
            )
            self.probe_progress.configure(value=pct)
            self.probe_status.configure(
                text=(
                    f"正在测量：{min(int(elapsed), self.probe_seconds)}"
                    f"/{self.probe_seconds} 秒"
                ),
                foreground=ui_theme.MUTED,
                font=_HINT_FONT,
            )
            self.probe_job = self.after(250, self._poll_probe)
            return
        try:
            out, err = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            self._stop_probe()
            self._finish_probe(
                "测量进程没有正常结束。",
                label="测量失败",
                status="测量失败",
                ok=False,
            )
            return
        self.probe_process = None
        data = self._parse_probe_json(out)
        if data is None or not data.get("ok"):
            detail = ""
            if isinstance(data, dict):
                detail = str(data.get("error") or "")
            if not detail:
                detail = (err or out or "没有返回结果").strip()
            detail = detail[-1200:]
            self._finish_probe(
                f"测量失败：\n{detail}",
                label="测量失败",
                status="测量失败",
                ok=False,
            )
            return
        self._apply_probe_result(data)

    def _measure_live_audio(self) -> None:
        """机器人已经在跑：直接读它最近 60 秒的音频统计，不再开第二条流。"""
        try:
            data = json.loads(
                self.audio_status_path.read_text(encoding="utf-8-sig")
            )
        except (OSError, ValueError):
            messagebox.showinfo(
                "还没有音频数据",
                "机器人正在运行，但还没有收到音频。"
                "请等开播、拉流正常后再试。",
                parent=self,
            )
            return
        if not isinstance(data, dict) or not data.get("ok"):
            messagebox.showerror(
                "测量失败", "机器人音频状态无效。", parent=self
            )
            return
        try:
            status_room = int(data.get("room_id") or 0)
        except (TypeError, ValueError):
            status_room = 0
        try:
            current_room = int(self.var_room.get().strip())
        except (TypeError, ValueError):
            current_room = 0
        if status_room and current_room and status_room != current_room:
            messagebox.showinfo(
                "房间不一致",
                f"机器人正在统计另一个房间（{status_room}），"
                f"当前设置是 {current_room}。\n"
                "请先切换房间或重启机器人后再测。",
                parent=self,
            )
            return
        try:
            age = time.time() - float(data.get("timestamp", 0))
        except (TypeError, ValueError):
            age = 999.0
        if age > 10:
            messagebox.showinfo(
                "音频未更新",
                f"机器人最近一次音频统计在 {age:.0f} 秒前，"
                "可能还没开播、断流，或翻译管线没在收音频。",
                parent=self,
            )
            return
        try:
            stats_seconds = float(data.get("seconds", 0))
        except (TypeError, ValueError):
            stats_seconds = 0.0
        if stats_seconds < 10:
            messagebox.showinfo(
                "音频统计还不够",
                f"机器人刚启动，最近只有 {stats_seconds:.1f} 秒音频。"
                "请等 10 秒后再测。",
                parent=self,
            )
            return
        self.probe_progress.configure(value=100)
        self._apply_probe_result(data, live=True)

    def measure_audio(self) -> None:
        if self._bot_running():
            self._measure_live_audio()
            return
        if self._probe_running():
            messagebox.showinfo(
                "正在测量",
                "测量还在进行，请等待完成或点“取消测量”。",
                parent=self,
            )
            return
        try:
            seconds = int(float(self.var_probe_seconds.get().strip()))
        except (TypeError, ValueError):
            messagebox.showerror(
                "测量时长", "测量时长必须填整数秒", parent=self
            )
            return
        seconds = max(10, min(300, seconds))
        self.var_probe_seconds.set(str(seconds))
        try:
            room = int(self.var_room.get().strip())
            if room <= 0:
                raise ValueError
        except (TypeError, ValueError):
            messagebox.showerror(
                "直播间号", "直播间号必须是正整数", parent=self
            )
            return
        try:
            gain_db = float(self.var_gain_db.get().strip())
        except (TypeError, ValueError):
            messagebox.showerror(
                "音量增益", "音量增益必须填数字", parent=self
            )
            return
        if not -30 <= gain_db <= 30:
            messagebox.showerror(
                "音量增益", "音量增益必须在 -30~30 dB 之间", parent=self
            )
            return
        script = self.base_dir / "tools" / "audio_probe.py"
        if not script.exists():
            messagebox.showerror(
                "找不到脚本", f"缺少 {script.name}", parent=self
            )
            return
        if not messagebox.askyesno(
            "测量当前直播间音量",
            f"会连接当前选中的直播间 {room} 录制 {seconds} 秒并分析"
            "底噪/人声电平，不会发弹幕，也不会改变试运行设置。\n\n"
            "结果显示在窗口里，并自动填入建议值。继续吗？",
            parent=self,
        ):
            return
        python = self._probe_python()
        cmd = [
            str(python),
            str(script),
            "--seconds",
            str(seconds),
            "--room",
            str(room),
            "--gain-db",
            _fmt_number(gain_db),
            "--json",
        ]
        try:
            self.probe_process = subprocess.Popen(
                cmd,
                cwd=str(self.base_dir),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(
                    subprocess, "CREATE_NO_WINDOW", 0
                ),
            )
        except OSError as exc:
            self.probe_process = None
            messagebox.showerror("启动失败", str(exc), parent=self)
            return
        self.probe_started = time.monotonic()
        self.probe_seconds = seconds
        self.probe_progress.configure(value=0)
        self.probe_status.configure(
            text=f"正在测量直播间 {room}：0/{seconds} 秒",
            foreground=ui_theme.MUTED,
            font=_HINT_FONT,
        )
        self._set_probe_result("测量中…\n结果会自动填入下方设置。")
        self.measure_button.state(["disabled"])
        self.probe_cancel.state(["!disabled"])
        self.status.configure(text=f"正在测量直播间 {room}，请稍候…")
        self.probe_job = self.after(250, self._poll_probe)

    def _toggle_key(self) -> None:
        self.key_entry.configure(show="" if self.var_show_key.get() else "*")

    def _clear_key(self) -> None:
        if not self.var_api_key.get():
            return
        if messagebox.askyesno(
            "清除 API Key",
            "确定清空 API Key 吗？应用后机器人可能无法启动"
            "（除非使用环境变量 DEEPSEEK_API_KEY）。",
            parent=self,
        ):
            self.var_api_key.set("")

    def save_as_scheme(self) -> None:
        if not self.load_ok:
            messagebox.showerror(
                "无法新增方案", "设置没有成功读取。", parent=self
            )
            return
        self._sync_current_scheme()
        current = self._find_scheme()
        if current is None:
            return
        name = simpledialog.askstring(
            "另存为新方案",
            "方案名称（不能与已有方案重名）：",
            initialvalue=f"{current.get('name', '方案')} 副本",
            parent=self,
        )
        if name is None:
            return
        name = name.strip()
        if not name:
            messagebox.showerror("方案名称", "方案名称不能为空", parent=self)
            return
        if any(str(item.get("name")) == name for item in self.schemes):
            messagebox.showerror(
                "方案名称", f"已有同名方案：{name}", parent=self
            )
            return
        new = dict(current)
        new["id"] = new_scheme_id()
        new["name"] = name
        self.scheme_keys[new["id"]] = self.scheme_keys.get(
            str(current.get("id")), ""
        )
        self.schemes.append(new)
        self._refresh_scheme_choices()
        self._load_scheme_into_ui(str(new["id"]))
        self.status.configure(
            text="已新增方案。点击底部“应用”后生效"
        )

    def delete_scheme(self) -> None:
        if not self.load_ok:
            return
        self._sync_current_scheme()
        current = self._find_scheme()
        if current is None:
            return
        if len(self.schemes) <= 1:
            messagebox.showinfo(
                "不能删除",
                "至少需要保留一个翻译方案。",
                parent=self,
            )
            return
        if not messagebox.askyesno(
            "删除方案",
            f"确定删除方案“{current.get('name')}”吗？\n"
            "点击底部“应用”后才会真正删除。",
            parent=self,
        ):
            return
        self.schemes = [
            item for item in self.schemes if item.get("id") != current["id"]
        ]
        self.scheme_keys.pop(str(current.get("id")), None)
        target = self.schemes[0]
        self._refresh_scheme_choices()
        self._load_scheme_into_ui(str(target["id"]))
        self.status.configure(
            text=f"已删除方案“{current.get('name')}”。点击底部“应用”后生效"
        )

    def _restore_prompt(self) -> None:
        try:
            default_text = read_text(
                self.base_dir / "提示词.example.txt", ""
            )
        except SettingsError as exc:
            messagebox.showerror("读取模板失败", str(exc), parent=self)
            return
        current = self._get_prompt_text()
        if current.strip() and not messagebox.askyesno(
            "恢复默认提示词",
            "确定用默认提示词覆盖当前内容吗？（应用后才生效）",
            parent=self,
        ):
            return
        self._set_prompt_text(default_text)

    # ---------------------------------------------------------------- 热更新
    def _hot_values(self, parsed: dict) -> dict:
        thinking = _LABEL_THINKING.get(
            self.var_thinking.get(), "auto"
        )
        if self._scheme_type_value() == "ollama":
            thinking = "off"
        translation = {
            "temperature": float(parsed["temperature"]),
            "context_turns": int(parsed["context_turns"]),
            "thinking_style": thinking,
            "streaming": bool(self.var_streaming.get()),
            "json_response": bool(self.var_json_response.get()),
            "no_system_role": bool(self.var_no_system_role.get()),
            "model": parsed["model"],
            "api_base": parsed["api_base"],
            "prompt": self._get_prompt_text(),
        }
        if (
            self.glossary_room_id
            and self.glossary_room_id == parsed["room_id"]
        ):
            translation["glossary"] = combine_enabled(
                self._current_glossaries()
            )
        return {
            "dry_run": parsed["dry_run"],
            "keep_waiting": parsed["keep_waiting"],
            "shutdown_after_live": parsed["shutdown_after_live"],
            "poll_interval_seconds": parsed["poll_seconds"],
            "max_wait_for_live_seconds": parsed["wait_minutes"] * 60,
            "danmaku": {
                "send_interval_min_seconds": parsed["interval_min"],
                "send_interval_max_seconds": parsed["interval_max"],
                "prefix": parsed["prefix"],
                "suffix": parsed["suffix"],
                "max_length": parsed["max_length"],
                "min_length": parsed["min_length"],
                "strip_period": parsed["strip_period"],
                "repeat_guard_enabled": parsed[
                    "repeat_guard_enabled"
                ],
                "repeat_guard_min_length": parsed[
                    "repeat_guard_min_length"
                ],
                "repeat_guard_max_consecutive": parsed[
                    "repeat_guard_max_consecutive"
                ],
                "repeat_guard_reset_after": parsed[
                    "repeat_guard_reset_after"
                ],
            },
            "vad": {
                "mode": parsed["vad_mode"],
                "energy_threshold": parsed["energy_percent"] / 100.0,
                "noise_margin_db": parsed["noise_margin_db"],
                "absolute_floor_dbfs": parsed["absolute_floor_dbfs"],
                "max_speech_seconds": parsed["max_speech_seconds"],
                "silence_seconds": parsed["silence_seconds"],
            },
            "skip_lines": {
                "enabled": parsed["skip_enabled"],
                "auto_detect": bool(parsed["skip_enabled"]),
                "repeat_threshold": parsed["skip_repeat_threshold"],
                "min_length": parsed["skip_min_length"],
                "similarity_threshold": parsed["skip_similarity"],
                "log_skipped": True,
                "session_only": parsed["skip_session_only"],
            },
            "voice_filter": {
                "enable_vocal_separation": parsed[
                    "vocal_separation_enabled"
                ],
                "feed_denoised_to_asr": parsed["feed_denoised_to_asr"],
                "enable_voiceprint": parsed["voiceprint_enabled"],
                "similarity_threshold": parsed["voiceprint_threshold"],
                "short_threshold_relax": parsed[
                    "voiceprint_short_relax"
                ],
            },
            "translation": translation,
        }

    # ------------------------------------------------------- 修改提示（底部）
    _RESTART_KEYS = (
        "room_id",
        "preload_asr",
        "gain_db",
        "scheme_id",
        "scheme_type",
        "model",
        "api_base",
        "proxy",
        "api_key",
    )
    _CHANGE_HOT_KEYS = (
        "dry_run",
        "keep_waiting",
        "shutdown_after_live",
        "wait_minutes",
        "poll_seconds",
        "interval_min",
        "interval_max",
        "prefix",
        "suffix",
        "max_length",
        "min_length",
        "strip_period",
        "repeat_guard_enabled",
        "repeat_guard_min_length",
        "repeat_guard_max_consecutive",
        "repeat_guard_reset_after",
        "skip_enabled",
        "skip_session_only",
        "skip_repeat_threshold",
        "skip_min_length",
        "skip_similarity",
        "skip_manual",
        "vocal_separation_enabled",
        "feed_denoised_to_asr",
        "voiceprint_enabled",
        "voiceprint_threshold",
        "voiceprint_short_relax",
        "energy_percent",
        "vad_mode",
        "noise_margin_db",
        "absolute_floor_dbfs",
        "max_speech_seconds",
        "silence_seconds",
        "context_turns",
        "temperature",
        "thinking",
        "streaming",
        "json_response",
        "no_system_role",
        "prompt",
        "glossary",
        "glossary_entries",
        "subtitle",
    )
    _TRANSLATION_VIEW_KEYS = (
        "scheme_id",
        "scheme_name",
        "scheme_type",
        "model",
        "api_base",
        "proxy",
        "context_turns",
        "temperature",
        "thinking",
        "streaming",
        "json_response",
        "no_system_role",
        "api_key",
    )

    def _bind_change_hints(self) -> None:
        variables = (
            self.var_room,
            self.var_dry,
            self.var_preload_asr,
            self.var_stay_after_live,
            self.var_shutdown_after_live,
            self.var_wait_minutes,
            self.var_poll_seconds,
            self.var_interval_min,
            self.var_interval_max,
            self.var_prefix,
            self.var_suffix,
            self.var_max_len,
            self.var_min_len,
            self.var_strip,
            self.var_repeat_enabled,
            self.var_repeat_min_len,
            self.var_repeat_max,
            self.var_repeat_reset,
            self.var_skip_enabled,
            self.var_skip_session_only,
            self.var_skip_threshold,
            self.var_skip_min_len,
            self.var_skip_similarity,
            self.var_vocal_sep,
            self.var_feed_denoised,
            self.var_voiceprint,
            self.var_vp_threshold,
            self.var_vp_short_relax,
            self.var_energy,
            self.var_gain_db,
            self.var_vad_mode,
            self.var_margin_db,
            self.var_floor_dbfs,
            self.var_max_speech,
            self.var_silence,
            self.var_scheme_type,
            self.var_model,
            self.var_api_base,
            self.var_proxy,
            self.var_context,
            self.var_temperature,
            self.var_thinking,
            self.var_streaming,
            self.var_json_response,
            self.var_no_system_role,
            self.var_api_key,
        )
        for variable in variables:
            variable.trace_add(
                "write", lambda *_args: self._schedule_change_hint()
            )
        for variable in (
            self.var_scheme_name,
            self.var_scheme_type,
            self.var_model,
            self.var_api_base,
            self.var_proxy,
            self.var_context,
            self.var_temperature,
            self.var_thinking,
            self.var_streaming,
            self.var_json_response,
            self.var_no_system_role,
            self.var_api_key,
        ):
            variable.trace_add("write", self._on_scheme_view_edited)
        for attr in ("prompt_text", "glossary_text", "skip_text"):
            widget = getattr(self, attr, None)
            if widget is not None and not getattr(widget, "_hint_bound", False):
                widget.bind(
                    "<<Modified>>", self._on_change_text_modified, add="+"
                )
                widget.edit_modified(False)
                widget._hint_bound = True

    def _on_change_text_modified(self, event=None) -> None:
        widget = getattr(event, "widget", None)
        if widget is not None:
            try:
                widget.edit_modified(False)
            except tk.TclError:
                pass
        self._schedule_change_hint()

    def _schedule_change_hint(self) -> None:
        if self.loading or not self.load_ok:
            return
        if self._change_hint_job is not None:
            try:
                self.after_cancel(self._change_hint_job)
            except tk.TclError:
                pass
        self._change_hint_job = self.after(200, self._update_change_hint)

    def _update_change_hint(self) -> None:
        self._change_hint_job = None
        if self.loading or not self.load_ok or not self.original:
            return
        try:
            current = self._collect()
        except Exception:
            return
        restart_changed = any(
            current.get(key) != self.original.get(key)
            for key in self._RESTART_KEYS
        )
        hot_changed = any(
            current.get(key) != self.original.get(key)
            for key in self._CHANGE_HOT_KEYS
        )
        if not restart_changed and not hot_changed:
            if self._change_hint_active:
                self.status.configure(text="")
                self._change_hint_active = False
            return
        if not self._bot_running():
            if self._change_hint_active:
                self.status.configure(text="")
                self._change_hint_active = False
            return
        text = (
            "需关闭机器人重启生效"
            if restart_changed
            else "点应用后生效（无需重启机器人）"
        )
        self.status.configure(text=text)
        self._change_hint_active = True

    def _poll_change_hint(self) -> None:
        """机器人可能被外部启动/停止，定时刷新左下角提示。"""
        self._poll_hint_timer = None
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self._update_change_hint()
        self._sync_subtitle_button()
        self._poll_hint_timer = self.after(3000, self._poll_change_hint)

    # ---------------------------------------------------------------- 应用
    def save(self, quiet: bool = False) -> None:
        if not self.load_ok:
            messagebox.showerror(
                "无法应用", "设置没有成功读取，请先修复错误再应用。", parent=self
            )
            return
        if (
            self.login_process is not None
            and self.login_process.poll() is None
        ):
            messagebox.showinfo(
                "请稍候", "扫码窗口还在运行，请完成后再应用。", parent=self
            )
            return
        self._sync_current_scheme()
        current_view = self._collect()
        running_target = (
            isinstance(self._pending_view, dict)
            and isinstance(self._displayed_view, dict)
        )
        if (
            self._running_translation
            and running_target
            and self._pending_schemes is not None
        ):
            translation_changed = any(
                current_view.get(key) != self._displayed_view.get(key)
                for key in self._TRANSLATION_VIEW_KEYS
            )
            if translation_changed:
                # 用户改了翻译设置：以窗口显示为准。
                self._running_view = False
                self._sync_current_scheme()
            else:
                # 没改翻译：保留文件里待重启的翻译目标。
                self.schemes = copy.deepcopy(self._pending_schemes)
                self.scheme_keys = dict(self._pending_keys or {})
                self._active_scheme_id = self._pending_active
                self._running_view = True
        kind = self._scheme_type_value()
        api_base = (
            LOCAL_API_BASE
            if kind == "ollama"
            else self.var_api_base.get().strip()
        )
        temperature = self.var_temperature.get().strip()
        raw = {
            "room_id": self.var_room.get(),
            "dry_run": self.var_dry.get(),
            "preload_asr": self.var_preload_asr.get(),
            "keep_waiting": self.var_stay_after_live.get(),
            "shutdown_after_live": self.var_shutdown_after_live.get(),
            "wait_minutes": self.var_wait_minutes.get(),
            "poll_seconds": self.var_poll_seconds.get(),
            "interval_min": self.var_interval_min.get(),
            "interval_max": self.var_interval_max.get(),
            "prefix": self.var_prefix.get(),
            "suffix": self.var_suffix.get(),
            "max_length": self.var_max_len.get(),
            "min_length": self.var_min_len.get(),
            "strip_period": self.var_strip.get(),
            "repeat_guard_enabled": self.var_repeat_enabled.get(),
            "repeat_guard_min_length": self.var_repeat_min_len.get(),
            "repeat_guard_max_consecutive": self.var_repeat_max.get(),
            "repeat_guard_reset_after": self.var_repeat_reset.get(),
            "skip_enabled": self.var_skip_enabled.get(),
            "skip_session_only": self.var_skip_session_only.get(),
            "skip_repeat_threshold": self.var_skip_threshold.get(),
            "skip_min_length": self.var_skip_min_len.get(),
            "skip_similarity": self.var_skip_similarity.get(),
            "vocal_separation_enabled": self.var_vocal_sep.get(),
            "feed_denoised_to_asr": self.var_feed_denoised.get(),
            "voiceprint_enabled": self.var_voiceprint.get(),
            "voiceprint_threshold": self.var_vp_threshold.get(),
            "voiceprint_short_relax": self.var_vp_short_relax.get(),
            "energy_percent": self._energy_text(),
            "gain_db": self.var_gain_db.get(),
            "vad_mode": self._vad_mode_value(),
            "noise_margin_db": self.var_margin_db.get(),
            "absolute_floor_dbfs": self.var_floor_dbfs.get(),
            "max_speech_seconds": self.var_max_speech.get(),
            "silence_seconds": self.var_silence.get(),
            "model": self.var_model.get(),
            "model_profile": "ollama" if kind == "ollama" else "custom",
            "api_base": api_base or "https://api.openai.com/v1",
            "gemini_api_base": (
                "https://generativelanguage.googleapis.com/v1beta/openai/"
            ),
            "custom_api_base": api_base or "https://api.openai.com/v1",
            "context_turns": self.var_context.get().strip(),
            "local_context_turns": self.var_context.get().strip(),
            "temperature": temperature,
            "custom_temperature": temperature,
            "api_key": self.var_api_key.get(),
        }
        if running_target:
            for key in self._overridden_keys:
                if (
                    key in raw
                    and current_view.get(key)
                    == self._displayed_view.get(key)
                ):
                    raw[key] = self._pending_view.get(key)
        try:
            parsed = parse_settings(raw)
        except SettingsError as exc:
            messagebox.showerror("设置有误", str(exc), parent=self)
            return

        normalized: list[dict] = []
        try:
            for item in self.schemes:
                scheme = normalize_scheme(item)
                validate_scheme(scheme, existing=normalized)
                normalized.append(scheme)
        except SchemeError as exc:
            messagebox.showerror("翻译方案有误", str(exc), parent=self)
            return
        active = next(
            (
                item
                for item in normalized
                if item["id"] == self._active_scheme_id
            ),
            normalized[0],
        )

        prompt_content = self._get_prompt_text()
        if (
            running_target
            and "prompt" in self._overridden_keys
            and current_view.get("prompt")
            == self._displayed_view.get("prompt")
            and isinstance(self._pending_view.get("prompt"), str)
        ):
            prompt_content = self._pending_view["prompt"]
        if not prompt_content.strip() and not messagebox.askyesno(
            "提示词为空",
            "提示词为空，机器人将不使用系统提示词。仍要应用吗？",
            parent=self,
        ):
            return
        if (
            active["type"] == "openai"
            and not self.scheme_keys.get(active["id"], "").strip()
            and not messagebox.askyesno(
                "API Key 为空",
                f"方案“{active['name']}”的 API Key 为空，机器人可能无法启动"
                "（除非设置了环境变量 OPENAI_API_KEY）。仍要应用吗？",
                parent=self,
            )
        ):
            return
        if not parsed["dry_run"] and not messagebox.askyesno(
            "真实发送",
            "当前是真实发送模式，启动后会真的发弹幕。确定应用吗？",
            parent=self,
        ):
            return

        self._cancel_room_switch()
        self._stash_glossary()
        self._stash_skip_list()
        if parsed["room_id"] != self.glossary_room_id:
            self._load_glossary_room(parsed["room_id"])
            self._stash_glossary()
        if parsed["room_id"] != self.skip_room_id:
            self._load_skip_room(parsed["room_id"])
            self._stash_skip_list()
        if (
            running_target
            and "glossary" in self._overridden_keys
            and current_view.get("glossary")
            == self._displayed_view.get("glossary")
        ):
            pending_entries = self._pending_glossary_entries(
                self._pending_view
            )
            if pending_entries is not None:
                self.glossary_drafts[self.glossary_room_id] = pending_entries

        glossary_saves: list[tuple[int, list[dict]]] = []
        for room_id, raw_entries in self.glossary_drafts.items():
            entries = normalize_entries(raw_entries)
            has_data = has_glossary_data(self.base_dir, room_id)
            meaningful = (
                has_data
                or len(entries) > 1
                or any(
                    str(item.get("content") or "").strip() for item in entries
                )
                or any(
                    item.get("name") != DEFAULT_GLOSSARY_NAME
                    for item in entries
                )
            )
            if meaningful:
                glossary_saves.append((room_id, entries))
        skip_writes = []
        for room_id, content in self.skip_drafts.items():
            path = self._skip_path_for(room_id)
            if content or path.exists():
                skip_writes.append((path, content))

        updates = {
            ("运行", "直播间号"): str(parsed["room_id"]),
            ("运行", "试运行"): "是" if parsed["dry_run"] else "否",
            ("运行", "提前预加载模型"): (
                "是" if parsed["preload_asr"] else "否"
            ),
            ("运行", "结束后继续等待"): (
                "是" if parsed["keep_waiting"] else "否"
            ),
            ("运行", "下播后关机"): (
                "是" if parsed["shutdown_after_live"] else "否"
            ),
            ("弹幕", "发送间隔最小"): _fmt_number(parsed["interval_min"]),
            ("弹幕", "发送间隔最大"): _fmt_number(parsed["interval_max"]),
            ("弹幕", "前缀"): parsed["prefix"],
            ("弹幕", "后缀"): parsed["suffix"],
            ("弹幕", "最大字数"): str(parsed["max_length"]),
            ("弹幕", "最小字数"): str(parsed["min_length"]),
            ("弹幕", "删除末尾句号"): (
                "是" if parsed["strip_period"] else "否"
            ),
            ("跳过台词", "启用台词过滤"): (
                "是" if parsed["skip_enabled"] else "否"
            ),
            ("跳过台词", "按本次直播累计"): (
                "是" if parsed["skip_session_only"] else "否"
            ),
            ("跳过台词", "重复台词阈值"): str(
                parsed["skip_repeat_threshold"]
            ),
            ("跳过台词", "跳过最短字数"): str(parsed["skip_min_length"]),
            ("跳过台词", "跳过相似度阈值"): _fmt_number(
                parsed["skip_similarity"]
            ),
            ("音色过滤", "启用人声分离"): (
                "是" if parsed["vocal_separation_enabled"] else "否"
            ),
            ("音色过滤", "降噪音频送入识别"): (
                "是" if parsed["feed_denoised_to_asr"] else "否"
            ),
            ("音色过滤", "启用声纹过滤"): (
                "是" if parsed["voiceprint_enabled"] else "否"
            ),
            ("音色过滤", "声纹相似度阈值"): _fmt_number(
                parsed["voiceprint_threshold"]
            ),
            ("音色过滤", "声纹短句放宽"): _fmt_number(
                parsed["voiceprint_short_relax"]
            ),
            ("识别", "能量阈值百分比"): _fmt_number(parsed["energy_percent"]),
            ("识别", "阈值模式"): (
                "自适应" if parsed["vad_mode"] == "adaptive" else "固定"
            ),
            ("识别", "自适应灵敏度"): _fmt_number(
                parsed["noise_margin_db"]
            ),
            ("识别", "绝对静音门限"): _fmt_number(
                parsed["absolute_floor_dbfs"]
            ),
            ("识别", "最长一句"): _fmt_number(
                parsed["max_speech_seconds"]
            ),
            ("识别", "句末停顿"): _fmt_number(
                parsed["silence_seconds"]
            ),
            ("音频", "音量增益"): _fmt_number(parsed["gain_db"]),
            ("翻译", "翻译方案"): active["name"],
            ("翻译", "提示词"): prompt_value(
                self.prompt_path, self.base_dir
            ),
            ("翻译", "上下文轮数"): str(active["context_turns"]),
            ("翻译", "温度"): _fmt_number(active["temperature"]),
        }
        if active["type"] == "ollama":
            updates[("翻译", "本地上下文轮数")] = str(
                active["context_turns"]
            )
        try:
            update_ini(self.ini_path, updates)
            write_text(self.prompt_path, prompt_content)
            for room_id, entries in glossary_saves:
                save_glossaries(self.base_dir, room_id, entries)
            for skip_path, skip_content in skip_writes:
                write_text(skip_path, skip_content)
            write_timeouts(
                self.config_path,
                parsed["poll_seconds"],
                parsed["wait_minutes"] * 60,
            )
            write_repeat_guard(
                self.config_path,
                enabled=parsed["repeat_guard_enabled"],
                min_length=parsed["repeat_guard_min_length"],
                max_consecutive=parsed[
                    "repeat_guard_max_consecutive"
                ],
                reset_after=parsed["repeat_guard_reset_after"],
            )
            write_skip_lines(
                self.config_path,
                enabled=parsed["skip_enabled"],
                repeat_threshold=parsed["skip_repeat_threshold"],
                min_length=parsed["skip_min_length"],
                similarity_threshold=parsed["skip_similarity"],
                session_only=parsed["skip_session_only"],
            )
            write_voice_filter(
                self.config_path,
                enable_vocal_separation=parsed[
                    "vocal_separation_enabled"
                ],
                feed_denoised_to_asr=parsed["feed_denoised_to_asr"],
                enable_voiceprint=parsed["voiceprint_enabled"],
                similarity_threshold=parsed["voiceprint_threshold"],
                short_threshold_relax=parsed["voiceprint_short_relax"],
            )
            write_api_key(self.config_path, "")
            current_ids = {item["id"] for item in normalized}
            for scheme_id in self._original_scheme_ids - current_ids:
                write_scheme_key(self.base_dir, scheme_id, "")
            for item in normalized:
                key = (
                    ""
                    if item["type"] == "ollama"
                    else self.scheme_keys.get(item["id"], "")
                )
                write_scheme_key(self.base_dir, item["id"], key)
            save_scheme_store(
                self.base_dir,
                {
                    "version": 2,
                    "active": active["id"],
                    "schemes": normalized,
                },
            )
            subtitle_style = self._subtitle_style_settings()
            subtitle_disk = load_desktop_subtitle(self.base_dir)
            disk_style = normalize_desktop_subtitle(subtitle_disk)
            disk_style["enabled"] = False
            disk_style["window_x"] = None
            disk_style["window_y"] = None
            if subtitle_style != disk_style:
                merged = dict(subtitle_style)
                merged["enabled"] = bool(subtitle_disk.get("enabled", False))
                merged["window_x"] = subtitle_disk.get("window_x")
                merged["window_y"] = subtitle_disk.get("window_y")
                save_desktop_subtitle(self.base_dir, merged)
        except (
            SettingsError,
            SchemeError,
            DpapiError,
            OSError,
            ValueError,
        ) as exc:
            messagebox.showerror("应用失败", str(exc), parent=self)
            return

        notes = []
        try:
            self.room_history = add_room(
                self.history_path,
                parsed["room_id"],
                known=self.room_history,
            )
            self._update_room_choices()
        except OSError:
            notes.append("直播间历史写入失败")
        try:
            save_profile(
                self.base_dir,
                parsed["room_id"],
                {
                    "gain_db": parsed["gain_db"],
                    "vad_mode": parsed["vad_mode"],
                    "noise_margin_db": parsed["noise_margin_db"],
                    "absolute_floor_dbfs": parsed["absolute_floor_dbfs"],
                },
            )
        except OSError:
            notes.append("音频配置写入失败")
        note = "".join(f"，{item}" for item in notes)

        # 应用后显示刚写入的目标值；只有重新打开设置且机器人仍在运行时，
        # 才重新显示机器人当前实际生效的值。
        self.load(apply_running=False)
        hot_error = ""
        try:
            hot_parsed = parse_settings(self._collect())
            write_hot(
                hot_path(self.base_dir),
                self._hot_values(hot_parsed),
                scheme_id=self._active_scheme_id,
                room_id=hot_parsed["room_id"],
            )
        except Exception as exc:
            hot_error = str(exc)
        running = self._bot_running()
        if running and hot_error:
            status_text = f"已应用，但热更新写入失败：{hot_error}"
        elif running:
            status_text = f"已应用，运行中的机器人已更新可热更新的设置{note}"
        else:
            status_text = f"已应用，可点击“启动”{note}"
        self._change_hint_active = False
        self.status.configure(text=status_text)
        if not quiet:
            messagebox.showinfo(
                "已应用",
                status_text,
                parent=self,
            )

    def _bot_running(self) -> bool:
        """用机器人自己的单实例锁判断是否已有实例在跑。"""
        process = self.bot_process
        if process is not None and process.poll() is None:
            return True
        try:
            from src.lock import SingleInstanceLock
        except Exception:
            return False
        lock = SingleInstanceLock(self.base_dir / "data" / "bot.lock")
        if not lock.acquire():
            return True
        lock.release()
        return False

    def start_bot(self) -> None:
        if not self.load_ok:
            messagebox.showerror(
                "无法启动", "设置没有成功读取，请先修复错误。", parent=self
            )
            return
        if (
            self.login_process is not None
            and self.login_process.poll() is None
        ):
            messagebox.showinfo(
                "请稍候",
                "扫码窗口还在运行，请完成扫码后再启动。",
                parent=self,
            )
            return

        bat = self.base_dir / "DanmakuBot.bat"
        if not bat.exists():
            messagebox.showerror(
                "找不到启动脚本", f"缺少 {bat.name}", parent=self
            )
            return
        if self._bot_running():
            messagebox.showinfo(
                "机器人已在运行",
                "检测到机器人已经在运行。请先关闭它的黑色窗口，再启动新实例。",
                parent=self,
            )
            return

        saved_now = False
        if self._collect() != self.original:
            answer = messagebox.askyesnocancel(
                "启动前应用",
                "有尚未应用的修改。\n\n"
                "是：应用后启动\n"
                "否：不应用，使用上次应用的设置启动\n"
                "取消：不启动",
                parent=self,
            )
            if answer is None:
                return
            if answer:
                self.save(quiet=True)
                if self._collect() != self.original:
                    return
                saved_now = True

        if not self.var_dry.get() and not saved_now:
            if not messagebox.askyesno(
                "真实发送",
                "当前是真实发送模式，启动后会真的发弹幕。确定启动吗？",
                parent=self,
            ):
                return
        try:
            kwargs = {
                "cwd": str(self.base_dir),
                "creationflags": getattr(
                    subprocess, "CREATE_NEW_CONSOLE", 0
                ),
            }
            startup = hidden_console_startup_info(self.base_dir)
            if startup is not None:
                kwargs["startupinfo"] = startup
            self.bot_process = subprocess.Popen(
                ["cmd.exe", "/c", "DanmakuBot.bat", "--run"],
                **kwargs,
            )
        except OSError as exc:
            messagebox.showerror("启动失败", str(exc), parent=self)
            return
        self._reset_subtitle_for_launch()
        self.status.configure(
            text="机器人已启动（新窗口）。关闭设置窗口不会停止它。"
        )

    def _on_window_configure(self, event) -> None:
        if event.widget is not self.root or not self.load_ok:
            return
        if self.root.state() != "normal":
            return
        rect = parse_tk_geometry(self.root.wm_geometry())
        if rect is None:
            return
        self._last_normal_rect = rect
        if self._placement_job is not None:
            self.root.after_cancel(self._placement_job)
        self._placement_job = self.root.after(
            500, self._save_window_placement
        )

    def _save_window_placement(self) -> None:
        self._placement_job = None
        if self.load_ok and self.root.state() == "normal":
            rect = parse_tk_geometry(self.root.wm_geometry())
            if rect is not None:
                self._last_normal_rect = rect
        rect = self._last_normal_rect
        if rect is None:
            return
        try:
            placement = placement_from_rect(rect, enumerate_monitors())
            if placement is not None:
                save_placement(
                    self._placement_path, "gui", placement
                )
        except Exception:
            pass

    def on_close(self) -> None:
        if (
            self.login_process is not None
            and self.login_process.poll() is None
            and not messagebox.askyesno(
                "扫码进行中",
                "扫码窗口还在运行。关闭设置窗口不会停止扫码，"
                "只是不再自动刷新。确定关闭吗？",
                parent=self,
            )
        ):
            return
        if self.load_ok and self._collect() != self.original:
            if not messagebox.askyesno(
                "未应用", "有尚未应用的修改，确定关闭吗？", parent=self
            ):
                return
        self._save_window_placement()
        self._cancel_room_switch()
        for attr in (
            "_defer_tab_job",
            "_poll_hint_timer",
            "_change_hint_job",
            "_placement_job",
            "_audio_devices_start_job",
            "_audio_devices_job",
            "_vp_status_job",
            "_vp_status_start_job",
        ):
            job = getattr(self, attr, None)
            if job is not None:
                try:
                    self.after_cancel(job)
                except tk.TclError:
                    pass
                setattr(self, attr, None)
        self._stop_probe()
        self._stop_enroll()
        self.winfo_toplevel().destroy()


def main() -> None:
    _enable_dpi_awareness()
    lock = SingleInstanceLock(ROOT / "data" / "gui.lock")
    if not lock.acquire():
        messagebox.showinfo(
            "设置窗口已打开", "设置窗口已经在运行。"
        )
        return
    try:
        root = tk.Tk()
        # 先隐藏顶层窗口，避免构建首屏控件与定位期间反复触发 Win32 重绘闪烁
        root.withdraw()
        _set_window_icon(root)
        root.title("DanmakuBot 设置")
        saved = load_window_rect(
            placement_path(ROOT), "gui", (860, 800)
        )
        if saved is not None:
            x, y, width, height = saved
            root.geometry(f"{width}x{height}+{x}+{y}")
        else:
            root.geometry("860x800")
        root.minsize(700, 600)
        app = SettingsApp(root, base_dir=ROOT, defer_tabs=True)
        root.protocol("WM_DELETE_WINDOW", app.on_close)
        root.update_idletasks()
        root.deiconify()
        root.update_idletasks()
        rect = parse_tk_geometry(root.wm_geometry())
        if rect is not None:
            app._last_normal_rect = rect
        root.mainloop()
    finally:
        lock.release()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log_path = ROOT / "data" / "logs" / "settings_error.log"
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text(traceback.format_exc(), encoding="utf-8")
        except Exception:
            pass
        try:
            messagebox.showerror(
                "设置启动失败", f"启动失败，详见：\n{log_path}"
            )
        except Exception:
            pass
