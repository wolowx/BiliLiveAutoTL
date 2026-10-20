# -*- coding: utf-8 -*-
"""人工验证 SenseVoice：读一个 16kHz 单声道 16-bit WAV，打印识别结果。

用法：
  .venv\\Scripts\\python.exe tools\\asr_smoke.py --wav sample.wav
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.asr_client import AsrClient, start_asr_worker  # noqa: E402

DEFAULT_PYTHON = r"E:\LiveTranslate\.venv\Scripts\python.exe"
DEFAULT_MODEL = r"E:\LiveTranslate\models\modelscope\models\iic--SenseVoiceSmall"


def read_wav(path: Path) -> bytes:
    with wave.open(str(path), "rb") as wav:
        if wav.getnchannels() != 1 or wav.getsampwidth() != 2:
            raise SystemExit("只支持单声道 16-bit WAV；请先用 ffmpeg 转成 16k mono s16le")
        if wav.getframerate() != 16000:
            raise SystemExit("采样率必须是 16000；请先用 ffmpeg 转成 16k mono s16le")
        return wav.readframes(wav.getnframes())


async def run(args) -> int:
    cfg = {
        "asr": {
            "python_path": args.python,
            "model_path": args.model,
            "device": args.device,
            "startup_timeout_seconds": 180,
        }
    }
    proc = start_asr_worker(cfg)
    try:
        client = AsrClient("127.0.0.1", proc.asr_port, timeout=60)
        text = await client.transcribe(read_wav(Path(args.wav)))
        print("识别结果：", text, flush=True)
        return 0 if text else 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--wav", required=True)
    parser.add_argument("--python", default=DEFAULT_PYTHON)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--device", default="cuda:0")
    args = parser.parse_args()
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main())
