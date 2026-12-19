# -*- coding: utf-8 -*-
"""设置窗口的直播间历史记录。

历史只是方便下次选择，读写失败不应影响正常设置，因此 load 对坏文件
一律返回空列表；写入失败由调用方决定是否提示。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

HISTORY_FILE_NAME = "直播间历史.json"
MAX_HISTORY = 20

_GLOSSARY_RE = re.compile(r"^(\d+)术语表\.txt$")


def history_path(base_dir: Path) -> Path:
    return Path(base_dir) / "data" / HISTORY_FILE_NAME


def normalize_rooms(values) -> list[int]:
    """转成正整数并去重，保留第一次出现的顺序。"""
    rooms: list[int] = []
    for value in values:
        try:
            room = int(str(value).strip())
        except (TypeError, ValueError):
            continue
        if room <= 0 or room in rooms:
            continue
        rooms.append(room)
    return rooms


def load_history(path: Path) -> list[int]:
    """读取历史；文件不存在或内容损坏时返回空列表。"""
    path = Path(path)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    if isinstance(data, dict):
        data = data.get("rooms", [])
    if not isinstance(data, list):
        return []
    return normalize_rooms(data)[:MAX_HISTORY]


def save_history(path: Path, rooms) -> list[int]:
    """把历史写回文件；返回实际写入的列表。"""
    path = Path(path)
    normalized = normalize_rooms(rooms)[:MAX_HISTORY]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(normalized, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return normalized


def add_room(path: Path, room_id: int, known=()) -> list[int]:
    """把房间放到历史最前面，同时保留 known 里已展示的房间。"""
    merged = [room_id, *known, *load_history(path)]
    return save_history(path, merged)


def remove_room(path: Path, room_id: int) -> list[int]:
    """从历史中删除指定房间；返回删除后实际写入的列表。"""
    try:
        target = int(room_id)
    except (TypeError, ValueError):
        return save_history(path, load_history(path))
    rooms = [room for room in load_history(path) if room != target]
    return save_history(path, rooms)


def rooms_from_glossaries(base_dir: Path) -> list[int]:
    """从 {房间号}术语表.txt 推断用过的房间，按房间号从大到小。"""
    rooms: list[int] = []
    try:
        paths = list(Path(base_dir).glob("*术语表.txt"))
    except OSError:
        return rooms
    for path in paths:
        match = _GLOSSARY_RE.match(path.name)
        if match:
            rooms.append(int(match.group(1)))
    return sorted(set(rooms), reverse=True)
