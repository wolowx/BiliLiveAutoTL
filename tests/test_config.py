# -*- coding: utf-8 -*-
import json
import logging
import shutil
from pathlib import Path

import pytest

from src.config import ConfigError, load_config, redact_config

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def api_key_env(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")


def prepare(tmp_path: Path, ini_text: str | None = None) -> Path:
    shutil.copy(ROOT / "config.example.json", tmp_path / "config.example.json")
    shutil.copy(ROOT / "用户设置.example.ini", tmp_path / "用户设置.example.ini")
    if ini_text is not None:
        (tmp_path / "用户设置.ini").write_text(ini_text, encoding="utf-8")
    return tmp_path


def test_loads_defaults(tmp_path):
    cfg = load_config(prepare(tmp_path))
    assert cfg["room_id"] == 21399689
    assert cfg["danmaku"]["send_interval_min_seconds"] == 2.0
    assert cfg["danmaku"]["send_interval_max_seconds"] == 3.0
    assert cfg["danmaku"]["prefix"] == "【"
    assert cfg["danmaku"]["suffix"] == "】"
    assert cfg["dry_run"] is True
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
    assert cfg["danmaku"]["send_interval_min_seconds"] == 2.0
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
直播间号 = 24481463
"""
    with caplog.at_level(logging.WARNING):
        cfg = load_config(prepare(tmp_path, ini))
    assert cfg["room_id"] == 24481463
    assert "覆盖" in caplog.text
