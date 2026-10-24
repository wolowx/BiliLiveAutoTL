# -*- coding: utf-8 -*-
"""测量当前直播间的底噪/人声电平，给出增益和自适应灵敏度建议。

用法：
    .venv\\Scripts\\python.exe tools\\audio_probe.py
    .venv\\Scripts\\python.exe tools\\audio_probe.py --seconds 20 --save data\\probe.wav
    .venv\\Scripts\\python.exe tools\\audio_probe.py --json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import load_config  # noqa: E402
from src.login import ensure_login  # noqa: E402
from src.stream_source import (  # noqa: E402
    build_ffmpeg_cmd,
    get_audio_url,
    resolve_ffmpeg,
)


def apply_overrides(
    cfg: dict, room: int | None = None, gain_db: float | None = None
) -> dict:
    """让测量使用设置窗口里尚未保存的房间/增益。"""
    if room is not None:
        if room <= 0:
            raise ValueError("直播间号必须是正整数")
        cfg["room_id"] = room
    if gain_db is not None:
        if not -30 <= gain_db <= 30:
            raise ValueError("音量增益必须在 -30~30 dB 之间")
        cfg["audio"]["gain_db"] = gain_db
    return cfg


async def record_pcm(cfg: dict, seconds: int) -> bytes:
    from bilibili_api import live

    cred = await ensure_login(cfg, None, interactive=False)
    room = live.LiveRoom(room_display_id=cfg["room_id"], credential=cred)
    url = await get_audio_url(room, cred)
    ffmpeg = resolve_ffmpeg(cfg)
    cmd = build_ffmpeg_cmd(ffmpeg, url, cfg["audio"])
    cmd[-1:-1] = ["-t", str(seconds)]
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=seconds + 30,
        check=False,
    )
    if not proc.stdout:
        raise RuntimeError("没有录到音频：可能未开播，或拉流失败")
    return proc.stdout


def analyze(pcm: bytes, cfg: dict, seconds: int) -> dict:
    sr = int(cfg["audio"]["sample_rate"])
    audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
    frame = max(1, int(sr * 0.03))
    frames = len(audio) // frame
    if not frames:
        raise RuntimeError("录到的音频太短")
    rms = np.array(
        [
            np.sqrt(np.mean(audio[i * frame:(i + 1) * frame] ** 2))
            for i in range(frames)
        ]
    )
    db = 20 * np.log10(np.maximum(rms, 1e-9))
    percentiles = {
        str(p): round(float(np.percentile(db, p)), 1)
        for p in (5, 10, 20, 50, 80, 90, 95, 99)
    }
    noise = percentiles["20"]
    speech = percentiles["90"]
    peak = 20 * math.log10(max(float(np.max(np.abs(audio))), 1e-9))
    current_gain = float(cfg["audio"].get("gain_db", 0.0))
    # 目标：人声 90 分位约 -18 dBFS，同时给峰值留 1 dB 余量。
    desired_delta = -18.0 - speech
    headroom_delta = -1.0 - peak
    delta = min(desired_delta, headroom_delta)
    gain = int(round(current_gain + delta))
    gain = max(-30, min(30, gain))
    margin = int(round((speech - noise) / 2.0))
    margin = max(4, min(10, margin))
    return {
        "ok": True,
        "room_id": cfg["room_id"],
        "seconds": round(len(audio) / sr, 2),
        "requested_seconds": seconds,
        "percentiles_dbfs": percentiles,
        "noise_floor_dbfs": noise,
        "speech_level_dbfs": speech,
        "peak_dbfs": round(float(peak), 1),
        "recommended_gain_db": gain,
        "recommended_margin_db": margin,
        "recommended_floor_dbfs": -55,
        "gain_limited_by_peak": headroom_delta < desired_delta,
        "current": {
            "gain_db": float(cfg["audio"].get("gain_db", 0.0)),
            "vad_mode": str(cfg["vad"].get("mode", "adaptive")),
            "noise_margin_db": float(cfg["vad"].get("noise_margin_db", 5.0)),
            "absolute_floor_dbfs": float(
                cfg["vad"].get("absolute_floor_dbfs", -55.0)
            ),
        },
    }


def print_report(result: dict) -> None:
    p = result["percentiles_dbfs"]
    current = result["current"]
    print()
    print(
        f"房间 {result.get('room_id', '-')}，"
        f"录制 {result['seconds']:.1f} 秒"
    )
    print(f"底噪（20 分位）: {result['noise_floor_dbfs']:.1f} dBFS")
    print(f"人声（90 分位）: {result['speech_level_dbfs']:.1f} dBFS")
    print(f"峰值: {result['peak_dbfs']:.1f} dBFS")
    print(
        "电平分布: "
        + "  ".join(f"p{k}={v:.1f}" for k, v in p.items())
    )
    print()
    print("建议设置：")
    print(
        f"  音量增益 = {result['recommended_gain_db']} dB"
        f"（当前 {current['gain_db']:g} dB）"
    )
    print(f"  阈值模式 = 自适应")
    print(f"  自适应灵敏度 = {result['recommended_margin_db']} dB")
    print(f"  绝对静音门限 = {result['recommended_floor_dbfs']} dBFS")
    if result.get("gain_limited_by_peak"):
        print("  注意：峰值余量不足，增益已被限制；不要为了更响而盲目加增益。")
    print()
    print(
        "当前设置："
        f"增益 {current['gain_db']:g} dB，"
        f"模式 {current['vad_mode']}，"
        f"灵敏度 {current['noise_margin_db']:g} dB，"
        f"门限 {current['absolute_floor_dbfs']:g} dBFS"
    )
    print("把上面的值填进 DanmakuBot.bat 打开的设置窗口“识别”页即可。")
    print()


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="测量直播间音频电平")
    parser.add_argument(
        "--seconds",
        type=int,
        default=30,
        help="录制秒数（10~300，默认 30）",
    )
    parser.add_argument("--room", type=int, help="覆盖设置文件里的直播间号")
    parser.add_argument("--gain-db", type=float, help="覆盖设置文件里的音量增益")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--save", type=Path, default=None)
    args = parser.parse_args()
    seconds = max(10, min(300, args.seconds))

    try:
        cfg = apply_overrides(
            load_config(ROOT), room=args.room, gain_db=args.gain_db
        )
        pcm = asyncio.run(record_pcm(cfg, seconds))
        result = analyze(pcm, cfg, seconds)
    except Exception as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        else:
            print(f"测量失败: {exc}")
        return 1

    if args.save:
        path = args.save if args.save.is_absolute() else ROOT / args.save
        path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(int(cfg["audio"]["sample_rate"]))
            w.writeframes(pcm)
        result["saved"] = str(path)

    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print_report(result)
        if args.save:
            print(f"录音已保存: {result['saved']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
