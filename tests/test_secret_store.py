# -*- coding: utf-8 -*-
import os
from pathlib import Path

import pytest

from src.secret_store import (
    custom_key_path,
    gemini_key_path,
    read_custom_key,
    read_gemini_key,
    write_custom_key,
    write_gemini_key,
)


pytestmark = pytest.mark.skipif(os.name != "nt", reason="DPAPI 仅 Windows")


def test_gemini_key_roundtrip_is_not_plaintext(tmp_path):
    write_gemini_key(tmp_path, "AQ.test-secret")
    assert read_gemini_key(tmp_path) == "AQ.test-secret"
    raw = gemini_key_path(tmp_path).read_bytes()
    assert b"AQ.test-secret" not in raw


def test_gemini_key_empty_deletes_file(tmp_path):
    write_gemini_key(tmp_path, "AQ.test-secret")
    write_gemini_key(tmp_path, "")
    assert gemini_key_path(tmp_path).exists() is False
    assert read_gemini_key(tmp_path) == ""


def test_missing_gemini_key_returns_empty(tmp_path):
    assert read_gemini_key(tmp_path) == ""


def test_custom_key_roundtrip_is_not_plaintext(tmp_path):
    write_custom_key(tmp_path, "sk-custom-secret")
    assert read_custom_key(tmp_path) == "sk-custom-secret"
    assert b"sk-custom-secret" not in custom_key_path(tmp_path).read_bytes()
