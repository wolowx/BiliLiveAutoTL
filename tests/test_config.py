# -*- coding: utf-8 -*-
import json
import logging
import shutil
from pathlib import Path

import pytest

from src.config import ConfigError, load_config, redact_config
from src.model_schemes import normalize_scheme, save_scheme_store
from src.secret_store import (
    write_custom_key,
    write_gemini_key,
    write_scheme_key,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def api_key_env(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")


def prepare(tmp_path: Path, ini_text: str | None = None) -> Path:
    shutil.copy(ROOT / "config.example.json", tmp_path / "config.example.json")
    shutil.copy(ROOT / "用户设置.example.ini", tmp_path / "用户设置.example.ini")
    shutil.copy(ROOT / "提示词.example.txt", tmp_path / "提示词.example.txt")
    if ini_text is not None:
        (tmp_path / "用户设置.ini").write_text(ini_text, encoding="utf-8")
    return tmp_path


def test_loads_defaults(tmp_path):
    cfg = load_config(prepare(tmp_path))
    assert cfg["room_id"] == 21399689
    assert cfg["danmaku"]["send_interval_min_seconds"] == 1.0
    assert cfg["danmaku"]["send_interval_max_seconds"] == 2.0
    assert cfg["danmaku"]["prefix"] == "『"
    assert cfg["danmaku"]["suffix"] == "』"
    assert cfg["danmaku"]["repeat_guard_enabled"] is True
    assert cfg["danmaku"]["repeat_guard_min_length"] == 6
    assert cfg["danmaku"]["repeat_guard_max_consecutive"] == 2
    assert cfg["danmaku"]["repeat_guard_reset_after"] == 3
    assert cfg["dry_run"] is True
    assert cfg["preload_asr"] is False
    assert cfg["keep_waiting"] is True
    assert cfg["shutdown_after_live"] is False
    assert cfg["skip_lines"] == {
        "enabled": True,
        "auto_detect": True,
        "repeat_threshold": 3,
        "min_length": 6,
        "similarity_threshold": 0.9,
        "log_skipped": True,
        "session_only": False,
    }
    assert cfg["components"]["check_on_startup"] is True
    assert cfg["components"]["ffmpeg"]["auto_check"] is True
    assert cfg["asr"]["python_path"] == ""
    assert cfg["asr"]["model_path"] == ""
    assert cfg["translation"]["api_key"] == "sk-test"


def test_user_ini_overrides_interval_prefix_and_dry_run(tmp_path):
    ini = """
[弹幕]
发送间隔最小 = 1.5
前缀 = 『
[运行]
试运行 = 否
"""
    cfg = load_config(prepare(tmp_path, ini))
    assert cfg["danmaku"]["send_interval_min_seconds"] == 1.5
    assert cfg["danmaku"]["prefix"] == "『"
    assert cfg["dry_run"] is False


def test_config_json_overrides_defaults_when_ini_does_not_set_it(tmp_path):
    prepare(tmp_path, "# 空用户设置，不覆盖直播间号\n")
    data = json.loads((tmp_path / "config.example.json").read_text(encoding="utf-8"))
    data["room_id"] = 24481463
    (tmp_path / "config.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    cfg = load_config(tmp_path)
    assert cfg["room_id"] == 24481463


def test_rejects_max_interval_less_than_min(tmp_path):
    ini = """
[弹幕]
发送间隔最小 = 4
发送间隔最大 = 3
"""
    with pytest.raises(ConfigError) as exc:
        load_config(prepare(tmp_path, ini))
    assert exc.value.field == "发送间隔最小"


def test_rejects_non_numeric_chinese_setting(tmp_path):
    ini = """
[弹幕]
最大字数 = 很多
"""
    with pytest.raises(ConfigError) as exc:
        load_config(prepare(tmp_path, ini))
    assert exc.value.field == "最大字数"


def test_unknown_ini_key_is_ignored_with_warning(tmp_path, caplog):
    ini = """
[弹幕]
未知项 = 1
"""
    with caplog.at_level(logging.WARNING):
        cfg = load_config(prepare(tmp_path, ini))
    assert cfg["danmaku"]["send_interval_min_seconds"] == 1.0
    assert "未知项" in caplog.text


def test_redact_config_hides_api_key():
    cfg = {
        "translation": {"api_key": "sk-secret"},
        "danmaku": {"prefix": "【"},
    }
    out = redact_config(cfg)
    assert out["translation"]["api_key"] == "***"
    assert out["danmaku"]["prefix"] == "【"
    assert cfg["translation"]["api_key"] == "sk-secret"


def test_missing_api_key_raises(tmp_path, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with pytest.raises(ConfigError) as exc:
        load_config(prepare(tmp_path))
    assert exc.value.field == "translation.api_key"


def test_missing_config_file_raises(tmp_path):
    with pytest.raises(ConfigError) as exc:
        load_config(tmp_path)
    assert exc.value.field == "config"


def write_config(tmp_path: Path, **overrides) -> None:
    data = json.loads((tmp_path / "config.example.json").read_text(encoding="utf-8"))
    data.update(overrides)
    (tmp_path / "config.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def test_max_audio_reconnect_attempts_defaults_to_8(tmp_path):
    cfg = load_config(prepare(tmp_path))
    assert cfg["max_audio_reconnect_attempts"] == 8


def test_stream_quality_recheck_defaults_to_60(tmp_path):
    cfg = load_config(prepare(tmp_path))
    assert cfg["stream_quality_recheck_seconds"] == 60


def test_stream_quality_recheck_allows_zero_to_disable(tmp_path):
    prepare(tmp_path)
    write_config(tmp_path, stream_quality_recheck_seconds=0)
    cfg = load_config(tmp_path)
    assert cfg["stream_quality_recheck_seconds"] == 0


def test_rejects_negative_stream_quality_recheck(tmp_path):
    prepare(tmp_path)
    write_config(tmp_path, stream_quality_recheck_seconds=-1)
    with pytest.raises(ConfigError) as exc:
        load_config(tmp_path)
    assert exc.value.field == "stream_quality_recheck_seconds"


def test_rejects_invalid_poll_interval(tmp_path):
    prepare(tmp_path)
    write_config(tmp_path, poll_interval_seconds=4)
    with pytest.raises(ConfigError) as exc:
        load_config(tmp_path)
    assert exc.value.field == "poll_interval_seconds"


def test_rejects_invalid_max_wait_for_live(tmp_path):
    prepare(tmp_path)
    write_config(tmp_path, max_wait_for_live_seconds=0)
    with pytest.raises(ConfigError) as exc:
        load_config(tmp_path)
    assert exc.value.field == "max_wait_for_live_seconds"


def test_rejects_invalid_max_audio_reconnect_attempts(tmp_path):
    prepare(tmp_path)
    write_config(tmp_path, max_audio_reconnect_attempts=0)
    with pytest.raises(ConfigError) as exc:
        load_config(tmp_path)
    assert exc.value.field == "max_audio_reconnect_attempts"


def test_rejects_invalid_repeat_guard_min_length(tmp_path):
    prepare(tmp_path)
    data = json.loads((tmp_path / "config.example.json").read_text(encoding="utf-8"))
    data["danmaku"]["repeat_guard_min_length"] = 0
    (tmp_path / "config.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with pytest.raises(ConfigError) as exc:
        load_config(tmp_path)
    assert exc.value.field == "repeat_guard_min_length"


def test_rejects_invalid_repeat_guard_max_consecutive(tmp_path):
    prepare(tmp_path)
    data = json.loads((tmp_path / "config.example.json").read_text(encoding="utf-8"))
    data["danmaku"]["repeat_guard_max_consecutive"] = 0
    (tmp_path / "config.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with pytest.raises(ConfigError) as exc:
        load_config(tmp_path)
    assert exc.value.field == "repeat_guard_max_consecutive"


def test_room_id_falls_back_to_room_url(tmp_path):
    prepare(tmp_path, "# 空用户设置\n")
    write_config(
        tmp_path,
        room_id=0,
        room_url="https://live.bilibili.com/24481463",
    )
    cfg = load_config(tmp_path)
    assert cfg["room_id"] == 24481463


def test_room_url_mismatch_warns_and_keeps_room_id(tmp_path, caplog):
    prepare(tmp_path, "# 空用户设置\n")
    write_config(
        tmp_path,
        room_id=21399689,
        room_url="https://live.bilibili.com/24481463",
    )
    with caplog.at_level(logging.WARNING):
        cfg = load_config(tmp_path)
    assert cfg["room_id"] == 21399689
    assert "room_url" in caplog.text


def test_user_ini_override_logs_warning(tmp_path, caplog):
    ini = """
[运行]
直播间号 = 12345678
"""
    with caplog.at_level(logging.WARNING):
        cfg = load_config(prepare(tmp_path, ini))
    assert cfg["room_id"] == 12345678
    assert "覆盖" in caplog.text
    assert "以后请直接改" not in caplog.text


def test_user_ini_enables_stay_after_live(tmp_path):
    ini = """
[运行]
结束后继续等待 = 是
"""
    cfg = load_config(prepare(tmp_path, ini))
    assert cfg["keep_waiting"] is True


def test_user_ini_enables_shutdown_after_live(tmp_path):
    ini = """
[运行]
结束后继续等待 = 否
下播后关机 = 是
"""
    cfg = load_config(prepare(tmp_path, ini))
    assert cfg["keep_waiting"] is False
    assert cfg["shutdown_after_live"] is True


def test_user_ini_rejects_waiting_and_shutdown_together(tmp_path):
    ini = """
[运行]
结束后继续等待 = 是
下播后关机 = 是
"""
    with pytest.raises(ConfigError) as exc:
        load_config(prepare(tmp_path, ini))
    assert "下播后关机" in str(exc.value)


def test_user_ini_enables_asr_preload(tmp_path):
    ini = """
[运行]
提前预加载模型 = 是
"""
    cfg = load_config(prepare(tmp_path, ini))
    assert cfg["preload_asr"] is True


def test_user_ini_skip_lines_overrides(tmp_path):
    ini = """
[跳过台词]
启用台词过滤 = 否
自动跳过重复台词 = 否
重复台词阈值 = 5
跳过最短字数 = 4
跳过相似度阈值 = 0.85
记录跳过日志 = 否
按本次直播累计 = 是
"""
    cfg = load_config(prepare(tmp_path, ini))
    assert cfg["skip_lines"] == {
        "enabled": False,
        "auto_detect": False,
        "repeat_threshold": 5,
        "min_length": 4,
        "similarity_threshold": pytest.approx(0.85),
        "log_skipped": True,
        "session_only": True,
    }


def test_user_ini_rejects_invalid_skip_line_threshold(tmp_path):
    ini = """
[跳过台词]
重复台词阈值 = 1
"""
    with pytest.raises(ConfigError) as exc:
        load_config(prepare(tmp_path, ini))
    assert "重复台词阈值" in str(exc.value)


def test_user_ini_overrides_prompt_context_and_energy_percent(tmp_path):
    ini = """
[识别]
能量阈值百分比 = 10
[翻译]
提示词 = 自定义提示词
上下文轮数 = 5
"""
    cfg = load_config(prepare(tmp_path, ini))
    assert cfg["vad"]["energy_threshold"] == pytest.approx(0.10)
    assert cfg["translation"]["system_prompt"] == "自定义提示词"
    assert cfg["translation"]["context_turns"] == 5


def test_user_ini_temperature_only_applies_to_local(tmp_path):
    ini = """
[翻译]
温度 = 0.2
"""
    cfg = load_config(prepare(tmp_path, ini))
    assert cfg["translation"]["local_temperature"] == pytest.approx(0.2)
    assert cfg["translation"]["temperature"] == pytest.approx(0.3)


def test_user_ini_selects_gemini_profile(tmp_path):
    ini = """
[翻译]
翻译模型 = gemini
Gemini模型 = gemini-3.5-flash
Gemini地址 = https://example.com/v1/
"""
    base = prepare(tmp_path, ini)
    write_gemini_key(base, "gemini-test-key")
    cfg = load_config(base)
    t = cfg["translation"]
    assert t["model_profile"] == "gemini"
    assert t["api_base"] == "https://example.com/v1/"
    assert t["model"] == "gemini-3.5-flash"
    assert t["api_key"] == "gemini-test-key"
    assert t["proxy"] == ""
    assert t["thinking_style"] == "openai"
    assert t["timeout_seconds"] >= 30


def test_user_ini_selects_custom_profile(tmp_path):
    ini = """
[翻译]
翻译模型 = custom
自定义模型 = my-model
自定义地址 = https://example.com/v1
自定义代理 = http://127.0.0.1:1080
自定义温度 = 0.2
"""
    base = prepare(tmp_path, ini)
    write_custom_key(base, "custom-test-key")
    cfg = load_config(base)
    t = cfg["translation"]
    assert t["model_profile"] == "custom"
    assert t["api_base"] == "https://example.com/v1"
    assert t["model"] == "my-model"
    assert t["api_key"] == "custom-test-key"
    assert t["proxy"] == "http://127.0.0.1:1080"
    assert t["temperature"] == pytest.approx(0.2)
    assert t["thinking_style"] == "auto"


def test_gemini_profile_requires_key(tmp_path):
    ini = """
[翻译]
翻译模型 = gemini
"""
    with pytest.raises(ConfigError) as exc:
        load_config(prepare(tmp_path, ini))
    assert exc.value.field == "translation.api_key"


def test_user_ini_rejects_removed_hunyuan_profile(tmp_path):
    ini = """
[翻译]
翻译模型 = hunyuan
"""
    with pytest.raises(ConfigError) as exc:
        load_config(prepare(tmp_path, ini))
    assert exc.value.field == "翻译模型"


def test_user_ini_deepseek_profile_keeps_custom_values(tmp_path):
    ini = """
[翻译]
翻译模型 = deepseek
模型 = deepseek-chat
上下文轮数 = 7
本地上下文轮数 = 4
温度 = 0.2
"""
    cfg = load_config(prepare(tmp_path, ini))
    t = cfg["translation"]
    assert t["model_profile"] == "deepseek"
    assert t["model"] == "deepseek-chat"
    assert t["context_turns"] == 7
    assert t["local_context_turns"] == 4
    assert t["local_temperature"] == pytest.approx(0.2)
    assert t["temperature"] == pytest.approx(0.3)
    assert t["api_base"] == "https://api.deepseek.com"


def test_rejects_unknown_translation_profile(tmp_path):
    ini = """
[翻译]
翻译模型 = foo
"""
    with pytest.raises(ConfigError) as exc:
        load_config(prepare(tmp_path, ini))
    assert exc.value.field == "翻译模型"


def test_energy_percent_accepts_percent_sign(tmp_path):
    ini = """
[识别]
能量阈值百分比 = 12%
"""
    cfg = load_config(prepare(tmp_path, ini))
    assert cfg["vad"]["energy_threshold"] == pytest.approx(0.12)


def test_energy_percent_rounds_to_integer(tmp_path):
    ini = """
[识别]
能量阈值百分比 = 40.6
"""
    cfg = load_config(prepare(tmp_path, ini))
    assert cfg["vad"]["energy_threshold"] == pytest.approx(0.41)


def test_energy_percent_rounds_half_up(tmp_path):
    ini = """
[识别]
能量阈值百分比 = 12.5
"""
    cfg = load_config(prepare(tmp_path, ini))
    assert cfg["vad"]["energy_threshold"] == pytest.approx(0.13)


def test_user_ini_sets_vad_mode_and_margin(tmp_path):
    ini = """
[识别]
阈值模式 = 固定
自适应灵敏度 = 8
绝对静音门限 = -50
"""
    cfg = load_config(prepare(tmp_path, ini))
    assert cfg["vad"]["mode"] == "fixed"
    assert cfg["vad"]["noise_margin_db"] == pytest.approx(8.0)
    assert cfg["vad"]["absolute_floor_dbfs"] == pytest.approx(-50.0)


def test_user_ini_sets_sentence_segmentation(tmp_path):
    ini = """
[识别]
最长一句 = 6
句末停顿 = 0.5
"""
    cfg = load_config(prepare(tmp_path, ini))
    assert cfg["vad"]["max_speech_seconds"] == pytest.approx(6.0)
    assert cfg["vad"]["silence_seconds"] == pytest.approx(0.5)


@pytest.mark.parametrize(
    "key,value,field",
    [
        ("最长一句", "1.9", "最长一句"),
        ("最长一句", "31", "最长一句"),
        ("句末停顿", "0.05", "句末停顿"),
        ("句末停顿", "3.1", "句末停顿"),
    ],
)
def test_rejects_invalid_sentence_segmentation(tmp_path, key, value, field):
    ini = f"""
[识别]
{key} = {value}
"""
    with pytest.raises(ConfigError) as exc:
        load_config(prepare(tmp_path, ini))
    assert exc.value.field == field


def test_rejects_invalid_vad_mode(tmp_path):
    ini = """
[识别]
阈值模式 = 随便
"""
    with pytest.raises(ConfigError) as exc:
        load_config(prepare(tmp_path, ini))
    assert exc.value.field == "阈值模式"


def test_user_ini_sets_audio_gain(tmp_path):
    ini = """
[音频]
音量增益 = 10
"""
    cfg = load_config(prepare(tmp_path, ini))
    assert cfg["audio"]["gain_db"] == pytest.approx(10.0)


def test_rejects_audio_gain_out_of_range(tmp_path):
    ini = """
[音频]
音量增益 = 31
"""
    with pytest.raises(ConfigError) as exc:
        load_config(prepare(tmp_path, ini))
    assert exc.value.field == "音量增益"


def test_prompt_file_is_loaded(tmp_path):
    prepare(tmp_path)
    (tmp_path / "提示词.txt").write_text(
        "文件里的提示词\n第二行", encoding="utf-8"
    )
    (tmp_path / "用户设置.ini").write_text(
        "[翻译]\n提示词 = @提示词.txt\n", encoding="utf-8"
    )
    cfg = load_config(tmp_path)
    assert cfg["translation"]["system_prompt"] == "文件里的提示词\n第二行"


def test_prompt_placeholders_are_replaced(tmp_path):
    prepare(tmp_path)
    (tmp_path / "提示词.txt").write_text(
        "Translate {source_lang} into {target_lang}.", encoding="utf-8"
    )
    (tmp_path / "用户设置.ini").write_text(
        "[翻译]\n提示词 = @提示词.txt\n", encoding="utf-8"
    )
    cfg = load_config(tmp_path)
    prompt = cfg["translation"]["system_prompt"]
    assert "日语" in prompt
    assert "简体中文" in prompt
    assert "{source_lang}" not in prompt
    assert "{target_lang}" not in prompt


def test_prompt_file_is_auto_created_from_example(tmp_path):
    cfg = load_config(prepare(tmp_path))
    assert (tmp_path / "提示词.txt").exists()
    example = (tmp_path / "提示词.example.txt").read_text(encoding="utf-8")
    assert cfg["translation"]["system_prompt"].strip() == example.strip()


def test_missing_custom_prompt_file_raises(tmp_path):
    ini = """
[翻译]
提示词 = @不存在的提示词.txt
"""
    with pytest.raises(ConfigError) as exc:
        load_config(prepare(tmp_path, ini))
    assert exc.value.field == "提示词"


def test_glossary_is_appended_to_prompt(tmp_path):
    ini = """
[翻译]
提示词 = 基础提示词
"""
    prepare(tmp_path, ini)
    (tmp_path / "21399689术语表.txt").write_text(
        "# 注释\nミラ Milu\nnicemenber 感谢舰长\n"
        "シャドウブリンガー => 暗影之逆焰\n",
        encoding="utf-8",
    )
    cfg = load_config(tmp_path)
    prompt = cfg["translation"]["system_prompt"]
    assert prompt.startswith("基础提示词")
    assert "ミラ => Milu" in prompt
    assert "nicemenber => 感谢舰长" in prompt
    assert "シャドウブリンガー => 暗影之逆焰" in prompt
    assert "# 注释" not in prompt


def test_legacy_energy_threshold_is_ignored_with_warning(tmp_path, caplog):
    ini = """
[识别]
能量阈值 = 50
"""
    with caplog.at_level(logging.WARNING):
        cfg = load_config(prepare(tmp_path, ini))
    assert cfg["vad"]["energy_threshold"] == pytest.approx(0.10)
    assert "已改名" in caplog.text


def test_rejects_context_turns_out_of_range(tmp_path):
    ini = """
[翻译]
上下文轮数 = 21
"""
    with pytest.raises(ConfigError) as exc:
        load_config(prepare(tmp_path, ini))
    assert exc.value.field == "上下文轮数"


def test_rejects_energy_percent_out_of_range(tmp_path):
    ini = """
[识别]
能量阈值百分比 = 0
"""
    with pytest.raises(ConfigError) as exc:
        load_config(prepare(tmp_path, ini))
    assert exc.value.field == "能量阈值百分比"


def test_empty_prompt_disables_system_message(tmp_path):
    ini = """
[翻译]
提示词 =
"""
    cfg = load_config(prepare(tmp_path, ini))
    assert cfg["translation"]["system_prompt"] == ""


def test_rejects_non_utf8_prompt_file(tmp_path):
    prepare(tmp_path)
    (tmp_path / "提示词.txt").write_bytes("中文".encode("gbk"))
    with pytest.raises(ConfigError) as exc:
        load_config(tmp_path)
    assert exc.value.field == "提示词"


def write_schemes(tmp_path, schemes, active):
    save_scheme_store(
        tmp_path,
        {"version": 1, "active": active, "schemes": schemes},
    )


def scheme(**overrides):
    raw = {
        "id": "silicon",
        "name": "硅基流动",
        "type": "openai",
        "api_base": "https://api.siliconflow.cn/v1",
        "model": "deepseek-ai/DeepSeek-V4.1-Flash",
        "proxy": "",
        "temperature": 0.2,
        "context_turns": 7,
        "thinking_style": "off",
        "timeout_seconds": 45,
    }
    raw.update(overrides)
    return normalize_scheme(raw)


def test_scheme_store_overrides_legacy_profile(tmp_path):
    ini = """
[翻译]
翻译模型 = deepseek
模型 = legacy-model
温度 = 0.9
"""
    base = prepare(tmp_path, ini)
    write_schemes(base, [scheme()], "silicon")
    write_scheme_key(base, "silicon", "sk-scheme")
    cfg = load_config(base)
    t = cfg["translation"]
    assert t["scheme_id"] == "silicon"
    assert t["scheme_name"] == "硅基流动"
    assert t["scheme_type"] == "openai"
    assert t["model_profile"] == "openai"
    assert t["api_base"] == "https://api.siliconflow.cn/v1"
    assert t["model"] == "deepseek-ai/DeepSeek-V4.1-Flash"
    assert t["api_key"] == "sk-scheme"
    assert t["proxy"] == ""
    assert t["temperature"] == pytest.approx(0.2)
    assert t["context_turns"] == 7
    assert t["timeout_seconds"] == pytest.approx(45)


def test_scheme_passes_model_behavior_fields(tmp_path):
    base = prepare(tmp_path, "# 空用户设置\n")
    write_schemes(
        base,
        [
            scheme(
                thinking_style="auto",
                streaming=False,
                json_response=True,
                no_system_role=True,
            )
        ],
        "silicon",
    )
    write_scheme_key(base, "silicon", "sk-scheme")
    cfg = load_config(base)
    t = cfg["translation"]
    assert t["thinking_style"] == "auto"
    assert t["streaming"] is False
    assert t["json_response"] is True
    assert t["no_system_role"] is True


def test_scheme_proxy_is_used_when_filled(tmp_path):
    base = prepare(tmp_path, "# 空用户设置\n")
    write_schemes(
        base, [scheme(proxy="http://127.0.0.1:1080")], "silicon"
    )
    write_scheme_key(base, "silicon", "sk-scheme")
    cfg = load_config(base)
    assert cfg["translation"]["proxy"] == "http://127.0.0.1:1080"


def test_scheme_empty_proxy_means_direct(tmp_path):
    base = prepare(tmp_path, "# 空用户设置\n")
    write_schemes(base, [scheme(proxy="")], "silicon")
    write_scheme_key(base, "silicon", "sk-scheme")
    cfg = load_config(base)
    assert cfg["translation"]["proxy"] == ""


def test_local_scheme_is_ollama_type_without_key(tmp_path):
    base = prepare(tmp_path, "# 空用户设置\n")
    write_schemes(
        base,
        [
            scheme(
                id="local",
                name="本地 Qwen3 8B",
                type="ollama",
                api_base="http://127.0.0.1:11434/v1",
                model="qwen3:8b",
                temperature=0.1,
                context_turns=2,
            )
        ],
        "local",
    )
    cfg = load_config(base)
    t = cfg["translation"]
    assert t["scheme_type"] == "ollama"
    assert t["model_profile"] == "ollama"
    assert t["api_key"] == "ollama"
    assert t["api_base"] == "http://127.0.0.1:11434/v1"
    assert t["model"] == "qwen3:8b"
    assert t["temperature"] == pytest.approx(0.1)
    assert t["context_turns"] == 2
    assert t["proxy"] == ""


def test_ini_scheme_name_selects_saved_scheme(tmp_path):
    ini = """
[翻译]
翻译方案 = 第二个
"""
    base = prepare(tmp_path, ini)
    write_schemes(
        base,
        [
            scheme(id="one", name="第一个"),
            scheme(id="two", name="第二个", model="second-model"),
        ],
        "one",
    )
    write_scheme_key(base, "one", "sk-one")
    write_scheme_key(base, "two", "sk-two")
    cfg = load_config(base)
    assert cfg["translation"]["scheme_id"] == "two"
    assert cfg["translation"]["scheme_name"] == "第二个"
    assert cfg["translation"]["model"] == "second-model"
    assert cfg["translation"]["api_key"] == "sk-two"


def test_ini_unknown_scheme_name_raises(tmp_path):
    ini = """
[翻译]
翻译方案 = 不存在
"""
    base = prepare(tmp_path, ini)
    write_schemes(base, [scheme()], "silicon")
    write_scheme_key(base, "silicon", "sk-scheme")
    with pytest.raises(ConfigError) as exc:
        load_config(base)
    assert exc.value.field == "翻译方案"


def test_scheme_without_key_requires_key(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    base = prepare(tmp_path, "# 空用户设置\n")
    write_schemes(base, [scheme()], "silicon")
    with pytest.raises(ConfigError) as exc:
        load_config(base)
    assert exc.value.field == "translation.api_key"
    assert "硅基流动" in exc.value.message


def test_scheme_openai_key_can_come_from_environment(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env")
    base = prepare(tmp_path, "# 空用户设置\n")
    write_schemes(base, [scheme()], "silicon")
    cfg = load_config(base)
    assert cfg["translation"]["api_key"] == "sk-env"


def test_scheme_ignores_invalid_legacy_profile_fields(tmp_path):
    ini = """
[翻译]
温度 = 9
本地上下文轮数 = 99
自定义温度 = 9
"""
    base = prepare(tmp_path, ini)
    write_schemes(base, [scheme()], "silicon")
    write_scheme_key(base, "silicon", "sk-scheme")
    cfg = load_config(base)
    assert cfg["translation"]["temperature"] == pytest.approx(0.2)
    assert cfg["translation"]["context_turns"] == 7


def test_voice_filter_defaults(tmp_path):
    cfg = load_config(prepare(tmp_path))
    assert cfg["voice_filter"] == {
        "enable_vocal_separation": False,
        "feed_denoised_to_asr": False,
        "enable_voiceprint": False,
        "similarity_threshold": 0.48,
        "short_threshold_relax": 0.06,
    }


def test_user_ini_voice_filter_overrides(tmp_path):
    ini = """
[音色过滤]
启用人声分离 = 是
降噪音频送入识别 = 是
启用声纹过滤 = 是
声纹相似度阈值 = 0.56
声纹短句放宽 = 0.12
"""
    cfg = load_config(prepare(tmp_path, ini))
    assert cfg["voice_filter"] == {
        "enable_vocal_separation": True,
        "feed_denoised_to_asr": True,
        "enable_voiceprint": True,
        "similarity_threshold": pytest.approx(0.56),
        "short_threshold_relax": pytest.approx(0.12),
    }


@pytest.mark.parametrize("relax", ["-0.01", "0.31", "abc"])
def test_voice_filter_rejects_invalid_short_relax(tmp_path, relax):
    ini = f"""
[音色过滤]
声纹短句放宽 = {relax}
"""
    with pytest.raises(ConfigError, match="声纹短句放宽|需要填数字"):
        load_config(prepare(tmp_path, ini))


@pytest.mark.parametrize("threshold", ["0.19", "0.91", "abc"])
def test_voice_filter_rejects_invalid_threshold(tmp_path, threshold):
    ini = f"""
[音色过滤]
声纹相似度阈值 = {threshold}
"""
    with pytest.raises(ConfigError, match="声纹相似度阈值|需要填数字"):
        load_config(prepare(tmp_path, ini))


def test_multiple_enabled_glossaries_appended_and_disabled_skipped(tmp_path):
    from src import glossaries as gl

    ini = """
[翻译]
提示词 = 基础提示词
"""
    path = prepare(tmp_path, ini)
    gl.save_glossaries(
        tmp_path,
        21399689,
        [
            {"name": "常用术语", "enabled": True, "content": "ミラ => Milu"},
            {"name": "原神", "enabled": True, "content": "旅人 => 旅行者"},
            {"name": "星穹铁道", "enabled": False, "content": "開拓者 => 开拓者"},
        ],
    )
    cfg = load_config(path)
    prompt = cfg["translation"]["system_prompt"]
    assert "ミラ => Milu" in prompt
    assert "旅人 => 旅行者" in prompt
    assert "開拓者" not in prompt
