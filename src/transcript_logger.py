# -*- coding: utf-8 -*-
"""译文记录：原文 / 译文 / 实际发送内容。"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from pathlib import Path

log = logging.getLogger(__name__)

_SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"(?i)(api[_-]?key\s*[=:]\s*)([^\s,;]+)"),
    re.compile(r"(?i)(sessdata\s*[=:]\s*)([^\s,;&]+)"),
    re.compile(r"(?i)(bili_jct\s*[=:]\s*)([^\s,;&]+)"),
)


def _redact(text: str) -> str:
    for pattern in _SECRET_PATTERNS:
        if pattern.groups >= 2:
            text = pattern.sub(r"\1***", text)
        else:
            text = pattern.sub("***", text)
    return text


class TranscriptLogger:
    def __init__(self, data_dir: Path, session_ts: str, retention_days: int = 30):
        self.dir = Path(data_dir) / "transcripts"
        self.dir.mkdir(parents=True, exist_ok=True)
        self._cleanup(retention_days)
        self.path = self.dir / f"live_{session_ts}.txt"
        self._fp = open(self.path, "a", encoding="utf-8", buffering=1)

    def _cleanup(self, retention_days: int) -> None:
        if retention_days is None or retention_days <= 0:
            return
        cutoff = datetime.now() - timedelta(days=retention_days)
        for path in self.dir.glob("live_*.txt"):
            try:
                created = datetime.strptime(path.stem, "live_%Y%m%d_%H%M%S")
            except ValueError:
                continue
            if created >= cutoff:
                continue
            try:
                path.unlink()
            except OSError as exc:
                log.warning("删除旧译文失败 %s: %s", path, exc)

    def log(self, original: str, translation: str, sent: list[str]) -> None:
        if self._fp is None:
            return
        timestamp = datetime.now().strftime("%H:%M:%S")
        original = _redact(str(original))
        translation = _redact(str(translation))
        sent_texts = [_redact(str(item)) for item in (sent or [])]

        lines = [
            f"[{timestamp}] 原文：{original}",
            f"          译文：{translation}",
        ]
        if sent_texts:
            lines.append(f"          发送：{' | '.join(sent_texts)}")
        else:
            lines.append("          发送：（未发送/试运行）")
        self._fp.write("\n".join(lines) + "\n\n")
        self._fp.flush()

    def close(self) -> None:
        if self._fp is None:
            return
        try:
            self._fp.close()
        except OSError:
            pass
        self._fp = None

    def __enter__(self) -> "TranscriptLogger":
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.close()
        return False
