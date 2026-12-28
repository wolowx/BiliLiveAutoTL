# -*- coding: utf-8 -*-
"""主播声纹档案管理与双模式提纯建库（直播流直采 / Windows 系统扬声器内录）。"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator

import numpy as np

from src.system_audio import (  # noqa: F401  # re-export for CLI/tests
    iter_system_audio_16k,
    to_16k_mono_float32,
)
from src.voice_filter import (
    DENOISER_FILENAME,
    SPEAKER_FILENAME,
    resolve_bundled_model,
)

log = logging.getLogger("autotl.voiceprint_enroll")

# 回调参数：(已累计有效人声秒数, 目标秒数, 当前块dBFS, 状态提示文本)
ProgressCallback = Callable[[float, float, float, str], None]
_SOURCE_LABELS = {
    "live": "直播间直采",
    "system": "电脑声音(录播/切片)",
    "file": "本地音频文件",
}


@dataclass
class EnrollResult:
    room_id: int
    save_path: Path
    collected_seconds: float
    used_segments: int
    dropped_outliers: int
    source: str


def voiceprint_dir(base_dir: Path) -> Path:
    return Path(base_dir) / "data" / "voiceprints"


def voiceprint_path(base_dir: Path, room_id: int) -> Path:
    return voiceprint_dir(base_dir) / f"{int(room_id)}.npz"


def delete_voiceprint(base_dir: Path, room_id: int) -> bool:
    removed = False
    for suffix in (".npz", ".npy"):
        path = voiceprint_dir(base_dir) / f"{int(room_id)}{suffix}"
        try:
            path.unlink()
            removed = True
        except FileNotFoundError:
            pass
    return removed


def voiceprint_info(base_dir: Path, room_id: int) -> dict:
    """读取指定房间的声纹建库信息，供设置界面展示。"""
    room = int(room_id or 0)
    if room <= 0:
        return {"exists": False, "room_id": room, "mtime_ns": 0}
    npz_path = voiceprint_path(base_dir, room)
    npy_path = voiceprint_dir(base_dir) / f"{room}.npy"
    target = (
        npz_path
        if npz_path.is_file()
        else (npy_path if npy_path.is_file() else None)
    )
    if target is None:
        return {"exists": False, "room_id": room, "mtime_ns": 0}
    stat = target.stat()
    updated_text = datetime.fromtimestamp(stat.st_mtime).strftime(
        "%Y-%m-%d %H:%M"
    )
    seconds = 0.0
    segments = 0
    source = ""
    if target.suffix == ".npz":
        try:
            with np.load(target, allow_pickle=False) as data:
                if "collected_seconds" in data:
                    seconds = float(data["collected_seconds"])
                if "used_segments" in data:
                    segments = int(data["used_segments"])
                if "source" in data:
                    source = str(data["source"])
        except Exception:
            pass
    return {
        "exists": True,
        "room_id": room,
        "path": target,
        "mtime_ns": stat.st_mtime_ns,
        "updated_at": updated_text,
        "collected_seconds": seconds,
        "used_segments": segments,
        "source": _SOURCE_LABELS.get(source, source),
    }


class VoiceprintEnroller:
    """消费任意 16kHz 单声道音频流，累计有效人声、剔除离群杂音并生成双域声纹。"""

    def __init__(self, base_dir: Path, *, num_threads: int = 2):
        self.base_dir = Path(base_dir)
        self.sample_rate = 16000
        self.num_threads = max(1, int(num_threads))
        self.speaker_model = resolve_bundled_model(
            self.base_dir, SPEAKER_FILENAME
        )
        self.denoiser_model = resolve_bundled_model(
            self.base_dir, DENOISER_FILENAME
        )
        self._extractor = self._load_extractor()
        self._denoiser = self._load_optional_denoiser()

    def enroll_from_stream(
        self,
        room_id: int,
        audio_iter: Iterator[np.ndarray],
        stop_event: threading.Event,
        *,
        source: str = "live",
        target_speech_sec: float = 15.0,
        rms_threshold_dbfs: float = -38.0,
        max_wall_seconds: float = 120.0,
        on_progress: ProgressCallback | None = None,
    ) -> EnrollResult:
        room = int(room_id)
        if room <= 0:
            raise ValueError("直播间号必须是正整数")
        target_speech_sec = max(
            5.0, min(60.0, float(target_speech_sec))
        )
        raw_segments: list[np.ndarray] = []
        current_buf: list[np.ndarray] = []
        current_samples = 0
        hangover_chunks = 0
        collected_sec = 0.0
        min_seg_samples = int(self.sample_rate * 1.2)
        max_seg_samples = int(self.sample_rate * 4.0)
        started_at = time.monotonic()
        last_voice_at = started_at
        for chunk in audio_iter:
            if stop_event.is_set():
                break
            now = time.monotonic()
            if now - started_at > max_wall_seconds:
                raise TimeoutError(
                    f"采集超时（{int(max_wall_seconds)} 秒内仅采集到 "
                    f"{collected_sec:.1f} 秒有效人声），"
                    "请确认主播或录播切片正在正常说话"
                )
            if chunk is None or chunk.size == 0:
                continue
            try:
                eval_chunk = (
                    self._denoise(chunk)
                    if self._denoiser is not None
                    else chunk
                )
            except Exception:
                eval_chunk = chunk
            rms = float(np.sqrt(np.mean(np.square(eval_chunk)) + 1e-12))
            dbfs = 20.0 * float(np.log10(max(rms, 1e-6)))
            if dbfs >= rms_threshold_dbfs:
                last_voice_at = now
                current_buf.append(chunk)
                current_samples += chunk.size
                hangover_chunks = 3
            elif hangover_chunks > 0 and current_buf:
                current_buf.append(chunk)
                current_samples += chunk.size
                hangover_chunks -= 1
            else:
                if current_samples >= min_seg_samples:
                    seg = np.concatenate(current_buf)
                    raw_segments.append(seg)
                    collected_sec += seg.size / self.sample_rate
                    current_buf.clear()
                    current_samples = 0
                if current_samples >= max_seg_samples:
                    seg = np.concatenate(current_buf)
                    raw_segments.append(seg)
                    collected_sec += seg.size / self.sample_rate
                    current_buf.clear()
                    current_samples = 0
                    hangover_chunks = 0
            if current_samples >= max_seg_samples:
                seg = np.concatenate(current_buf)
                raw_segments.append(seg)
                collected_sec += seg.size / self.sample_rate
                current_buf.clear()
                current_samples = 0
                hangover_chunks = 0
            if on_progress is not None:
                in_flight = (
                    current_samples / self.sample_rate
                    if current_samples >= min_seg_samples
                    else 0.0
                )
                shown = min(
                    collected_sec + in_flight, target_speech_sec
                )
                silent_for = now - last_voice_at
                hint = ""
                if silent_for >= 5.0:
                    hint = (
                        "暂未检测到清晰人声，请确认录播或切片正在播放且未静音"
                        if source == "system"
                        else "暂未检测到主播说话，正在等待主播开口..."
                    )
                on_progress(shown, target_speech_sec, dbfs, hint)
            if collected_sec >= target_speech_sec:
                stop_event.set()
                break
        if (
            current_samples >= min_seg_samples
            and collected_sec < target_speech_sec
        ):
            seg = np.concatenate(current_buf)
            raw_segments.append(seg)
            collected_sec += seg.size / self.sample_rate
        if len(raw_segments) < 2 or collected_sec < 3.0:
            raise ValueError(
                "采集到的有效人声过少（不足 3 秒），请确认音频正在播放且人声清晰"
            )
        return self._build_and_save(
            room, raw_segments, collected_sec, source
        )

    def _build_and_save(
        self,
        room_id: int,
        raw_segments: list[np.ndarray],
        collected_sec: float,
        source: str,
    ) -> EnrollResult:
        raw_embs: list[np.ndarray] = []
        den_embs: list[np.ndarray] = []
        for seg in raw_segments:
            e_raw = self._extract_emb(seg)
            if e_raw is None:
                continue
            raw_embs.append(e_raw)
            if self._denoiser is not None:
                try:
                    e_den = self._extract_emb(self._denoise(seg))
                except Exception:
                    e_den = None
                den_embs.append(e_den if e_den is not None else e_raw)
            else:
                den_embs.append(e_raw)
        if len(raw_embs) < 2:
            raise RuntimeError("未能从采集片段中提取出有效声纹特征，请重试")
        primary = np.stack(den_embs, axis=0)
        rough_center = np.mean(primary, axis=0)
        rough_center /= float(np.linalg.norm(rough_center)) + 1e-8
        sims = primary @ rough_center
        # 片段 >= 4 段时自动剔除偏离度最大的 20% 异常片段（过滤偶发提示音、咳嗽或过场音效）
        keep_count = (
            max(2, int(np.ceil(len(sims) * 0.8)))
            if len(sims) >= 4
            else len(sims)
        )
        keep_idx = np.argsort(sims)[-keep_count:]
        dropped = len(sims) - len(keep_idx)
        final_raw = np.mean(
            np.stack(raw_embs, axis=0)[keep_idx], axis=0
        )
        final_raw = (
            final_raw / (float(np.linalg.norm(final_raw)) + 1e-8)
        ).astype(np.float32)
        final_den = np.mean(primary[keep_idx], axis=0)
        final_den = (
            final_den / (float(np.linalg.norm(final_den)) + 1e-8)
        ).astype(np.float32)
        out_dir = voiceprint_dir(self.base_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        save_path = out_dir / f"{room_id}.npz"
        tmp_path = out_dir / f"{room_id}.tmp.npz"
        np.savez(
            tmp_path,
            raw=final_raw,
            denoised=final_den,
            collected_seconds=np.float32(collected_sec),
            used_segments=np.int32(len(keep_idx)),
            source=np.array(str(source)),
        )
        tmp_path.replace(save_path)
        return EnrollResult(
            room_id=room_id,
            save_path=save_path,
            collected_seconds=round(collected_sec, 1),
            used_segments=int(len(keep_idx)),
            dropped_outliers=int(dropped),
            source=source,
        )

    def _denoise(self, samples: np.ndarray) -> np.ndarray:
        out = self._denoiser(samples, self.sample_rate)
        return np.asarray(out.samples, dtype=np.float32)

    def _extract_emb(self, samples: np.ndarray) -> np.ndarray | None:
        stream = self._extractor.create_stream()
        stream.accept_waveform(
            sample_rate=self.sample_rate,
            waveform=np.asarray(samples, dtype=np.float32).tolist(),
        )
        stream.input_finished()
        if not self._extractor.is_ready(stream):
            return None
        vec = np.asarray(self._extractor.compute(stream), dtype=np.float32)
        norm = float(np.linalg.norm(vec))
        return vec / norm if norm > 1e-8 else None

    def _load_extractor(self):
        try:
            import sherpa_onnx
        except ImportError as exc:
            raise RuntimeError(
                "缺少运行依赖 sherpa-onnx，请运行 install.bat 或执行 pip install -r requirements.txt"
            ) from exc
        if not self.speaker_model.is_file():
            raise FileNotFoundError(
                f"缺少内置声纹模型文件：{self.speaker_model}（请检查 assets/voice_filter 目录）"
            )
        cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(self.speaker_model),
            num_threads=self.num_threads,
            provider="cpu",
        )
        return sherpa_onnx.SpeakerEmbeddingExtractor(cfg)

    def _load_optional_denoiser(self):
        if not self.denoiser_model.is_file():
            return None
        try:
            import sherpa_onnx

            cfg = sherpa_onnx.OfflineSpeechDenoiserConfig(
                model=sherpa_onnx.OfflineSpeechDenoiserModelConfig(
                    gtcrn=sherpa_onnx.OfflineSpeechDenoiserGtcrnModelConfig(
                        model=str(self.denoiser_model)
                    ),
                    num_threads=self.num_threads,
                    provider="cpu",
                )
            )
            return sherpa_onnx.OfflineSpeechDenoiser(cfg)
        except Exception:
            return None
