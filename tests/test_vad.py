# -*- coding: utf-8 -*-
import numpy as np

from src.vad import EnergyVad

SR = 16000

CFG = {
    "vad": {
        "frame_ms": 30,
        "energy_threshold": 0.05,
        "min_speech_seconds": 1.5,
        "max_speech_seconds": 5.0,
        "silence_seconds": 0.3,
        "pre_roll_ms": 200,
    }
}


def tone(seconds, amp=0.1):
    n = int(SR * seconds)
    t = np.arange(n) / SR
    return (np.sin(2 * np.pi * 440 * t) * amp * 32767).astype("<i2").tobytes()


def silence(seconds):
    return np.zeros(int(SR * seconds), dtype="<i2").tobytes()


def test_stats_reports_recent_levels():
    vad = EnergyVad(CFG)
    vad.feed(tone(1.0, amp=0.1) + silence(1.0))
    stats = vad.stats()
    assert stats is not None
    assert stats["seconds"] >= 1.9
    assert set(stats["percentiles_dbfs"]) == {
        "5", "10", "20", "50", "80", "90", "95", "99"
    }
    assert stats["speech_level_dbfs"] > stats["noise_floor_dbfs"]


def test_stats_empty_returns_none():
    assert EnergyVad(CFG).stats() is None


def test_silence_emits_nothing():
    vad = EnergyVad(CFG)
    assert vad.feed(silence(1.0)) == []


def test_short_tone_below_min_speech_is_dropped():
    vad = EnergyVad(CFG)
    assert vad.feed(tone(0.5) + silence(0.5)) == []


def test_tone_then_silence_emits_one_utterance():
    vad = EnergyVad(CFG)
    out = vad.feed(tone(2.0) + silence(0.5))
    assert len(out) == 1
    assert 1.95 * SR <= len(out[0]) <= 2.2 * SR


def test_long_tone_splits_at_max_speech():
    cfg = {"vad": dict(CFG["vad"], max_speech_seconds=3.0)}
    vad = EnergyVad(cfg)
    out = vad.feed(tone(8.0) + silence(0.5))
    assert len(out) == 3
    assert 2.9 * SR <= len(out[0]) <= 3.1 * SR
    assert 2.9 * SR <= len(out[1]) <= 3.1 * SR
    assert 1.9 * SR <= len(out[2]) <= 2.2 * SR


def test_pre_roll_includes_audio_before_onset():
    vad = EnergyVad(CFG)
    out = vad.feed(silence(0.5) + tone(2.0) + silence(0.5))
    assert len(out) == 1
    # 200ms pre-roll + 2s speech；末尾静音被裁掉
    assert 2.15 * SR <= len(out[0]) <= 2.4 * SR


def test_noise_below_threshold_is_ignored():
    vad = EnergyVad(CFG)
    assert vad.feed(tone(2.0, amp=0.01) + silence(0.5)) == []


def test_flush_outputs_remaining_speech():
    vad = EnergyVad(CFG)
    assert vad.feed(tone(2.0)) == []
    out = vad.flush()
    assert len(out) == 1
    assert 1.95 * SR <= len(out[0]) <= 2.2 * SR


ADAPTIVE = {
    "vad": {
        **CFG["vad"],
        "mode": "adaptive",
        "noise_margin_db": 5.0,
        "absolute_floor_dbfs": -55.0,
        "noise_window_seconds": 3.0,
        "density_min": 0.25,
    }
}


def test_adaptive_ignores_steady_background_noise():
    vad = EnergyVad(ADAPTIVE)
    assert vad.feed(tone(3.0, amp=0.01)) == []


def test_adaptive_detects_speech_above_background():
    vad = EnergyVad(ADAPTIVE)
    out = vad.feed(
        tone(2.0, amp=0.01) + tone(2.0, amp=0.1) + tone(0.5, amp=0.01)
    )
    assert len(out) == 1
    assert 1.95 * SR <= len(out[0]) <= 2.4 * SR


def test_adaptive_tracks_louder_background():
    vad = EnergyVad(ADAPTIVE)
    out = vad.feed(
        tone(2.0, amp=0.05) + tone(2.0, amp=0.2) + tone(0.5, amp=0.05)
    )
    assert len(out) == 1
    assert 1.95 * SR <= len(out[0]) <= 2.4 * SR


def test_adaptive_density_check_discards_sparse_clicks():
    vad = EnergyVad(ADAPTIVE)
    signal = b""
    for _ in range(4):
        signal += tone(0.03, amp=0.2) + tone(0.47, amp=0.01)
    signal += tone(0.5, amp=0.01)
    assert vad.feed(signal) == []



def test_apply_hot_updates_thresholds_and_lengths():
    vad = EnergyVad(CFG)
    vad.apply_hot(
        {
            "mode": "adaptive",
            "energy_threshold": 0.1,
            "noise_margin_db": 8,
            "absolute_floor_dbfs": -45,
            "max_speech_seconds": 7,
            "silence_seconds": 1.2,
        }
    )
    assert vad.mode == "adaptive"
    assert vad.energy_threshold == 0.1
    assert vad.noise_margin_db == 8
    assert vad.absolute_floor_dbfs == -45
    assert vad.max_samples == 7 * SR
    assert vad.silence_needed == 40
