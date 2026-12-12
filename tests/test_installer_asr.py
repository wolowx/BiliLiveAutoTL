# -*- coding: utf-8 -*-
import threading

from packaging.installer.asr_step import cleanup_partial, run_asr


def make_partial(target):
    venv = target / "data" / "asr-venv"
    venv.mkdir(parents=True)
    (venv / "python.exe").write_bytes(b"partial")
    model = target / "data" / "models" / "iic--SenseVoiceSmall"
    model.mkdir(parents=True)
    (model / "model.bin").write_bytes(b"partial")
    (target / "data" / "asr.json").write_text("{}", encoding="utf-8")


def test_cleanup_partial_removes_asr_venv_and_model(tmp_path):
    make_partial(tmp_path)
    cleanup_partial(tmp_path)
    assert not (tmp_path / "data" / "asr-venv").exists()
    assert not (
        tmp_path / "data" / "models" / "iic--SenseVoiceSmall"
    ).exists()
    assert not (tmp_path / "data" / "asr.json").exists()


def test_run_asr_returns_false_when_cancelled(tmp_path):
    make_partial(tmp_path)
    cancel = threading.Event()
    cancel.set()

    assert run_asr(tmp_path, tmp_path / "python.exe", cancel=cancel) is False
    assert not (tmp_path / "data" / "asr-venv").exists()
