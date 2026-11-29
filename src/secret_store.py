# -*- coding: utf-8 -*-
"""API Key 密文存储（Windows DPAPI，按当前用户解密）。"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from src.dpapi import DpapiError, protect, unprotect

log = logging.getLogger(__name__)


def gemini_key_path(base_dir: Path) -> Path:
    return Path(base_dir) / "data" / "gemini_key.bin"


def read_gemini_key(base_dir: Path) -> str:
    path = gemini_key_path(base_dir)
    if not path.exists():
        return ""
    try:
        return unprotect(path.read_bytes()).decode("utf-8")
    except (OSError, DpapiError, UnicodeDecodeError) as exc:
        log.warning("Gemini Key 解密失败：%s", exc)
        return ""


def write_gemini_key(base_dir: Path, key: str) -> None:
    path = gemini_key_path(base_dir)
    text = str(key or "").strip()
    if not text:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            log.warning("删除 Gemini Key 失败：%s", exc)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(protect(text.encode("utf-8")))
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
