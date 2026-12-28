# -*- coding: utf-8 -*-
"""开发打包辅助脚本：一次性拉取两个内置 ONNX 模型到 assets/voice_filter 并做推理校验。"""

from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

import numpy as np

CODE_DIR = Path(__file__).resolve().parents[1]
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from src.voice_filter import (  # noqa: E402
    BUNDLED_MODEL_REL,
    DENOISER_FILENAME,
    SPEAKER_FILENAME,
)

MODELS = [
    {
        "name": "GTCRN 16kHz 实时人声分离模型",
        "filename": DENOISER_FILENAME,
        "min_bytes": 400_000,
        "urls": [
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/speech-enhancement-models/gtcrn_simple.onnx",
            "https://gh-proxy.com/https://github.com/k2-fsa/sherpa-onnx/releases/download/speech-enhancement-models/gtcrn_simple.onnx",
            "https://hf-mirror.com/bitsydarel/gtcrn-onnx/resolve/main/gtcrn_simple.onnx",
            "https://huggingface.co/bitsydarel/gtcrn-onnx/resolve/main/gtcrn_simple.onnx",
        ],
    },
    {
        "name": "3D-Speaker CAM++ 声纹识别模型",
        "filename": SPEAKER_FILENAME,
        "min_bytes": 20_000_000,
        "urls": [
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
            "https://gh-proxy.com/https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
            "https://hf-mirror.com/bitsydarel/campplus-onnx/resolve/main/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
            "https://huggingface.co/bitsydarel/campplus-onnx/resolve/main/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
        ],
    },
]


def _fetch_one(item: dict, dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / item["filename"]
    if target.is_file() and target.stat().st_size >= item["min_bytes"]:
        print(
            f"[已就绪] {target} ({target.stat().st_size / (1024 * 1024):.2f} MB)"
        )
        return target
    tmp = target.with_name(target.name + ".part")
    for url in item["urls"]:
        print(f"[下载] {item['name']}\n  <- {url}")
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "BiliLiveAutoTL-Builder/1.2"}
            )
            with urllib.request.urlopen(req, timeout=60) as resp, open(
                tmp, "wb"
            ) as out:
                while True:
                    buf = resp.read(128 * 1024)
                    if not buf:
                        break
                    out.write(buf)
            size = tmp.stat().st_size
            if size < item["min_bytes"]:
                raise ValueError(f"下载大小异常（{size} bytes）")
            with open(tmp, "rb") as fp:
                head = fp.read(64)
            if head.lstrip().startswith((b"<!DOCTYPE", b"<html", b"<HTML")):
                raise ValueError("返回内容为 HTML 而非 ONNX 二进制模型")
            tmp.replace(target)
            print(
                f"[完成] {target} ({size / (1024 * 1024):.2f} MB)"
            )
            return target
        except Exception as exc:
            print(f"  源失败：{exc}")
            try:
                tmp.unlink()
            except OSError:
                pass
    raise RuntimeError(f"所有镜像源均无法下载模型：{item['filename']}")


def _verify_inference(den_path: Path, spk_path: Path) -> None:
    try:
        import sherpa_onnx
    except ImportError:
        print("[提示] 当前 Python 环境尚未安装 sherpa-onnx，跳过加载自检")
        return
    model_cfg = sherpa_onnx.OfflineSpeechDenoiserModelConfig(
        gtcrn=sherpa_onnx.OfflineSpeechDenoiserGtcrnModelConfig(
            model=str(den_path)
        ),
        num_threads=1,
        provider="cpu",
    )
    den_cfg = sherpa_onnx.OfflineSpeechDenoiserConfig(model=model_cfg)
    denoiser = sherpa_onnx.OfflineSpeechDenoiser(den_cfg)
    dummy = np.sin(np.linspace(0, 100, 16000)).astype(np.float32) * 0.1
    den_out = denoiser(dummy, 16000)
    assert len(den_out.samples) > 0
    online_note = "流式降噪不可用（使用离线重叠窗回退）"
    if hasattr(sherpa_onnx, "OnlineSpeechDenoiser"):
        try:
            try:
                on_cfg = sherpa_onnx.OnlineSpeechDenoiserConfig(
                    model=model_cfg
                )
            except TypeError:
                on_cfg = sherpa_onnx.OnlineSpeechDenoiserConfig()
                on_cfg.model.gtcrn.model = str(den_path)
                on_cfg.model.num_threads = 1
                on_cfg.model.provider = "cpu"
            online = sherpa_onnx.OnlineSpeechDenoiser(on_cfg)
            run_fn = getattr(online, "run", online)
            on_out = run_fn(dummy, 16000)
            assert len(on_out.samples) > 0
            online_note = "流式降噪可用"
        except Exception as exc:
            online_note = f"流式降噪不可用（使用离线重叠窗回退）：{exc}"
    spk_cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
        model=str(spk_path), num_threads=1, provider="cpu"
    )
    extractor = sherpa_onnx.SpeakerEmbeddingExtractor(spk_cfg)
    stream = extractor.create_stream()
    stream.accept_waveform(sample_rate=16000, waveform=dummy.tolist())
    stream.input_finished()
    assert extractor.is_ready(stream)
    emb = extractor.compute(stream)
    assert len(emb) > 32
    print(
        f"[推理自检通过] GTCRN 输出 {len(den_out.samples)} 采样点，"
        f"{online_note}，CAM++ 声纹维度 {len(emb)}"
    )


def main() -> int:
    dest = CODE_DIR / BUNDLED_MODEL_REL
    den = _fetch_one(MODELS[0], dest)
    spk = _fetch_one(MODELS[1], dest)
    _verify_inference(den, spk)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
