# -*- coding: utf-8 -*-
"""ASR 子进程客户端：长度前缀 PCM + 一行 JSON 响应。"""

from __future__ import annotations

import asyncio
import json
import queue
import re
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class AsrError(Exception):
    pass


_TAG_RE = re.compile(r"<\|[^|]*\|>")
_OTHER_TAG_RE = re.compile(r"</?s>|<unk>|<pad>", re.IGNORECASE)
_LANGUAGE_TAG_RE = re.compile(r"<\|(zh|en|yue|ja|ko|nospeech)\|>")


def clean_sensevoice_text(raw: str) -> str:
    text = _TAG_RE.sub("", raw or "")
    text = _OTHER_TAG_RE.sub("", text)
    return text.strip()


def detect_sensevoice_language(raw: str) -> str:
    match = _LANGUAGE_TAG_RE.search(raw or "")
    return match.group(1) if match else ""


def prepare_sensevoice_text(raw: str) -> tuple[str, str]:
    """解析 SenseVoice 的 <|zh|>/<|ja|> 标签；中文/粤语直接返回空文本。

    SenseVoice 即使指定 language="ja"，也会在结果开头输出实际识别到的
    语言标签。这里利用它从 ASR 层跳过中文，而不是在译文里做事后过滤。
    """
    language = detect_sensevoice_language(raw)
    text = clean_sensevoice_text(raw)
    if language in ("zh", "yue"):
        return "", language
    return text, language


class AsrClient:
    """每次请求开一条 localhost 连接；单并发，保证顺序。"""

    def __init__(self, host: str, port: int, timeout: float):
        self.host = host
        self.port = int(port)
        self.timeout = float(timeout)
        self._lock = asyncio.Lock()

    async def _request(self, pcm: bytes) -> dict:
        async with self._lock:
            try:
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(self.host, self.port),
                    timeout=self.timeout,
                )
            except (OSError, asyncio.TimeoutError) as exc:
                raise AsrError(f"无法连接 ASR 服务: {exc}") from exc

            try:
                writer.write(struct.pack(">I", len(pcm)) + pcm)
                await writer.drain()
                try:
                    line = await asyncio.wait_for(
                        reader.readline(), timeout=self.timeout
                    )
                except asyncio.TimeoutError as exc:
                    raise AsrError("ASR 超时") from exc
                if not line:
                    raise AsrError("ASR 服务断开")
                try:
                    data = json.loads(line.decode("utf-8"))
                except Exception as exc:
                    raise AsrError(f"ASR 返回不是 JSON: {line[:100]!r}") from exc
                if not isinstance(data, dict):
                    raise AsrError("ASR 返回格式错误")
                if not data.get("ok"):
                    raise AsrError(str(data.get("error") or "ASR 失败"))
                return data
            finally:
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception:
                    pass

    async def transcribe(self, pcm: bytes) -> str:
        if not pcm:
            raise AsrError("音频为空")
        data = await self._request(pcm)
        return clean_sensevoice_text(str(data.get("text") or ""))

    async def ping(self) -> None:
        await self._request(b"")

    async def close(self) -> None:
        # 每次请求独立连接，没有常驻连接需要关闭
        return None


def start_asr_worker(cfg: dict) -> subprocess.Popen:
    """启动 ASR 子进程，返回 Popen；端口挂在 proc.asr_port 上。"""
    asr_cfg = cfg.get("asr", {}) if isinstance(cfg, dict) else {}
    python_path = asr_cfg.get("python_path") or sys.executable
    model_path = asr_cfg.get("model_path") or ""
    device = asr_cfg.get("device", "cuda:0")
    timeout = float(asr_cfg.get("startup_timeout_seconds", 120))

    cmd = [
        str(python_path),
        str(ROOT / "src" / "asr_worker.py"),
        "--model",
        str(model_path),
        "--device",
        str(device),
        "--port",
        "0",
    ]
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
    except OSError as exc:
        raise AsrError(f"无法启动 ASR 子进程: {exc}") from exc

    lines: queue.Queue[str | None] = queue.Queue()

    def _reader():
        try:
            for line in proc.stdout or []:
                lines.put(line)
        finally:
            lines.put(None)

    threading.Thread(target=_reader, daemon=True).start()

    port = None
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            line = lines.get(timeout=0.2)
        except queue.Empty:
            if proc.poll() is not None:
                break
            continue
        if line is None:
            break
        if line.startswith("READY "):
            try:
                port = int(line.split()[1])
            except (IndexError, ValueError):
                port = None
            break

    if port is None:
        try:
            proc.kill()
        except OSError:
            pass
        raise AsrError("ASR 子进程启动失败（没有收到 READY）")

    proc.asr_port = port  # type: ignore[attr-defined]
    return proc
