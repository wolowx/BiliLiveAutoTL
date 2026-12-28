# -*- coding: utf-8 -*-
"""主播声纹采集独立子进程入口（供设置窗口后台调用，也可命令行独立运行）。

注意：不导入 src.main，避免触发顶层控制台窗口跟踪器。
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Iterator

import numpy as np

CODE_DIR = Path(__file__).resolve().parents[1]
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from src.stream_source import (  # noqa: E402
    build_ffmpeg_cmd,
    get_audio_stream,
    resolve_ffmpeg,
)
from src.voiceprint_enroll import (  # noqa: E402
    VoiceprintEnroller,
    iter_system_audio_16k,
)


def _resolve_base_dir(code_dir: Path) -> Path:
    raw = str(os.environ.get("AUTOTL_BASE_DIR") or "").strip()
    if not raw:
        return Path(code_dir)
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = Path(code_dir) / path
    return path.resolve()


def _emit(payload: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False), flush=True)
        return
    kind = payload.get("type")
    if kind == "progress":
        hint = f"({payload['hint']})" if payload.get("hint") else ""
        print(
            f"\r已采集有效人声: {payload['collected_sec']:.1f}/"
            f"{payload['target_sec']:.1f}s | 电平: {payload['dbfs']:.1f} dBFS{hint} ",
            end="",
            flush=True,
        )
    elif payload.get("ok"):
        print(
            f"\n声纹采集完成：{payload['save_path']} "
            f"（有效人声 {payload['collected_seconds']}s，保留 {payload['used_segments']} 段）",
            flush=True,
        )
    else:
        print(f"\n声纹采集失败：{payload.get('error')}", flush=True)


def _load_optional_cfg(base_dir: Path) -> dict:
    for name in ("config.json", "config.example.json"):
        path = base_dir / name
        if path.is_file():
            try:
                return json.loads(path.read_text(encoding="utf-8-sig"))
            except Exception:
                pass
    return {}


async def _resolve_live_stream_url(
    base_dir: Path, room_id: int, cfg: dict
) -> str:
    from bilibili_api import live

    cred = None
    try:
        from src.login import ensure_login
        from src.notifier import Notifier

        cred = await ensure_login(
            cfg,
            Notifier({"notify": {"enabled": False}}),
            interactive=False,
            base_dir=base_dir,
        )
    except Exception:
        cred = None
    room = live.LiveRoom(room_display_id=int(room_id), credential=cred)
    try:
        info = await asyncio.wait_for(room.get_room_info(), timeout=10.0)
        room_info = (info or {}).get("room_info") if isinstance(info, dict) else None
        if isinstance(room_info, dict) and int(room_info.get("live_status") or 0) != 1:
            raise RuntimeError(
                f"直播间 {room_id} 当前未开播，请改用“录制电脑声音（录播/切片）”采集"
            )
    except RuntimeError:
        raise
    except Exception:
        pass
    stream = await get_audio_stream(
        room, cred, quality_retries=2, quality_retry_delay=1.0
    )
    return str(stream["url"])


def _iter_ffmpeg_pcm_16k(
    cmd: list[str], stop_event: threading.Event, chunk_ms: int = 100
) -> Iterator[np.ndarray]:
    kwargs: dict = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(cmd, **kwargs)
    bytes_per_chunk = int(16000 * (chunk_ms / 1000.0)) * 2
    try:
        assert proc.stdout is not None
        while not stop_event.is_set():
            buf = proc.stdout.read(bytes_per_chunk)
            if not buf:
                break
            yield (
                np.frombuffer(buf, dtype="<i2").astype(np.float32) / 32768.0
            )
    finally:
        with contextlib.suppress(Exception):
            proc.kill()
        with contextlib.suppress(Exception):
            proc.wait(timeout=3)


def _build_file_ffmpeg_cmd(ffmpeg: str, file_path: str) -> list[str]:
    return [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-i",
        file_path,
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-f",
        "s16le",
        "-acodec",
        "pcm_s16le",
        "pipe:1",
    ]


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="采集主播声纹档案")
    parser.add_argument(
        "--source", choices=("live", "system", "file"), required=True
    )
    parser.add_argument("--room", type=int, required=True)
    parser.add_argument("--seconds", type=float, default=15.0)
    parser.add_argument("--gain-db", type=float, default=0.0)
    parser.add_argument("--file", type=str, default="")
    parser.add_argument("--device", type=str, default="")
    parser.add_argument("--base-dir", type=str, default="")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    base_dir = (
        Path(args.base_dir).resolve()
        if args.base_dir
        else _resolve_base_dir(CODE_DIR)
    )
    stop_event = threading.Event()
    last_emit = [0.0]

    def on_progress(
        collected: float, target: float, dbfs: float, hint: str
    ) -> None:
        now = time.monotonic()
        if now - last_emit[0] < 0.25 and collected < target:
            return
        last_emit[0] = now
        _emit(
            {
                "type": "progress",
                "collected_sec": round(collected, 2),
                "target_sec": round(target, 1),
                "dbfs": round(dbfs, 1),
                "hint": hint,
            },
            args.json,
        )

    try:
        enroller = VoiceprintEnroller(base_dir)
        cfg = _load_optional_cfg(base_dir)
        if args.source == "system":
            audio_iter = iter_system_audio_16k(
                stop_event,
                device_name=args.device or None,
                chunk_ms=100,
            )
        elif args.source == "live":
            ffmpeg = resolve_ffmpeg(cfg)
            url = asyncio.run(
                _resolve_live_stream_url(base_dir, args.room, cfg)
            )
            audio_cfg = {
                "sample_rate": 16000,
                "channels": 1,
                "low_latency": True,
                "gain_db": float(args.gain_db),
            }
            cmd = build_ffmpeg_cmd(ffmpeg, url, audio_cfg)
            audio_iter = _iter_ffmpeg_pcm_16k(cmd, stop_event)
        else:
            file_path = Path(args.file)
            if not file_path.is_file():
                raise FileNotFoundError(f"找不到音频文件：{file_path}")
            ffmpeg = resolve_ffmpeg(cfg)
            cmd = _build_file_ffmpeg_cmd(ffmpeg, str(file_path))
            audio_iter = _iter_ffmpeg_pcm_16k(cmd, stop_event)
        wall_limit = max(90.0, float(args.seconds) * 6.0)
        result = enroller.enroll_from_stream(
            args.room,
            audio_iter,
            stop_event,
            source=args.source,
            target_speech_sec=args.seconds,
            max_wall_seconds=wall_limit,
            on_progress=on_progress,
        )
        _emit(
            {
                "type": "result",
                "ok": True,
                "room_id": result.room_id,
                "save_path": str(result.save_path),
                "collected_seconds": result.collected_seconds,
                "used_segments": result.used_segments,
                "dropped_outliers": result.dropped_outliers,
                "source": result.source,
            },
            args.json,
        )
        return 0
    except Exception as exc:
        _emit(
            {
                "type": "result",
                "ok": False,
                "error": str(exc),
            },
            args.json,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
