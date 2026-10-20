# -*- coding: utf-8 -*-
"""日志：文件轮转 + 控制台 + 密钥脱敏。"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

_SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"(?i)(api[_-]?key\s*[=:]\s*)([^\s,;]+)"),
    re.compile(r"(?i)(sessdata\s*[=:]\s*)([^\s,;&]+)"),
    re.compile(r"(?i)(bili_jct\s*[=:]\s*)([^\s,;&]+)"),
    re.compile(r"(?i)(cookie\s*[=:]\s*)([^\s]+)"),
)


def _redact(text: str) -> str:
    for pattern in _SECRET_PATTERNS:
        if pattern.groups >= 2:
            text = pattern.sub(r"\1***", text)
        else:
            text = pattern.sub("***", text)
    return text


class RedactFilter(logging.Filter):
    """把日志消息里的 API Key / Cookie 替换成 ***。"""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        redacted = _redact(msg)
        if redacted != msg:
            record.msg = redacted
            record.args = ()
        return True


def setup_logging(data_dir: Path, cfg: dict) -> logging.Logger:
    log_cfg = cfg.get("logging", {}) if isinstance(cfg, dict) else {}
    level_name = str(log_cfg.get("level", "INFO")).upper()
    level = getattr(logging, level_name, logging.INFO)

    logger = logging.getLogger("autotl")
    logger.setLevel(level)
    logger.propagate = True

    root = logging.getLogger()
    root.setLevel(level)
    for handler in list(root.handlers):
        if getattr(handler, "_autotl", False):
            root.removeHandler(handler)
            try:
                handler.close()
            except Exception:
                pass

    logs_dir = Path(data_dir) / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / f"autotl_{datetime.now():%Y%m%d}.log"

    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=int(log_cfg.get("max_bytes", 5 * 1024 * 1024)),
        backupCount=int(log_cfg.get("backup_count", 5)),
        encoding="utf-8",
    )
    console_handler = logging.StreamHandler()

    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    file_handler.setFormatter(formatter)
    console_handler.setFormatter(formatter)

    redact = RedactFilter()
    logger.addFilter(redact)
    file_handler.addFilter(redact)
    console_handler.addFilter(redact)
    file_handler._autotl = True
    console_handler._autotl = True

    # 挂到 root，保证 src.* 模块的日志也进同一个文件；
    # 只移除/添加带 _autotl 标记的 handler，不碰 pytest/caplog 的 handler。
    root.addHandler(file_handler)
    root.addHandler(console_handler)
    return logger
