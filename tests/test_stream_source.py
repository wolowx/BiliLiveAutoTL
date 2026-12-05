# -*- coding: utf-8 -*-
import asyncio
import logging

import pytest
from bilibili_api.live import ScreenResolution

from src.stream_source import (
    StreamError,
    _find_stream,
    _log_quality,
    build_ffmpeg_cmd,
    parse_ffmpeg_version,
    collect_stderr_tail,
    format_stderr_tail,
    get_audio_stream,
    get_audio_url,
    get_lower_quality_stream,
    iter_audio_with_quality,
    iter_pcm_chunks,
    resolve_ffmpeg,
)


class FakeRoom:
    def __init__(self, info):
        self.info = info

    async def get_room_play_info(self):
        return self.info


class FakeRoomV2(FakeRoom):
    def __init__(
        self,
        v2_info=None,
        v1_info=None,
        v2_error=None,
        v2_infos=None,
    ):
        super().__init__(v1_info or {})
        self.v2_info = v2_info
        self.v2_error = v2_error
        self.v2_infos = list(v2_infos or [])
        self.v2_qn = None
        self.v2_calls = 0

    async def get_room_play_info_v2(self, live_qn=None):
        self.v2_qn = live_qn
        self.v2_calls += 1
        if self.v2_error is not None:
            raise self.v2_error
        if self.v2_infos:
            return self.v2_infos.pop(0)
        return self.v2_info


def v2_stream(url, qn, accept=None, size=None):
    codec = {
        "base_url": url,
        "current_qn": qn,
        "accept_qn": accept or [qn],
    }
    if size is not None:
        codec["media_info"] = {"width": size[0], "height": size[1]}
    return {
        "playurl_info": {
            "playurl": {
                "stream": [
                    {
                        "protocol_name": "http_stream",
                        "format": [
                            {
                                "format_name": "flv",
                                "codec": [codec],
                            }
                        ],
                    }
                ]
            }
        }
    }


def test_ffmpeg_cmd_is_audio_only_and_low_latency():
    cmd = build_ffmpeg_cmd(
        "ffmpeg",
        "http://example/live.flv",
        {"sample_rate": 16000, "channels": 1, "low_latency": True},
    )
    assert "-vn" in cmd
    assert cmd[cmd.index("-ac") + 1] == "1"
    assert cmd[cmd.index("-ar") + 1] == "16000"
    assert cmd[-1] == "pipe:1"
    assert "-fflags" in cmd
    assert "nobuffer" in cmd
    headers = cmd[cmd.index("-headers") + 1]
    assert "Referer: https://live.bilibili.com/" in headers
    assert "User-Agent:" in headers
    assert "-probesize" not in cmd
    assert "-analyzeduration" not in cmd


def test_ffmpeg_cmd_without_low_latency_omits_flags():
    cmd = build_ffmpeg_cmd(
        "ffmpeg",
        "http://example/live.flv",
        {"sample_rate": 16000, "channels": 1, "low_latency": False},
    )
    assert "-fflags" not in cmd
    assert "-vn" in cmd
    assert "-headers" in cmd


def test_ffmpeg_cmd_applies_gain_and_limiter():
    cmd = build_ffmpeg_cmd(
        "ffmpeg",
        "http://example/live.flv",
        {"sample_rate": 16000, "channels": 1, "gain_db": 10},
    )
    audio_filter = cmd[cmd.index("-af") + 1]
    assert "volume=10dB" in audio_filter
    assert "alimiter=limit=0.95:latency=1:level=0" in audio_filter
    assert cmd.index("-af") < cmd.index("-ac")


def test_ffmpeg_cmd_omits_filter_without_gain():
    cmd = build_ffmpeg_cmd(
        "ffmpeg",
        "http://example/live.flv",
        {"sample_rate": 16000, "channels": 1, "gain_db": 0},
    )
    assert "-af" not in cmd


async def test_get_audio_url_prefers_dash_audio():
    room = FakeRoom(
        {
            "dash": {
                "audio": [
                    {"base_url": "https://audio.example/a.m4s"},
                    {"base_url": "https://audio.example/b.m4s"},
                ]
            }
        }
    )
    assert await get_audio_url(room, None) == "https://audio.example/a.m4s"


async def test_get_audio_url_falls_back_to_flv():
    room = FakeRoom(
        {
            "playurl_info": {
                "playurl": {
                    "stream": [
                        {
                            "protocol_name": "http_stream",
                            "format": [
                                {
                                    "format_name": "flv",
                                    "codec": [
                                        {
                                            "base_url": "/live/abc.flv",
                                            "url_info": [
                                                {
                                                    "host": "https://host.example",
                                                    "extra": "?token=1",
                                                }
                                            ],
                                        }
                                    ],
                                }
                            ],
                        }
                    ]
                }
            }
        }
    )
    assert (
        await get_audio_url(room, None)
        == "https://host.example/live/abc.flv?token=1"
    )


async def test_get_audio_url_raises_when_missing():
    with pytest.raises(StreamError):
        await get_audio_url(FakeRoom({}), None)


async def test_get_audio_url_prefers_v2_interface():
    v2 = {
        "playurl_info": {
            "playurl": {
                "stream": [
                    {
                        "protocol_name": "http_stream",
                        "format": [
                            {
                                "format_name": "flv",
                                "codec": [
                                    {
                                        "base_url": "/live/new.flv",
                                        "url_info": [
                                            {
                                                "host": "https://host.example",
                                                "extra": "?token=2",
                                            }
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ]
            }
        }
    }
    room = FakeRoomV2(
        v2_info=v2,
        v1_info={"play_url": "https://old.example/old.flv"},
    )
    assert (
        await get_audio_url(room, None)
        == "https://host.example/live/new.flv?token=2"
    )
    assert room.v2_qn == ScreenResolution.FLUENCY


def test_find_stream_records_cdn_hosts():
    info = {
        "playurl_info": {
            "playurl": {
                "stream": [
                    {
                        "protocol_name": "http_hls",
                        "format": [
                            {
                                "format_name": "fmp4",
                                "codec": [
                                    {
                                        "base_url": "/live/a.m3u8",
                                        "current_qn": 250,
                                        "accept_qn": [250],
                                        "url_info": [
                                            {
                                                "host": "https://a.example",
                                                "extra": "?token=1",
                                            },
                                            {
                                                "host": "https://b.example",
                                                "extra": "?token=1",
                                            },
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ]
            }
        }
    }
    stream = _find_stream(info)
    assert stream is not None
    assert stream["host"] == "a.example"
    assert stream["hosts"] == ["a.example", "b.example"]


class FakeStderr:
    def __init__(self, lines):
        self.lines = list(lines)

    async def readline(self):
        return self.lines.pop(0) if self.lines else b""


async def test_collect_stderr_tail_redacts_urls_and_keeps_last_lines():
    tail = []
    await collect_stderr_tail(
        FakeStderr(
            [
                b"HTTP error 503 https://cdn.example/seg.m4s?token=secret\n",
                b"line two\n",
                b"line three\n",
            ]
        ),
        tail,
        max_lines=2,
    )
    assert tail == ["line two", "line three"]


def test_format_stderr_tail_joins_lines():
    assert format_stderr_tail(["a", "b"]) == "a | b"
    assert format_stderr_tail([]) == ""


async def test_get_audio_url_selects_lowest_quality_codec():
    info = {
        "playurl_info": {
            "playurl": {
                "stream": [
                    {
                        "protocol_name": "http_stream",
                        "format": [
                            {
                                "format_name": "flv",
                                "codec": [
                                    {
                                        "base_url": "https://host/high.flv",
                                        "current_qn": 10000,
                                        "accept_qn": [10000, 400, 250],
                                    },
                                    {
                                        "base_url": "https://host/low.flv",
                                        "current_qn": 250,
                                        "accept_qn": [10000, 400, 250],
                                    },
                                ],
                            }
                        ],
                    }
                ]
            }
        }
    }
    room = FakeRoomV2(v2_info=info)
    assert await get_audio_url(room, None) == "https://host/low.flv"


async def test_get_audio_url_retries_until_low_quality_ready():
    high = v2_stream(
        "https://host/high.flv", 10000, accept=[10000, 400, 250]
    )
    low = v2_stream("https://host/low.flv", 250, accept=[10000, 400, 250])
    room = FakeRoomV2(v2_infos=[high, low])
    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    url = await get_audio_url(
        room,
        None,
        sleep=fake_sleep,
        quality_retries=2,
        quality_retry_delay=0.01,
    )
    assert url == "https://host/low.flv"
    assert room.v2_calls == 2
    assert sleeps == [0.01]


async def test_default_quality_retry_is_two_seconds_for_one_minute():
    not_ready = v2_stream(
        "https://host/original.flv", 10000, accept=[10000]
    )
    room = FakeRoomV2(v2_info=not_ready)
    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    await get_audio_url(room, None, sleep=fake_sleep)
    assert len(sleeps) == 30
    assert set(sleeps) == {2.0}


async def test_get_audio_url_retries_when_original_metadata_missing():
    not_ready = v2_stream(
        "https://host/original.flv", 10000, accept=[10000]
    )
    ready = v2_stream(
        "https://host/low.flv", 250, accept=[10000, 250], size=(1280, 720)
    )
    room = FakeRoomV2(v2_infos=[not_ready, ready])
    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    url = await get_audio_url(
        room,
        None,
        sleep=fake_sleep,
        quality_retries=2,
        quality_retry_delay=0.01,
    )
    assert url == "https://host/low.flv"
    assert room.v2_calls == 2
    assert sleeps == [0.01]


async def test_get_audio_url_retries_when_v2_has_no_stream_yet():
    low = v2_stream("https://host/low.flv", 250, accept=[10000, 400, 250])
    room = FakeRoomV2(v2_infos=[{}, low])
    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    url = await get_audio_url(
        room,
        None,
        sleep=fake_sleep,
        quality_retries=2,
        quality_retry_delay=0.01,
    )
    assert url == "https://host/low.flv"
    assert room.v2_calls == 2
    assert sleeps == [0.01]


async def test_get_audio_url_uses_original_after_quality_retries():
    high = v2_stream(
        "https://host/high.flv", 10000, accept=[10000, 400, 250]
    )
    room = FakeRoomV2(v2_infos=[high, high, high])
    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    url = await get_audio_url(
        room,
        None,
        sleep=fake_sleep,
        quality_retries=2,
        quality_retry_delay=0.01,
    )
    assert url == "https://host/high.flv"
    assert room.v2_calls == 3
    assert sleeps == [0.01, 0.01]


async def test_get_audio_url_does_not_retry_when_quality_is_lowest():
    low = v2_stream("https://host/low.flv", 250, accept=[10000, 400, 250])
    room = FakeRoomV2(v2_info=low)
    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)

    url = await get_audio_url(
        room,
        None,
        sleep=fake_sleep,
        quality_retries=2,
        quality_retry_delay=0.01,
    )
    assert url == "https://host/low.flv"
    assert room.v2_calls == 1
    assert sleeps == []


async def test_get_audio_url_falls_back_to_v1_when_v2_fails():
    room = FakeRoomV2(
        v2_error=RuntimeError("v2 down"),
        v1_info={"play_url": "https://old.example/old.flv"},
    )
    assert await get_audio_url(room, None) == "https://old.example/old.flv"


async def test_get_audio_stream_returns_quality_metadata():
    info = v2_stream(
        "https://host/low.flv", 250, accept=[10000, 250], size=(1280, 720)
    )
    room = FakeRoomV2(v2_info=info)
    stream = await get_audio_stream(room, None, quality_retries=0)
    assert stream["url"] == "https://host/low.flv"
    assert stream["qn"] == 250
    assert stream["width"] == 1280


async def test_get_lower_quality_stream_finds_720_after_1080():
    info = v2_stream(
        "https://host/low.flv", 250, accept=[10000, 250], size=(1280, 720)
    )
    room = FakeRoomV2(v2_info=info)
    lower = await get_lower_quality_stream(room, None, 10000)
    assert lower is not None
    assert lower["url"] == "https://host/low.flv"
    assert lower["qn"] == 250


async def test_get_lower_quality_stream_returns_none_when_same_quality():
    info = v2_stream(
        "https://host/high.flv", 10000, accept=[10000], size=(1920, 1080)
    )
    room = FakeRoomV2(v2_info=info)
    assert await get_lower_quality_stream(room, None, 10000) is None


async def test_get_lower_quality_stream_ignores_probe_errors():
    room = FakeRoomV2(v2_error=RuntimeError("temporary"))
    assert await get_lower_quality_stream(room, None, 10000) is None


async def test_get_lower_quality_stream_skips_when_already_low():
    room = FakeRoomV2(v2_info=v2_stream("https://host/low.flv", 250))
    assert await get_lower_quality_stream(room, None, 250) is None
    assert room.v2_calls == 0


class StoppableStream:
    def __init__(self, chunks, wait_event=None):
        self._chunks = list(chunks)
        self._wait_event = wait_event
        self.stop_event = asyncio.Event()

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self._chunks:
            return self._chunks.pop(0)
        if self._wait_event is not None:
            await self._wait_event.wait()
        raise StopAsyncIteration


async def test_iter_audio_switches_to_lower_quality_without_reconnect():
    opened = []
    probe_calls = []

    async def open_stream(url):
        opened.append(url)
        if url == "high":
            wait_event = asyncio.Event()
            stream = StoppableStream([b"a"], wait_event=wait_event)
            return stream, wait_event.set
        return StoppableStream([b"b"]), lambda: None

    async def probe(current_qn):
        probe_calls.append(current_qn)
        if len(probe_calls) == 1:
            return {"url": "low", "qn": 250}
        return None

    chunks = []
    async for chunk in iter_audio_with_quality(
        open_stream,
        {"url": "high", "qn": 10000},
        probe,
        recheck_seconds=0.01,
    ):
        chunks.append(chunk)

    assert chunks == [b"a", b"b"]
    assert opened == ["high", "low"]
    assert probe_calls == [10000]


async def test_iter_audio_retries_probe_until_lower_quality_appears():
    opened = []
    probe_calls = []

    async def open_stream(url):
        opened.append(url)
        if url == "high":
            wait_event = asyncio.Event()
            stream = StoppableStream([b"a"], wait_event=wait_event)
            return stream, wait_event.set
        return StoppableStream([b"b"]), lambda: None

    async def probe(current_qn):
        probe_calls.append(current_qn)
        if len(probe_calls) < 3:
            return None
        return {"url": "low", "qn": 250}

    async for _chunk in iter_audio_with_quality(
        open_stream,
        {"url": "high", "qn": 10000},
        probe,
        recheck_seconds=0.01,
    ):
        pass

    assert opened == ["high", "low"]
    assert probe_calls == [10000, 10000, 10000]


async def test_iter_audio_does_not_probe_already_low_quality():
    opened = []
    probe_calls = []

    async def open_stream(url):
        opened.append(url)
        return StoppableStream([b"a"]), lambda: None

    async def probe(current_qn):
        probe_calls.append(current_qn)
        return {"url": "even_lower", "qn": 150}

    chunks = []
    async for chunk in iter_audio_with_quality(
        open_stream,
        {"url": "low", "qn": 250},
        probe,
        recheck_seconds=0.01,
    ):
        chunks.append(chunk)

    assert chunks == [b"a"]
    assert opened == ["low"]
    assert probe_calls == []


async def test_iter_audio_quality_recheck_can_be_disabled():
    opened = []
    probe_calls = []

    async def open_stream(url):
        opened.append(url)
        return StoppableStream([b"a"]), lambda: None

    async def probe(current_qn):
        probe_calls.append(current_qn)
        return {"url": "low", "qn": 250}

    chunks = []
    async for chunk in iter_audio_with_quality(
        open_stream,
        {"url": "high", "qn": 10000},
        probe,
        recheck_seconds=0,
    ):
        chunks.append(chunk)

    assert chunks == [b"a"]
    assert opened == ["high"]
    assert probe_calls == []


class FakeStdout:
    def __init__(self, data):
        self.data = data

    async def readexactly(self, n):
        if not self.data:
            raise asyncio.IncompleteReadError(b"", n)
        chunk = self.data[:n]
        self.data = self.data[n:]
        if len(chunk) < n:
            raise asyncio.IncompleteReadError(chunk, n)
        return chunk


class FakeProc:
    def __init__(self, data):
        self.stdout = FakeStdout(data)


async def test_iter_pcm_chunks_yields_sizes_and_partial():
    proc = FakeProc(b"abcdefghij")
    chunks = [chunk async for chunk in iter_pcm_chunks(proc, 4)]
    assert chunks == [b"abcd", b"efgh", b"ij"]


def test_resolve_ffmpeg_prefers_config(tmp_path):
    exe = tmp_path / "ffmpeg.exe"
    exe.write_bytes(b"")
    assert resolve_ffmpeg({"ffmpeg_path": str(exe)}) == str(exe)


def test_resolve_ffmpeg_uses_managed_version(monkeypatch, tmp_path):
    exe = tmp_path / "ffmpeg.exe"
    exe.write_bytes(b"")
    monkeypatch.setattr(
        "src.stream_source.managed_ffmpeg", lambda: str(exe)
    )
    assert resolve_ffmpeg({}) == str(exe)


def test_log_quality_includes_protocol_and_format(caplog):
    stream = {
        "qn": 250,
        "width": 1280,
        "height": 720,
        "codec": "avc",
        "protocol": "http_hls",
        "format": "fmp4",
        "host": "example.bilivideo.com",
        "hosts": ["example.bilivideo.com"],
    }
    with caplog.at_level(logging.INFO):
        _log_quality(stream)
    assert "http_hls/fmp4" in caplog.text


def test_log_quality_marks_missing_protocol(caplog):
    stream = {
        "qn": 250,
        "width": 1280,
        "height": 720,
        "codec": "avc",
        "host": "example.bilivideo.com",
        "hosts": ["example.bilivideo.com"],
    }
    with caplog.at_level(logging.INFO):
        _log_quality(stream)
    assert "?/?" in caplog.text


def test_parse_ffmpeg_version_uses_first_line():
    text = "ffmpeg version 7.1.3 Copyright (c) 2000-2025\nbuilt with gcc\n"
    assert parse_ffmpeg_version(text) == "ffmpeg version 7.1.3 Copyright (c) 2000-2025"


def test_parse_ffmpeg_version_handles_empty_output():
    assert parse_ffmpeg_version("") == "未知版本"
