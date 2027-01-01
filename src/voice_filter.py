# -*- coding: utf-8 -*-
"""可热切换的流式人声分离 + 主播声纹过滤模块（使用 assets/voice_filter 内置模型）。"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from pathlib import Path

import numpy as np

log = logging.getLogger("autotl.voice_filter")

CODE_ROOT = Path(__file__).resolve().parents[1]
BUNDLED_MODEL_REL = Path("assets") / "voice_filter"
DENOISER_FILENAME = "gtcrn_simple.onnx"
SPEAKER_FILENAME = "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx"


def resolve_bundled_model(base_dir: Path, filename: str) -> Path:
    """优先查找当前 base_dir 下的 assets/voice_filter，隔离目录试运行时回退到代码根目录。"""
    primary = Path(base_dir) / BUNDLED_MODEL_REL / filename
    if primary.is_file():
        return primary
    shared = CODE_ROOT / BUNDLED_MODEL_REL / filename
    if shared.is_file():
        return shared
    return primary


def voice_filter_ready(
    base_dir: Path, *, require_loopback: bool = False
) -> tuple[bool, str]:
    """检查内置模型与运行依赖是否就绪，供 GUI 采集前做前置检查。"""
    try:
        import sherpa_onnx  # noqa: F401
    except ImportError:
        return (
            False,
            "缺少运行依赖 sherpa-onnx，请运行 install.bat 或执行 pip install -r requirements.txt",
        )
    if require_loopback:
        try:
            import pyaudiowpatch  # noqa: F401
        except ImportError:
            return (
                False,
                "缺少系统内录依赖 PyAudioWPatch，请运行 install.bat 或执行 pip install PyAudioWPatch",
            )
    for filename, label in (
        (SPEAKER_FILENAME, "声纹识别模型"),
        (DENOISER_FILENAME, "人声分离模型"),
    ):
        model_path = resolve_bundled_model(base_dir, filename)
        if not model_path.is_file():
            return (
                False,
                f"缺少内置{label}文件：\n{model_path}\n请确认 assets/voice_filter 目录完整。",
            )
    return True, ""


class VoiceFilter:
    def __init__(
        self,
        base_dir: Path,
        room_id: int,
        cfg: dict | None = None,
        *,
        sample_rate: int = 16000,
    ):
        self.base_dir = Path(base_dir)
        self.room_id = int(room_id or 0)
        vcfg = cfg if isinstance(cfg, dict) else {}
        if "voice_filter" in vcfg and isinstance(vcfg["voice_filter"], dict):
            vcfg = vcfg["voice_filter"]
        self.sample_rate = max(8000, int(sample_rate or 16000))
        self.enable_separation = bool(
            vcfg.get("enable_vocal_separation", False)
        )
        self.feed_denoised_to_asr = bool(
            vcfg.get("feed_denoised_to_asr", False)
        )
        self.enable_voiceprint = bool(vcfg.get("enable_voiceprint", False))
        self.threshold = max(
            0.20, min(0.90, float(vcfg.get("similarity_threshold", 0.48)))
        )
        self.short_utterance_seconds = float(
            vcfg.get("short_utterance_seconds", 2.2)
        )
        self.short_threshold_relax = max(
            0.0,
            min(0.30, float(vcfg.get("short_threshold_relax", 0.06))),
        )
        self.num_threads = max(1, int(vcfg.get("num_threads", 2)))
        self._custom_den = str(vcfg.get("denoiser_model") or "").strip()
        self._custom_spk = str(vcfg.get("speaker_model") or "").strip()
        self.denoiser_model = (
            Path(self._custom_den)
            if self._custom_den
            else resolve_bundled_model(self.base_dir, DENOISER_FILENAME)
        )
        self.speaker_model = (
            Path(self._custom_spk)
            if self._custom_spk
            else resolve_bundled_model(self.base_dir, SPEAKER_FILENAME)
        )
        self.profile_dir = self.base_dir / "data" / "voiceprints"
        self._lock = threading.RLock()
        self._online_denoiser = None
        self._offline_denoiser = None
        self._offline_tail = np.empty(0, dtype=np.float32)
        self._raw_fifo = bytearray()
        self._extractor = None
        self._profile_raw: np.ndarray | None = None
        self._profile_denoised: np.ndarray | None = None
        self._profile_loaded_room: int | None = None
        self._profile_mtime_ns: int = 0
        self._warned_missing_denoiser = False
        self._warned_missing_speaker = False
        self._warned_missing_room: int | None = None
        self._warned_runtime_error = False
        # 低配 CPU 过载熔断保护：连续慢推理临时旁路 30 秒，防止直播音频积压导致弹幕滞后
        self._slow_chunks = 0
        self._bypass_separation_until = 0.0
        self._sync_models()

    def apply_hot(self, values: dict) -> None:
        """供 HotReloader 动态更新开关与阈值。"""
        if not isinstance(values, dict):
            return
        with self._lock:
            prev_sep = self.enable_separation
            if isinstance(values.get("enable_vocal_separation"), bool):
                self.enable_separation = values["enable_vocal_separation"]
            if isinstance(values.get("feed_denoised_to_asr"), bool):
                self.feed_denoised_to_asr = values["feed_denoised_to_asr"]
            if isinstance(values.get("enable_voiceprint"), bool):
                self.enable_voiceprint = values["enable_voiceprint"]
            val = values.get("similarity_threshold")
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                self.threshold = max(0.20, min(0.90, float(val)))
            relax = values.get("short_threshold_relax")
            if isinstance(relax, (int, float)) and not isinstance(
                relax, bool
            ):
                self.short_threshold_relax = max(
                    0.0, min(0.30, float(relax))
                )
            if prev_sep != self.enable_separation:
                self._raw_fifo.clear()
                self._offline_tail = np.empty(0, dtype=np.float32)
                self._slow_chunks = 0
                self._bypass_separation_until = 0.0
            if self.enable_separation:
                self._warned_missing_denoiser = False
            if self.enable_voiceprint:
                self._warned_missing_speaker = False
                self._warned_missing_room = None
            self._sync_models()

    def reset_stream(self) -> None:
        """FFmpeg 断流重连时清空对齐队列并重置流式降噪内部循环状态。"""
        with self._lock:
            self._raw_fifo.clear()
            self._offline_tail = np.empty(0, dtype=np.float32)
            self._slow_chunks = 0
            if self._online_denoiser is not None:
                self._online_denoiser = None
            if self.enable_separation:
                self._ensure_denoiser()

    def reload_profile(self) -> bool:
        with self._lock:
            self._profile_loaded_room = None
            self._warned_missing_room = None
            return self._ensure_profile()

    # -------------------- 阶段 1：VAD 前流式双轨人声分离 --------------------
    def process_chunk(self, raw_pcm: bytes) -> tuple[bytes, bytes | None]:
        """输入 16kHz 单声道 s16le PCM，返回 (主音频轨, 检测辅助轨)。"""
        if not raw_pcm:
            return raw_pcm, None
        with self._lock:
            if not self.enable_separation:
                return raw_pcm, None
            if time.monotonic() < self._bypass_separation_until:
                return raw_pcm, None
            if self._online_denoiser is None and self._offline_denoiser is None:
                self._ensure_denoiser()
            if self._online_denoiser is None and self._offline_denoiser is None:
                return raw_pcm, None
            t0 = time.monotonic()
            samples = (
                np.frombuffer(raw_pcm, dtype="<i2").astype(np.float32)
                / 32768.0
            )
            try:
                den_samples = self._denoise_stream_chunk(samples)
            except Exception as exc:
                if not self._warned_runtime_error:
                    log.warning("人声分离推理异常，已自动旁路: %s", exc)
                    self._warned_runtime_error = True
                return raw_pcm, None
            elapsed = time.monotonic() - t0
            chunk_sec = max(0.02, samples.size / float(self.sample_rate))
            if elapsed > chunk_sec * 0.85:
                self._slow_chunks += 1
                if self._slow_chunks >= 15:
                    log.warning(
                        "人声分离单块耗时 %.0fms 接近实时上限，临时旁路 30 秒防延迟积压",
                        elapsed * 1000.0,
                    )
                    self._bypass_separation_until = time.monotonic() + 30.0
                    self._raw_fifo.clear()
                    self._offline_tail = np.empty(0, dtype=np.float32)
                    self._slow_chunks = 0
                    return raw_pcm, None
            else:
                self._slow_chunks = max(0, self._slow_chunks - 1)
            self._raw_fifo.extend(raw_pcm)
            if den_samples.size == 0:
                return b"", b""
            den_pcm = (
                np.clip(den_samples * 32768.0, -32768, 32767)
                .astype("<i2")
                .tobytes()
            )
            need = len(den_pcm)
            if len(self._raw_fifo) >= need:
                aligned_raw = bytes(self._raw_fifo[:need])
                del self._raw_fifo[:need]
            else:
                pad = b"\x00" * (need - len(self._raw_fifo))
                aligned_raw = bytes(self._raw_fifo) + pad
                self._raw_fifo.clear()
            if self.feed_denoised_to_asr:
                return den_pcm, den_pcm
            return aligned_raw, den_pcm

    def _denoise_stream_chunk(self, samples: np.ndarray) -> np.ndarray:
        if self._online_denoiser is not None:
            run_fn = getattr(
                self._online_denoiser, "run", self._online_denoiser
            )
            out = run_fn(samples, self.sample_rate)
            return np.asarray(out.samples, dtype=np.float32)
        # 离线模型重叠窗回退：拼接前 100ms 历史帧消除分块边界咔哒声
        ctx_len = int(self.sample_rate * 0.1)
        if self._offline_tail.size > 0:
            merged = np.concatenate([self._offline_tail, samples])
            prefix = self._offline_tail.size
        else:
            merged = samples
            prefix = 0
        self._offline_tail = samples[-ctx_len:].copy()
        out = self._offline_denoiser(merged, self.sample_rate)
        enh = np.asarray(out.samples, dtype=np.float32)
        return enh[prefix:] if enh.size >= prefix else enh

    # -------------------- 阶段 2：VAD 后句级声纹校验 --------------------
    async def verify_utterance_async(self, utterance: np.ndarray) -> bool:
        if not self.enable_voiceprint:
            return True
        try:
            return await asyncio.to_thread(self.verify_utterance, utterance)
        except Exception as exc:
            if not self._warned_runtime_error:
                log.warning("声纹校验异常，已自动放行: %s", exc)
                self._warned_runtime_error = True
            return True

    def verify_utterance(self, utterance: np.ndarray) -> bool:
        with self._lock:
            if not self.enable_voiceprint:
                return True
            if utterance is None or utterance.size == 0:
                return False
            if self._extractor is None:
                self._ensure_extractor()
            if self._extractor is None or not self._ensure_profile():
                return True
            duration = utterance.size / float(self.sample_rate)
            eff_threshold = self.threshold
            if duration < self.short_utterance_seconds:
                eff_threshold = max(
                    0.20, self.threshold - self.short_threshold_relax
                )
            eval_audio = self._trim_active_region(utterance)
            emb = self._compute_embedding(eval_audio)
            if emb is None:
                return True
            if self.enable_separation and self.feed_denoised_to_asr:
                target = (
                    self._profile_denoised
                    if self._profile_denoised is not None
                    else self._profile_raw
                )
                sim = self._score_similarity(emb, target)
            else:
                sim = self._score_similarity(emb, self._profile_raw)
            # 双域回退：若原声混有响亮游戏 BGM 导致原声分低于阈值，
            # 对活跃段做一次离线人声提纯后再比对 denoised 声纹，降低 BGM 误杀率
            if (
                sim < eff_threshold
                and self._profile_denoised is not None
                and self._ensure_offline_denoiser()
            ):
                try:
                    clean_eval = np.asarray(
                        self._offline_denoiser(
                            eval_audio, self.sample_rate
                        ).samples,
                        dtype=np.float32,
                    )
                    clean_emb = self._compute_embedding(
                        self._trim_active_region(clean_eval)
                    )
                except Exception:
                    clean_emb = None
                if clean_emb is not None:
                    sim_den = self._score_similarity(
                        clean_emb, self._profile_denoised
                    )
                    sim = max(sim, sim_den)
            passed = sim >= eff_threshold
            relax = max(0.0, self.threshold - eff_threshold)
            if relax > 1e-9:
                threshold_text = (
                    f"阈值 {eff_threshold:.2f}，配置 {self.threshold:.2f}，"
                    f"短句放宽 {relax:.2f}"
                )
            else:
                threshold_text = (
                    f"阈值 {eff_threshold:.2f}，配置 {self.threshold:.2f}"
                )
            log.info(
                "声纹校验: 时长 %.2fs | 相似度 %.3f (%s) -> %s",
                duration,
                sim,
                threshold_text,
                "放行" if passed else "拦截",
            )
            return passed

    @staticmethod
    def _score_similarity(
        emb: np.ndarray, target: np.ndarray | None
    ) -> float:
        if target is None:
            return 1.0
        if target.ndim == 2:
            return float(np.max(target @ emb))
        return float(np.dot(target, emb))

    def _trim_active_region(self, audio: np.ndarray) -> np.ndarray:
        frame = max(1, int(self.sample_rate * 0.05))
        if audio.size < frame * 8:
            return audio
        usable = (audio.size // frame) * frame
        blocks = audio[:usable].reshape(-1, frame)
        rms = np.sqrt(np.mean(blocks ** 2, axis=1))
        peak = float(np.max(rms))
        if peak <= 1e-5:
            return audio
        active = blocks[rms >= peak * 0.15].reshape(-1)
        if active.size < int(self.sample_rate * 0.8):
            return audio
        return active[: int(self.sample_rate * 4.0)]

    # -------------------- 内部模型与声纹底库加载 --------------------
    def _sync_models(self) -> None:
        if self.enable_separation:
            self._ensure_denoiser()
        if self.enable_voiceprint:
            self._ensure_extractor()
            self._ensure_profile()

    def _refresh_default_paths(self) -> None:
        if not self._custom_den and not self.denoiser_model.is_file():
            self.denoiser_model = resolve_bundled_model(
                self.base_dir, DENOISER_FILENAME
            )
        if not self._custom_spk and not self.speaker_model.is_file():
            self.speaker_model = resolve_bundled_model(
                self.base_dir, SPEAKER_FILENAME
            )

    def _ensure_offline_denoiser(self) -> bool:
        if self._offline_denoiser is not None:
            return True
        self._refresh_default_paths()
        if not self.denoiser_model.is_file():
            return False
        try:
            import sherpa_onnx

            model_cfg = sherpa_onnx.OfflineSpeechDenoiserModelConfig(
                gtcrn=sherpa_onnx.OfflineSpeechDenoiserGtcrnModelConfig(
                    model=str(self.denoiser_model)
                ),
                num_threads=self.num_threads,
                provider="cpu",
            )
            cfg = sherpa_onnx.OfflineSpeechDenoiserConfig(model=model_cfg)
            self._offline_denoiser = sherpa_onnx.OfflineSpeechDenoiser(cfg)
            return True
        except Exception as exc:
            log.debug("加载离线降噪模型失败: %s", exc)
            return False

    def _ensure_denoiser(self) -> None:
        if (
            self._online_denoiser is not None
            or self._offline_denoiser is not None
        ):
            return
        self._refresh_default_paths()
        if not self.denoiser_model.is_file():
            if not self._warned_missing_denoiser:
                log.warning(
                    "未找到内置人声分离模型 %s，人声分离已自动旁路",
                    self.denoiser_model,
                )
                self._warned_missing_denoiser = True
            return
        try:
            import sherpa_onnx

            model_cfg = sherpa_onnx.OfflineSpeechDenoiserModelConfig(
                gtcrn=sherpa_onnx.OfflineSpeechDenoiserGtcrnModelConfig(
                    model=str(self.denoiser_model)
                ),
                num_threads=self.num_threads,
                provider="cpu",
            )
            if hasattr(sherpa_onnx, "OnlineSpeechDenoiser"):
                try:
                    try:
                        on_cfg = sherpa_onnx.OnlineSpeechDenoiserConfig(
                            model=model_cfg
                        )
                    except TypeError:
                        on_cfg = sherpa_onnx.OnlineSpeechDenoiserConfig()
                        on_cfg.model.gtcrn.model = str(self.denoiser_model)
                        on_cfg.model.num_threads = self.num_threads
                        on_cfg.model.provider = "cpu"
                    online = sherpa_onnx.OnlineSpeechDenoiser(on_cfg)
                    run_fn = getattr(online, "run", online)
                    _ = run_fn(
                        np.zeros(160, dtype=np.float32), self.sample_rate
                    )
                    self._online_denoiser = online
                    log.info(
                        "已加载流式人声分离模型: %s",
                        self.denoiser_model.name,
                    )
                    return
                except Exception as exc:
                    log.debug("流式降噪回退到离线重叠窗模式: %s", exc)
            if self._ensure_offline_denoiser():
                log.info(
                    "已加载人声分离模型（重叠窗模式）: %s",
                    self.denoiser_model.name,
                )
        except Exception as exc:
            if not self._warned_missing_denoiser:
                log.warning("加载人声分离模块失败，已自动旁路: %s", exc)
                self._warned_missing_denoiser = True

    def _ensure_extractor(self) -> None:
        if self._extractor is not None:
            return
        self._refresh_default_paths()
        if not self.speaker_model.is_file():
            if not self._warned_missing_speaker:
                log.warning(
                    "未找到内置声纹模型 %s，声纹过滤已自动旁路",
                    self.speaker_model,
                )
                self._warned_missing_speaker = True
            return
        try:
            import sherpa_onnx

            cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                model=str(self.speaker_model),
                num_threads=self.num_threads,
                provider="cpu",
            )
            self._extractor = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
            log.info("已加载声纹识别模型: %s", self.speaker_model.name)
        except Exception as exc:
            if not self._warned_missing_speaker:
                log.warning("加载声纹识别模块失败，已自动旁路: %s", exc)
                self._warned_missing_speaker = True

    def _ensure_profile(self) -> bool:
        """按文件 mtime_ns 自动感知新采集、更新或删除的声纹档案，无需重启。"""
        npz_path = self.profile_dir / f"{self.room_id}.npz"
        npy_path = self.profile_dir / f"{self.room_id}.npy"
        target_file = (
            npz_path
            if npz_path.is_file()
            else (npy_path if npy_path.is_file() else None)
        )
        if target_file is None:
            self._profile_raw = None
            self._profile_denoised = None
            self._profile_loaded_room = None
            self._profile_mtime_ns = 0
            if self._warned_missing_room != self.room_id:
                log.warning(
                    "直播间 %s 尚未采集主播声纹，声纹过滤已自动旁路放行",
                    self.room_id,
                )
                self._warned_missing_room = self.room_id
            return False
        try:
            mtime_ns = target_file.stat().st_mtime_ns
        except OSError:
            mtime_ns = 0
        if (
            self._profile_loaded_room == self.room_id
            and self._profile_raw is not None
            and self._profile_mtime_ns == mtime_ns
        ):
            return True
        try:
            if target_file.suffix == ".npz":
                with np.load(target_file, allow_pickle=False) as data:
                    self._profile_raw = self._norm_emb(data["raw"])
                    self._profile_denoised = (
                        self._norm_emb(data["denoised"])
                        if "denoised" in data
                        else self._profile_raw
                    )
            else:
                vec = self._norm_emb(
                    np.load(target_file, allow_pickle=False)
                )
                self._profile_raw = vec
                self._profile_denoised = vec
        except Exception as exc:
            log.warning("读取声纹档案 %s 失败，已旁路: %s", target_file, exc)
            self._profile_raw = None
            self._profile_denoised = None
            return False
        self._profile_loaded_room = self.room_id
        self._profile_mtime_ns = mtime_ns
        self._warned_missing_room = None
        log.info("已加载直播间 %s 的主播声纹档案", self.room_id)
        return True

    @staticmethod
    def _norm_emb(arr: np.ndarray) -> np.ndarray:
        arr = np.asarray(arr, dtype=np.float32)
        if arr.ndim == 2:
            norms = np.linalg.norm(arr, axis=1, keepdims=True) + 1e-8
            return arr / norms
        arr = arr.reshape(-1)
        return arr / (float(np.linalg.norm(arr)) + 1e-8)

    def _compute_embedding(self, samples: np.ndarray) -> np.ndarray | None:
        if self._extractor is None or samples.size == 0:
            return None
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
