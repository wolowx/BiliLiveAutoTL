# -*- coding: utf-8 -*-
"""SenseVoice ASR 子进程（用 LiveTranslate 的 venv 运行）。

协议：4 字节大端长度 + int16 PCM；0 长度 = ping。
响应：一行 JSON。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.asr_client import prepare_sensevoice_text  # noqa: E402


async def _handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, model):
    try:
        header = await reader.readexactly(4)
        size = struct.unpack(">I", header)[0]
        if size == 0:
            response = {"ok": True, "pong": True}
        else:
            import numpy as np

            pcm = await reader.readexactly(size)
            audio = np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768.0
            result = await asyncio.to_thread(
                model.generate,
                input=audio,
                language="ja",
                use_itn=True,
                batch_size_s=60,
            )
            text = ""
            if result:
                text = str(result[0].get("text") or "")
            text, language = prepare_sensevoice_text(text)
            response = {
                "ok": True,
                "text": text,
                "language": language or "ja",
            }
    except Exception as exc:
        response = {"ok": False, "error": str(exc)}

    try:
        writer.write(
            (json.dumps(response, ensure_ascii=False) + "\n").encode("utf-8")
        )
        await writer.drain()
    except Exception:
        pass
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass


def _resolve_model_path(model_path: str) -> str:
    """模型根目录可能是 ModelScope 的 iic--SenseVoiceSmall/，真正快照在 snapshots/ 下。"""
    path = Path(model_path)
    snapshots = path / "snapshots"
    if snapshots.is_dir():
        dirs = sorted(item for item in snapshots.iterdir() if item.is_dir())
        if dirs:
            return str(dirs[-1])
    return str(path)


async def _serve(args) -> None:
    from funasr import AutoModel

    model_path = _resolve_model_path(args.model)
    kwargs = {
        "model": model_path,
        "device": args.device,
        "disable_update": True,
        "trust_remote_code": True,
        "hub": "ms",
    }
    # 不用 fp16：FunASR 的 fbank 输出是 float32，直接 fp16 会和模型权重 dtype 不匹配。
    model = AutoModel(**kwargs)
    server = await asyncio.start_server(
        lambda r, w: _handle(r, w, model),
        "127.0.0.1",
        args.port,
    )
    port = server.sockets[0].getsockname()[1]
    print(f"READY {port}", flush=True)
    async with server:
        await server.serve_forever()


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--device", default="cuda:0")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()

    try:
        asyncio.run(_serve(args))
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
