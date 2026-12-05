# -*- coding: utf-8 -*-
"""机器人本次运行实际使用的设置快照。

设置窗口在机器人运行期间重新打开时，用这份快照显示「当前生效的值」，
而不是文件里等待重启后生效的目标值。快照只写非敏感字段，不包含任何
Key、Cookie 或账号凭据。

结构（version 2）：
{
  "version": 2,
  "started_at": ..., "updated_at": ..., "pid": ...,
  "values": {
    "room_id": ..., "dry_run": ..., "preload_asr": ..., ...,
    "danmaku": {...}, "vad": {...}, "gain_db": ...,
    "translation": {...},
    "prompt": "...", "glossary": "..."
  }
}
"""

from __future__ import annotations

import json
import time
from pathlib import Path

FILE_NAME = "运行中设置.json"
STATE_VERSION = 2


def state_path(base_dir: Path) -> Path:
    return Path(base_dir) / "data" / FILE_NAME


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".part")
    temp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temp.replace(path)


def write_running_state(
    base_dir: Path, values: dict, *, pid: int | None = None
) -> None:
    """机器人启动时写入完整快照。"""
    now = time.time()
    _write(
        state_path(base_dir),
        {
            "version": STATE_VERSION,
            "started_at": now,
            "updated_at": now,
            "pid": int(pid) if pid is not None else None,
            "values": values,
        },
    )


def _merge(base: dict, updates: dict) -> None:
    for key, value in updates.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value


def update_running_state(base_dir: Path, updates: dict) -> None:
    """热更新应用后合并到快照；文件不存在时创建一个。"""
    path = state_path(base_dir)
    payload = read_running_state(base_dir) or {}
    values = payload.get("values")
    if not isinstance(values, dict):
        values = {}
    _merge(values, updates)
    now = time.time()
    payload = {
        "version": STATE_VERSION,
        "started_at": payload.get("started_at", now),
        "updated_at": now,
        "pid": payload.get("pid"),
        "values": values,
    }
    _write(path, payload)


def read_running_state(base_dir: Path) -> dict | None:
    try:
        data = json.loads(state_path(base_dir).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None
