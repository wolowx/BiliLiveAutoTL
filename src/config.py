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
    "keep_waiting": False,
    "dry_run": True,
    "expected_uid": 0,
    "expected_uname": "",
    "ffmpeg_path": "",
    "audio": {
        "sample_rate": 16000,
        "channels": 1,
        "chunk_ms": 100,
        "low_latency": True,
        "stall_seconds": 5.0,
    },
    "vad": {
        "frame_ms": 30,
        "energy_threshold": 0.05,
        "min_speech_seconds": 1.5,
        "max_speech_seconds": 9.0,
        "silence_seconds": 0.8,
        "pre_roll_ms": 200,
    },
    "asr": {
        "python_path": r"E:\LiveTranslate\.venv\Scripts\python.exe",
        "model_path": r"E:\LiveTranslate\models\modelscope\models\iic--SenseVoiceSmall",
        "device": "cuda:0",
        "language": "ja",
        "language_filter": True,
        "startup_timeout_seconds": 120,
    },
    "translation": {
        "api_base": "https://api.deepseek.com",
        "api_key": "",
        "model": "deepseek-flash",
        "timeout_seconds": 15,
        "context_turns": 3,
        "max_tokens": 512,
        "temperature": 0.3,
        "thinking_style": "deepseek",
        "auth_error_is_fatal": True,
        "failure_cooldown_seconds": 60,
        "max_cooldowns": 3,
        "system_prompt": (
            "你是一个日语直播同传翻译。把用户给出的日语翻译成自然、口语化的简体中文。"
            "只输出译文，不要解释、不要引号、不要加括号。保留人名和专有名词。"
        ),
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


# 中文键 -> (config 段, 字段, 类型)；段名为空表示根级字段。
USER_SETTING_MAP: dict[str, tuple[str, str, type]] = {
    "发送间隔最小": ("danmaku", "send_interval_min_seconds", float),
    "发送间隔最大": ("danmaku", "send_interval_max_seconds", float),
    "前缀": ("danmaku", "prefix", str),
    "后缀": ("danmaku", "suffix", str),
    "最大字数": ("danmaku", "max_length", int),
    "最小字数": ("danmaku", "min_length", int),
    "删除末尾句号": ("danmaku", "strip_period", bool),
    "试运行": ("", "dry_run", bool),
    "直播间号": ("", "room_id", int),
    "能量阈值": ("vad", "energy_threshold", float),
    "模型": ("translation", "model", str),
}

_TRUE = {"是", "true", "1", "yes", "on", "开"}
_FALSE = {"否", "false", "0", "no", "off", "关"}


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
    try:
        with open(ini_path, encoding="utf-8-sig") as fp:
            parser.read_file(fp)
    except (OSError, configparser.Error) as exc:
        raise ConfigError("用户设置.ini", f"读取失败: {exc}") from exc

    for section in parser.sections():
        for key, raw in parser.items(section):
            mapping = USER_SETTING_MAP.get(key)
            if mapping is None:
                log.warning("用户设置.ini: 未知项 [%s] %s（已忽略）", section, key)
                continue
            target_section, field, typ = mapping
            value = _parse_value(key, raw, typ)
            if target_section:
                cfg.setdefault(target_section, {})[field] = value
            else:
                cfg[field] = value


def _require_number(cfg: dict, section: str, field: str, label: str) -> float:
    value = cfg[section][field]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(label, f"需要数字，当前是 {value!r}")
    return float(value)


def validate_config(cfg: dict) -> None:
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

    expected_uid = cfg.get("expected_uid", 0)
    if isinstance(expected_uid, bool) or not isinstance(expected_uid, int) or expected_uid < 0:
        raise ConfigError("expected_uid", "必须是 0 或正整数")

    api_key = (cfg.get("translation") or {}).get("api_key") or ""
    if not api_key:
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
                "用户设置.ini 覆盖了 config.json：直播间号 %s -> %s，试运行 %s -> %s；"
                "以后请直接改 用户设置.ini",
                pre_room,
                cfg.get("room_id"),
                pre_dry,
                cfg.get("dry_run"),
            )

    translation = cfg.setdefault("translation", {})
    if not translation.get("api_key"):
        env_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        if env_key:
            translation["api_key"] = env_key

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
