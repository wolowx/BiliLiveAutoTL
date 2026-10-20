# -*- coding: utf-8 -*-
"""小号凭据的本地读写与身份校验。"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)


class LoginError(Exception):
    pass


def load_credential_data(path: Path) -> dict | None:
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("凭据文件读取失败：%s", exc)
        return None
    return data if isinstance(data, dict) else None


def save_credential_data(path: Path, data: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def check_identity(data: dict, expected_uid: int, expected_uname: str) -> None:
    uid = int(data.get("uid") or 0)
    uname = str(data.get("uname") or "")
    if expected_uid and uid != int(expected_uid):
        raise LoginError(f"当前登录 UID {uid} 不是指定小号 UID {expected_uid}")
    if expected_uname and uname != expected_uname:
        raise LoginError(f"当前登录昵称 {uname!r} 不是指定小号 {expected_uname!r}")
