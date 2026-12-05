# -*- coding: utf-8 -*-
"""机器人启动时实际使用的重启项快照。

这些设置改了以后要重启机器人才会生效。设置窗口在机器人运行期间重新打开时，
用这份快照显示「正在运行的值」，避免把待重启的保存值当成已经生效。
只写非敏感字段，不包含任何 Key、Cookie 或账号凭据。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

FILE_NAME = "运行中设置.json"


def state_path(base_dir: Path) -> Path:
    return Path(base_dir) / "data" / FILE_NAME


def write_running_state(
    base_dir: Path, *, room_id: int, gain_db: float, pid: int | None = None
) -> None:
    """原子写入机器人启动时的有效值。"""
    path = state_path(base_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "started_at": time.time(),
        "pid": int(pid) if pid is not None else None,
        "room_id": int(room_id),
        "gain_db": round(float(gain_db), 3),
    }
    temp = path.with_name(path.name + ".part")
    temp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temp.replace(path)


def read_running_state(base_dir: Path) -> dict | None:
    try:
        data = json.loads(state_path(base_dir).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None
