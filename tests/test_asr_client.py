# -*- coding: utf-8 -*-
import asyncio
import json
import struct

import pytest

from src import asr_client
from src.asr_client import (
    AsrClient,
    AsrError,
    clean_sensevoice_text,
    prepare_sensevoice_text,
    start_asr_worker,
)


async def start_fake(handler):
    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    return server, port


async def stop_fake(server):
    server.close()
    await server.wait_closed()


def make_complete_model(path):
    from src.asr_setup import MODEL_REQUIRED_FILES

    path = path
    path.mkdir(parents=True, exist_ok=True)
    for name in MODEL_REQUIRED_FILES:
        (path / name).write_bytes(b"weights")
    return path


async def test_transcribe_roundtrip_with_fake_server():
    async def handler(reader, writer):
        try:
            header = await reader.readexactly(4)
            size = struct.unpack(">I", header)[0]
            if size:
                await reader.readexactly(size)
            body = {"ok": True, "text": "テスト", "language": "ja"}
            writer.write((json.dumps(body, ensure_ascii=False) + "\n").encode("utf-8"))
            await writer.drain()
        finally:
            writer.close()

    server, port = await start_fake(handler)
    try:
        client = AsrClient("127.0.0.1", port, timeout=2)
        assert await client.transcribe(b"\x00\x00") == "テスト"
    finally:
        await stop_fake(server)


async def test_worker_error_response_raises():
    async def handler(reader, writer):
        try:
            header = await reader.readexactly(4)
            size = struct.unpack(">I", header)[0]
            if size:
                await reader.readexactly(size)
            body = {"ok": False, "error": "boom"}
            writer.write((json.dumps(body) + "\n").encode("utf-8"))
            await writer.drain()
        finally:
            writer.close()

    server, port = await start_fake(handler)
    try:
        client = AsrClient("127.0.0.1", port, timeout=2)
        with pytest.raises(AsrError, match="boom"):
            await client.transcribe(b"\x00\x00")
    finally:
        await stop_fake(server)


async def test_timeout_raises():
    async def handler(reader, writer):
        try:
            header = await reader.readexactly(4)
            size = struct.unpack(">I", header)[0]
            if size:
                await reader.readexactly(size)
            await asyncio.sleep(1)
        except Exception:
            pass
        finally:
            writer.close()

    server, port = await start_fake(handler)
    try:
        client = AsrClient("127.0.0.1", port, timeout=0.1)
        with pytest.raises(AsrError):
            await client.transcribe(b"\x00\x00")
    finally:
        await stop_fake(server)


async def test_ping_roundtrip():
    async def handler(reader, writer):
        try:
            header = await reader.readexactly(4)
            size = struct.unpack(">I", header)[0]
            assert size == 0
            body = {"ok": True, "pong": True}
            writer.write((json.dumps(body) + "\n").encode("utf-8"))
            await writer.drain()
        finally:
            writer.close()

    server, port = await start_fake(handler)
    try:
        client = AsrClient("127.0.0.1", port, timeout=2)
        await client.ping()
    finally:
        await stop_fake(server)


def test_clean_sensevoice_text_strips_tags():
    raw = "<|ja|><|NEUTRAL|><|Speech|><|woitn|>こんにちは"
    assert clean_sensevoice_text(raw) == "こんにちは"


def test_prepare_sensevoice_text_keeps_japanese():
    text, language = prepare_sensevoice_text(
        "<|ja|><|NEUTRAL|><|Speech|><|withitn|>こんにちは"
    )
    assert text == "こんにちは"
    assert language == "ja"


def test_prepare_sensevoice_text_drops_chinese():
    text, language = prepare_sensevoice_text(
        "<|zh|><|NEUTRAL|><|Speech|><|withitn|>这是中文测试"
    )
    assert text == ""
    assert language == "zh"


def test_prepare_sensevoice_text_drops_yue():
    text, language = prepare_sensevoice_text(
        "<|yue|><|NEUTRAL|><|Speech|><|withitn|>呢句係中文"
    )
    assert text == ""
    assert language == "yue"


def test_prepare_sensevoice_text_without_language_tag():
    text, language = prepare_sensevoice_text("テスト")
    assert text == "テスト"
    assert language == ""


def test_start_asr_worker_reports_missing_runtime(monkeypatch, tmp_path):
    monkeypatch.setattr(
        asr_client,
        "asr_runtime_info",
        lambda base, cfg: {
            "python": str(tmp_path / "missing" / "python.exe"),
            "flavor": "cpu",
        },
    )
    monkeypatch.setattr(
        asr_client, "asr_model_path", lambda base, cfg: tmp_path / "model"
    )
    with pytest.raises(AsrError, match="ASR 运行时未安装"):
        start_asr_worker({})


def test_start_asr_worker_reports_missing_model(monkeypatch, tmp_path):
    python = tmp_path / "asr-venv" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")
    monkeypatch.setattr(
        asr_client,
        "asr_runtime_info",
        lambda base, cfg: {"python": str(python), "flavor": "cpu"},
    )
    monkeypatch.setattr(
        asr_client,
        "asr_model_path",
        lambda base, cfg: tmp_path / "missing-model",
    )
    with pytest.raises(AsrError, match="ASR 模型未安装"):
        start_asr_worker({})


def test_start_asr_worker_forces_cpu_for_cpu_runtime(monkeypatch, tmp_path):
    python = tmp_path / "asr-venv" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")
    model = make_complete_model(tmp_path / "model")
    monkeypatch.setattr(
        asr_client,
        "asr_runtime_info",
        lambda base, cfg: {"python": str(python), "flavor": "cpu"},
    )
    monkeypatch.setattr(asr_client, "asr_model_path", lambda base, cfg: model)
    seen = {}

    class FakeProc:
        stdout = ["READY 1234\n"]

        def poll(self):
            return None

        def kill(self):
            pass

    def fake_popen(cmd, **kwargs):
        seen["cmd"] = list(cmd)
        return FakeProc()

    monkeypatch.setattr(asr_client.subprocess, "Popen", fake_popen)
    proc = start_asr_worker(
        {"asr": {"device": "cuda:0", "startup_timeout_seconds": 5}}
    )
    assert proc.asr_port == 1234
    assert "--device" in seen["cmd"]
    device_index = seen["cmd"].index("--device")
    assert seen["cmd"][device_index + 1] == "cpu"


def test_start_asr_worker_forwards_progress_logs(monkeypatch, tmp_path, caplog):
    import logging

    python = tmp_path / "asr-venv" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")
    model = make_complete_model(tmp_path / "model")
    monkeypatch.setattr(
        asr_client,
        "asr_runtime_info",
        lambda base, cfg: {"python": str(python), "flavor": "cpu"},
    )
    monkeypatch.setattr(asr_client, "asr_model_path", lambda base, cfg: model)

    class FakeProc:
        stdout = [
            "[ASR] 正在导入 PyTorch / FunASR……\n",
            "[ASR] 模型加载完成，用时 1.2 秒\n",
            "READY 4321\n",
        ]

        def poll(self):
            return None

        def kill(self):
            pass

    monkeypatch.setattr(asr_client.subprocess, "Popen", lambda cmd, **kw: FakeProc())
    with caplog.at_level(logging.INFO, logger="autotl.asr"):
        proc = start_asr_worker({"asr": {"startup_timeout_seconds": 5}})
    assert proc.asr_port == 4321
    assert "正在导入 PyTorch / FunASR" in caplog.text
    assert "模型加载完成" in caplog.text


def test_startup_timeout_has_safe_minimum():
    assert asr_client._startup_timeout({}) == 300.0
    assert asr_client._startup_timeout({"startup_timeout_seconds": 120}) == 300.0
    assert (
        asr_client._startup_timeout({"startup_timeout_seconds": 600}) == 600.0
    )
    assert (
        asr_client._startup_timeout({"startup_timeout_seconds": "bad"}) == 300.0
    )


def test_worker_resolve_device_falls_back_to_cpu():
    from src.asr_worker import _resolve_device

    assert _resolve_device("cuda:0", lambda: False) == ("cpu", True)
    assert _resolve_device("cuda:0", lambda: True) == ("cuda:0", False)
    assert _resolve_device("cpu", lambda: False) == ("cpu", False)

    def boom():
        raise RuntimeError("no driver")

    assert _resolve_device("cuda:0", boom) == ("cpu", True)


def test_start_asr_worker_reports_early_crash_not_timeout(
    monkeypatch, tmp_path
):
    python = tmp_path / "asr-venv" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")
    model = make_complete_model(tmp_path / "model")
    monkeypatch.setattr(
        asr_client,
        "asr_runtime_info",
        lambda base, cfg: {"python": str(python), "flavor": "cpu"},
    )
    monkeypatch.setattr(asr_client, "asr_model_path", lambda base, cfg: model)

    class FakeProc:
        pid = None
        stdout = [
            "[ASR] 正在导入 PyTorch / FunASR……\n",
            "OSError: [WinError 1114] Error loading c10.dll\n",
        ]

        def poll(self):
            return 1

        def wait(self, timeout=None):
            return 1

        def kill(self):
            pass

    monkeypatch.setattr(asr_client.subprocess, "Popen", lambda cmd, **kw: FakeProc())
    with pytest.raises(AsrError) as excinfo:
        start_asr_worker({"asr": {"startup_timeout_seconds": 5}})
    message = str(excinfo.value)
    assert "启动失败（退出码 1" in message
    assert "WinError 1114" in message
    assert "超时" not in message
