# -*- coding: utf-8 -*-
"""API Key 密文存储（Windows DPAPI，按当前用户解密）。"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path

from src.dpapi import DpapiError, protect, unprotect

log = logging.getLogger(__name__)

_SCHEME_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def scheme_key_path(base_dir: Path, scheme_id: str) -> Path:
    text = str(scheme_id or "")
    if not _SCHEME_ID_RE.fullmatch(text):
        raise ValueError(f"非法方案 ID：{scheme_id!r}")
    return Path(base_dir) / "data" / "keys" / f"{text}.bin"


def gemini_key_path(base_dir: Path) -> Path:
    return Path(base_dir) / "data" / "gemini_key.bin"


def custom_key_path(base_dir: Path) -> Path:
    return Path(base_dir) / "data" / "custom_key.bin"


def _read_secret(path: Path, label: str) -> str:
    if not path.exists():
        return ""
    try:
        return unprotect(path.read_bytes()).decode("utf-8")
    except (OSError, DpapiError, UnicodeDecodeError) as exc:
        log.warning("%s Key 解密失败：%s", label, exc)
        return ""


def read_gemini_key(base_dir: Path) -> str:
    return _read_secret(gemini_key_path(base_dir), "Gemini")


def read_custom_key(base_dir: Path) -> str:
    return _read_secret(custom_key_path(base_dir), "自定义模型")


def _write_secret(path: Path, key: str, label: str) -> None:
    text = str(key or "").strip()
    if not text:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            log.warning("删除 %s Key 失败：%s", label, exc)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(protect(text.encode("utf-8")))
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def write_gemini_key(base_dir: Path, key: str) -> None:
    _write_secret(gemini_key_path(base_dir), key, "Gemini")


def write_custom_key(base_dir: Path, key: str) -> None:
    _write_secret(custom_key_path(base_dir), key, "自定义模型")


def read_scheme_key(base_dir: Path, scheme_id: str) -> str:
    return _read_secret(scheme_key_path(base_dir, scheme_id), f"方案 {scheme_id}")


def write_scheme_key(base_dir: Path, scheme_id: str, key: str) -> None:
    _write_secret(scheme_key_path(base_dir, scheme_id), key, f"方案 {scheme_id}")
