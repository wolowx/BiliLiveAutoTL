# -*- coding: utf-8 -*-
"""两层配置：config.json（高级默认值）+ 用户设置.ini（日常覆盖）。

对外只暴露 load_config / redact_config / ConfigError / USER_SETTING_MAP。
"""

from __future__ import annotations

import configparser
import copy
import json
import logging
import math
import os
import re
import shutil
from pathlib import Path

from src.glossaries import (
    combine_enabled,
    enabled_names,
    load_glossaries,
)
from src.model_schemes import SchemeError, load_scheme_store, scheme_key
from src.secret_store import read_custom_key, read_gemini_key

log = logging.getLogger(__name__)


class ConfigError(Exception):
    """配置错误；field 用于告诉用户是哪一项写错了。"""

    def __init__(self, field: str, message: str):
        self.field = field
        self.message = message
        super().__init__(f"{field}: {message}")


DEFAULTS: dict = {
    "room_id": 21399689,
    "room_url": "https://live.bilibili.com/21399689",
    "poll_interval_seconds": 30,
    "max_wait_for_live_seconds": 7200,
    "offline_exit_seconds": 600,
    "max_audio_reconnect_attempts": 8,
    "stream_quality_recheck_seconds": 60,
    "keep_waiting": False,
    "shutdown_after_live": False,
    "dry_run": True,
    "preload_asr": False,
    "components": {
        "check_on_startup": True,
        "manifest_url": "",
        "ffmpeg": {
            "auto_check": True,
            "skipped_version": "",
        },
    },
    "expected_uid": 0,
    "expected_uname": "",
    "ffmpeg_path": "",
    "audio": {
        "sample_rate": 16000,
        "channels": 1,
        "chunk_ms": 100,
        "low_latency": True,
        "stall_seconds": 5.0,
        "gain_db": 0.0,
    },
    "vad": {
        "frame_ms": 30,
        "mode": "adaptive",
        "energy_threshold": 0.05,
        "noise_margin_db": 5.0,
        "absolute_floor_dbfs": -55.0,
        "noise_window_seconds": 10.0,
        "density_min": 0.25,
        "min_speech_seconds": 1.5,
        "max_speech_seconds": 9.0,
        "silence_seconds": 0.8,
        "pre_roll_ms": 200,
    },
    "asr": {
        "python_path": "",
        "model_path": "",
        "device": "cuda:0",
        "language": "ja",
        "language_filter": True,
        "startup_timeout_seconds": 300,
    },
    "translation": {
        "model_profile": "deepseek",
        "api_base": "https://api.deepseek.com",
        "api_key": "",
        "model": "deepseek-flash",
        "timeout_seconds": 15,
        "context_turns": 3,
        "local_context_turns": 3,
        "max_tokens": 512,
        "temperature": 0.3,
        "local_temperature": 0.3,
        "gemini_model": "gemini-3.5-flash",
        "gemini_api_base": (
            "https://generativelanguage.googleapis.com/v1beta/openai/"
        ),
        "gemini_proxy": "",
        "custom_model": "gpt-4o-mini",
        "custom_api_base": "https://api.openai.com/v1",
        "custom_proxy": "",
        "custom_temperature": 0.3,
        "custom_thinking_style": "auto",
        "thinking_style": "deepseek",
        "streaming": False,
        "json_response": False,
        "no_system_role": False,
        "auth_error_is_fatal": True,
        "failure_cooldown_seconds": 60,
        "max_cooldowns": 3,
        "ollama_exe": "",
        "ollama_models_dir": "",
        "ollama_start_timeout_seconds": 30,
        "ollama_keep_alive": "5m",
        "system_prompt": (
            "你是一个日语直播同传翻译。把用户给出的日语翻译成自然、口语化的简体中文。"
            "只输出译文，不要解释、不要引号、不要加括号。保留人名和专有名词。"
        ),
    },
    "skip_lines": {
        "enabled": True,
        "auto_detect": True,
        "repeat_threshold": 3,
        "min_length": 6,
        "similarity_threshold": 0.9,
        "log_skipped": True,
        "session_only": False,
    },
    "voice_filter": {
        "enable_vocal_separation": False,
        "feed_denoised_to_asr": False,
        "enable_voiceprint": False,
        "similarity_threshold": 0.48,
        "short_threshold_relax": 0.06,
    },
    "danmaku": {
        "prefix": "【",
        "suffix": "】",
        "max_length": 40,
        "min_length": 2,
        "strip_period": True,
        "send_interval_min_seconds": 2.0,
        "send_interval_max_seconds": 3.0,
        "retry_count": 2,
        "dedupe_seconds": 15,
        "max_queue": 50,
        "max_pipeline_age_seconds": 30,
        "send_failure_cooldown_seconds": 300,
        "send_failure_max_cooldowns": 3,
        "repeat_guard_enabled": True,
        "repeat_guard_min_length": 6,
        "repeat_guard_max_consecutive": 2,
        "repeat_guard_reset_after": 3,
    },
    "notify": {
        "enabled": True,
        "duration": "short",
        "dedupe_seconds": 300,
    },
    "logging": {
        "level": "INFO",
        "max_bytes": 5242880,
        "backup_count": 5,
        "transcript_retention_days": 30,
    },
}


# 本地模型固定走 Ollama 的 OpenAI 兼容接口；DeepSeek 继续用 config.json 里的字段。
TRANSLATION_PROFILES: dict[str, dict] = {
    "gemini": {
        "api_base": (
            "https://generativelanguage.googleapis.com/v1beta/openai/"
        ),
        "model": "gemini-3.5-flash",
        "thinking_style": "openai",
        "timeout_seconds": 30,
    },
}

# 中文键 -> (config 段, 字段, 类型)；段名为空表示根级字段。
USER_SETTING_MAP: dict[str, tuple[str, str, type]] = {
    "启用台词过滤": ("skip_lines", "enabled", bool),
    "自动跳过重复台词": ("skip_lines", "auto_detect", bool),
    "重复台词阈值": ("skip_lines", "repeat_threshold", int),
    "跳过最短字数": ("skip_lines", "min_length", int),
    "跳过相似度阈值": ("skip_lines", "similarity_threshold", float),
    "记录跳过日志": ("skip_lines", "log_skipped", bool),
    "按本次直播累计": ("skip_lines", "session_only", bool),
    "启用人声分离": ("voice_filter", "enable_vocal_separation", bool),
    "降噪音频送入识别": ("voice_filter", "feed_denoised_to_asr", bool),
    "启用声纹过滤": ("voice_filter", "enable_voiceprint", bool),
    "声纹相似度阈值": ("voice_filter", "similarity_threshold", float),
    "声纹短句放宽": ("voice_filter", "short_threshold_relax", float),
    "发送间隔最小": ("danmaku", "send_interval_min_seconds", float),
    "发送间隔最大": ("danmaku", "send_interval_max_seconds", float),
    "前缀": ("danmaku", "prefix", str),
    "后缀": ("danmaku", "suffix", str),
    "最大字数": ("danmaku", "max_length", int),
    "最小字数": ("danmaku", "min_length", int),
    "删除末尾句号": ("danmaku", "strip_period", bool),
    "试运行": ("", "dry_run", bool),
    "提前预加载模型": ("", "preload_asr", bool),
    "结束后继续等待": ("", "keep_waiting", bool),
    "下播后关机": ("", "shutdown_after_live", bool),
    "直播间号": ("", "room_id", int),
    "能量阈值百分比": ("vad", "energy_threshold", float),
    "阈值模式": ("vad", "mode", str),
    "自适应灵敏度": ("vad", "noise_margin_db", float),
    "绝对静音门限": ("vad", "absolute_floor_dbfs", float),
    "最长一句": ("vad", "max_speech_seconds", float),
    "句末停顿": ("vad", "silence_seconds", float),
    "音量增益": ("audio", "gain_db", float),
    "提示词": ("translation", "system_prompt", str),
    "上下文轮数": ("translation", "context_turns", int),
    "本地上下文轮数": ("translation", "local_context_turns", int),
    "温度": ("translation", "local_temperature", float),
    "模型": ("translation", "model", str),
    "Gemini模型": ("translation", "gemini_model", str),
    "DeepSeek地址": ("translation", "api_base", str),
    "Gemini地址": ("translation", "gemini_api_base", str),
    "Gemini代理": ("translation", "gemini_proxy", str),
    "自定义模型": ("translation", "custom_model", str),
    "自定义地址": ("translation", "custom_api_base", str),
    "自定义代理": ("translation", "custom_proxy", str),
    "自定义温度": ("translation", "custom_temperature", float),
    "翻译模型": ("translation", "model_profile", str),
    "翻译方案": ("translation", "scheme_name", str),
}

# 这些键在 INI 里填百分比，内部统一换算成 0~1 的小数。
_PERCENT_SETTINGS = {"能量阈值百分比"}

# 旧键 -> 新键；旧值的单位是小数，直接套用会把 0.05 当成 0.05%，因此只提示不生效。
_DEPRECATED_SETTINGS = {"能量阈值": "能量阈值百分比"}

PROMPT_FILE_NAME = "提示词.txt"
PROMPT_EXAMPLE_NAME = "提示词.example.txt"
_PROMPT_PLACEHOLDERS = {
    "{source_lang}": "日语",
    "{target_lang}": "简体中文",
    "{context}": "",
}

_TRUE = {"是", "true", "1", "yes", "on", "开"}
_FALSE = {"否", "false", "0", "no", "off", "关"}
_VAD_MODES = {
    "自适应": "adaptive",
    "adaptive": "adaptive",
    "auto": "adaptive",
    "自动": "adaptive",
    "固定": "fixed",
    "fixed": "fixed",
    "百分比": "fixed",
    "percent": "fixed",
}


def _normalize_vad_mode(value: str) -> str:
    text = str(value).strip().lower()
    mode = _VAD_MODES.get(text)
    if mode is None:
        raise ConfigError("阈值模式", "需要填 自适应 或 固定")
    return mode


def _deep_merge(base, override):
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise ConfigError("config", f"无法读取 {path.name}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError("config", f"{path.name} 不是合法 JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError("config", f"{path.name} 顶层必须是对象")
    return data


def _parse_value(key: str, raw: str, typ: type):
    text = raw.strip()
    if typ is str:
        return text
    if text == "":
        raise ConfigError(key, "不能为空")
    if typ is bool:
        low = text.lower()
        if low in _TRUE:
            return True
        if low in _FALSE:
            return False
        raise ConfigError(key, "需要填 是 / 否")
    if typ is int:
        try:
            value = float(text)
            if not math.isfinite(value):
                raise ValueError
            return int(value)
        except ValueError as exc:
            raise ConfigError(key, f"需要填整数，当前是 {text!r}") from exc
    if typ is float:
        try:
            value = float(text)
            if not math.isfinite(value):
                raise ValueError
            return value
        except ValueError as exc:
            raise ConfigError(key, f"需要填数字，当前是 {text!r}") from exc
    raise ConfigError(key, f"不支持的配置类型 {typ!r}")


def _apply_user_settings(cfg: dict, ini_path: Path) -> None:
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str
    try:
        with open(ini_path, encoding="utf-8-sig") as fp:
            parser.read_file(fp)
    except (OSError, configparser.Error) as exc:
        raise ConfigError("用户设置.ini", f"读取失败: {exc}") from exc

    for section in parser.sections():
        for key, raw in parser.items(section):
            if key in _DEPRECATED_SETTINGS:
                log.warning(
                    "用户设置.ini: [%s] %s 已改名为 %s（新单位是百分比，5 = 5%%）；"
                    "当前值已忽略",
                    section,
                    key,
                    _DEPRECATED_SETTINGS[key],
                )
                continue
            mapping = USER_SETTING_MAP.get(key)
            if mapping is None:
                log.warning("用户设置.ini: 未知项 [%s] %s（已忽略）", section, key)
                continue
            target_section, field, typ = mapping
            if key in _PERCENT_SETTINGS:
                text = raw.strip()
                if text.endswith(("%", "％")):
                    raw = text[:-1].strip()
            value = _parse_value(key, raw, typ)
            if key == "阈值模式":
                value = _normalize_vad_mode(value)
            if key in _PERCENT_SETTINGS:
                value = int(math.floor(value + 0.5))
                value = value / 100.0
            if target_section:
                cfg.setdefault(target_section, {})[field] = value
            else:
                cfg[field] = value


_PROFILE_ALIASES = {
    "": "deepseek",
    "deepseek": "deepseek",
    "云端": "deepseek",
    "deepseek-flash": "deepseek",
    "gemini": "gemini",
    "谷歌": "gemini",
    "google": "gemini",
    "custom": "custom",
    "openai": "custom",
    "自定义": "custom",
}


def _apply_translation_profile(cfg: dict, base_dir: Path) -> None:
    """按 model_profile 覆盖连接参数；DeepSeek 保持 config.json 原值。"""
    translation = cfg.setdefault("translation", {})
    raw = str(translation.get("model_profile", "deepseek") or "").strip().lower()
    profile = _PROFILE_ALIASES.get(raw)
    if profile is None:
        raise ConfigError(
            "翻译模型",
            "只能填 deepseek、gemini 或 custom",
        )
    translation["model_profile"] = profile

    if profile == "gemini":
        translation.update(TRANSLATION_PROFILES["gemini"])
        translation["api_base"] = (
            str(translation.get("gemini_api_base") or "").strip()
            or TRANSLATION_PROFILES["gemini"]["api_base"]
        )
        translation["model"] = translation.get(
            "gemini_model", "gemini-3.5-flash"
        )
        translation["api_key"] = read_gemini_key(base_dir)
        translation["proxy"] = str(translation.get("gemini_proxy") or "")
        try:
            timeout = float(translation.get("timeout_seconds", 30))
        except (TypeError, ValueError):
            timeout = 30.0
        translation["timeout_seconds"] = max(30.0, timeout)
        return

    if profile == "custom":
        translation["api_base"] = (
            str(translation.get("custom_api_base") or "").strip()
            or "https://api.openai.com/v1"
        )
        translation["model"] = translation.get("custom_model", "gpt-4o-mini")
        translation["api_key"] = read_custom_key(base_dir)
        translation["proxy"] = str(translation.get("custom_proxy") or "")
        translation["temperature"] = translation.get("custom_temperature", 0.3)
        translation["thinking_style"] = translation.get(
            "custom_thinking_style", "auto"
        )
        try:
            timeout = float(translation.get("timeout_seconds", 30))
        except (TypeError, ValueError):
            timeout = 30.0
        translation["timeout_seconds"] = max(30.0, timeout)
        return



def _apply_scheme_profile(cfg: dict, base_dir: Path) -> bool:
    """有翻译方案文件时，用方案覆盖全部连接参数；否则返回 False。"""
    translation = cfg.setdefault("translation", {})
    store = load_scheme_store(base_dir)
    if store is None:
        return False

    schemes = store["schemes"]
    requested = str(translation.get("scheme_name") or "").strip()
    scheme = None
    if requested:
        for item in schemes:
            if requested in (item.get("name"), item.get("id")):
                scheme = item
                break
        if scheme is None:
            raise ConfigError(
                "翻译方案", f"找不到已保存的方案：{requested}"
            )
    if scheme is None:
        for item in schemes:
            if item.get("id") == store.get("active"):
                scheme = item
                break
    if scheme is None:
        scheme = schemes[0]

    kind = str(scheme.get("type") or "openai")
    translation["scheme_id"] = str(scheme.get("id") or "")
    translation["scheme_name"] = str(scheme.get("name") or "")
    translation["scheme_type"] = kind
    translation["model_profile"] = "ollama" if kind == "ollama" else "openai"
    translation["api_base"] = str(scheme.get("api_base") or "")
    translation["model"] = str(scheme.get("model") or "")
    translation["proxy"] = (
        "" if kind == "ollama" else str(scheme.get("proxy") or "")
    )
    translation["temperature"] = scheme.get("temperature", 0.3)
    translation["context_turns"] = scheme.get("context_turns", 3)
    translation["thinking_style"] = scheme.get(
        "thinking_style", "auto" if kind == "openai" else "off"
    )
    translation["streaming"] = bool(scheme.get("streaming", True))
    translation["json_response"] = bool(scheme.get("json_response", False))
    translation["no_system_role"] = bool(scheme.get("no_system_role", False))
    translation["timeout_seconds"] = scheme.get("timeout_seconds", 30)
    if kind == "ollama":
        translation["api_key"] = "ollama"
    else:
        translation["api_key"] = scheme_key(base_dir, scheme)
    return True


def _read_utf8(path: Path, field: str) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ConfigError(
            field, f"{path.name} 不是 UTF-8 编码，请用记事本另存为 UTF-8"
        ) from exc
    except OSError as exc:
        raise ConfigError(field, f"无法读取 {path.name}: {exc}") from exc


def _resolve_prompt_path(base_dir: Path, raw_path: str) -> Path:
    name = raw_path.strip()
    if not name:
        raise ConfigError("提示词", "@ 后面要写文件名，例如 @提示词.txt")
    path = Path(name)
    if not path.is_absolute():
        path = base_dir / path
    if not path.exists() and path.name == PROMPT_FILE_NAME:
        example = base_dir / PROMPT_EXAMPLE_NAME
        if example.exists():
            try:
                shutil.copyfile(example, path)
            except OSError as exc:
                raise ConfigError(
                    "提示词", f"无法创建 {PROMPT_FILE_NAME}: {exc}"
                ) from exc
            log.info("已从 %s 创建 %s", PROMPT_EXAMPLE_NAME, PROMPT_FILE_NAME)
    if not path.exists():
        raise ConfigError("提示词", f"找不到提示词文件：{raw_path}")
    return path


def _fill_prompt_placeholders(text: str) -> str:
    """兼容从 LiveTranslate 复制来的 {source_lang}/{target_lang} 模板。"""
    for key, value in _PROMPT_PLACEHOLDERS.items():
        text = text.replace(key, value)
    return text


def _format_glossary(raw: str) -> str:
    lines: list[str] = []
    for line in raw.splitlines():
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        if "=>" in text:
            lines.append(text)
            continue
        parts = text.split(maxsplit=1)
        if len(parts) == 2:
            lines.append(f"{parts[0]} => {parts[1]}")
        else:
            lines.append(text)
    if not lines:
        return ""
    return "【术语表】以下术语优先使用对照译法：\n" + "\n".join(lines)


def build_system_prompt(prompt_text: str, glossary_text: str = "") -> str:
    """按启动时的规则拼接提示词和术语表，供热更新复用。"""
    text = _fill_prompt_placeholders(str(prompt_text or "")).strip()
    glossary = _format_glossary(str(glossary_text or ""))
    if glossary:
        text = f"{text}\n\n{glossary}" if text else glossary
    return text


def _apply_prompt_and_glossary(cfg: dict, base_dir: Path) -> None:
    translation = cfg.setdefault("translation", {})
    raw_prompt = translation.get("system_prompt", "")
    if not isinstance(raw_prompt, str):
        raise ConfigError("提示词", "必须是字符串")
    text = raw_prompt.strip()
    if text.startswith("@"):
        path = _resolve_prompt_path(base_dir, text[1:])
        text = _read_utf8(path, "提示词")
        translation["raw_prompt"] = text
        text = text.strip()
    else:
        translation["raw_prompt"] = raw_prompt
    text = _fill_prompt_placeholders(text)

    glossary_raw = ""
    try:
        entries = load_glossaries(base_dir, cfg.get("room_id") or 0)
    except (OSError, UnicodeError) as exc:
        raise ConfigError("术语表", f"无法读取术语表: {exc}") from exc
    glossary_raw = combine_enabled(entries)
    glossary = _format_glossary(glossary_raw)
    if glossary:
        text = f"{text}\n\n{glossary}" if text else glossary
        log.info(
            "已加载术语表：%s",
            "、".join(enabled_names(entries)) or "常用术语",
        )
    translation["raw_glossary"] = glossary_raw
    translation["system_prompt"] = text


def _require_number(cfg: dict, section: str, field: str, label: str) -> float:
    value = cfg[section][field]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(label, f"需要数字，当前是 {value!r}")
    return float(value)


def validate_config(cfg: dict) -> None:
    scheme_active = bool((cfg.get("translation") or {}).get("scheme_id"))
    room_id = cfg.get("room_id")
    if isinstance(room_id, bool) or not isinstance(room_id, int) or room_id <= 0:
        raise ConfigError("直播间号", "必须填正整数")

    min_interval = _require_number(cfg, "danmaku", "send_interval_min_seconds", "发送间隔最小")
    max_interval = _require_number(cfg, "danmaku", "send_interval_max_seconds", "发送间隔最大")
    if min_interval <= 0 or max_interval < min_interval:
        raise ConfigError(
            "发送间隔最小",
            "发送间隔最小必须大于 0，且不能大于发送间隔最大",
        )

    max_length = cfg["danmaku"].get("max_length")
    min_length = cfg["danmaku"].get("min_length")
    if not isinstance(max_length, int) or isinstance(max_length, bool) or max_length <= 0:
        raise ConfigError("最大字数", "必须填正整数")
    if not isinstance(min_length, int) or isinstance(min_length, bool) or min_length <= 0:
        raise ConfigError("最小字数", "必须填正整数")
    if max_length < min_length:
        raise ConfigError("最大字数", "必须大于等于最小字数")

    repeat_enabled = cfg["danmaku"].get("repeat_guard_enabled", True)
    if not isinstance(repeat_enabled, bool):
        raise ConfigError("repeat_guard_enabled", "必须是 true 或 false")
    repeat_min_length = cfg["danmaku"].get("repeat_guard_min_length", 6)
    if (
        isinstance(repeat_min_length, bool)
        or not isinstance(repeat_min_length, int)
        or not 1 <= repeat_min_length <= 40
    ):
        raise ConfigError("repeat_guard_min_length", "必须是 1~40 的整数")
    repeat_max = cfg["danmaku"].get("repeat_guard_max_consecutive", 2)
    if (
        isinstance(repeat_max, bool)
        or not isinstance(repeat_max, int)
        or not 1 <= repeat_max <= 20
    ):
        raise ConfigError("repeat_guard_max_consecutive", "必须是 1~20 的整数")
    repeat_reset = cfg["danmaku"].get("repeat_guard_reset_after", 3)
    if (
        isinstance(repeat_reset, bool)
        or not isinstance(repeat_reset, int)
        or not 1 <= repeat_reset <= 20
    ):
        raise ConfigError("repeat_guard_reset_after", "必须是 1~20 的整数")

    context_turns = (cfg.get("translation") or {}).get("context_turns", 3)
    if isinstance(context_turns, bool) or not isinstance(context_turns, int):
        raise ConfigError("上下文轮数", "必须填整数")
    if not 0 <= context_turns <= 20:
        raise ConfigError("上下文轮数", "必须在 0~20 之间")

    if not scheme_active:
        local_context = (cfg.get("translation") or {}).get(
            "local_context_turns", 3
        )
        if isinstance(local_context, bool) or not isinstance(
            local_context, int
        ):
            raise ConfigError("本地上下文轮数", "必须填整数")
        if not 0 <= local_context <= 20:
            raise ConfigError("本地上下文轮数", "必须在 0~20 之间")

    temperature = (cfg.get("translation") or {}).get("temperature", 0.3)
    if isinstance(temperature, bool) or not isinstance(
        temperature, (int, float)
    ):
        raise ConfigError("温度", "必须填数字")
    if not 0 <= float(temperature) <= 2:
        raise ConfigError("温度", "必须在 0~2 之间")

    if not scheme_active:
        local_temperature = (cfg.get("translation") or {}).get(
            "local_temperature", 0.3
        )
        if isinstance(local_temperature, bool) or not isinstance(
            local_temperature, (int, float)
        ):
            raise ConfigError("本地温度", "必须填数字")
        if not 0 <= float(local_temperature) <= 2:
            raise ConfigError("本地温度", "必须在 0~2 之间")

        custom_temperature = (cfg.get("translation") or {}).get(
            "custom_temperature", 0.3
        )
        if isinstance(custom_temperature, bool) or not isinstance(
            custom_temperature, (int, float)
        ):
            raise ConfigError("自定义温度", "必须填数字")
        if not 0 <= float(custom_temperature) <= 2:
            raise ConfigError("自定义温度", "必须在 0~2 之间")

    energy_threshold = _require_number(
        cfg, "vad", "energy_threshold", "能量阈值百分比"
    )
    if not 0 < energy_threshold <= 1.0:
        raise ConfigError(
            "能量阈值百分比",
            "必须是 0~100 的整数（不含 0；100 表示几乎不触发）；"
            "config.json 的 energy_threshold 是 0~1 的小数",
        )

    gain_db = _require_number(cfg, "audio", "gain_db", "音量增益")
    if not -30 <= gain_db <= 30:
        raise ConfigError("音量增益", "必须在 -30~30 dB 之间")

    vad_mode = str((cfg.get("vad") or {}).get("mode", "adaptive")).strip().lower()
    if vad_mode not in ("adaptive", "fixed"):
        raise ConfigError("阈值模式", "必须填 自适应 或 固定")

    noise_margin = _require_number(
        cfg, "vad", "noise_margin_db", "自适应灵敏度"
    )
    if not 0 <= noise_margin <= 30:
        raise ConfigError("自适应灵敏度", "必须在 0~30 dB 之间")

    floor_dbfs = _require_number(
        cfg, "vad", "absolute_floor_dbfs", "绝对静音门限"
    )
    if not -90 <= floor_dbfs <= -20:
        raise ConfigError("绝对静音门限", "必须在 -90~-20 dBFS 之间")

    max_speech_seconds = _require_number(
        cfg, "vad", "max_speech_seconds", "最长一句"
    )
    if not 2 <= max_speech_seconds <= 30:
        raise ConfigError("最长一句", "必须在 2~30 秒之间")

    silence_seconds = _require_number(
        cfg, "vad", "silence_seconds", "句末停顿"
    )
    if not 0.1 <= silence_seconds <= 3:
        raise ConfigError("句末停顿", "必须在 0.1~3 秒之间")

    expected_uid = cfg.get("expected_uid", 0)
    if isinstance(expected_uid, bool) or not isinstance(expected_uid, int) or expected_uid < 0:
        raise ConfigError("expected_uid", "必须是 0 或正整数")

    if not isinstance(cfg.get("preload_asr", False), bool):
        raise ConfigError("preload_asr", "必须是布尔值（true/false）")

    if not isinstance(cfg.get("keep_waiting", False), bool):
        raise ConfigError("keep_waiting", "必须是布尔值（true/false）")

    shutdown_after_live = cfg.get("shutdown_after_live", False)
    if not isinstance(shutdown_after_live, bool):
        raise ConfigError(
            "shutdown_after_live", "必须是布尔值（true/false）"
        )
    if cfg.get("keep_waiting", False) and shutdown_after_live:
        raise ConfigError(
            "下播后关机", "不能与“结束后继续等待”同时开启"
        )

    skip_lines = cfg.get("skip_lines", {})
    if not isinstance(skip_lines, dict):
        raise ConfigError("skip_lines", "必须是对象")
    for key, label in (
        ("enabled", "启用台词过滤"),
        ("auto_detect", "自动跳过重复台词"),
        ("log_skipped", "记录跳过日志"),
        ("session_only", "按本次直播累计"),
    ):
        if not isinstance(skip_lines.get(key), bool):
            raise ConfigError(
                f"skip_lines.{key}", f"{label}必须是布尔值（true/false）"
            )
    repeat_threshold = skip_lines.get("repeat_threshold")
    if (
        isinstance(repeat_threshold, bool)
        or not isinstance(repeat_threshold, int)
        or not 2 <= repeat_threshold <= 20
    ):
        raise ConfigError(
            "skip_lines.repeat_threshold", "重复台词阈值必须是 2~20 的整数"
        )
    skip_min_length = skip_lines.get("min_length")
    if (
        isinstance(skip_min_length, bool)
        or not isinstance(skip_min_length, int)
        or not 0 <= skip_min_length <= 100
    ):
        raise ConfigError(
            "skip_lines.min_length", "跳过最短字数必须是 0~100 的整数"
        )
    skip_similarity = skip_lines.get("similarity_threshold")
    if isinstance(skip_similarity, bool) or not isinstance(
        skip_similarity, (int, float)
    ):
        raise ConfigError(
            "skip_lines.similarity_threshold", "跳过相似度阈值必须是数字"
        )
    if not 0 <= float(skip_similarity) <= 1:
        raise ConfigError(
            "skip_lines.similarity_threshold", "跳过相似度阈值必须在 0~1 之间"
        )

    voice_filter = cfg.get("voice_filter", {})
    if not isinstance(voice_filter, dict):
        raise ConfigError("voice_filter", "必须是对象")
    for key, label in (
        ("enable_vocal_separation", "启用人声分离"),
        ("feed_denoised_to_asr", "降噪音频送入识别"),
        ("enable_voiceprint", "启用声纹过滤"),
    ):
        if not isinstance(voice_filter.get(key, False), bool):
            raise ConfigError(
                f"voice_filter.{key}", f"{label}必须是布尔值（true/false）"
            )
    vp_threshold = voice_filter.get("similarity_threshold", 0.48)
    if isinstance(vp_threshold, bool) or not isinstance(
        vp_threshold, (int, float)
    ):
        raise ConfigError(
            "voice_filter.similarity_threshold", "声纹相似度阈值必须是数字"
        )
    if not 0.20 <= float(vp_threshold) <= 0.90:
        raise ConfigError(
            "voice_filter.similarity_threshold",
            "声纹相似度阈值必须在 0.20~0.90 之间",
        )
    vp_relax = voice_filter.get("short_threshold_relax", 0.06)
    if isinstance(vp_relax, bool) or not isinstance(
        vp_relax, (int, float)
    ):
        raise ConfigError(
            "voice_filter.short_threshold_relax", "声纹短句放宽必须是数字"
        )
    if not 0.0 <= float(vp_relax) <= 0.30:
        raise ConfigError(
            "voice_filter.short_threshold_relax",
            "声纹短句放宽必须在 0~0.30 之间",
        )

    max_reconnects = cfg.get("max_audio_reconnect_attempts", 8)
    if (
        isinstance(max_reconnects, bool)
        or not isinstance(max_reconnects, int)
        or not 1 <= max_reconnects <= 20
    ):
        raise ConfigError(
            "max_audio_reconnect_attempts", "必须是 1~20 的整数"
        )

    recheck = cfg.get("stream_quality_recheck_seconds", 60)
    if (
        isinstance(recheck, bool)
        or not isinstance(recheck, int)
        or not 0 <= recheck <= 3600
    ):
        raise ConfigError(
            "stream_quality_recheck_seconds",
            "必须是 0~3600 的整数秒（0 = 关闭清晰度复查）",
        )

    poll_interval = cfg.get("poll_interval_seconds", 30)
    if (
        isinstance(poll_interval, bool)
        or not isinstance(poll_interval, int)
        or not 5 <= poll_interval <= 600
    ):
        raise ConfigError("poll_interval_seconds", "必须是 5~600 的整数秒")

    max_wait = cfg.get("max_wait_for_live_seconds", 7200)
    if (
        isinstance(max_wait, bool)
        or not isinstance(max_wait, int)
        or not 60 <= max_wait <= 86400
    ):
        raise ConfigError(
            "max_wait_for_live_seconds", "必须是 60~86400 的整数秒"
        )

    translation = cfg.get("translation") or {}
    api_key = translation.get("api_key") or ""
    if not api_key:
        if translation.get("scheme_type") == "openai":
            name = translation.get("scheme_name") or "当前方案"
            raise ConfigError(
                "translation.api_key",
                f"缺少「{name}」的 API Key：请在设置窗口填写",
            )
        if translation.get("model_profile") == "gemini":
            raise ConfigError(
                "translation.api_key",
                "缺少 Gemini API Key：请在设置窗口选 Gemini 后填写",
            )
        if translation.get("model_profile") == "custom":
            raise ConfigError(
                "translation.api_key",
                "缺少自定义模型 API Key：请在设置窗口选自定义后填写",
            )
        raise ConfigError(
            "translation.api_key",
            "缺少 API Key：请在 config.json 填 translation.api_key，或设置环境变量 DEEPSEEK_API_KEY",
        )


def _room_id_from_url(url: str) -> int:
    match = re.search(r"live\.bilibili\.com/(\d+)", str(url or ""))
    return int(match.group(1)) if match else 0


def _apply_room_url(cfg: dict, raw: dict) -> None:
    raw_id = raw.get("room_id")
    raw_url = raw.get("room_url") or cfg.get("room_url")
    url_id = _room_id_from_url(raw_url)
    if (not raw_id or raw_id == 0) and url_id:
        cfg["room_id"] = url_id
    elif raw_id and url_id and int(raw_id) != url_id:
        log.warning(
            "config.json 的 room_url 指向 %s，但 room_id 是 %s；以 room_id 为准",
            url_id,
            raw_id,
        )


def load_config(base_dir: Path) -> dict:
    """读取 config.json + 用户设置.ini，校验后返回配置 dict。"""
    base_dir = Path(base_dir)
    config_path = base_dir / "config.json"
    if not config_path.exists():
        config_path = base_dir / "config.example.json"
    if not config_path.exists():
        raise ConfigError("config", "找不到 config.json 或 config.example.json")

    raw = _read_json(config_path)
    cfg = _deep_merge(DEFAULTS, raw)
    _apply_room_url(cfg, raw)

    pre_room = cfg.get("room_id")
    pre_dry = cfg.get("dry_run")

    ini_path = base_dir / "用户设置.ini"
    ini_example = base_dir / "用户设置.example.ini"
    if not ini_path.exists() and ini_example.exists():
        try:
            shutil.copyfile(ini_example, ini_path)
        except OSError as exc:
            log.warning("无法复制 用户设置.example.ini: %s", exc)
    if ini_path.exists():
        _apply_user_settings(cfg, ini_path)
        if cfg.get("room_id") != pre_room or cfg.get("dry_run") != pre_dry:
            log.warning(
                "用户设置.ini 覆盖了 config.json：直播间号 %s -> %s，试运行 %s -> %s",
                pre_room,
                cfg.get("room_id"),
                pre_dry,
                cfg.get("dry_run"),
            )
    skip_lines_cfg = cfg.get("skip_lines")
    if isinstance(skip_lines_cfg, dict):
        # 自动跳过重复台词跟随台词过滤自动开启；跳过日志固定保持开启。
        skip_lines_cfg["auto_detect"] = bool(
            skip_lines_cfg.get("enabled", True)
        )
        skip_lines_cfg["log_skipped"] = True

    try:
        scheme_applied = _apply_scheme_profile(cfg, base_dir)
    except SchemeError as exc:
        raise ConfigError("翻译方案", str(exc)) from exc
    if not scheme_applied:
        _apply_translation_profile(cfg, base_dir)

    translation = cfg.setdefault("translation", {})
    if not translation.get("api_key"):
        if scheme_applied:
            env_key = (
                os.environ.get("OPENAI_API_KEY", "").strip()
                if translation.get("scheme_type") == "openai"
                else ""
            )
        elif translation.get("model_profile") == "gemini":
            env_key = (
                os.environ.get("GEMINI_API_KEY", "")
                or os.environ.get("GOOGLE_API_KEY", "")
            ).strip()
        elif translation.get("model_profile") == "deepseek":
            env_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        elif translation.get("model_profile") == "custom":
            env_key = os.environ.get("OPENAI_API_KEY", "").strip()
        else:
            env_key = ""
        if env_key:
            translation["api_key"] = env_key

    _apply_prompt_and_glossary(cfg, base_dir)
    validate_config(cfg)
    return cfg


_SECRET_MARKERS = ("key", "cookie", "sessdata", "bili_jct", "token", "secret")


def redact_config(cfg: dict) -> dict:
    """返回脱敏副本，用于日志/异常输出。"""

    def walk(value):
        if isinstance(value, dict):
            out = {}
            for key, item in value.items():
                if (
                    isinstance(item, str)
                    and item
                    and any(marker in key.lower() for marker in _SECRET_MARKERS)
                ):
                    out[key] = "***"
                else:
                    out[key] = walk(item)
            return out
        if isinstance(value, list):
            return [walk(item) for item in value]
        return copy.deepcopy(value)

    return walk(cfg)
