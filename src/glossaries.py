# -*- coding: utf-8 -*-
"""按直播间管理多个场景术语表。

旧的单文件 ``{房间号}术语表.txt`` 继续兼容，并对应默认术语表“常用术语”。
多个术语表的结构化数据保存在 ``data/glossaries/{房间号}.json``，每次保存会
同时把“常用术语”的内容同步回旧文件，卸载/更新时随 data/ 保留。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

DEFAULT_GLOSSARY_NAME = "常用术语"
MAX_NAME_LENGTH = 30
STORE_DIR_NAME = "glossaries"
STORE_VERSION = 1

_LEGACY_RE = re.compile(r"^(\d+)术语表\.txt$")


def store_dir(base_dir) -> Path:
    return Path(base_dir) / "data" / STORE_DIR_NAME


def store_path(base_dir, room_id: int) -> Path:
    return store_dir(base_dir) / f"{int(room_id)}.json"


def legacy_path(base_dir, room_id: int) -> Path:
    return Path(base_dir) / f"{int(room_id)}术语表.txt"


def _norm_newlines(text) -> str:
    return str(text or "").replace("\r\n", "\n").replace("\r", "\n")


def normalize_entries(entries) -> list[dict]:
    """过滤非法条目、按名称去重并统一字段类型。"""
    if not isinstance(entries, (list, tuple)):
        return []
    result: list[dict] = []
    seen: set[str] = set()
    for item in entries:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name or "\n" in name or "\r" in name or name in seen:
            continue
        seen.add(name)
        result.append(
            {
                "name": name,
                "enabled": bool(item.get("enabled", True)),
                "content": _norm_newlines(item.get("content", "")),
            }
        )
    return result


def validate_glossary_name(name, entries) -> str:
    text = str(name or "").strip()
    if not text:
        raise ValueError("术语表名称不能为空")
    if "\n" in text or "\r" in text or "\t" in text:
        raise ValueError("术语表名称不能包含换行或制表符")
    if len(text) > MAX_NAME_LENGTH:
        raise ValueError(f"术语表名称不能超过 {MAX_NAME_LENGTH} 个字符")
    existing = {str(e.get("name") or "") for e in entries or []}
    if text in existing:
        raise ValueError(f"术语表“{text}”已经存在")
    return text


def load_glossaries(base_dir, room_id: int) -> list[dict]:
    room = int(room_id or 0)
    if room <= 0:
        return []
    path = store_path(base_dir, room)
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            raw = data.get("glossaries") if isinstance(data, dict) else data
            if isinstance(raw, list):
                return normalize_entries(raw)
        except (OSError, ValueError):
            pass
    legacy = legacy_path(base_dir, room)
    if legacy.is_file():
        content = legacy.read_text(encoding="utf-8-sig")
        return [
            {
                "name": DEFAULT_GLOSSARY_NAME,
                "enabled": True,
                "content": _norm_newlines(content),
            }
        ]
    return [
        {
            "name": DEFAULT_GLOSSARY_NAME,
            "enabled": True,
            "content": "",
        }
    ]


def has_glossary_data(base_dir, room_id: int) -> bool:
    room = int(room_id or 0)
    if room <= 0:
        return False
    return store_path(base_dir, room).is_file() or legacy_path(
        base_dir, room
    ).is_file()


def delete_glossaries(base_dir, room_id: int) -> None:
    room = int(room_id or 0)
    if room <= 0:
        return
    for path in (store_path(base_dir, room), legacy_path(base_dir, room)):
        try:
            path.unlink()
        except FileNotFoundError:
            pass


def save_glossaries(base_dir, room_id: int, entries) -> list[dict]:
    room = int(room_id or 0)
    if room <= 0:
        raise ValueError("直播间号无效")
    normalized = normalize_entries(entries)
    if not normalized:
        delete_glossaries(base_dir, room)
        return []
    path = store_path(base_dir, room)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": STORE_VERSION,
        "room_id": room,
        "glossaries": normalized,
    }
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temp.replace(path)

    legacy = legacy_path(base_dir, room)
    default = next(
        (
            item
            for item in normalized
            if item["name"] == DEFAULT_GLOSSARY_NAME
        ),
        None,
    )
    if default is not None:
        content = default["content"]
        if content.strip() or legacy.exists():
            legacy.write_text(content, encoding="utf-8")
    else:
        try:
            legacy.unlink()
        except FileNotFoundError:
            pass
    return normalized


def combine_enabled(entries) -> str:
    parts: list[str] = []
    for item in entries or []:
        if not isinstance(item, dict):
            continue
        if not bool(item.get("enabled", True)):
            continue
        content = _norm_newlines(item.get("content", "")).strip()
        if content:
            parts.append(content)
    return "\n".join(parts)


def enabled_names(entries) -> list[str]:
    return [
        str(item.get("name") or "")
        for item in entries or []
        if isinstance(item, dict)
        and bool(item.get("enabled", True))
        and str(item.get("content") or "").strip()
    ]


def room_ids(base_dir) -> list[int]:
    rooms: set[int] = set()
    root = Path(base_dir)
    try:
        for path in root.glob("*术语表.txt"):
            match = _LEGACY_RE.match(path.name)
            if match:
                rooms.add(int(match.group(1)))
    except OSError:
        pass
    try:
        for path in store_dir(root).glob("*.json"):
            if path.stem.isdigit():
                rooms.add(int(path.stem))
    except OSError:
        pass
    return sorted(rooms, reverse=True)
