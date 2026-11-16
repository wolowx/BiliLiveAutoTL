# -*- coding: utf-8 -*-
import asyncio
import json
import struct

import pytest

from src.asr_client import (
    AsrClient,
    AsrError,
    clean_sensevoice_text,
    prepare_sensevoice_text,
)


async def start_fake(handler):
    server = await asyncio.start_server(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    return server, port


async def stop_fake(server):
    server.close()
    await server.wait_closed()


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
