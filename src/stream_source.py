# -*- coding: utf-8 -*-
"""直播流取址与 ffmpeg 音频读取。"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import subprocess
from typing import AsyncIterator
from urllib.parse import urlparse

from src.components import managed_ffmpeg

log = logging.getLogger("autotl.stream")

_STREAM_URL_RE = re.compile(r"https?://[^\s|]+")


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
    managed = managed_ffmpeg()
    if managed:
        return managed
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise StreamError(
            "找不到 ffmpeg：请安装 imageio-ffmpeg，或在 config.ffmpeg_path 指定路径"
        ) from exc


def parse_ffmpeg_version(output: str) -> str:
    lines = (output or "").strip().splitlines()
    return lines[0].strip() if lines else "未知版本"


def ffmpeg_version(ffmpeg: str) -> str:
    """读取 ffmpeg -version 第一行；失败时返回未知版本。"""
    kwargs = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": 5,
        "check": False,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run([ffmpeg, "-version"], **kwargs)
    except Exception:
        return "未知版本"
    return parse_ffmpeg_version(proc.stdout)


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


def _codec_url(codec: dict) -> str | None:
    base = codec.get("base_url") or codec.get("baseUrl")
    if not isinstance(base, str) or not base:
        return None
    if base.startswith("http"):
        return base
    url_info = codec.get("url_info") or []
    if url_info and isinstance(url_info[0], dict):
        host = url_info[0].get("host") or ""
        extra = url_info[0].get("extra") or ""
        return f"{host}{base}{extra}"
    return base


def _codec_hosts(codec: dict) -> list[str]:
    hosts: list[str] = []
    for entry in codec.get("url_info") or []:
        if not isinstance(entry, dict):
            continue
        host = entry.get("host")
        if not isinstance(host, str) or not host:
            continue
        name = urlparse(host).hostname or host
        if name not in hosts:
            hosts.append(name)
    return hosts


def _find_stream(info: dict) -> dict | None:
    """选清晰度最低的流；同清晰度优先 FLV/AVC，减少 ffmpeg 兼容问题。"""
    candidates: list[dict] = []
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
            protocol = str(stream.get("protocol_name") or "")
            for fmt in stream.get("format") or []:
                if not isinstance(fmt, dict):
                    continue
                format_name = str(fmt.get("format_name") or "")
                for codec in fmt.get("codec") or []:
                    if not isinstance(codec, dict):
                        continue
                    url = _codec_url(codec)
                    if not url:
                        continue
                    qn = codec.get("current_qn")
                    if isinstance(qn, bool) or not isinstance(qn, int):
                        qn = None
                    accept = [
                        value
                        for value in (codec.get("accept_qn") or [])
                        if isinstance(value, int) and not isinstance(value, bool)
                    ]
                    media = codec.get("media_info") or {}
                    hosts = _codec_hosts(codec)
                    url_host = urlparse(url).hostname or ""
                    if not hosts and url_host:
                        hosts = [url_host]
                    candidates.append(
                        {
                            "url": url,
                            "host": hosts[0] if hosts else "",
                            "hosts": hosts,
                            "qn": qn,
                            "accept_qn": accept,
                            "width": media.get("width"),
                            "height": media.get("height"),
                            "protocol": protocol,
                            "format": format_name,
                            "codec": str(codec.get("codec_name") or ""),
                        }
                    )

    if candidates:
        def sort_key(item: dict):
            qn = item["qn"] if item["qn"] is not None else 10**9
            is_flv = item["protocol"] == "http_stream" and item["format"] == "flv"
            is_avc = item["codec"] == "avc"
            return (qn, 0 if is_flv else 1, 0 if is_avc else 1)

        return min(candidates, key=sort_key)

    for item in _walk(info):
        for key in ("url", "play_url"):
            value = item.get(key)
            if isinstance(value, str) and value.startswith("http"):
                host = urlparse(value).hostname or ""
                return {
                    "url": value,
                    "host": host,
                    "hosts": [host] if host else [],
                    "qn": None,
                    "accept_qn": [],
                    "width": None,
                    "height": None,
                    "protocol": "",
                    "format": "",
                    "codec": "",
                }
    return None


def _find_stream_url(info: dict) -> str | None:
    stream = _find_stream(info)
    return stream["url"] if stream else None


def _can_use_lower_quality(stream: dict) -> bool:
    qn = stream.get("qn")
    if not isinstance(qn, int):
        return False
    return any(value < qn for value in stream.get("accept_qn") or [])


def _stream_metadata_ready(stream: dict) -> bool:
    """开播瞬间接口可能先返回 qn=10000 但没有分辨率/码率信息，此时 URL 常 404。"""
    if stream.get("qn") == 10000 and not (
        stream.get("width") and stream.get("height")
    ):
        return False
    return True


def _log_quality(stream: dict) -> None:
    host = stream.get("host") or "未知"
    hosts = stream.get("hosts") or []
    host_text = f"host={host}"
    if len(hosts) > 1:
        host_text += f"，备用={','.join(hosts[1:])}"
    qn = stream.get("qn")
    if qn is None:
        log.info("拉流清晰度：接口未标注（%s）", host_text)
        return
    width = stream.get("width")
    height = stream.get("height")
    size = f"{width}x{height}" if width and height else "未知分辨率"
    log.info(
        "拉流清晰度：qn=%s（%s，%s，%s/%s，%s）",
        qn,
        size,
        stream.get("codec") or "?",
        stream.get("protocol") or "?",
        stream.get("format") or "?",
        host_text,
    )


def redact_stream_urls(text: str) -> str:
    return _STREAM_URL_RE.sub("<url>", text or "")


async def collect_stderr_tail(stderr, tail: list[str], max_lines: int = 30) -> None:
    """持续读取 ffmpeg stderr，只保留最后几行；URL 会脱敏。"""
    max_lines = max(1, int(max_lines))
    while True:
        line = await stderr.readline()
        if not line:
            return
        if isinstance(line, bytes):
            text = line.decode("utf-8", errors="replace")
        else:
            text = str(line)
        text = redact_stream_urls(text.strip())[:300]
        if not text:
            continue
        tail.append(text)
        if len(tail) > max_lines:
            del tail[:-max_lines]


def format_stderr_tail(lines: list[str]) -> str:
    return " | ".join(str(line) for line in lines if line)


async def get_audio_stream(
    room,
    credential,
    *,
    sleep=asyncio.sleep,
    quality_retries: int = 30,
    quality_retry_delay: float = 2.0,
) -> dict:
    """从 LiveRoom 的播放信息里取音频地址和清晰度信息。

    返回 dict：至少含 ``url``，FLV/HLS 流还会含 ``qn``/``accept_qn``/
    ``width``/``height`` 等字段，供后续清晰度复查使用。

    优先新版 v2 接口：老接口 ``get_room_play_info`` 在部分房间只返回
    ``play_url=None``（2026-10-20 正式房间实测），v2 才会给出 playurl_info。

    主播刚开播时 B 站可能还没生成低清晰度，v2 会先返回原画；这里会短暂
    重试几次，等低清晰度就绪后再开始拉流，避免整场都按原画下载视频。
    """
    v2 = getattr(room, "get_room_play_info_v2", None)
    if callable(v2):
        # 只取音频，但 B 站这个接口没有纯音频流；请求最低画质，
        # 视频仍会被 ffmpeg 丢弃，音频码率不变。
        from bilibili_api.live import ScreenResolution

        stream = None
        for attempt in range(max(0, int(quality_retries)) + 1):
            try:
                try:
                    info = await asyncio.wait_for(
                        v2(live_qn=ScreenResolution.FLUENCY),
                        timeout=20.0,
                    )
                except TypeError:
                    # 兼容旧版 bilibili-api 不支持 live_qn 参数。
                    info = await asyncio.wait_for(v2(), timeout=20.0)
            except Exception as exc:
                log.warning("v2 拉流接口失败：%s", exc)
                break

            if isinstance(info, dict):
                dash_url = _find_dash_url(info)
                if dash_url:
                    log.info("拉流方式：DASH 音频")
                    return {
                        "url": dash_url,
                        "host": "",
                        "hosts": [],
                        "qn": None,
                        "accept_qn": [],
                        "width": None,
                        "height": None,
                        "protocol": "dash",
                        "format": "",
                        "codec": "",
                    }
                candidate = _find_stream(info)
                if candidate is not None:
                    stream = candidate
                    metadata_ready = _stream_metadata_ready(candidate)
                    if metadata_ready and not _can_use_lower_quality(candidate):
                        break
                    if attempt >= max(0, int(quality_retries)):
                        break
                    if not metadata_ready:
                        log.info(
                            "直播流信息还没就绪（当前 qn=%s，分辨率未知），"
                            "%.0f 秒后重试（%d/%d）",
                            candidate.get("qn"),
                            quality_retry_delay,
                            attempt + 1,
                            max(0, int(quality_retries)),
                        )
                    else:
                        log.info(
                            "B站低清晰度还没就绪（当前 qn=%s），"
                            "%.0f 秒后重试（%d/%d）",
                            candidate.get("qn"),
                            quality_retry_delay,
                            attempt + 1,
                            max(0, int(quality_retries)),
                        )
                    await sleep(quality_retry_delay)
                    continue

            if attempt >= max(0, int(quality_retries)):
                break
            log.info(
                "直播流还没就绪，%.0f 秒后重试（%d/%d）",
                quality_retry_delay,
                attempt + 1,
                max(0, int(quality_retries)),
            )
            await sleep(quality_retry_delay)

        if stream is not None:
            _log_quality(stream)
            if not _stream_metadata_ready(stream) or _can_use_lower_quality(stream):
                log.warning(
                    "多次重试后流信息仍不完整（qn=%s）；先用当前流，"
                    "断线重连时会再试",
                    stream.get("qn"),
                )
            return stream

    try:
        info = await asyncio.wait_for(
            room.get_room_play_info(), timeout=20.0
        )
    except Exception as exc:
        raise StreamError(f"获取直播流地址失败: {exc}") from exc
    if not isinstance(info, dict):
        raise StreamError("直播流地址返回格式错误")

    url = _find_dash_url(info) or _find_stream_url(info)
    if not url:
        raise StreamError("没有找到可用的直播流地址（可能未开播或需要登录）")
    log.warning("使用旧接口播放地址，无法指定清晰度，带宽可能偏高")
    return {
        "url": url,
        "host": urlparse(url).hostname or "",
        "hosts": [],
        "qn": None,
        "accept_qn": [],
        "width": None,
        "height": None,
        "protocol": "",
        "format": "",
        "codec": "",
    }


async def get_audio_url(
    room,
    credential,
    *,
    sleep=asyncio.sleep,
    quality_retries: int = 30,
    quality_retry_delay: float = 2.0,
) -> str:
    stream = await get_audio_stream(
        room,
        credential,
        sleep=sleep,
        quality_retries=quality_retries,
        quality_retry_delay=quality_retry_delay,
    )
    return stream["url"]


def _can_watch_quality(qn) -> bool:
    return (
        isinstance(qn, int)
        and not isinstance(qn, bool)
        and qn >= 10000
    )


async def get_lower_quality_stream(
    room, credential, current_qn
) -> dict | None:
    """复查一次是否有比 current_qn 更低的清晰度；失败/没有就返回 None。"""
    if not _can_watch_quality(current_qn):
        return None
    v2 = getattr(room, "get_room_play_info_v2", None)
    if not callable(v2):
        return None
    from bilibili_api.live import ScreenResolution

    try:
        try:
            info = await v2(live_qn=ScreenResolution.FLUENCY)
        except TypeError:
            info = await v2()
    except Exception as exc:
        log.debug("清晰度复查失败：%s", exc)
        return None
    if not isinstance(info, dict) or _find_dash_url(info):
        return None
    candidate = _find_stream(info)
    if candidate is None or not _stream_metadata_ready(candidate):
        return None
    qn = candidate.get("qn")
    if not isinstance(qn, int) or isinstance(qn, bool):
        return None
    if qn >= current_qn:
        return None
    return candidate


async def iter_audio_with_quality(
    open_stream,
    initial_stream: dict,
    probe_lower,
    *,
    recheck_seconds: float,
):
    """边拉音频边复查清晰度；发现更低清晰度时主动切换 ffmpeg。"""
    interval = float(recheck_seconds or 0)
    current = dict(initial_stream)
    while True:
        iterator, stop = await open_stream(current["url"])
        upgrade = None
        watcher = None

        if interval > 0 and _can_watch_quality(current.get("qn")):
            async def watch(qn=current.get("qn")):
                nonlocal upgrade
                while True:
                    await asyncio.sleep(interval)
                    found = await probe_lower(qn)
                    if found:
                        upgrade = found
                        stop()
                        return

            watcher = asyncio.create_task(watch())

        try:
            try:
                async for chunk in iterator:
                    yield chunk
            except Exception:
                if upgrade is None:
                    raise
        finally:
            if watcher is not None:
                watcher.cancel()
                with contextlib.suppress(
                    asyncio.CancelledError, Exception
                ):
                    await watcher
            aclose = getattr(iterator, "aclose", None)
            if aclose is not None:
                with contextlib.suppress(Exception):
                    await aclose()

        if upgrade is None:
            return
        old_qn = current.get("qn")
        current = dict(upgrade)
        log.info(
            "检测到更低清晰度 qn=%s，从 qn=%s 切换",
            current.get("qn"),
            old_qn,
        )
