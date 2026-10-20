# -*- coding: utf-8 -*-
import json

import pytest

from src.credential_store import (
    LoginError,
    check_identity,
    load_credential_data,
    save_credential_data,
)


def test_save_load_roundtrip(tmp_path):
    path = tmp_path / "data" / "credential.json"
    data = {
        "sessdata": "abc",
        "bili_jct": "def",
        "buvid3": "ghi",
        "dedeuserid": "123",
        "uid": 123,
        "uname": "small",
    }
    save_credential_data(path, data)
    assert load_credential_data(path) == data


def test_missing_file_returns_none(tmp_path):
    assert load_credential_data(tmp_path / "nope.json") is None


def test_invalid_json_returns_none(tmp_path):
    path = tmp_path / "credential.json"
    path.write_text("not json", encoding="utf-8")
    assert load_credential_data(path) is None


def test_expected_uid_mismatch_raises():
    data = {"uid": 123, "uname": "small", "sessdata": "SECRET"}
    with pytest.raises(LoginError) as exc:
        check_identity(data, 999, "")
    assert "123" in str(exc.value)
    assert "999" in str(exc.value)
    assert "SECRET" not in str(exc.value)


def test_expected_uname_mismatch_raises():
    data = {"uid": 123, "uname": "small"}
    with pytest.raises(LoginError) as exc:
        check_identity(data, 0, "big")
    assert "small" in str(exc.value)
    assert "big" in str(exc.value)


def test_expected_uid_zero_skips_check():
    data = {"uid": 123, "uname": "small"}
    check_identity(data, 0, "")


def test_expected_uname_empty_skips_check():
    data = {"uid": 123, "uname": "small"}
    check_identity(data, 123, "")
