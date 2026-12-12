# -*- coding: utf-8 -*-
"""应用版本与发布页面信息。"""

from __future__ import annotations

import json
from pathlib import Path

from src.version import describe_version

APP_NAME = "BiliLiveAutoTL"
RELEASES_URL = "https://github.com/wolowx/BiliLiveAutoTL/releases"


def read_version(base_dir: Path) -> str:
    """安装标记优先，其次 VERSION，最后回退到 git commit。"""
    base = Path(base_dir)
    try:
        data = json.loads(
            (base / "install.json").read_text(encoding="utf-8-sig")
        )
    except (OSError, ValueError):
        data = None
    if isinstance(data, dict):
        version = str(data.get("version") or "").strip()
        if version:
            return version
    try:
        version = (base / "VERSION").read_text(encoding="utf-8-sig").strip()
    except OSError:
        version = ""
    if version:
        return version
    return describe_version(base)


def version_label(base_dir: Path) -> str:
    return f"版本 {read_version(base_dir)}"
