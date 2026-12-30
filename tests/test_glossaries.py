# -*- coding: utf-8 -*-
import json
from pathlib import Path

import pytest

from src import glossaries as gl


def test_load_legacy_glossary_as_default_entry(tmp_path):
    (tmp_path / "21399689术语表.txt").write_text(
        "ミラ => Milu\n", encoding="utf-8"
    )
    entries = gl.load_glossaries(tmp_path, 21399689)
    assert entries == [
        {
            "name": gl.DEFAULT_GLOSSARY_NAME,
            "enabled": True,
            "content": "ミラ => Milu\n",
        }
    ]


def test_load_missing_room_returns_empty_default_entry(tmp_path):
    entries = gl.load_glossaries(tmp_path, 24481463)
    assert entries == [
        {
            "name": gl.DEFAULT_GLOSSARY_NAME,
            "enabled": True,
            "content": "",
        }
    ]


def test_save_multiple_entries_roundtrip_and_legacy_sync(tmp_path):
    entries = [
        {"name": "常用术语", "enabled": True, "content": "a => 甲\n"},
        {"name": "原神", "enabled": False, "content": "b => 乙\n"},
        {"name": "星穹铁道", "enabled": True, "content": "c => 丙\n"},
    ]
    saved = gl.save_glossaries(tmp_path, 21399689, entries)
    assert [e["name"] for e in saved] == ["常用术语", "原神", "星穹铁道"]
    assert (tmp_path / "21399689术语表.txt").read_text(
        encoding="utf-8"
    ) == "a => 甲\n"
    raw = json.loads(
        gl.store_path(tmp_path, 21399689).read_text(encoding="utf-8")
    )
    assert raw["version"] == 1
    assert raw["room_id"] == 21399689
    assert len(raw["glossaries"]) == 3
    loaded = gl.load_glossaries(tmp_path, 21399689)
    assert loaded == saved
    assert gl.combine_enabled(loaded) == "a => 甲\nc => 丙"
    assert gl.enabled_names(loaded) == ["常用术语", "星穹铁道"]


def test_delete_glossaries_removes_store_and_legacy(tmp_path):
    gl.save_glossaries(
        tmp_path,
        1,
        [{"name": "常用术语", "enabled": True, "content": "a b"}],
    )
    assert gl.has_glossary_data(tmp_path, 1)
    gl.delete_glossaries(tmp_path, 1)
    assert not gl.has_glossary_data(tmp_path, 1)
    assert not (tmp_path / "1术语表.txt").exists()


def test_removing_default_entry_removes_legacy_file(tmp_path):
    (tmp_path / "1术语表.txt").write_text("old", encoding="utf-8")
    gl.save_glossaries(
        tmp_path,
        1,
        [{"name": "原神", "enabled": True, "content": "a => 甲"}],
    )
    assert not (tmp_path / "1术语表.txt").exists()
    assert gl.load_glossaries(tmp_path, 1)[0]["name"] == "原神"


def test_explicitly_deleted_all_entries_survives_reload(tmp_path):
    gl.save_glossaries(
        tmp_path,
        1,
        [{"name": "常用术语", "enabled": True, "content": "a b"}],
    )
    gl.save_glossaries(tmp_path, 1, [])
    loaded = gl.load_glossaries(tmp_path, 1)
    assert loaded == [
        {
            "name": gl.DEFAULT_GLOSSARY_NAME,
            "enabled": True,
            "content": "",
        }
    ]
    assert not gl.has_glossary_data(tmp_path, 1)


def test_corrupt_store_falls_back_to_legacy(tmp_path):
    gl.store_path(tmp_path, 1).parent.mkdir(parents=True, exist_ok=True)
    gl.store_path(tmp_path, 1).write_text("{broken", encoding="utf-8")
    (tmp_path / "1术语表.txt").write_text("legacy", encoding="utf-8")
    entries = gl.load_glossaries(tmp_path, 1)
    assert entries[0]["content"] == "legacy"


def test_validate_glossary_name_rules():
    entries = [{"name": "常用术语", "enabled": True, "content": ""}]
    assert gl.validate_glossary_name(" 原神 ", entries) == "原神"
    with pytest.raises(ValueError):
        gl.validate_glossary_name("   ", entries)
    with pytest.raises(ValueError):
        gl.validate_glossary_name("常用术语", entries)
    with pytest.raises(ValueError):
        gl.validate_glossary_name("a\nb", entries)
    with pytest.raises(ValueError):
        gl.validate_glossary_name("x" * (gl.MAX_NAME_LENGTH + 1), entries)


def test_room_ids_include_store_and_legacy(tmp_path):
    (tmp_path / "222术语表.txt").write_text("x", encoding="utf-8")
    gl.store_path(tmp_path, 111).parent.mkdir(parents=True, exist_ok=True)
    gl.store_path(tmp_path, 111).write_text(
        json.dumps({"version": 1, "glossaries": []}), encoding="utf-8"
    )
    assert gl.room_ids(tmp_path) == [222, 111]
