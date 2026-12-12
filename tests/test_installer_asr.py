# -*- coding: utf-8 -*-
import threading

from packaging.installer.asr_step import (
    ASR_VENV,
    MODEL_RELATIVE,
    STATE_RELATIVE,
    asr_installed,
    cleanup_partial,
    run_asr,
)


def make_partial(target):
    venv = target / ASR_VENV
    (venv / "Scripts").mkdir(parents=True)
    (venv / "Scripts" / "python.exe").write_bytes(b"partial")
    model = target / MODEL_RELATIVE
    model.mkdir(parents=True)
    (model / "model.bin").write_bytes(b"partial")
    state = target / STATE_RELATIVE
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text("{}", encoding="utf-8")


def test_cleanup_partial_removes_asr_venv_and_model(tmp_path):
    make_partial(tmp_path)
    cleanup_partial(tmp_path)
    assert not (tmp_path / ASR_VENV).exists()
    assert not (tmp_path / MODEL_RELATIVE).exists()
    assert not (tmp_path / STATE_RELATIVE).exists()


def test_cleanup_partial_preserves_existing_when_asked(tmp_path):
    make_partial(tmp_path)
    preserve = (
        tmp_path / ASR_VENV,
        tmp_path / MODEL_RELATIVE,
        tmp_path / STATE_RELATIVE,
    )
    cleanup_partial(tmp_path, preserve)
    assert (tmp_path / ASR_VENV).exists()
    assert (tmp_path / MODEL_RELATIVE).exists()
    assert (tmp_path / STATE_RELATIVE).exists()


def test_asr_installed_requires_venv_and_model(tmp_path):
    make_partial(tmp_path)
    assert asr_installed(tmp_path) is True
    import shutil

    shutil.rmtree(tmp_path / MODEL_RELATIVE)
    assert asr_installed(tmp_path) is False


def test_run_asr_returns_false_when_cancelled(tmp_path):
    cancel = threading.Event()
    cancel.set()

    assert run_asr(tmp_path, tmp_path / "python.exe", cancel=cancel) is False
    assert not (tmp_path / ASR_VENV).exists()


def test_run_asr_cancel_preserves_existing_asr(tmp_path):
    make_partial(tmp_path)
    cancel = threading.Event()
    cancel.set()

    assert run_asr(tmp_path, tmp_path / "python.exe", cancel=cancel) is False
    assert (tmp_path / ASR_VENV).exists()
    assert (tmp_path / MODEL_RELATIVE).exists()
    assert (tmp_path / STATE_RELATIVE).exists()
