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
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.asr_client import prepare_sensevoice_text  # noqa: E402

PROGRESS_PREFIX = "[ASR]"
LOAD_HEARTBEAT_SECONDS = 10.0


def _progress(message: str) -> None:
    print(f"{PROGRESS_PREFIX} {message}", flush=True)


def _resolve_device(requested: str, cuda_available) -> tuple[str, bool]:
    """解析实际推理设备；配置 cuda 但不可用时回退到 cpu。"""
    device = str(requested or "").strip() or "cpu"
    if device.lower().startswith("cuda"):
        try:
            available = bool(cuda_available())
        except Exception:
            available = False
        if not available:
            return "cpu", True
    return device, False


def _disable_funasr_state_deepcopy() -> None:
    """FunASR 加载权重时会 deepcopy 整个 state_dict（约多占 1GB 内存）。

    它只读取 src_state，从未修改，因此跳过 deepcopy 不影响加载结果，
    可以显著降低低内存机器加载模型时的内存压力和耗时。
    """
    try:
        import importlib

        loader = importlib.import_module(
            "funasr.train_utils.load_pretrained_model"
        )
    except Exception:
        return
    if getattr(loader, "_autotl_no_deepcopy", False):
        return

    class _NoDeepcopyCopy:
        _autotl_no_deepcopy = True

        @staticmethod
        def deepcopy(value):
            return value

    if hasattr(loader, "copy"):
        loader.copy = _NoDeepcopyCopy()
        try:
            loader._autotl_no_deepcopy = True
        except Exception:
            pass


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
    started = time.monotonic()
    stage = ["正在导入 PyTorch / FunASR"]
    stop_heartbeat = threading.Event()

    def set_stage(text: str) -> None:
        stage[0] = text
        _progress(f"{text}……")

    def heartbeat() -> None:
        while not stop_heartbeat.wait(LOAD_HEARTBEAT_SECONDS):
            _progress(
                f"{stage[0]}，已用时 {time.monotonic() - started:.0f} 秒……"
            )

    heartbeat_thread = threading.Thread(target=heartbeat, daemon=True)
    heartbeat_thread.start()
    try:
        _progress(f"{stage[0]}……")
        import_started = time.monotonic()
        try:
            import torch
        except OSError as exc:
            code = getattr(exc, "winerror", None)
            hint = ""
            if code in (126, 1114):
                hint = (
                    "（可能是 VC++ 运行库缺失或 PyTorch 与系统不兼容，"
                    "请在设置→组件页重新安装 ASR 运行时）"
                )
            _progress(f"导入 PyTorch 失败：{exc}{hint}")
            raise
        from funasr import AutoModel

        cuda_available = False
        try:
            cuda_available = bool(torch.cuda.is_available())
        except Exception:
            cuda_available = False
        _progress(
            f"导入完成（{time.monotonic() - import_started:.1f} 秒，"
            f"PyTorch {torch.__version__}，CUDA 可用：{cuda_available}）"
        )

        device, fell_back = _resolve_device(args.device, lambda: cuda_available)
        if fell_back:
            _progress(f"未检测到可用 CUDA，改用 CPU（配置设备：{args.device}）")
        model_path = _resolve_model_path(args.model)
        stage[0] = "正在加载语音模型"
        _progress(
            f"正在加载语音模型（设备：{device}，路径：{model_path}）……"
        )
        _disable_funasr_state_deepcopy()

        kwargs = {
            "model": model_path,
            "device": device,
            "disable_update": True,
            "trust_remote_code": True,
            "hub": "ms",
        }
        # 不用 fp16：FunASR 的 fbank 输出是 float32，直接 fp16 会和模型权重 dtype 不匹配。
        load_started = time.monotonic()
        try:
            model = AutoModel(**kwargs)
        finally:
            stop_heartbeat.set()
            heartbeat_thread.join(timeout=1.0)
        _progress(
            f"模型加载完成，用时 {time.monotonic() - load_started:.1f} 秒"
        )
        set_stage("正在启动识别服务")
    finally:
        stop_heartbeat.set()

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
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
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
