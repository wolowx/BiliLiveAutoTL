# -*- coding: utf-8 -*-
import json

from src.room_history import (
    MAX_HISTORY,
    add_room,
    history_path,
    load_history,
    normalize_rooms,
    remove_room,
    rooms_from_glossaries,
    save_history,
)


def test_load_history_missing_file_returns_empty(tmp_path):
    assert load_history(tmp_path / "missing.json") == []


def test_save_and_load_history_roundtrip(tmp_path):
    path = tmp_path / "data" / "直播间历史.json"
    assert save_history(path, [22748536, "24481463"]) == [22748536, 24481463]
    assert load_history(path) == [22748536, 24481463]


def test_normalize_rooms_drops_invalid_and_duplicates():
    assert normalize_rooms([1, "2", "2", 0, -3, "abc", None]) == [1, 2]


def test_add_room_moves_existing_room_to_front(tmp_path):
    path = tmp_path / "data" / "直播间历史.json"
    save_history(path, [1, 2, 3])
    assert add_room(path, 2) == [2, 1, 3]


def test_add_room_keeps_known_rooms(tmp_path):
    path = tmp_path / "data" / "直播间历史.json"
    save_history(path, [1])
    assert add_room(path, 3, known=[1, 2]) == [3, 1, 2]


def test_add_room_caps_history(tmp_path):
    path = tmp_path / "data" / "直播间历史.json"
    save_history(path, range(1, MAX_HISTORY + 1))
    rooms = add_room(path, 999)
    assert len(rooms) == MAX_HISTORY
    assert rooms[0] == 999


def test_remove_room_drops_only_target(tmp_path):
    path = tmp_path / "data" / "直播间历史.json"
    save_history(path, [1, 2, 3, 2])
    assert remove_room(path, 2) == [1, 3]
    assert load_history(path) == [1, 3]


def test_remove_room_missing_file_returns_empty(tmp_path):
    path = tmp_path / "data" / "直播间历史.json"
    assert remove_room(path, 123) == []
    assert load_history(path) == []


def test_load_history_tolerates_bad_json(tmp_path):
    path = tmp_path / "直播间历史.json"
    path.write_text("{bad", encoding="utf-8")
    assert load_history(path) == []


def test_load_history_accepts_dict_shape(tmp_path):
    path = tmp_path / "直播间历史.json"
    path.write_text(
        json.dumps({"rooms": [123, "456"]}), encoding="utf-8"
    )
    assert load_history(path) == [123, 456]


def test_rooms_from_glossaries(tmp_path):
    (tmp_path / "24481463术语表.txt").write_text("a", encoding="utf-8")
    (tmp_path / "21399689术语表.txt").write_text("b", encoding="utf-8")
    (tmp_path / "提示词.txt").write_text("c", encoding="utf-8")
    assert rooms_from_glossaries(tmp_path) == [24481463, 21399689]


def test_history_path_is_under_data(tmp_path):
    assert history_path(tmp_path) == tmp_path / "data" / "直播间历史.json"


def test_rooms_from_multi_glossary_store(tmp_path):
    from src import glossaries as gl

    gl.store_path(tmp_path, 123).parent.mkdir(parents=True, exist_ok=True)
    gl.store_path(tmp_path, 123).write_text(
        '{"version": 1, "glossaries": []}', encoding="utf-8"
    )
    assert rooms_from_glossaries(tmp_path) == [123]
