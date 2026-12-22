# -*- coding: utf-8 -*-
"""ASR 子进程客户端：长度前缀 PCM + 一行 JSON 响应。"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import queue
import re
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

from src.asr_setup import asr_model_path, asr_model_status, asr_runtime_info

ROOT = Path(__file__).resolve().parents[1]
log = logging.getLogger("autotl.asr")

PROGRESS_PREFIX = "[ASR]"
DEFAULT_STARTUP_TIMEOUT_SECONDS = 300.0
MIN_STARTUP_TIMEOUT_SECONDS = 300.0


def _startup_timeout(asr_cfg: dict) -> float:
    raw = asr_cfg.get("startup_timeout_seconds", DEFAULT_STARTUP_TIMEOUT_SECONDS)
    try:
        timeout = float(raw)
    except (TypeError, ValueError):
        timeout = DEFAULT_STARTUP_TIMEOUT_SECONDS
    if timeout <= 0:
        timeout = DEFAULT_STARTUP_TIMEOUT_SECONDS
    return max(timeout, MIN_STARTUP_TIMEOUT_SECONDS)


def _terminate_process_tree(proc) -> None:
    pid = getattr(proc, "pid", None)
    if os.name == "nt" and pid:
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
        except Exception:
            pass
    try:
        if proc.poll() is None:
            proc.kill()
    except Exception:
        pass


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
    base = Path(str(os.environ.get("AUTOTL_BASE_DIR") or "").strip() or ROOT)
    runtime = asr_runtime_info(base, cfg)
    python_path = Path(str(runtime["python"]))
    model_path = asr_model_path(base, cfg)
    device = asr_cfg.get("device", "cuda:0")
    if runtime["flavor"] == "cpu" and str(device).lower().startswith("cuda"):
        device = "cpu"
    timeout = _startup_timeout(asr_cfg)

    if not python_path.is_file():
        raise AsrError(
            f"ASR 运行时未安装（找不到 Python：{python_path}），"
            "请先在设置→组件页安装 ASR 运行时"
        )
    if not asr_model_status(model_path)["installed"]:
        raise AsrError(
            f"ASR 模型未安装（{model_path}），"
            "请先在设置→组件页下载 ASR 模型"
        )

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
    log.info("启动 ASR 子进程：%s（模型：%s，设备：%s）", python_path, model_path, device)
    log.info("首次加载 ASR 模型可能需要几十秒，请稍候……")
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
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
    tail: list[str] = []
    eof = False
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            line = lines.get(timeout=0.2)
        except queue.Empty:
            if proc.poll() is not None:
                eof = True
                break
            continue
        if line is None:
            eof = True
            break
        text = line.strip()
        if text and text.startswith(PROGRESS_PREFIX):
            log.info("%s", text)
        if text and (not tail or tail[-1] != text):
            tail.append(text)
            tail = tail[-12:]
        if line.startswith("READY "):
            try:
                port = int(line.split()[1])
            except (IndexError, ValueError):
                port = None
            break

    if port is None:
        exit_code = proc.poll()
        if exit_code is None and eof:
            # 输出管道先关闭时进程可能还没完全退出，稍等再取退出码
            wait = getattr(proc, "wait", None)
            if callable(wait):
                try:
                    exit_code = wait(timeout=3)
                except subprocess.TimeoutExpired:
                    exit_code = proc.poll()
                except Exception:
                    exit_code = proc.poll()
        timed_out = exit_code is None and not eof
        _terminate_process_tree(proc)
        detail = " | ".join(tail[-6:])
        if timed_out:
            message = f"ASR 子进程启动超时（{timeout:g} 秒，没有收到 READY）"
        elif exit_code is not None:
            message = (
                f"ASR 子进程启动失败（退出码 {exit_code}，没有收到 READY）"
            )
        else:
            message = "ASR 子进程启动失败（没有收到 READY）"
        if detail:
            message += f"：{detail}"
        log.error("%s", message)
        raise AsrError(message)

    log.info("ASR 已就绪（端口 %s）", port)
    proc.asr_port = port  # type: ignore[attr-defined]
    return proc
