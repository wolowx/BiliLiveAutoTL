# -*- coding: utf-8 -*-
from src.transcript_logger import TranscriptLogger


def transcript_file(tmp_path, session_ts):
    return tmp_path / "transcripts" / f"live_{session_ts}.txt"


def test_writes_original_and_translation(tmp_path):
    logger = TranscriptLogger(tmp_path, "20261020_120000")
    logger.log("車が壊れた、最悪。", "车坏了，糟透了。", ["【车坏了，糟透了】"])
    logger.close()

    path = transcript_file(tmp_path, "20261020_120000")
    text = path.read_text(encoding="utf-8")
    assert "原文：車が壊れた、最悪。" in text
    assert "译文：车坏了，糟透了。" in text
    assert "发送：【车坏了，糟透了】" in text


def test_does_not_write_secrets(tmp_path):
    logger = TranscriptLogger(tmp_path, "20261020_120000")
    logger.log("SESSDATA=abc123", "api_key=sk-secret123", [])
    logger.close()

    text = transcript_file(tmp_path, "20261020_120000").read_text(encoding="utf-8")
    assert "abc123" not in text
    assert "sk-secret123" not in text
    assert "***" in text


def test_rotates_by_session(tmp_path):
    # 固定日期会随系统时间推移超过保留期，导致第一个文件被清理；
    # 这个用例只验证按场次分文件，不验证保留策略。
    first = TranscriptLogger(tmp_path, "20261020_120000", retention_days=0)
    first.log("一", "一", ["【一】"])
    first.close()

    second = TranscriptLogger(tmp_path, "20261020_130000", retention_days=0)
    second.log("二", "二", ["【二】"])
    second.close()

    assert transcript_file(tmp_path, "20261020_120000").exists()
    assert transcript_file(tmp_path, "20261020_130000").exists()


def test_removes_transcripts_older_than_retention(tmp_path):
    transcripts = tmp_path / "transcripts"
    transcripts.mkdir(parents=True)
    old = transcripts / "live_20000101_000000.txt"
    old.write_text("old", encoding="utf-8")

    logger = TranscriptLogger(tmp_path, "20261020_120000", retention_days=1)
    logger.close()

    assert not old.exists()
    assert transcript_file(tmp_path, "20261020_120000").exists()
