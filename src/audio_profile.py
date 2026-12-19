# -*- coding: utf-8 -*-
"""按直播间保存音频/VAD 参数，换房间时自动套用。"""

from __future__ import annotations

import json
from pathlib import Path

PROFILE_FILE_NAME = "音频配置.json"


def profile_path(base_dir: Path) -> Path:
    return Path(base_dir) / "data" / PROFILE_FILE_NAME


def load_all(base_dir: Path) -> dict:
    path = profile_path(base_dir)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load_profile(base_dir: Path, room_id: int) -> dict:
    data = load_all(base_dir)
    profile = data.get(str(int(room_id)))
    return profile if isinstance(profile, dict) else {}


def save_profile(base_dir: Path, room_id: int, profile: dict) -> None:
    path = profile_path(base_dir)
    data = load_all(base_dir)
    data[str(int(room_id))] = dict(profile)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def delete_profile(base_dir: Path, room_id: int) -> bool:
    """删除某个直播间的音频配置；返回是否真的删除了条目。"""
    path = profile_path(base_dir)
    data = load_all(base_dir)
    key = str(int(room_id))
    if key not in data:
        return False
    del data[key]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return True
