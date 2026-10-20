# -*- coding: utf-8 -*-
import logging

from src.logging_setup import setup_logging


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
