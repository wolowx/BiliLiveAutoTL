# -*- coding: utf-8 -*-
"""能量 VAD：16kHz 单声道 s16le -> float32 语音段。"""

from __future__ import annotations

import collections

import numpy as np


class EnergyVad:
    def __init__(self, cfg: dict):
        vad_cfg = cfg.get("vad", cfg) if isinstance(cfg, dict) else {}
        self.sample_rate = int(vad_cfg.get("sample_rate", 16000))
        self.frame_ms = int(vad_cfg.get("frame_ms", 30))
        self.frame_samples = max(1, int(self.sample_rate * self.frame_ms / 1000))
        self.frame_bytes = self.frame_samples * 2
        self.energy_threshold = float(vad_cfg.get("energy_threshold", 0.05))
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
        self._pre_roll = collections.deque(maxlen=self.pre_roll_frames)
        self._speech: list[np.ndarray] = []
        self._in_speech = False
        self._silence_frames = 0
        self._last_voice_pos = 0
        self._speech_samples = 0

    def _to_audio(self, frame: bytes) -> np.ndarray:
        return np.frombuffer(frame, dtype="<i2").astype(np.float32) / 32768.0

    def _energy(self, audio: np.ndarray) -> float:
        if audio.size == 0:
            return 0.0
        return float(np.sqrt(np.mean(audio.astype(np.float64) ** 2)))

    def _reset_speech(self) -> None:
        self._speech = []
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
        self._reset_speech()
        if not frames:
            return None
        audio = np.concatenate(frames)
        if len(audio) < self.min_samples:
            return None
        return audio

    def _process_frame(self, frame: bytes) -> np.ndarray | None:
        audio = self._to_audio(frame)
        voiced = self._energy(audio) > self.energy_threshold

        if not self._in_speech:
            self._pre_roll.append(audio)
            if not voiced:
                return None
            self._speech = list(self._pre_roll)
            self._speech_samples = sum(len(item) for item in self._speech)
            self._last_voice_pos = len(self._speech)
            self._in_speech = True
            self._silence_frames = 0
            return None

        self._speech.append(audio)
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

    def feed(self, pcm: bytes) -> list[np.ndarray]:
        out: list[np.ndarray] = []
        self._byte_buf += pcm
        while len(self._byte_buf) >= self.frame_bytes:
            frame = self._byte_buf[: self.frame_bytes]
            self._byte_buf = self._byte_buf[self.frame_bytes :]
            item = self._process_frame(frame)
            if item is not None:
                out.append(item)
        return out

    def flush(self) -> list[np.ndarray]:
        out: list[np.ndarray] = []
        if self._byte_buf:
            padded = self._byte_buf + b"\x00" * (self.frame_bytes - len(self._byte_buf))
            self._byte_buf = b""
            item = self._process_frame(padded)
            if item is not None:
                out.append(item)
        if self._in_speech:
            item = self._finalize()
            if item is not None:
                out.append(item)
        return out
