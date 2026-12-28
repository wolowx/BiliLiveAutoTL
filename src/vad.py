# -*- coding: utf-8 -*-
"""能量 VAD：16kHz 单声道 s16le -> float32 语音段。

支持两种模式：
- fixed：固定 RMS 百分比阈值（旧行为）；
- adaptive：滚动估计底噪，按“高于底噪多少 dB”触发，适合不同直播间音量。
"""

from __future__ import annotations

import collections
import logging

import numpy as np

log = logging.getLogger("autotl.vad")


class EnergyVad:
    def __init__(self, cfg: dict):
        vad_cfg = cfg.get("vad", cfg) if isinstance(cfg, dict) else {}
        self.sample_rate = int(vad_cfg.get("sample_rate", 16000))
        self.frame_ms = int(vad_cfg.get("frame_ms", 30))
        self.frame_samples = max(1, int(self.sample_rate * self.frame_ms / 1000))
        self.frame_bytes = self.frame_samples * 2
        self.energy_threshold = float(vad_cfg.get("energy_threshold", 0.05))
        self.mode = str(vad_cfg.get("mode", "fixed")).strip().lower()
        if self.mode not in ("adaptive", "fixed"):
            self.mode = "fixed"
        self.noise_margin_db = float(vad_cfg.get("noise_margin_db", 5.0))
        self.absolute_floor_dbfs = float(
            vad_cfg.get("absolute_floor_dbfs", -55.0)
        )
        self.noise_window_seconds = float(
            vad_cfg.get("noise_window_seconds", 10.0)
        )
        self.density_min = float(vad_cfg.get("density_min", 0.25))

        self.min_samples = int(
            float(vad_cfg.get("min_speech_seconds", 1.5)) * self.sample_rate
        )
        self.max_samples = int(
            float(vad_cfg.get("max_speech_seconds", 9.0)) * self.sample_rate
        )
        self.silence_needed = max(
            1,
            int(round(float(vad_cfg.get("silence_seconds", 0.8)) * 1000 / self.frame_ms)),
        )
        pre_roll_ms = float(vad_cfg.get("pre_roll_ms", 200))
        self.pre_roll_frames = max(1, int(round(pre_roll_ms / self.frame_ms)))

        self._byte_buf = b""
        self._detect_byte_buf = b""
        self._pre_roll = collections.deque(maxlen=self.pre_roll_frames)
        self._speech: list[np.ndarray] = []
        self._speech_flags: list[bool] = []
        self._in_speech = False
        self._silence_frames = 0
        self._last_voice_pos = 0
        self._speech_samples = 0

        window_frames = max(
            1, int(round(self.noise_window_seconds * 1000 / self.frame_ms))
        )
        self._noise_hist: collections.deque[float] = collections.deque(
            maxlen=window_frames
        )
        stats_frames = max(
            1, int(round(60_000 / self.frame_ms))
        )
        self._recent_dbfs: collections.deque[float] = collections.deque(
            maxlen=stats_frames
        )
        self._recent_peaks: collections.deque[float] = collections.deque(
            maxlen=stats_frames
        )
        self._noise_warmup_frames = max(
            1, int(round(1000 / self.frame_ms))
        )
        self._frame_index = 0
        self._diag_every = max(
            1, int(round(60_000 / self.frame_ms))
        )
        self._noise_floor_db = self.absolute_floor_dbfs
        self._threshold_db = self.absolute_floor_dbfs
        self.last_frame_dbfs = self.absolute_floor_dbfs
        self.last_noise_floor_dbfs = self.absolute_floor_dbfs
        self.last_threshold_dbfs = self.absolute_floor_dbfs

    def apply_hot(self, values: dict) -> None:
        """热更新 VAD 参数；下一帧音频开始使用。"""
        if not isinstance(values, dict):
            return
        mode = values.get("mode")
        if isinstance(mode, str):
            mode = mode.strip().lower()
            if mode in ("adaptive", "fixed"):
                self.mode = mode
        for key, attr in (
            ("energy_threshold", "energy_threshold"),
            ("noise_margin_db", "noise_margin_db"),
            ("absolute_floor_dbfs", "absolute_floor_dbfs"),
        ):
            value = values.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                setattr(self, attr, float(value))
        max_speech = values.get("max_speech_seconds")
        if isinstance(max_speech, (int, float)) and not isinstance(
            max_speech, bool
        ):
            seconds = max(1.0, float(max_speech))
            self.max_samples = int(seconds * self.sample_rate)
        silence = values.get("silence_seconds")
        if isinstance(silence, (int, float)) and not isinstance(
            silence, bool
        ):
            seconds = max(0.1, float(silence))
            self.silence_needed = max(
                1, int(round(seconds * 1000 / self.frame_ms))
            )

    def _to_audio(self, frame: bytes) -> np.ndarray:
        return np.frombuffer(frame, dtype="<i2").astype(np.float32) / 32768.0

    def _energy(self, audio: np.ndarray) -> float:
        if audio.size == 0:
            return 0.0
        return float(np.sqrt(np.mean(audio.astype(np.float64) ** 2)))

    @staticmethod
    def _to_db(rms: float) -> float:
        return 20.0 * float(np.log10(max(rms, 1e-9)))

    def stats(self) -> dict | None:
        """最近 60 秒的实时电平统计，供 GUI 测量使用。"""
        if not self._recent_dbfs:
            return None
        values = np.fromiter(self._recent_dbfs, dtype=np.float64)
        percentiles = {
            str(percentile): round(
                float(np.percentile(values, percentile)), 1
            )
            for percentile in (5, 10, 20, 50, 80, 90, 95, 99)
        }
        peak = max(self._recent_peaks) if self._recent_peaks else 0.0
        return {
            "seconds": round(
                len(values) * self.frame_ms / 1000.0, 2
            ),
            "percentiles_dbfs": percentiles,
            "noise_floor_dbfs": percentiles["20"],
            "speech_level_dbfs": percentiles["90"],
            "peak_dbfs": round(self._to_db(peak), 1),
        }

    def _update_noise_floor(self, frame_db: float, in_speech: bool) -> None:
        """滚动底噪；说话期间冻结，避免人声把底噪抬高。"""
        if self.mode != "adaptive":
            return
        self._frame_index += 1
        if self._frame_index <= self._noise_warmup_frames or not in_speech:
            self._noise_hist.append(frame_db)
        if len(self._noise_hist) >= 10:
            self._noise_floor_db = float(
                np.percentile(self._noise_hist, 20)
            )
        else:
            self._noise_floor_db = self.absolute_floor_dbfs

    def _adaptive_voiced(self, frame_db: float) -> bool:
        base = max(self.absolute_floor_dbfs, self._noise_floor_db)
        enter = base + self.noise_margin_db
        # 已进入语音后放宽 3 dB，避免句尾/弱音节被切掉。
        continue_at = base + max(0.0, self.noise_margin_db - 3.0)
        threshold = continue_at if self._in_speech else enter
        self._threshold_db = threshold
        return frame_db > threshold

    def _reset_speech(self) -> None:
        self._speech = []
        self._speech_flags = []
        self._in_speech = False
        self._silence_frames = 0
        self._last_voice_pos = 0
        self._speech_samples = 0
        self._pre_roll.clear()

    def _finalize(self) -> np.ndarray | None:
        frames = (
            self._speech[: self._last_voice_pos]
            if self._last_voice_pos > 0
            else list(self._speech)
        )
        flags = (
            self._speech_flags[: self._last_voice_pos]
            if self._last_voice_pos > 0
            else list(self._speech_flags)
        )
        speech_samples = sum(len(item) for item in frames)
        self._reset_speech()
        if not frames:
            return None
        if self.mode == "adaptive" and len(flags) >= 4:
            density = sum(1 for flag in flags if flag) / len(flags)
            if density < self.density_min:
                log.debug(
                    "VAD 语音密度 %.0f%% < %.0f%%，丢弃 %.2fs",
                    density * 100,
                    self.density_min * 100,
                    speech_samples / self.sample_rate,
                )
                return None
        audio = np.concatenate(frames)
        if len(audio) < self.min_samples:
            return None
        return audio

    def _process_frame(
        self, frame: bytes, detect_frame: bytes | None = None
    ) -> np.ndarray | None:
        audio = self._to_audio(frame)
        raw_rms = self._energy(audio)
        raw_db = self._to_db(raw_rms)
        self._recent_dbfs.append(raw_db)
        self._recent_peaks.append(
            float(np.max(np.abs(audio))) if audio.size else 0.0
        )
        if detect_frame is not None:
            det_audio = self._to_audio(detect_frame)
            rms = self._energy(det_audio)
            frame_db = self._to_db(rms)
        else:
            rms = raw_rms
            frame_db = raw_db
        self.last_frame_dbfs = frame_db
        if self.mode == "adaptive":
            voiced = self._adaptive_voiced(frame_db)
            self._update_noise_floor(
                frame_db, self._in_speech or voiced
            )
            self.last_noise_floor_dbfs = self._noise_floor_db
            self.last_threshold_dbfs = self._threshold_db
            if self._frame_index % self._diag_every == 0:
                log.info(
                    "VAD 电平: 底噪 %.1f dBFS, 触发 %.1f dBFS, 当前 %.1f dBFS",
                    self._noise_floor_db,
                    self._threshold_db,
                    frame_db,
                )
        else:
            voiced = rms > self.energy_threshold

        if not self._in_speech:
            self._pre_roll.append(audio)
            if not voiced:
                return None
            self._speech = list(self._pre_roll)
            self._speech_flags = [True] * len(self._speech)
            self._speech_samples = sum(len(item) for item in self._speech)
            self._last_voice_pos = len(self._speech)
            self._in_speech = True
            self._silence_frames = 0
            return None

        self._speech.append(audio)
        self._speech_flags.append(voiced)
        self._speech_samples += len(audio)
        if voiced:
            self._last_voice_pos = len(self._speech)
            self._silence_frames = 0
        else:
            self._silence_frames += 1

        if (
            self._silence_frames >= self.silence_needed
            or self._speech_samples >= self.max_samples
        ):
            return self._finalize()
        return None

    def feed(
        self, pcm: bytes, detect_pcm: bytes | None = None
    ) -> list[np.ndarray]:
        if not pcm:
            return []
        out: list[np.ndarray] = []
        if detect_pcm is None:
            self._detect_byte_buf = b""
            self._byte_buf += pcm
            while len(self._byte_buf) >= self.frame_bytes:
                frame = self._byte_buf[: self.frame_bytes]
                self._byte_buf = self._byte_buf[self.frame_bytes :]
                item = self._process_frame(frame)
                if item is not None:
                    out.append(item)
            return out
        if len(self._detect_byte_buf) != len(self._byte_buf):
            self._detect_byte_buf = self._byte_buf
        self._byte_buf += pcm
        self._detect_byte_buf += detect_pcm
        while (
            len(self._byte_buf) >= self.frame_bytes
            and len(self._detect_byte_buf) >= self.frame_bytes
        ):
            frame = self._byte_buf[: self.frame_bytes]
            self._byte_buf = self._byte_buf[self.frame_bytes :]
            det_frame = self._detect_byte_buf[: self.frame_bytes]
            self._detect_byte_buf = self._detect_byte_buf[
                self.frame_bytes :
            ]
            item = self._process_frame(frame, det_frame)
            if item is not None:
                out.append(item)
        return out

    def flush(self) -> list[np.ndarray]:
        out: list[np.ndarray] = []
        if self._byte_buf:
            pad_len = self.frame_bytes - len(self._byte_buf)
            padded = self._byte_buf + b"\x00" * pad_len
            det_padded = None
            if self._detect_byte_buf:
                det_raw = self._detect_byte_buf[: self.frame_bytes]
                det_padded = det_raw + b"\x00" * (
                    self.frame_bytes - len(det_raw)
                )
            self._byte_buf = b""
            self._detect_byte_buf = b""
            item = self._process_frame(padded, det_padded)
            if item is not None:
                out.append(item)
        else:
            self._detect_byte_buf = b""
        if self._in_speech:
            item = self._finalize()
            if item is not None:
                out.append(item)
        return out
