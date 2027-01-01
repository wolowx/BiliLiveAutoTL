# -*- coding: utf-8 -*-
"""人声分离、双轨 VAD 对齐与主播声纹过滤单元测试。"""

from __future__ import annotations

import threading
from pathlib import Path

import numpy as np

from src.vad import EnergyVad
from src.voice_filter import VoiceFilter
from src.voiceprint_enroll import (
    VoiceprintEnroller,
    delete_voiceprint,
    to_16k_mono_float32,
    voiceprint_info,
)


def test_disabled_filter_is_zero_dependency_passthrough(tmp_path: Path):
    vf = VoiceFilter(tmp_path, 21399689, {})
    raw = (np.ones(1600, dtype="<i2") * 1200).tobytes()
    main_pcm, detect_pcm = vf.process_chunk(raw)
    assert main_pcm == raw
    assert detect_pcm is None
    assert vf.verify_utterance(np.ones(24000, dtype=np.float32) * 0.2) is True


def test_missing_models_safely_bypass_without_muting(tmp_path: Path):
    vf = VoiceFilter(
        tmp_path,
        21399689,
        {
            "enable_vocal_separation": True,
            "enable_voiceprint": True,
            "similarity_threshold": 0.60,
            "denoiser_model": str(tmp_path / "missing_gtcrn.onnx"),
            "speaker_model": str(tmp_path / "missing_spk.onnx"),
        },
    )
    raw = (np.ones(1600, dtype="<i2") * 1000).tobytes()
    main_pcm, detect_pcm = vf.process_chunk(raw)
    assert main_pcm == raw
    assert detect_pcm is None
    assert vf.verify_utterance(np.ones(32000, dtype=np.float32) * 0.2) is True


def test_dual_track_fifo_alignment_and_vad_stats_isolation(tmp_path: Path):
    class _DummyOut:
        def __init__(self, samples):
            self.samples = samples

    class _DummyOnlineDenoiser:
        def run(self, samples, _sr):
            return _DummyOut(np.zeros_like(samples, dtype=np.float32))

    vf = VoiceFilter(
        tmp_path,
        1001,
        {
            "enable_vocal_separation": True,
            "feed_denoised_to_asr": False,
            "denoiser_model": str(tmp_path / "missing_gtcrn.onnx"),
        },
    )
    vf._online_denoiser = _DummyOnlineDenoiser()
    bgm_pcm = (np.ones(16000, dtype="<i2") * 12000).tobytes()
    main_pcm, detect_pcm = vf.process_chunk(bgm_pcm)
    assert len(main_pcm) == len(detect_pcm) == len(bgm_pcm)
    vad = EnergyVad(
        {
            "mode": "fixed",
            "energy_threshold": 0.05,
            "min_speech_seconds": 0.2,
            "silence_seconds": 0.2,
        }
    )
    utterances = vad.feed(main_pcm, detect_pcm)
    utterances += vad.flush()
    assert utterances == []
    stats = vad.stats()
    assert stats is not None
    assert stats["peak_dbfs"] > -15.0


def test_voiceprint_verification_short_relax_and_live_file_detection(
    tmp_path: Path,
):
    profile_dir = tmp_path / "data" / "voiceprints"
    profile_dir.mkdir(parents=True)
    vf = VoiceFilter(
        tmp_path,
        8888,
        {
            "enable_voiceprint": True,
            "similarity_threshold": 0.50,
            "speaker_model": str(tmp_path / "missing_spk.onnx"),
        },
    )
    vf._extractor = object()
    vf._compute_embedding = lambda _a: np.array(
        [0.1, 0.99, 0.0, 0.0], dtype=np.float32
    )
    # 1. 未建库时安全旁路放行
    assert vf.verify_utterance(np.ones(48000, dtype=np.float32) * 0.2) is True
    # 2. 运行中途落盘新档案后，下一句自动感知并拦截非主播音色
    target = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
    np.savez(profile_dir / "8888.npz", raw=target, denoised=target)
    assert vf.verify_utterance(np.ones(48000, dtype=np.float32) * 0.2) is False
    # 3. 主播高相似度放行
    vf._compute_embedding = lambda _a: np.array(
        [0.8, 0.6, 0.0, 0.0], dtype=np.float32
    )
    assert vf.verify_utterance(np.ones(48000, dtype=np.float32) * 0.2) is True
    # 4. 短句 (< 2.2s) 阈值放宽 0.06 (0.44)，得分 0.46 应放行
    vf._compute_embedding = lambda _a: np.array(
        [0.46, 0.888, 0.0, 0.0], dtype=np.float32
    )
    assert vf.verify_utterance(np.ones(26000, dtype=np.float32) * 0.2) is True


def test_enroller_outlier_rejection_and_profile_lifecycle(tmp_path: Path):
    enroller = VoiceprintEnroller.__new__(VoiceprintEnroller)
    enroller.base_dir = tmp_path
    enroller.sample_rate = 16000
    enroller._denoiser = None
    vectors = [
        np.array([1.0, 0.0], dtype=np.float32),
        np.array([0.99, 0.14], dtype=np.float32),
        np.array([0.98, -0.19], dtype=np.float32),
        np.array([1.0, 0.02], dtype=np.float32),
        np.array([0.0, 1.0], dtype=np.float32),
    ]
    idx = [0]

    def fake_extract(_samples):
        v = vectors[min(idx[0], len(vectors) - 1)]
        idx[0] += 1
        return v / np.linalg.norm(v)

    enroller._extract_emb = fake_extract

    def fake_audio():
        speech = np.ones(1600, dtype=np.float32) * 0.15
        silence = np.zeros(1600, dtype=np.float32)
        for _ in range(5):
            for _ in range(15):
                yield speech
            for _ in range(4):
                yield silence
            yield silence

    res = enroller.enroll_from_stream(
        9999,
        fake_audio(),
        threading.Event(),
        source="system",
        target_speech_sec=8.0,
    )
    assert res.dropped_outliers == 1
    assert res.used_segments == 4
    info = voiceprint_info(tmp_path, 9999)
    assert info["exists"] is True
    with np.load(res.save_path) as data:
        assert float(data["raw"][0]) > 0.99
    assert delete_voiceprint(tmp_path, 9999) is True
    assert voiceprint_info(tmp_path, 9999)["exists"] is False


def test_resample_7_1_headset_to_16k_mono():
    frames = 4800
    multi = np.zeros((frames, 8), dtype="<i2")
    multi[:, 0] = 16384
    multi[:, 1] = 16384
    out = to_16k_mono_float32(multi.tobytes(), 48000, 8)
    assert out.size == 1600
    assert 0.45 < float(np.mean(out[100:-100])) < 0.55


def test_voiceprint_log_shows_configured_and_relaxed_threshold(
    tmp_path: Path, caplog
):
    profile_dir = tmp_path / "data" / "voiceprints"
    profile_dir.mkdir(parents=True)
    target = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
    np.savez(profile_dir / "7777.npz", raw=target, denoised=target)
    vf = VoiceFilter(
        tmp_path,
        7777,
        {
            "enable_voiceprint": True,
            "similarity_threshold": 0.52,
            "speaker_model": str(tmp_path / "missing_spk.onnx"),
            "denoiser_model": str(tmp_path / "missing_gtcrn.onnx"),
        },
    )
    vf._extractor = object()
    vf._compute_embedding = lambda _a: np.array(
        [0.46, 0.888, 0.0, 0.0], dtype=np.float32
    )
    with caplog.at_level("INFO", logger="autotl.voice_filter"):
        assert vf.verify_utterance(
            np.ones(26000, dtype=np.float32) * 0.2
        ) is True
    assert "阈值 0.46" in caplog.text
    assert "配置 0.52" in caplog.text
    assert "短句放宽 0.06" in caplog.text

    caplog.clear()
    vf._compute_embedding = lambda _a: np.array(
        [0.60, 0.80, 0.0, 0.0], dtype=np.float32
    )
    with caplog.at_level("INFO", logger="autotl.voice_filter"):
        assert vf.verify_utterance(
            np.ones(48000, dtype=np.float32) * 0.2
        ) is True
    assert "阈值 0.52" in caplog.text
    assert "配置 0.52" in caplog.text
    assert "短句放宽" not in caplog.text


def test_short_threshold_relax_configurable_and_hot(
    tmp_path: Path, caplog
):
    profile_dir = tmp_path / "data" / "voiceprints"
    profile_dir.mkdir(parents=True)
    target = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
    np.savez(profile_dir / "7778.npz", raw=target, denoised=target)
    vf = VoiceFilter(
        tmp_path,
        7778,
        {
            "enable_voiceprint": True,
            "similarity_threshold": 0.52,
            "short_threshold_relax": 0.12,
            "speaker_model": str(tmp_path / "missing_spk.onnx"),
            "denoiser_model": str(tmp_path / "missing_gtcrn.onnx"),
        },
    )
    vf._extractor = object()
    vf._compute_embedding = lambda _a: np.array(
        [0.44, 0.898, 0.0, 0.0], dtype=np.float32
    )
    with caplog.at_level("INFO", logger="autotl.voice_filter"):
        assert vf.verify_utterance(
            np.ones(26000, dtype=np.float32) * 0.2
        ) is True
    assert "阈值 0.40" in caplog.text
    assert "短句放宽 0.12" in caplog.text

    vf.apply_hot({"short_threshold_relax": 0.0})
    assert vf.short_threshold_relax == 0.0
    caplog.clear()
    with caplog.at_level("INFO", logger="autotl.voice_filter"):
        assert vf.verify_utterance(
            np.ones(26000, dtype=np.float32) * 0.2
        ) is False
    assert "阈值 0.52" in caplog.text
    assert "短句放宽" not in caplog.text

    vf.apply_hot({"short_threshold_relax": 0.99})
    assert vf.short_threshold_relax == 0.30
