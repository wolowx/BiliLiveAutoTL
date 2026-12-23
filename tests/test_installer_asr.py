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


def test_asr_runtime_needs_update_detects_old_or_changed_requirements(tmp_path):
    from packaging.installer.asr_step import asr_runtime_needs_update

    assert asr_runtime_needs_update(tmp_path) == (False, "auto", "")
    make_partial(tmp_path)
    torch_version = (
        tmp_path
        / ASR_VENV
        / "Lib"
        / "site-packages"
        / "torch"
        / "version.py"
    )
    torch_version.parent.mkdir(parents=True)
    torch_version.write_text("__version__ = '2.9.1+cpu'\n", encoding="utf-8")
    (tmp_path / "requirements-asr-cpu.txt").write_text(
        "torch==2.8.0+cpu\n", encoding="utf-8"
    )
    needs, flavor, _reason = asr_runtime_needs_update(tmp_path)
    assert needs is True
    assert flavor == "cpu"

    import hashlib

    digest = hashlib.sha256(
        (tmp_path / "requirements-asr-cpu.txt").read_bytes()
    ).hexdigest()
    (tmp_path / STATE_RELATIVE).write_text(
        '{"flavor": "cpu", "requirements_hash": "' + digest + '"}',
        encoding="utf-8",
    )
    assert asr_runtime_needs_update(tmp_path) == (False, "cpu", "")


def test_run_asr_skips_model_download_when_model_installed(tmp_path):
    from packaging.installer.asr_step import MODEL_REQUIRED_FILES

    model = tmp_path / MODEL_RELATIVE
    model.mkdir(parents=True)
    for name in MODEL_REQUIRED_FILES:
        (model / name).write_bytes(b"weights")
    calls = []

    class FakeProc:
        stdout = []
        returncode = 0

        def wait(self):
            return 0

    def fake_popen(cmd, **kwargs):
        calls.append(list(cmd))
        return FakeProc()

    assert (
        run_asr(
            tmp_path,
            tmp_path / "python.exe",
            popen=fake_popen,
            flavor="cpu",
        )
        is True
    )
    assert len(calls) == 1
    assert "--flavor" in calls[0]
    assert calls[0][calls[0].index("--flavor") + 1] == "cpu"
    assert "download-model" not in calls[0]


def test_console_segments_splits_progress_and_lines():
    from packaging.installer.asr_step import _iter_console_segments

    segments = list(
        _iter_console_segments(
            ["下载中 10%\r下载中 20%\r下载：model.pt\n完成\r\n"]
        )
    )
    assert segments == [
        ("progress", "下载中 10%"),
        ("progress", "下载中 20%"),
        ("line", "下载：model.pt"),
        ("line", "完成"),
    ]
