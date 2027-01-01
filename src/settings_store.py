# -*- coding: utf-8 -*-
"""设置 GUI 的配置读写：INI 按行更新、文本/JSON 读写。

不依赖 GUI；所有异常统一抛 SettingsError，方便窗口层用中文提示。
"""

from __future__ import annotations

import configparser
import json
import math
import shutil
from pathlib import Path

PROMPT_FILE_NAME = "提示词.txt"


class SettingsError(Exception):
    """配置读写失败；message 可直接展示给用户。"""


def read_ini(path: Path) -> dict[str, dict[str, str]]:
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str
    try:
        with open(path, encoding="utf-8-sig") as fp:
            parser.read_file(fp)
    except UnicodeDecodeError as exc:
        raise SettingsError(
            f"{Path(path).name} 不是 UTF-8 编码，请用记事本另存为 UTF-8"
        ) from exc
    except (OSError, configparser.Error) as exc:
        raise SettingsError(f"读取 {Path(path).name} 失败: {exc}") from exc
    return {section: dict(parser.items(section)) for section in parser.sections()}


def update_ini(path: Path, updates: dict[tuple[str, str], str]) -> None:
    """按行更新 INI，保留注释、空行和未知项；缺的段/键自动补齐。"""
    path = Path(path)
    if path.exists():
        try:
            lines = path.read_text(encoding="utf-8-sig").splitlines()
        except UnicodeDecodeError as exc:
            raise SettingsError(
                f"{path.name} 不是 UTF-8 编码，请用记事本另存为 UTF-8"
            ) from exc
        except OSError as exc:
            raise SettingsError(f"读取 {path.name} 失败: {exc}") from exc
    else:
        lines = []

    pending = dict(updates)
    current_section = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            current_section = stripped[1:-1].strip()
            continue
        if current_section is None or not stripped:
            continue
        if stripped.startswith(("#", ";")):
            continue
        if "=" not in line:
            continue
        key = line.split("=", 1)[0].strip()
        token = (current_section, key)
        if token in pending:
            indent = line[: len(line) - len(line.lstrip())]
            lines[index] = f"{indent}{key} = {pending.pop(token)}"

    for (section, key), value in pending.items():
        start = None
        for index, line in enumerate(lines):
            if line.strip() == f"[{section}]":
                start = index
                break
        if start is None:
            if lines and lines[-1].strip():
                lines.append("")
            lines.append(f"[{section}]")
            lines.append(f"{key} = {value}")
            continue

        end = len(lines)
        for index in range(start + 1, len(lines)):
            stripped = lines[index].strip()
            if stripped.startswith("[") and stripped.endswith("]"):
                end = index
                break
        insert_at = end
        while insert_at > start + 1 and lines[insert_at - 1].strip() == "":
            insert_at -= 1
        lines.insert(insert_at, f"{key} = {value}")

    try:
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError as exc:
        raise SettingsError(f"写入 {path.name} 失败: {exc}") from exc


def ensure_file(path: Path, example: Path) -> None:
    """目标不存在时从模板复制；已存在则绝不覆盖。"""
    path = Path(path)
    example = Path(example)
    if path.exists():
        return
    if not example.exists():
        raise SettingsError(f"找不到模板 {example.name}")
    try:
        shutil.copyfile(example, path)
    except OSError as exc:
        raise SettingsError(f"无法创建 {path.name}: {exc}") from exc


def read_text(path: Path, default: str = "") -> str:
    path = Path(path)
    if not path.exists():
        return default
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SettingsError(
            f"{path.name} 不是 UTF-8 编码，请用记事本另存为 UTF-8"
        ) from exc
    except OSError as exc:
        raise SettingsError(f"无法读取 {path.name}: {exc}") from exc


def write_text(path: Path, text: str) -> None:
    path = Path(path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except OSError as exc:
        raise SettingsError(f"无法写入 {path.name}: {exc}") from exc


def _read_json(path: Path) -> dict:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SettingsError(
            f"{path.name} 不是 UTF-8 编码，请用记事本另存为 UTF-8"
        ) from exc
    except OSError as exc:
        raise SettingsError(f"无法读取 {path.name}: {exc}") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SettingsError(f"{path.name} 不是合法 JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise SettingsError(f"{path.name} 顶层必须是对象")
    return data


def read_api_key(path: Path) -> str:
    data = _read_json(path)
    translation = data.get("translation")
    if not isinstance(translation, dict):
        return ""
    return str(translation.get("api_key") or "")


def read_account(path: Path) -> tuple[int, str]:
    """读取 config.json 里绑定的小号身份；不读取凭据文件。"""
    data = _read_json(path)
    uid = data.get("expected_uid", 0)
    if isinstance(uid, bool) or not isinstance(uid, int):
        uid = 0
    return uid, str(data.get("expected_uname") or "")


def _write_json(path: Path, data: dict) -> None:
    path = Path(path)
    try:
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError as exc:
        raise SettingsError(f"无法写入 {path.name}: {exc}") from exc


def write_api_key(path: Path, api_key: str) -> None:
    path = Path(path)
    data = _read_json(path)
    translation = data.get("translation")
    if translation is None:
        translation = {}
        data["translation"] = translation
    if not isinstance(translation, dict):
        raise SettingsError(f"{path.name} 的 translation 必须是对象")
    translation["api_key"] = str(api_key)
    _write_json(path, data)


def read_timeouts(path: Path) -> tuple[int, int]:
    """读取等待开播的轮询间隔和最长等待（秒）。"""
    data = _read_json(path)

    def number(key: str, default: int) -> int:
        value = data.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return default
        value = int(value)
        return value if value > 0 else default

    return number("poll_interval_seconds", 30), number(
        "max_wait_for_live_seconds", 7200
    )


def write_timeouts(
    path: Path, poll_seconds: int, max_wait_seconds: int
) -> None:
    path = Path(path)
    data = _read_json(path)
    data["poll_interval_seconds"] = int(poll_seconds)
    data["max_wait_for_live_seconds"] = int(max_wait_seconds)
    _write_json(path, data)


_REPEAT_DEFAULTS = {
    "enabled": True,
    "min_length": 6,
    "max_consecutive": 2,
    "reset_after": 3,
}


def read_repeat_guard(path: Path) -> dict:
    """读取 config.json 的重复译文拦截设置。"""
    data = _read_json(Path(path))
    danmaku = data.get("danmaku")
    if not isinstance(danmaku, dict):
        danmaku = {}

    def number(key: str, default: int) -> int:
        value = danmaku.get(key, default)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return default
        value = int(value)
        return value if value > 0 else default

    return {
        "enabled": bool(
            danmaku.get("repeat_guard_enabled", _REPEAT_DEFAULTS["enabled"])
        ),
        "min_length": number(
            "repeat_guard_min_length", _REPEAT_DEFAULTS["min_length"]
        ),
        "max_consecutive": number(
            "repeat_guard_max_consecutive",
            _REPEAT_DEFAULTS["max_consecutive"],
        ),
        "reset_after": number(
            "repeat_guard_reset_after", _REPEAT_DEFAULTS["reset_after"]
        ),
    }


def write_repeat_guard(
    path: Path,
    *,
    enabled: bool,
    min_length: int,
    max_consecutive: int,
    reset_after: int,
) -> None:
    path = Path(path)
    data = _read_json(path)
    danmaku = data.get("danmaku")
    if not isinstance(danmaku, dict):
        danmaku = {}
        data["danmaku"] = danmaku
    danmaku["repeat_guard_enabled"] = bool(enabled)
    danmaku["repeat_guard_min_length"] = int(min_length)
    danmaku["repeat_guard_max_consecutive"] = int(max_consecutive)
    danmaku["repeat_guard_reset_after"] = int(reset_after)
    _write_json(path, data)


def write_skip_lines(
    path: Path,
    *,
    enabled: bool,
    repeat_threshold: int,
    min_length: int,
    similarity_threshold: float,
    session_only: bool = False,
) -> None:
    path = Path(path)
    data = _read_json(path)
    section = data.get("skip_lines")
    if not isinstance(section, dict):
        section = {}
        data["skip_lines"] = section
    section["enabled"] = bool(enabled)
    # 自动跳过重复台词随过滤启用自动开启，跳过日志固定开启。
    section["auto_detect"] = bool(enabled)
    section["repeat_threshold"] = int(repeat_threshold)
    section["min_length"] = int(min_length)
    section["similarity_threshold"] = float(similarity_threshold)
    section["log_skipped"] = True
    section["session_only"] = bool(session_only)
    _write_json(path, data)


def write_voice_filter(
    path: Path,
    *,
    enable_vocal_separation: bool,
    feed_denoised_to_asr: bool,
    enable_voiceprint: bool,
    similarity_threshold: float,
    short_threshold_relax: float = 0.06,
) -> None:
    path = Path(path)
    data = _read_json(path)
    section = data.get("voice_filter")
    if not isinstance(section, dict):
        section = {}
        data["voice_filter"] = section
    section["enable_vocal_separation"] = bool(enable_vocal_separation)
    section["feed_denoised_to_asr"] = bool(feed_denoised_to_asr)
    section["enable_voiceprint"] = bool(enable_voiceprint)
    section["similarity_threshold"] = float(similarity_threshold)
    section["short_threshold_relax"] = float(short_threshold_relax)
    _write_json(path, data)


_TRUE = {"是", "true", "1", "yes", "on", "开"}
_FALSE = {"否", "false", "0", "no", "off", "关"}
_ADAPTIVE_MODES = {"自适应", "adaptive", "auto", "自动"}
_FIXED_MODES = {"固定", "fixed", "百分比", "percent"}


def _text(raw: dict, key: str) -> str:
    return str(raw.get(key, "")).strip()


def _int_value(
    raw: dict, key: str, label: str, default: int | None = None
) -> int:
    text = _text(raw, key)
    if not text and default is not None:
        return int(default)
    try:
        number = float(text)
    except ValueError as exc:
        raise SettingsError(f"{label} 必须填整数") from exc
    if not math.isfinite(number) or not number.is_integer():
        raise SettingsError(f"{label} 必须填整数")
    return int(number)


def _float_value(
    raw: dict, key: str, label: str, default: float | None = None
) -> float:
    text = _text(raw, key)
    if not text and default is not None:
        return float(default)
    try:
        number = float(text)
    except ValueError as exc:
        raise SettingsError(f"{label} 必须填数字") from exc
    if not math.isfinite(number):
        raise SettingsError(f"{label} 必须填数字")
    return number


def _mode_value(
    raw: dict, key: str, label: str, default: str = "adaptive"
) -> str:
    text = _text(raw, key).lower()
    if not text:
        return default
    if text in _ADAPTIVE_MODES:
        return "adaptive"
    if text in _FIXED_MODES:
        return "fixed"
    raise SettingsError(f"{label} 必须填 自适应 或 固定")


_DEEPSEEK_PROFILES = {"", "deepseek", "云端", "deepseek-flash"}
_LOCAL_PROFILES = {"ollama", "local", "本地"}
_GEMINI_PROFILES = {"gemini", "google", "谷歌"}
_CUSTOM_PROFILES = {"custom", "openai", "自定义"}


def _model_profile_value(
    raw: dict, key: str, label: str, default: str = "deepseek"
) -> str:
    text = _text(raw, key).lower()
    if not text:
        return default
    if text in _DEEPSEEK_PROFILES:
        return "deepseek"
    if text in _LOCAL_PROFILES:
        return "ollama"
    if text in _GEMINI_PROFILES:
        return "gemini"
    if text in _CUSTOM_PROFILES:
        return "custom"
    raise SettingsError(
        f"{label} 只能填 deepseek、gemini、custom 或 ollama（本地）"
    )


def _bool_value(raw: dict, key: str, default: bool) -> bool:
    value = raw.get(key, default)
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise SettingsError(f"{key} 需要填 是 / 否")


def parse_settings(raw: dict) -> dict:
    """校验并转换 GUI 字段；失败时抛 SettingsError（中文，可直接展示）。"""
    room_id = _int_value(raw, "room_id", "直播间号")
    if room_id <= 0:
        raise SettingsError("直播间号 必须填正整数")

    wait_minutes = _int_value(
        raw, "wait_minutes", "最长等待开播", 120
    )
    if not 1 <= wait_minutes <= 1440:
        raise SettingsError("最长等待开播 必须在 1~1440 分钟之间")

    poll_seconds = _int_value(
        raw, "poll_seconds", "状态轮询间隔", 30
    )
    if not 5 <= poll_seconds <= 600:
        raise SettingsError("状态轮询间隔 必须在 5~600 秒之间")

    interval_min = _float_value(raw, "interval_min", "发送间隔最小")
    interval_max = _float_value(raw, "interval_max", "发送间隔最大")
    if interval_min <= 0:
        raise SettingsError("发送间隔最小 必须大于 0")
    if interval_max < interval_min:
        raise SettingsError("发送间隔最小 不能大于发送间隔最大")

    max_length = _int_value(raw, "max_length", "最大字数")
    min_length = _int_value(raw, "min_length", "最小字数")
    if not 1 <= max_length <= 40:
        raise SettingsError("最大字数 必须在 1~40 之间")
    if not 1 <= min_length <= max_length:
        raise SettingsError("最小字数 必须在 1~最大字数 之间")

    energy_percent = _int_value(raw, "energy_percent", "能量阈值百分比")
    if not 0 < energy_percent <= 100:
        raise SettingsError("能量阈值百分比 必须是 0~100 的整数（不含 0）")

    gain_db = _float_value(raw, "gain_db", "音量增益", 0.0)
    if not -30 <= gain_db <= 30:
        raise SettingsError("音量增益 必须在 -30~30 dB 之间")

    vad_mode = _mode_value(raw, "vad_mode", "阈值模式")
    noise_margin_db = _float_value(
        raw, "noise_margin_db", "自适应灵敏度", 5.0
    )
    if not 0 <= noise_margin_db <= 30:
        raise SettingsError("自适应灵敏度 必须在 0~30 dB 之间")

    absolute_floor_dbfs = _float_value(
        raw, "absolute_floor_dbfs", "绝对静音门限", -55.0
    )
    if not -90 <= absolute_floor_dbfs <= -20:
        raise SettingsError("绝对静音门限 必须在 -90~-20 dBFS 之间")

    max_speech_seconds = _float_value(
        raw, "max_speech_seconds", "最长一句", 9.0
    )
    if not 2 <= max_speech_seconds <= 30:
        raise SettingsError("最长一句 必须在 2~30 秒之间")

    silence_seconds = _float_value(
        raw, "silence_seconds", "句末停顿", 0.8
    )
    if not 0.1 <= silence_seconds <= 3:
        raise SettingsError("句末停顿 必须在 0.1~3 秒之间")

    context_turns = _int_value(raw, "context_turns", "上下文轮数")
    if not 0 <= context_turns <= 20:
        raise SettingsError("上下文轮数 必须在 0~20 之间")

    local_context_turns = _int_value(
        raw, "local_context_turns", "本地上下文轮数", 3
    )
    if not 0 <= local_context_turns <= 20:
        raise SettingsError("本地上下文轮数 必须在 0~20 之间")

    temperature = _float_value(raw, "temperature", "温度", 0.3)
    if not 0 <= temperature <= 2:
        raise SettingsError("温度 必须在 0~2 之间")

    repeat_min_length = _int_value(
        raw, "repeat_guard_min_length", "重复拦截最少字数", 6
    )
    if not 1 <= repeat_min_length <= 40:
        raise SettingsError("重复拦截最少字数 必须在 1~40 之间")
    repeat_max_consecutive = _int_value(
        raw, "repeat_guard_max_consecutive", "允许连续发送次数", 2
    )
    if not 1 <= repeat_max_consecutive <= 20:
        raise SettingsError("允许连续发送次数 必须在 1~20 之间")
    repeat_reset_after = _int_value(
        raw, "repeat_guard_reset_after", "连续拦截后清空上下文", 3
    )
    if not 1 <= repeat_reset_after <= 20:
        raise SettingsError("连续拦截后清空上下文 必须在 1~20 之间")

    skip_repeat_threshold = _int_value(
        raw, "skip_repeat_threshold", "重复台词阈值", 3
    )
    if not 2 <= skip_repeat_threshold <= 20:
        raise SettingsError("重复台词阈值 必须在 2~20 之间")
    skip_min_length = _int_value(
        raw, "skip_min_length", "跳过最短字数", 6
    )
    if not 0 <= skip_min_length <= 100:
        raise SettingsError("跳过最短字数 必须在 0~100 之间")
    skip_similarity = _float_value(
        raw, "skip_similarity", "跳过相似度阈值", 0.9
    )
    if not 0 <= skip_similarity <= 1:
        raise SettingsError("跳过相似度阈值 必须在 0~1 之间")

    voiceprint_threshold = _float_value(
        raw, "voiceprint_threshold", "声纹相似度阈值", 0.48
    )
    if not 0.20 <= voiceprint_threshold <= 0.90:
        raise SettingsError("声纹相似度阈值 必须在 0.20~0.90 之间")
    voiceprint_short_relax = _float_value(
        raw, "voiceprint_short_relax", "声纹短句放宽", 0.06
    )
    if not 0 <= voiceprint_short_relax <= 0.30:
        raise SettingsError("声纹短句放宽 必须在 0~0.30 之间")

    custom_temperature = _float_value(
        raw, "custom_temperature", "自定义温度", 0.3
    )
    if not 0 <= custom_temperature <= 2:
        raise SettingsError("自定义温度 必须在 0~2 之间")

    model_profile = _model_profile_value(raw, "model_profile", "翻译模型")
    model = _text(raw, "model")
    if not model:
        raise SettingsError("模型 不能为空")

    api_base = _text(raw, "api_base") or "https://api.deepseek.com"
    gemini_api_base = _text(raw, "gemini_api_base") or (
        "https://generativelanguage.googleapis.com/v1beta/openai/"
    )
    custom_api_base = _text(raw, "custom_api_base") or (
        "https://api.openai.com/v1"
    )
    for label, value in (
        ("DeepSeek 地址", api_base),
        ("Gemini 地址", gemini_api_base),
        ("自定义地址", custom_api_base),
    ):
        if not value.startswith(("http://", "https://")):
            raise SettingsError(f"{label} 必须以 http:// 或 https:// 开头")

    keep_waiting = _bool_value(raw, "keep_waiting", False)
    shutdown_after_live = _bool_value(raw, "shutdown_after_live", False)
    if keep_waiting and shutdown_after_live:
        raise SettingsError(
            "“结束后继续等待下次开播”和“下播后关机”只能选一个"
        )

    return {
        "room_id": room_id,
        "wait_minutes": wait_minutes,
        "poll_seconds": poll_seconds,
        "dry_run": _bool_value(raw, "dry_run", True),
        "preload_asr": _bool_value(raw, "preload_asr", False),
        "keep_waiting": keep_waiting,
        "shutdown_after_live": shutdown_after_live,
        "interval_min": interval_min,
        "interval_max": interval_max,
        "prefix": _text(raw, "prefix"),
        "suffix": _text(raw, "suffix"),
        "max_length": max_length,
        "min_length": min_length,
        "strip_period": _bool_value(raw, "strip_period", True),
        "energy_percent": energy_percent,
        "gain_db": gain_db,
        "vad_mode": vad_mode,
        "noise_margin_db": noise_margin_db,
        "absolute_floor_dbfs": absolute_floor_dbfs,
        "max_speech_seconds": max_speech_seconds,
        "silence_seconds": silence_seconds,
        "model": model,
        "model_profile": model_profile,
        "api_base": api_base,
        "gemini_api_base": gemini_api_base,
        "custom_api_base": custom_api_base,
        "custom_temperature": custom_temperature,
        "context_turns": context_turns,
        "local_context_turns": local_context_turns,
        "temperature": temperature,
        "api_key": _text(raw, "api_key"),
        "repeat_guard_enabled": _bool_value(
            raw, "repeat_guard_enabled", True
        ),
        "repeat_guard_min_length": repeat_min_length,
        "repeat_guard_max_consecutive": repeat_max_consecutive,
        "repeat_guard_reset_after": repeat_reset_after,
        "skip_enabled": _bool_value(raw, "skip_enabled", True),
        "skip_session_only": _bool_value(raw, "skip_session_only", False),
        "skip_repeat_threshold": skip_repeat_threshold,
        "skip_min_length": skip_min_length,
        "skip_similarity": skip_similarity,
        "vocal_separation_enabled": _bool_value(
            raw, "vocal_separation_enabled", False
        ),
        "feed_denoised_to_asr": _bool_value(
            raw, "feed_denoised_to_asr", False
        ),
        "voiceprint_enabled": _bool_value(
            raw, "voiceprint_enabled", False
        ),
        "voiceprint_threshold": voiceprint_threshold,
        "voiceprint_short_relax": voiceprint_short_relax,
    }


def prompt_path(root: Path, value: str) -> Path:
    """把 INI 的 提示词 值解析成文件路径；非 @ 值使用默认 提示词.txt。"""
    root = Path(root)
    text = str(value or "").strip()
    if not text.startswith("@"):
        return root / PROMPT_FILE_NAME
    name = text[1:].strip()
    if not name:
        raise SettingsError("提示词 = @ 后面要写文件名")
    path = Path(name)
    return path if path.is_absolute() else root / path


def prompt_value(path: Path, root: Path) -> str:
    """把提示词文件路径写成 INI 值，优先用相对项目根目录的路径。"""
    path = Path(path)
    root = Path(root)
    try:
        relative = path.relative_to(root)
    except ValueError:
        return f"@{path}"
    return f"@{relative}"
