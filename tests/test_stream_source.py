# -*- coding: utf-8 -*-
import asyncio

import pytest
from bilibili_api.live import ScreenResolution

from src.stream_source import (
    StreamError,
    build_ffmpeg_cmd,
    get_audio_url,
    iter_pcm_chunks,
    resolve_ffmpeg,
)


class FakeRoom:
    def __init__(self, info):
        self.info = info

    async def get_room_play_info(self):
        return self.info


class FakeRoomV2(FakeRoom):
    def __init__(self, v2_info=None, v1_info=None, v2_error=None):
        super().__init__(v1_info or {})
        self.v2_info = v2_info
        self.v2_error = v2_error
        self.v2_qn = None

    async def get_room_play_info_v2(self, live_qn=None):
        self.v2_qn = live_qn
        if self.v2_error is not None:
            raise self.v2_error
        return self.v2_info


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


async def test_get_audio_url_falls_back_to_v1_when_v2_fails():
    room = FakeRoomV2(
        v2_error=RuntimeError("v2 down"),
        v1_info={"play_url": "https://old.example/old.flv"},
    )
    assert await get_audio_url(room, None) == "https://old.example/old.flv"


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
