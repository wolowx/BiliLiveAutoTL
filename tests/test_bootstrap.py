# -*- coding: utf-8 -*-
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools import bootstrap


class FakeRunner:
    def __init__(self, version="3.12.10"):
        self.version = version
        self.calls = []

    def __call__(self, cmd, **kwargs):
        self.calls.append((list(cmd), kwargs))
        if "venv" in cmd:
            venv_dir = Path(cmd[-1])
            python = bootstrap.bot_python(venv_dir.parent)
            python.parent.mkdir(parents=True, exist_ok=True)
            python.write_bytes(b"")
        return SimpleNamespace(
            returncode=0, stdout=self.version + "\n", stderr=""
        )


def test_run_python_version_check():
    runner = FakeRunner("3.12.10")
    assert bootstrap.python_version_ok(
        [r"C:\Python312\python.exe"], runner=runner
    )
    assert not bootstrap.python_version_ok(
        [r"C:\Python311\python.exe"], runner=FakeRunner("3.11.9")
    )


def test_ensure_bot_venv_creates_and_installs(tmp_path):
    runner = FakeRunner()
    python = bootstrap.ensure_bot_venv(
        tmp_path,
        python_cmd=[r"C:\Python312\python.exe"],
        runner=runner,
    )
    assert python.is_file()
    commands = [" ".join(cmd) for cmd, _ in runner.calls]
    assert any("requirements.txt" in cmd for cmd in commands)
    assert any("pip" in cmd and "install" in cmd for cmd in commands)
    assert any(bootstrap.PIP_INDEX in cmd for cmd in commands)


def test_bootstrap_reports_missing_python(tmp_path):
    runner = FakeRunner("3.11.9")
    with pytest.raises(bootstrap.BootstrapError):
        bootstrap.ensure_bot_venv(
            tmp_path,
            python_cmd=[r"C:\Python311\python.exe"],
            runner=runner,
        )
