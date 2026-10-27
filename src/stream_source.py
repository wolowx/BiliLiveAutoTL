# -*- coding: utf-8 -*-
"""直播流取址与 ffmpeg 音频读取。"""

from __future__ import annotations

import asyncio
from typing import AsyncIterator


class StreamError(Exception):
    pass


# B站 CDN 会拒绝不带 Referer/UA 的请求（实测 403）；这两个头对所有直播间通用。
_HTTP_HEADERS = (
    "Referer: https://live.bilibili.com/\r\n"
    "User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36\r\n"
)


def resolve_ffmpeg(cfg: dict) -> str:
    path = str((cfg or {}).get("ffmpeg_path") or "").strip()
    if path:
        return path
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise StreamError(
            "找不到 ffmpeg：请安装 imageio-ffmpeg，或在 config.ffmpeg_path 指定路径"
        ) from exc


def build_ffmpeg_cmd(ffmpeg: str, url: str, audio_cfg: dict) -> list[str]:
    audio_cfg = audio_cfg or {}
    sample_rate = int(audio_cfg.get("sample_rate", 16000))
    channels = int(audio_cfg.get("channels", 1))
    low_latency = bool(audio_cfg.get("low_latency", True))
    gain_db = float(audio_cfg.get("gain_db", 0.0) or 0.0)

    cmd = [ffmpeg, "-hide_banner", "-loglevel", "warning", "-nostdin"]
    if low_latency:
        # 不要用 probesize=32/analyzeduration=0：FLV 会因帧数不足直接
        # “Output file does not contain any stream”（2026-10-20 实测）。
        cmd += ["-fflags", "nobuffer", "-flags", "low_delay"]
    cmd += ["-headers", _HTTP_HEADERS, "-i", url, "-vn"]
    if gain_db:
        # 原始流通常比播放器 AGC 后的声音小；固定增益 + 限幅，
        # 不改变语音与 BGM 的相对电平，也不会增加延迟。
        cmd += [
            "-af",
            (
                f"volume={gain_db:g}dB,"
                "alimiter=limit=0.95:latency=1:level=0"
            ),
        ]
    cmd += [
        "-ac",
        str(channels),
        "-ar",
        str(sample_rate),
        "-f",
        "s16le",
        "-acodec",
        "pcm_s16le",
        "pipe:1",
    ]
    return cmd


async def iter_pcm_chunks(
    proc: asyncio.subprocess.Process, chunk_bytes: int
) -> AsyncIterator[bytes]:
    stdout = proc.stdout
    if stdout is None:
        return
    while True:
        try:
            chunk = await stdout.readexactly(chunk_bytes)
        except asyncio.IncompleteReadError as exc:
            if exc.partial:
                yield exc.partial
            return
        yield chunk


def _walk(obj):
    if isinstance(obj, dict):
        yield obj
        for value in obj.values():
            yield from _walk(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from _walk(value)


def _find_dash_url(info: dict) -> str | None:
    for item in _walk(info):
        dash = item.get("dash")
        if not isinstance(dash, dict):
            continue
        audio = dash.get("audio")
        if not isinstance(audio, list):
            continue
        for entry in audio:
            if isinstance(entry, dict):
                url = entry.get("base_url") or entry.get("baseUrl") or entry.get("url")
                if isinstance(url, str) and url:
                    return url
    return None


def _find_stream_url(info: dict) -> str | None:
    for item in _walk(info):
        playurl = item.get("playurl")
        if not isinstance(playurl, dict):
            continue
        streams = playurl.get("stream")
        if not isinstance(streams, list):
            continue
        for stream in streams:
            if not isinstance(stream, dict):
                continue
            for fmt in stream.get("format") or []:
                if not isinstance(fmt, dict):
                    continue
                for codec in fmt.get("codec") or []:
                    if not isinstance(codec, dict):
                        continue
                    base = codec.get("base_url") or codec.get("baseUrl")
                    if not isinstance(base, str) or not base:
                        continue
                    if base.startswith("http"):
                        return base
                    url_info = codec.get("url_info") or []
                    if url_info and isinstance(url_info[0], dict):
                        host = url_info[0].get("host") or ""
                        extra = url_info[0].get("extra") or ""
                        return f"{host}{base}{extra}"
                    return base

    for item in _walk(info):
        for key in ("url", "play_url"):
            value = item.get(key)
            if isinstance(value, str) and value.startswith("http"):
                return value
    return None


async def get_audio_url(room, credential) -> str:
    """从 LiveRoom 的播放信息里取音频地址。

    优先新版 v2 接口：老接口 ``get_room_play_info`` 在部分房间只返回
    ``play_url=None``（2026-10-20 正式房间实测），v2 才会给出 playurl_info。
    """
    v2 = getattr(room, "get_room_play_info_v2", None)
    if callable(v2):
        try:
            # 只取音频，但 B 站这个接口没有纯音频流；请求最低画质，
            # 视频仍会被 ffmpeg 丢弃，音频码率不变，带宽可降约 80%。
            from bilibili_api.live import ScreenResolution

            info = await v2(live_qn=ScreenResolution.FLUENCY)
        except TypeError:
            try:
                info = await v2()
            except Exception:
                info = None
        except Exception:
            info = None
        if isinstance(info, dict):
            url = _find_dash_url(info) or _find_stream_url(info)
            if url:
                return url

    try:
        info = await room.get_room_play_info()
    except Exception as exc:
        raise StreamError(f"获取直播流地址失败: {exc}") from exc
    if not isinstance(info, dict):
        raise StreamError("直播流地址返回格式错误")

    url = _find_dash_url(info) or _find_stream_url(info)
    if not url:
        raise StreamError("没有找到可用的直播流地址（可能未开播或需要登录）")
    return url
