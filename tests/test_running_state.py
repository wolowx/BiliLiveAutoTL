# -*- coding: utf-8 -*-
import json

from src.running_state import read_running_state, state_path, write_running_state


def test_write_and_read_running_state(tmp_path):
    write_running_state(tmp_path, room_id=21399689, gain_db=2, pid=1234)
    data = read_running_state(tmp_path)
    assert data["room_id"] == 21399689
    assert data["gain_db"] == 2
    assert data["pid"] == 1234
    assert data["started_at"] > 0

    raw = json.loads(state_path(tmp_path).read_text(encoding="utf-8"))
    assert "api_key" not in json.dumps(raw)


def test_missing_or_broken_state_is_ignored(tmp_path):
    assert read_running_state(tmp_path) is None
    path = state_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("{bad json", encoding="utf-8")
    assert read_running_state(tmp_path) is None
