# -*- coding: utf-8 -*-
"""日志：文件轮转 + 控制台 + 密钥脱敏。"""

from __future__ import annotations

import logging
import queue
import re
import sys
import contextlib
import threading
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


class NonBlockingConsoleHandler(logging.Handler):
    """控制台输出放到后台线程，避免选中文字时卡住整个机器人。

    Windows 控制台默认开启“快速编辑”后，只要在窗口里选中文字，
    控制台写入就会被暂停。如果直接在事件循环里写 stdout，整个
    机器人都会停住，日志里也不会再有任何新行。这里改成有界队列：
    后台线程负责写控制台；队列满时丢弃控制台行，但文件日志和
    翻译流程继续。
    """

    def __init__(self, stream=None, queue_size: int = 1000):
        super().__init__()
        self.stream = stream if stream is not None else (sys.stdout or sys.stderr)
        self.terminator = "\n"
        self._queue: queue.Queue[str | None] = queue.Queue(
            maxsize=max(1, int(queue_size))
        )
        self._closed = False
        self.dropped = 0
        self._thread = threading.Thread(
            target=self._writer,
            name="autotl-console-log",
            daemon=True,
        )
        self._thread.start()

    def emit(self, record: logging.LogRecord) -> None:
        if self._closed:
            return
        try:
            text = self.format(record)
        except Exception:
            self.handleError(record)
            return
        try:
            self._queue.put_nowait(text)
        except queue.Full:
            self.dropped += 1

    def _writer(self) -> None:
        while True:
            text = self._queue.get()
            if text is None:
                return
            try:
                self.stream.write(text + self.terminator)
                self.stream.flush()
            except Exception:
                pass

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            try:
                self._queue.put_nowait(None)
            except queue.Full:
                try:
                    self._queue.get_nowait()
                except queue.Empty:
                    pass
                try:
                    self._queue.put_nowait(None)
                except queue.Full:
                    pass
        super().close()


def setup_logging(
    data_dir: Path, cfg: dict, *, console: bool = True
) -> logging.Logger:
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
    console_handler = NonBlockingConsoleHandler()

    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    file_handler.setFormatter(formatter)
    console_handler.setFormatter(formatter)

    redact = RedactFilter()
    logger.addFilter(redact)
    file_handler.addFilter(redact)
    file_handler._autotl = True
    if console:
        console_handler.addFilter(redact)
        console_handler._autotl = True
    else:
        with contextlib.suppress(Exception):
            console_handler.close()

    # 挂到 root，保证 src.* 模块的日志也进同一个文件；
    # 只移除/添加带 _autotl 标记的 handler，不碰 pytest/caplog 的 handler。
    root.addHandler(file_handler)
    if console:
        root.addHandler(console_handler)
    return logger
