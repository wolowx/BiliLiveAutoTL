# -*- coding: utf-8 -*-
import json

from src.app_info import read_version, version_label


def test_read_version_prefers_install_marker(tmp_path):
    (tmp_path / "VERSION").write_text("1.2.3\n", encoding="utf-8")
    (tmp_path / "install.json").write_text(
        json.dumps({"version": "1.3.0"}), encoding="utf-8"
    )
    assert read_version(tmp_path) == "1.3.0"
    assert version_label(tmp_path) == "版本 1.3.0"


def test_read_version_falls_back_to_version_file(tmp_path):
    (tmp_path / "VERSION").write_text("1.2.3\n", encoding="utf-8")
    assert read_version(tmp_path) == "1.2.3"


def test_read_version_ignores_bad_install_marker(tmp_path):
    (tmp_path / "install.json").write_text("not json", encoding="utf-8")
    (tmp_path / "VERSION").write_text("1.2.3\n", encoding="utf-8")
    assert read_version(tmp_path) == "1.2.3"


def test_read_version_falls_back_to_commit(tmp_path):
    assert read_version(tmp_path).startswith("commit")
