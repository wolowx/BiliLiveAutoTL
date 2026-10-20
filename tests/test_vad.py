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
