# -*- coding: utf-8 -*-
import json

from src.running_state import (
    read_running_state,
    state_path,
    update_running_state,
    write_running_state,
)


def test_write_and_read_running_state(tmp_path):
    write_running_state(
        tmp_path,
        {
            "room_id": 21399689,
            "gain_db": 2,
            "preload_asr": False,
            "danmaku": {"prefix": "【"},
        },
        pid=1234,
    )
    data = read_running_state(tmp_path)
    assert data["version"] == 2
    assert data["pid"] == 1234
    assert data["started_at"] > 0
    assert data["values"]["room_id"] == 21399689
    assert data["values"]["gain_db"] == 2
    assert data["values"]["danmaku"]["prefix"] == "【"

    raw = json.loads(state_path(tmp_path).read_text(encoding="utf-8"))
    assert "api_key" not in json.dumps(raw)


def test_update_merges_nested_values(tmp_path):
    write_running_state(
        tmp_path,
        {
            "room_id": 1,
            "danmaku": {"prefix": "【", "max_length": 40},
            "translation": {"temperature": 0.3},
        },
        pid=1,
    )
    update_running_state(
        tmp_path,
        {
            "danmaku": {"prefix": "『"},
            "translation": {"temperature": 0.8},
            "gain_db": 2,
        },
    )
    values = read_running_state(tmp_path)["values"]
    assert values["danmaku"] == {"prefix": "『", "max_length": 40}
    assert values["translation"]["temperature"] == 0.8
    assert values["gain_db"] == 2
    assert values["room_id"] == 1


def test_update_creates_file(tmp_path):
    update_running_state(tmp_path, {"dry_run": False})
    values = read_running_state(tmp_path)["values"]
    assert values == {"dry_run": False}


def test_missing_or_broken_state_is_ignored(tmp_path):
    assert read_running_state(tmp_path) is None
    path = state_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("{bad json", encoding="utf-8")
    assert read_running_state(tmp_path) is None
