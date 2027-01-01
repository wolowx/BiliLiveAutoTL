# -*- coding: utf-8 -*-
import json
from pathlib import Path

import pytest

from src.settings_store import (
    SettingsError,
    ensure_file,
    parse_settings,
    prompt_path,
    prompt_value,
    read_account,
    read_api_key,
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


def write_ini(tmp_path, text):
    path = tmp_path / "用户设置.ini"
    path.write_text(text, encoding="utf-8")
    return path


def test_read_ini_returns_sections_and_values(tmp_path):
    path = write_ini(tmp_path, "[运行]\n试运行 = 是\n[弹幕]\n最大字数 = 40\n")
    assert read_ini(path) == {"运行": {"试运行": "是"}, "弹幕": {"最大字数": "40"}}


def test_read_ini_missing_file_raises(tmp_path):
    with pytest.raises(SettingsError):
        read_ini(tmp_path / "missing.ini")


def test_update_ini_preserves_comments_and_unknown_keys(tmp_path):
    path = write_ini(
        tmp_path,
        "# 顶部注释\n[运行]\n# 试运行说明\n试运行 = 是\n未知项 = 保留\n\n"
        "[弹幕]\n最大字数 = 40\n",
    )
    update_ini(path, {("运行", "试运行"): "否", ("弹幕", "最大字数"): "30"})
    text = path.read_text(encoding="utf-8")
    assert "# 顶部注释" in text
    assert "# 试运行说明" in text
    assert "未知项 = 保留" in text
    assert "试运行 = 否" in text
    assert "最大字数 = 30" in text


def test_update_ini_inserts_missing_key_in_existing_section(tmp_path):
    path = write_ini(tmp_path, "[弹幕]\n最大字数 = 40\n\n[运行]\n试运行 = 是\n")
    update_ini(path, {("弹幕", "最小字数"): "2"})
    text = path.read_text(encoding="utf-8")
    assert "最小字数 = 2" in text
    assert text.index("最小字数 = 2") < text.index("[运行]")


def test_update_ini_creates_missing_section(tmp_path):
    path = write_ini(tmp_path, "[运行]\n试运行 = 是\n")
    update_ini(path, {("识别", "能量阈值百分比"): "10"})
    text = path.read_text(encoding="utf-8")
    assert "[识别]" in text
    assert "能量阈值百分比 = 10" in text


def test_update_ini_creates_file_if_missing(tmp_path):
    path = tmp_path / "用户设置.ini"
    update_ini(path, {("运行", "试运行"): "是"})
    assert read_ini(path)["运行"]["试运行"] == "是"


def test_update_ini_preserves_indentation(tmp_path):
    path = write_ini(tmp_path, "[运行]\n    试运行 = 是\n")
    update_ini(path, {("运行", "试运行"): "否"})
    assert "    试运行 = 否" in path.read_text(encoding="utf-8")


def test_ensure_file_copies_example_once(tmp_path):
    example = tmp_path / "用户设置.example.ini"
    example.write_text("示例", encoding="utf-8")
    target = tmp_path / "用户设置.ini"
    ensure_file(target, example)
    assert target.read_text(encoding="utf-8") == "示例"
    target.write_text("用户内容", encoding="utf-8")
    ensure_file(target, example)
    assert target.read_text(encoding="utf-8") == "用户内容"


def test_ensure_file_missing_example_raises(tmp_path):
    with pytest.raises(SettingsError):
        ensure_file(tmp_path / "a", tmp_path / "missing.example")


def test_read_write_text_roundtrip_utf8(tmp_path):
    path = tmp_path / "提示词.txt"
    write_text(path, "你好\n世界")
    assert read_text(path) == "你好\n世界"


def test_read_text_missing_returns_default(tmp_path):
    assert read_text(tmp_path / "missing.txt", "默认") == "默认"


def test_read_text_non_utf8_raises(tmp_path):
    path = tmp_path / "bad.txt"
    path.write_bytes("中文".encode("gbk"))
    with pytest.raises(SettingsError):
        read_text(path)


def test_read_api_key(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"translation": {"api_key": "sk-test"}}), encoding="utf-8"
    )
    assert read_api_key(path) == "sk-test"


def test_write_api_key_preserves_other_fields(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {"room_id": 1, "translation": {"api_key": "old", "model": "m"}},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    write_api_key(path, "new")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["translation"]["api_key"] == "new"
    assert data["translation"]["model"] == "m"
    assert data["room_id"] == 1


def test_write_api_key_creates_translation_section(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"room_id": 1}', encoding="utf-8")
    write_api_key(path, "k")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["translation"]["api_key"] == "k"
    assert data["room_id"] == 1


def test_read_api_key_invalid_json_raises(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{bad", encoding="utf-8")
    with pytest.raises(SettingsError):
        read_api_key(path)


def test_read_timeouts_defaults(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{}", encoding="utf-8")
    assert read_timeouts(path) == (30, 7200)


def test_write_timeouts_preserves_other_fields(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"room_id": 1, "poll_interval_seconds": 30}),
        encoding="utf-8",
    )
    write_timeouts(path, 45, 5400)
    assert read_timeouts(path) == (45, 5400)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["room_id"] == 1


def test_read_account(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {"expected_uid": 123, "expected_uname": "小号"},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    assert read_account(path) == (123, "小号")


def test_read_account_missing_identity(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{}", encoding="utf-8")
    assert read_account(path) == (0, "")


def test_read_account_invalid_uid(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        '{"expected_uid": "x", "expected_uname": "新号"}',
        encoding="utf-8",
    )
    assert read_account(path) == (0, "新号")


def test_prompt_path_resolves_relative_and_absolute(tmp_path):
    assert prompt_path(tmp_path, "@提示词.txt") == tmp_path / "提示词.txt"
    assert prompt_path(tmp_path, "@sub/提示词.txt") == tmp_path / "sub" / "提示词.txt"
    absolute = tmp_path / "other.txt"
    assert prompt_path(tmp_path, f"@{absolute}") == absolute
    assert prompt_path(tmp_path, "直接写的提示词") == tmp_path / "提示词.txt"
    assert prompt_path(tmp_path, "") == tmp_path / "提示词.txt"


def test_prompt_value_uses_relative_path_when_possible(tmp_path):
    assert prompt_value(tmp_path / "提示词.txt", tmp_path) == "@提示词.txt"
    assert (
        prompt_value(tmp_path / "sub" / "p.txt", tmp_path)
        == f"@{Path('sub') / 'p.txt'}"
    )
    outside = tmp_path.parent / "outside.txt"
    assert prompt_value(outside, tmp_path) == f"@{outside}"


def valid_raw(**overrides):
    raw = {
        "room_id": "21399689",
        "dry_run": True,
        "preload_asr": True,
        "keep_waiting": True,
        "wait_minutes": "90",
        "poll_seconds": "45",
        "interval_min": "2.0",
        "interval_max": "3.0",
        "prefix": "【",
        "suffix": "】",
        "max_length": "40",
        "min_length": "2",
        "strip_period": True,
        "energy_percent": "5",
        "gain_db": "10",
        "vad_mode": "adaptive",
        "noise_margin_db": "6",
        "absolute_floor_dbfs": "-50",
        "max_speech_seconds": "6",
        "silence_seconds": "0.5",
        "model": "deepseek-flash",
        "model_profile": "deepseek",
        "api_base": "https://api.deepseek.com",
        "gemini_api_base": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "custom_api_base": "https://api.openai.com/v1",
        "context_turns": "3",
        "local_context_turns": "4",
        "temperature": "0.3",
        "custom_temperature": "0.3",
        "api_key": "sk-test",
    }
    raw.update(overrides)
    return raw


def test_repeat_guard_roundtrip(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"danmaku": {"prefix": "【"}}), encoding="utf-8")
    write_repeat_guard(
        path,
        enabled=False,
        min_length=8,
        max_consecutive=1,
        reset_after=4,
    )
    assert read_repeat_guard(path) == {
        "enabled": False,
        "min_length": 8,
        "max_consecutive": 1,
        "reset_after": 4,
    }
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["danmaku"]["prefix"] == "【"


def test_read_repeat_guard_defaults_when_missing(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{}", encoding="utf-8")
    assert read_repeat_guard(path) == {
        "enabled": True,
        "min_length": 6,
        "max_consecutive": 2,
        "reset_after": 3,
    }


def test_parse_settings_returns_typed_values():
    parsed = parse_settings(valid_raw())
    assert parsed["room_id"] == 21399689
    assert parsed["repeat_guard_enabled"] is True
    assert parsed["repeat_guard_min_length"] == 6
    assert parsed["repeat_guard_max_consecutive"] == 2
    assert parsed["repeat_guard_reset_after"] == 3
    assert parsed["wait_minutes"] == 90
    assert parsed["poll_seconds"] == 45
    assert parsed["dry_run"] is True
    assert parsed["preload_asr"] is True
    assert parsed["keep_waiting"] is True
    assert parsed["interval_min"] == pytest.approx(2.0)
    assert parsed["interval_max"] == pytest.approx(3.0)
    assert parsed["prefix"] == "【"
    assert parsed["max_length"] == 40
    assert parsed["energy_percent"] == 5
    assert isinstance(parsed["energy_percent"], int)
    assert parsed["gain_db"] == pytest.approx(10.0)
    assert parsed["vad_mode"] == "adaptive"
    assert parsed["noise_margin_db"] == pytest.approx(6.0)
    assert parsed["absolute_floor_dbfs"] == pytest.approx(-50.0)
    assert parsed["max_speech_seconds"] == pytest.approx(6.0)
    assert parsed["silence_seconds"] == pytest.approx(0.5)
    assert parsed["context_turns"] == 3
    assert parsed["local_context_turns"] == 4
    assert parsed["temperature"] == pytest.approx(0.3)
    assert parsed["api_key"] == "sk-test"
    assert parsed["model_profile"] == "deepseek"
    assert parsed["api_base"] == "https://api.deepseek.com"
    assert parsed["gemini_api_base"].endswith("/v1beta/openai/")
    assert parsed["custom_api_base"] == "https://api.openai.com/v1"
    assert parsed["custom_temperature"] == pytest.approx(0.3)


def test_parse_settings_rejects_bad_api_base():
    with pytest.raises(SettingsError, match="地址"):
        parse_settings(valid_raw(api_base="api.deepseek.com"))
    with pytest.raises(SettingsError, match="地址"):
        parse_settings(valid_raw(gemini_api_base="ftp://example.com"))


def test_parse_settings_accepts_ollama_profile():
    parsed = parse_settings(valid_raw(model_profile="本地"))
    assert parsed["model_profile"] == "ollama"


def test_parse_settings_accepts_gemini_profile():
    parsed = parse_settings(valid_raw(model_profile="gemini"))
    assert parsed["model_profile"] == "gemini"


def test_parse_settings_accepts_custom_profile():
    parsed = parse_settings(valid_raw(model_profile="自定义"))
    assert parsed["model_profile"] == "custom"


def test_parse_settings_requires_model_for_gemini():
    with pytest.raises(SettingsError, match="模型"):
        parse_settings(valid_raw(model_profile="gemini", model=""))


def test_read_ini_preserves_key_case(tmp_path):
    path = write_ini(tmp_path, "[翻译]\nGemini模型 = gemini-3.5-flash\n")
    assert read_ini(path)["翻译"]["Gemini模型"] == "gemini-3.5-flash"


def test_parse_settings_rejects_unknown_profile():
    with pytest.raises(SettingsError, match="翻译模型"):
        parse_settings(valid_raw(model_profile="foo"))


def test_parse_settings_rejects_removed_hunyuan_profile():
    with pytest.raises(SettingsError, match="翻译模型"):
        parse_settings(valid_raw(model_profile="hunyuan"))


def test_parse_settings_requires_model_for_local_profile():
    with pytest.raises(SettingsError, match="模型"):
        parse_settings(valid_raw(model_profile="ollama", model=""))


@pytest.mark.parametrize(
    "field,value,message",
    [
        ("room_id", "abc", "直播间号"),
        ("room_id", "0", "直播间号"),
        ("wait_minutes", "0", "最长等待开播"),
        ("wait_minutes", "1441", "最长等待开播"),
        ("poll_seconds", "4", "状态轮询间隔"),
        ("poll_seconds", "601", "状态轮询间隔"),
        ("interval_min", "0", "发送间隔最小"),
        ("interval_min", "4", "发送间隔最小"),
        ("max_length", "41", "最大字数"),
        ("min_length", "41", "最小字数"),
        ("energy_percent", "0", "能量阈值百分比"),
        ("energy_percent", "5.5", "能量阈值百分比"),
        ("energy_percent", "101", "能量阈值百分比"),
        ("context_turns", "21", "上下文轮数"),
        ("context_turns", "-1", "上下文轮数"),
        ("temperature", "abc", "温度"),
        ("temperature", "-0.1", "温度"),
        ("temperature", "2.1", "温度"),
        ("model", "", "模型"),
        ("max_length", "3.5", "最大字数"),
        ("gain_db", "31", "音量增益"),
        ("vad_mode", "x", "阈值模式"),
        ("noise_margin_db", "-1", "自适应灵敏度"),
        ("absolute_floor_dbfs", "-100", "绝对静音门限"),
        ("max_speech_seconds", "1.9", "最长一句"),
        ("max_speech_seconds", "31", "最长一句"),
        ("silence_seconds", "0.05", "句末停顿"),
        ("silence_seconds", "3.1", "句末停顿"),
    ],
)
def test_parse_settings_rejects_invalid_values(field, value, message):
    with pytest.raises(SettingsError) as exc:
        parse_settings(valid_raw(**{field: value}))
    assert message in str(exc.value)


def test_parse_settings_preload_defaults_to_false():
    raw = valid_raw()
    raw.pop("preload_asr")
    assert parse_settings(raw)["preload_asr"] is False


def test_parse_settings_keep_waiting_defaults_to_false():
    raw = valid_raw()
    raw.pop("keep_waiting")
    assert parse_settings(raw)["keep_waiting"] is False


def test_parse_settings_shutdown_after_live_defaults_to_false():
    raw = valid_raw()
    raw.pop("shutdown_after_live", None)
    assert parse_settings(raw)["shutdown_after_live"] is False


def test_parse_settings_accepts_shutdown_after_live_alone():
    raw = valid_raw(keep_waiting=False, shutdown_after_live=True)
    parsed = parse_settings(raw)
    assert parsed["keep_waiting"] is False
    assert parsed["shutdown_after_live"] is True


def test_parse_settings_rejects_waiting_and_shutdown_together():
    raw = valid_raw(keep_waiting=True, shutdown_after_live=True)
    with pytest.raises(SettingsError) as exc:
        parse_settings(raw)
    assert "只能选一个" in str(exc.value)


def test_parse_settings_skip_line_defaults():
    parsed = parse_settings(valid_raw())
    assert parsed["skip_enabled"] is True
    assert parsed["skip_session_only"] is False
    assert parsed["skip_repeat_threshold"] == 3
    assert parsed["skip_min_length"] == 6
    assert parsed["skip_similarity"] == pytest.approx(0.9)


def test_parse_settings_skip_line_custom_values():
    parsed = parse_settings(
        valid_raw(
            skip_enabled=False,
            skip_session_only=True,
            skip_repeat_threshold="5",
            skip_min_length="0",
            skip_similarity="0.85",
        )
    )
    assert parsed["skip_enabled"] is False
    assert parsed["skip_session_only"] is True
    assert parsed["skip_repeat_threshold"] == 5
    assert parsed["skip_min_length"] == 0
    assert parsed["skip_similarity"] == pytest.approx(0.85)


@pytest.mark.parametrize(
    "values,message",
    [
        ({"skip_repeat_threshold": "1"}, "重复台词阈值"),
        ({"skip_min_length": "-1"}, "跳过最短字数"),
        ({"skip_similarity": "1.2"}, "跳过相似度阈值"),
    ],
)
def test_parse_settings_rejects_bad_skip_line_values(values, message):
    with pytest.raises(SettingsError, match=message):
        parse_settings(valid_raw(**values))


def test_write_skip_lines_updates_section_only(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"danmaku": {"prefix": "【"}}), encoding="utf-8"
    )
    write_skip_lines(
        path,
        enabled=False,
        repeat_threshold=4,
        min_length=3,
        similarity_threshold=0.8,
        session_only=True,
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["danmaku"]["prefix"] == "【"
    assert data["skip_lines"] == {
        "enabled": False,
        "auto_detect": False,
        "repeat_threshold": 4,
        "min_length": 3,
        "similarity_threshold": 0.8,
        "log_skipped": True,
        "session_only": True,
    }


def test_parse_settings_segmentation_defaults():
    raw = valid_raw()
    raw.pop("max_speech_seconds")
    raw.pop("silence_seconds")
    parsed = parse_settings(raw)
    assert parsed["max_speech_seconds"] == pytest.approx(9.0)
    assert parsed["silence_seconds"] == pytest.approx(0.8)


def test_parse_settings_accepts_chinese_vad_mode():
    assert parse_settings(valid_raw(vad_mode="固定"))["vad_mode"] == "fixed"
    assert parse_settings(valid_raw(vad_mode="自适应"))["vad_mode"] == "adaptive"


def test_write_and_parse_voice_filter_settings(tmp_path):
    parsed = parse_settings(valid_raw())
    assert parsed["vocal_separation_enabled"] is False
    assert parsed["feed_denoised_to_asr"] is False
    assert parsed["voiceprint_enabled"] is False
    assert parsed["voiceprint_threshold"] == pytest.approx(0.48)
    assert parsed["voiceprint_short_relax"] == pytest.approx(0.06)
    with pytest.raises(SettingsError, match="声纹相似度阈值"):
        parse_settings(valid_raw(voiceprint_threshold="0.95"))
    with pytest.raises(SettingsError, match="声纹相似度阈值"):
        parse_settings(valid_raw(voiceprint_threshold="0.10"))
    with pytest.raises(SettingsError, match="声纹短句放宽"):
        parse_settings(valid_raw(voiceprint_short_relax="0.31"))
    with pytest.raises(SettingsError, match="声纹短句放宽"):
        parse_settings(valid_raw(voiceprint_short_relax="-0.01"))
    path = tmp_path / "config.json"
    path.write_text("{}", encoding="utf-8")
    write_voice_filter(
        path,
        enable_vocal_separation=True,
        feed_denoised_to_asr=False,
        enable_voiceprint=True,
        similarity_threshold=0.52,
        short_threshold_relax=0.12,
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["voice_filter"] == {
        "enable_vocal_separation": True,
        "feed_denoised_to_asr": False,
        "enable_voiceprint": True,
        "similarity_threshold": 0.52,
        "short_threshold_relax": 0.12,
    }
