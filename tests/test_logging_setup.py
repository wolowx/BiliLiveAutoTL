# -*- coding: utf-8 -*-
import io
import logging
import threading
import time

from src.logging_setup import NonBlockingConsoleHandler, setup_logging


def make_cfg():
    return {
        "logging": {
            "level": "INFO",
            "max_bytes": 1024 * 1024,
            "backup_count": 2,
        }
    }


def test_log_file_created(tmp_path):
    logger = setup_logging(tmp_path, make_cfg())
    logger.info("hello log file")
    for handler in logger.handlers:
        handler.flush()

    files = list((tmp_path / "logs").glob("autotl_*.log"))
    assert files, "log file not created"
    assert "hello log file" in files[0].read_text(encoding="utf-8")


def test_module_logger_reaches_file(tmp_path):
    setup_logging(tmp_path, make_cfg())
    logging.getLogger("src.danmaku_sender").warning("send failed module log")
    for handler in logging.getLogger().handlers:
        handler.flush()

    files = list((tmp_path / "logs").glob("autotl_*.log"))
    assert files
    assert "send failed module log" in files[0].read_text(encoding="utf-8")


def test_redact_filter_masks_api_key_and_cookie(tmp_path, caplog):
    logger = setup_logging(tmp_path, make_cfg())
    with caplog.at_level(logging.INFO, logger="autotl"):
        logger.info(
            "api_key=sk-secret123 SESSDATA=abc123 bili_jct=def456 "
            "standalone sk-standalone123"
        )

    assert "sk-secret123" not in caplog.text
    assert "SESSDATA=abc123" not in caplog.text
    assert "bili_jct=def456" not in caplog.text
    assert "sk-standalone123" not in caplog.text
    assert "***" in caplog.text


class _BlockingStream:
    def __init__(self):
        self.release = threading.Event()
        self.writes = []

    def write(self, text):
        self.release.wait(timeout=5)
        self.writes.append(text)

    def flush(self):
        pass


def _console_logger(handler):
    logger = logging.getLogger("test.nonblocking_console")
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


def test_nonblocking_console_handler_writes():
    stream = io.StringIO()
    handler = NonBlockingConsoleHandler(stream=stream, queue_size=10)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger = _console_logger(handler)
    try:
        logger.info("hello console")
        deadline = time.monotonic() + 1.0
        while "hello console" not in stream.getvalue():
            if time.monotonic() >= deadline:
                break
            time.sleep(0.01)
        assert "hello console" in stream.getvalue()
    finally:
        handler.close()
        logger.handlers = []


def test_nonblocking_console_handler_does_not_block_when_console_paused():
    stream = _BlockingStream()
    handler = NonBlockingConsoleHandler(stream=stream, queue_size=5)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger = _console_logger(handler)
    try:
        started = time.monotonic()
        for index in range(1000):
            logger.info("line %d", index)
        elapsed = time.monotonic() - started
        assert elapsed < 1.0
        assert handler.dropped > 0
    finally:
        stream.release.set()
        handler.close()
        logger.handlers = []
