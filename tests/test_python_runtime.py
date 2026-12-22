# -*- coding: utf-8 -*-
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src import python_runtime


class FakeRunner:
    def __init__(self, version="3.12.10", create=True):
        self.version = version
        self.create = create
        self.calls = []

    def __call__(self, cmd, **kwargs):
        self.calls.append((list(cmd), kwargs))
        target = None
        for item in cmd:
            if str(item).startswith("TargetDir="):
                target = Path(str(item).split("=", 1)[1])
        if target is not None and self.create:
            target.mkdir(parents=True, exist_ok=True)
            (target / "python.exe").write_bytes(b"")
        return SimpleNamespace(
            returncode=0, stdout=self.version + "\n", stderr=""
        )


def test_managed_python_path(tmp_path):
    path = python_runtime.managed_python(tmp_path)
    assert "python312" in str(path)


def test_install_python_runs_installer_and_verifies(tmp_path):
    installer = tmp_path / "python-installer.exe"
    installer.write_bytes(b"")
    target = tmp_path / "data" / "runtime" / "python312"
    runner = FakeRunner("3.12.10")
    python = python_runtime.install_python(
        installer,
        target,
        runner=runner,
        verify=lambda _python: "3.12.10",
    )

    assert python == python_runtime.managed_python(tmp_path)
    assert python.is_file()
    commands = [" ".join(cmd) for cmd, _ in runner.calls]
    assert any("InstallAllUsers=0" in cmd for cmd in commands)


def test_install_python_rejects_wrong_version(tmp_path):
    installer = tmp_path / "python-installer.exe"
    installer.write_bytes(b"")
    target = tmp_path / "data" / "runtime" / "python312"
    with pytest.raises(python_runtime.PythonSetupError):
        python_runtime.install_python(
            installer,
            target,
            runner=FakeRunner(),
            verify=lambda _python: "3.11.9",
        )


def test_python_status_reports_installed(tmp_path):
    python = python_runtime.managed_python(tmp_path)
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")
    status = python_runtime.python_status(
        tmp_path, version_reader=lambda _python: "3.12.10"
    )
    assert status["installed"] is True
    assert status["version"] == "3.12.10"


def test_find_python312(monkeypatch):
    monkeypatch.setattr(
        python_runtime,
        "python_candidates",
        lambda root=None: [["python311"], ["python312"]],
    )

    def runner(cmd, **kwargs):
        version = "3.12.10" if cmd[0] == "python312" else "3.11.9"
        return SimpleNamespace(
            returncode=0, stdout=version + "\n", stderr=""
        )

    assert python_runtime.find_python312(runner=runner) == ["python312"]


def test_find_python312_missing(monkeypatch):
    monkeypatch.setattr(
        python_runtime, "python_candidates", lambda root=None: [["a"]]
    )

    def runner(cmd, **kwargs):
        return SimpleNamespace(
            returncode=1, stdout="", stderr="no"
        )

    assert python_runtime.find_python312(runner=runner) is None


def test_python_status_missing(tmp_path):
    status = python_runtime.python_status(tmp_path)
    assert status["installed"] is False


def test_python_status_detects_bundled_python(tmp_path):
    bundled = tmp_path / "python" / "python.exe"
    bundled.parent.mkdir(parents=True)
    bundled.write_bytes(b"")
    status = python_runtime.python_status(
        tmp_path, version_reader=lambda _path: "3.12.10"
    )
    assert status["installed"] is True
    assert status["source"] == "bundled"
    assert status["path"] == str(bundled)
    assert status["version"] == "3.12.10"


def test_python_status_detects_project_venv(tmp_path):
    venv_python = tmp_path / ".venv" / "Scripts" / "python.exe"
    venv_python.parent.mkdir(parents=True)
    venv_python.write_bytes(b"")
    status = python_runtime.python_status(
        tmp_path, version_reader=lambda _path: "3.12.10"
    )
    assert status["installed"] is True
    assert status["source"] == "venv"
    assert status["path"] == str(venv_python)


def test_python_candidates_normalizes_pythonw(monkeypatch, tmp_path):
    bundle = tmp_path / "python"
    bundle.mkdir()
    console = bundle / "python.exe"
    windowless = bundle / "pythonw.exe"
    console.write_bytes(b"")
    windowless.write_bytes(b"")
    from src import asr_setup

    monkeypatch.setattr(asr_setup.shutil, "which", lambda _name: None)
    monkeypatch.setattr(
        asr_setup, "sys", SimpleNamespace(executable=str(windowless))
    )
    candidates = asr_setup.python_candidates(tmp_path)
    assert [str(console)] in candidates
    assert [str(windowless)] not in candidates


def test_manifest_python_entry_is_valid():
    root = Path(__file__).resolve().parents[1]
    data = json.loads((root / "components.example.json").read_text("utf-8"))
    python = data.get("python")
    assert python is not None
    assert python["latest"].startswith("3.12")
