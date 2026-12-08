# -*- coding: utf-8 -*-
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src import asr_setup


class FakeRunner:
    def __init__(self):
        self.calls = []

    def __call__(self, cmd, **kwargs):
        self.calls.append((list(cmd), kwargs))
        if "venv" in cmd:
            venv_dir = Path(cmd[-1])
            python = asr_setup.venv_python(venv_dir)
            python.parent.mkdir(parents=True, exist_ok=True)
            python.write_bytes(b"")
        return SimpleNamespace(returncode=0, stdout="", stderr="")


def test_detect_nvidia_gpus(monkeypatch):
    monkeypatch.setattr(
        asr_setup.shutil,
        "which",
        lambda name: "nvidia-smi" if name == "nvidia-smi" else None,
    )

    def runner(cmd, **kwargs):
        return SimpleNamespace(
            returncode=0,
            stdout="NVIDIA GeForce RTX 3060, 12288 MiB\n",
            stderr="",
        )

    assert asr_setup.detect_nvidia_gpus(runner) == [
        "NVIDIA GeForce RTX 3060, 12288 MiB"
    ]


def test_detect_nvidia_gpus_without_smi(monkeypatch):
    monkeypatch.setattr(asr_setup.shutil, "which", lambda name: None)
    assert asr_setup.detect_nvidia_gpus() == []


def test_venv_python_uses_scripts_on_windows(tmp_path):
    path = asr_setup.venv_python(tmp_path / "asr-venv")
    assert path.name.lower() == "python.exe" or path.name == "python"


def test_python_candidates_prefers_managed(tmp_path):
    managed = asr_setup.managed_python(tmp_path)
    managed.parent.mkdir(parents=True)
    managed.write_bytes(b"")
    candidates = asr_setup.python_candidates(tmp_path)
    assert candidates[0] == [str(managed)]


def test_install_asr_runtime_creates_venv_and_writes_state(tmp_path):
    root = tmp_path
    runner = FakeRunner()
    python = asr_setup.ensure_asr_runtime(
        root,
        "cuda",
        python_cmd=[r"C:\Python312\python.exe"],
        runner=runner,
        verify=lambda _python: True,
    )

    assert python.exists()
    state = json.loads((root / "data" / "runtime" / "asr.json").read_text("utf-8"))
    assert state["flavor"] == "cuda"
    assert state["python"] == "data/asr-venv/Scripts/python.exe"
    commands = [" ".join(cmd) for cmd, _ in runner.calls]
    assert any("requirements-asr-cuda.txt" in cmd for cmd in commands)
    assert any(asr_setup.PIP_INDEX in cmd for cmd in commands)


def test_install_asr_runtime_cpu_uses_cpu_requirements(tmp_path):
    runner = FakeRunner()
    asr_setup.ensure_asr_runtime(
        tmp_path,
        "cpu",
        python_cmd=[r"C:\Python312\python.exe"],
        runner=runner,
        verify=lambda _python: True,
    )
    commands = [" ".join(cmd) for cmd, _ in runner.calls]
    assert any("requirements-asr-cpu.txt" in cmd for cmd in commands)


def test_install_asr_runtime_can_stream_pip_output(tmp_path):
    runner = FakeRunner()
    asr_setup.ensure_asr_runtime(
        tmp_path,
        "cuda",
        python_cmd=[r"C:\Python312\python.exe"],
        runner=runner,
        verify=lambda _python: True,
        capture=False,
    )
    assert all("capture_output" not in kwargs for _, kwargs in runner.calls)


def test_install_asr_runtime_rejects_unknown_flavor(tmp_path):
    with pytest.raises(asr_setup.AsrSetupError):
        asr_setup.ensure_asr_runtime(
            tmp_path,
            "rocm",
            python_cmd=[r"C:\Python312\python.exe"],
            runner=FakeRunner(),
            verify=lambda _python: True,
        )


def test_install_asr_runtime_fails_when_verify_fails(tmp_path):
    with pytest.raises(asr_setup.AsrSetupError):
        asr_setup.ensure_asr_runtime(
            tmp_path,
            "cuda",
            python_cmd=[r"C:\Python312\python.exe"],
            runner=FakeRunner(),
            verify=lambda _python: False,
        )
    assert not (tmp_path / "data" / "runtime" / "asr.json").exists()


def test_asr_install_state_detects_external_python(tmp_path):
    python = tmp_path / "external" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")
    state = asr_setup.asr_install_state(
        tmp_path,
        {"asr": {"python_path": str(python)}},
    )
    assert state["external"] is True
    assert state["managed"] is False
    assert state["needs_install"] is False


def test_asr_install_state_managed(tmp_path):
    runtime = tmp_path / "data" / "runtime"
    runtime.mkdir(parents=True)
    (runtime / "asr.json").write_text(
        json.dumps({"flavor": "cuda", "python": "data/asr-venv/Scripts/python.exe"}),
        encoding="utf-8",
    )
    python = tmp_path / "data" / "asr-venv" / "Scripts" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")
    state = asr_setup.asr_install_state(tmp_path, {})
    assert state["managed"] is True
    assert state["needs_install"] is False


def test_runtime_status_reads_state(tmp_path):
    runtime = tmp_path / "data" / "runtime"
    runtime.mkdir(parents=True)
    (runtime / "asr.json").write_text(
        json.dumps(
            {
                "flavor": "cuda",
                "python": "data/asr-venv/Scripts/python.exe",
            }
        ),
        encoding="utf-8",
    )
    venv_python = tmp_path / "data" / "asr-venv" / "Scripts" / "python.exe"
    venv_python.parent.mkdir(parents=True)
    venv_python.write_bytes(b"")

    status = asr_setup.asr_runtime_status(tmp_path)
    assert status["installed"] is True
    assert status["flavor"] == "cuda"
    assert status["python"] == str(venv_python)


def test_model_status_detects_snapshot(tmp_path):
    model_root = tmp_path / "data" / "models"
    snapshot = model_root / "iic--SenseVoiceSmall" / "snapshots" / "abc"
    snapshot.mkdir(parents=True)
    (snapshot / "model.pt").write_bytes(b"x" * 10)

    status = asr_setup.asr_model_status(
        model_root / "iic--SenseVoiceSmall"
    )
    assert status["installed"] is True
    assert status["snapshot"] == str(snapshot)
    assert status["size_bytes"] == 10


def test_model_status_missing(tmp_path):
    status = asr_setup.asr_model_status(tmp_path / "nope")
    assert status["installed"] is False
    assert status["size_bytes"] == 0


def test_download_asr_model_creates_snapshot(tmp_path):
    def fake_download(model_id, cache_dir, python):
        snapshot = Path(cache_dir) / "iic--SenseVoiceSmall" / "snapshots" / "abc"
        snapshot.mkdir(parents=True)
        (snapshot / "model.pt").write_bytes(b"weights")
        return snapshot

    model_path = asr_setup.download_asr_model(
        tmp_path,
        python=[r"C:\asr-venv\Scripts\python.exe"],
        downloader=fake_download,
    )

    assert model_path.name == "iic--SenseVoiceSmall"
    status = asr_setup.asr_model_status(model_path)
    assert status["installed"] is True
    assert status["size_bytes"] == 7


def test_update_config_asr_paths(tmp_path):
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps({"asr": {"device": "cuda:0"}, "room_id": 1}),
        encoding="utf-8",
    )
    asr_setup.update_config_asr_paths(
        config_path,
        python_path=tmp_path / "asr-venv" / "Scripts" / "python.exe",
        model_path=tmp_path / "models" / "SenseVoiceSmall",
    )
    data = json.loads(config_path.read_text(encoding="utf-8"))
    assert data["asr"]["device"] == "cuda:0"
    assert data["asr"]["python_path"].endswith("python.exe")
    assert data["asr"]["model_path"].endswith("SenseVoiceSmall")
    assert data["room_id"] == 1


def test_requirements_files_exist():
    root = Path(__file__).resolve().parents[1]
    for name in (
        "requirements-asr.txt",
        "requirements-asr-cuda.txt",
        "requirements-asr-cpu.txt",
    ):
        assert (root / name).is_file()
