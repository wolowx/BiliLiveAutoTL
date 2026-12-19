# -*- coding: utf-8 -*-
from src.audio_profile import (
    delete_profile,
    load_all,
    load_profile,
    profile_path,
    save_profile,
)


def test_load_profile_missing_returns_empty(tmp_path):
    assert load_profile(tmp_path, 1) == {}


def test_save_and_load_profile_roundtrip(tmp_path):
    save_profile(
        tmp_path,
        21399689,
        {"gain_db": 10, "vad_mode": "adaptive", "noise_margin_db": 5},
    )
    assert load_profile(tmp_path, 21399689)["gain_db"] == 10
    assert load_profile(tmp_path, 21399689)["vad_mode"] == "adaptive"


def test_save_profile_keeps_other_rooms(tmp_path):
    save_profile(tmp_path, 1, {"gain_db": 1})
    save_profile(tmp_path, 2, {"gain_db": 2})
    assert load_profile(tmp_path, 1)["gain_db"] == 1
    assert load_profile(tmp_path, 2)["gain_db"] == 2


def test_delete_profile_keeps_other_rooms(tmp_path):
    save_profile(tmp_path, 1, {"gain_db": 1})
    save_profile(tmp_path, 2, {"gain_db": 2})
    assert delete_profile(tmp_path, 1) is True
    assert load_profile(tmp_path, 1) == {}
    assert load_profile(tmp_path, 2)["gain_db"] == 2


def test_delete_profile_missing_returns_false(tmp_path):
    assert delete_profile(tmp_path, 1) is False
    save_profile(tmp_path, 2, {"gain_db": 2})
    assert delete_profile(tmp_path, 1) is False
    assert load_profile(tmp_path, 2)["gain_db"] == 2


def test_bad_json_returns_empty(tmp_path):
    path = profile_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("{bad", encoding="utf-8")
    assert load_all(tmp_path) == {}
    assert load_profile(tmp_path, 1) == {}
