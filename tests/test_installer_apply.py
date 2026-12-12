# -*- coding: utf-8 -*-
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from packaging.installer.apply import install, recover_interrupted
from src.lock import SingleInstanceLock
from packaging.installer.install_core import (
    InstallerError,
    backup_current,
    read_install_marker,
    read_update_marker,
    requirements_hash,
    write_install_marker,
    validate_target,
    write_update_marker,
)


def make_payload(tmp_path, version="1.1.0"):
    payload = tmp_path / "payload"
    code = payload / "code"
    (code / "src").mkdir(parents=True)
    (code / "tools").mkdir()
    (code / "src" / "main.py").write_text("new code", encoding="utf-8")
    (code / "tools" / "init_config.py").write_text(
        "# init", encoding="utf-8"
    )
    (code / "VERSION").write_text(version + "\n", encoding="utf-8")
    (code / "requirements.txt").write_text(
        "bilibili-api-python==17.4.2\n", encoding="utf-8"
    )
    for name in (
        "config.example.json",
        "用户设置.example.ini",
        "提示词.example.txt",
        "components.example.json",
    ):
        (code / name).write_text("{}", encoding="utf-8")
    (payload / "python").mkdir()
    (payload / "python" / "python.exe").write_bytes(b"py")
    (payload / "wheelhouse").mkdir()
    (payload / "wheelhouse" / "x.whl").write_bytes(b"whl")
    (payload / "installer").mkdir()
    (payload / "installer" / "installer_gui.py").write_text(
        "# gui", encoding="utf-8"
    )
    return payload


def make_installed_target(tmp_path):
    target = tmp_path / "target"
    (target / "src").mkdir(parents=True)
    (target / "src" / "main.py").write_text("old code", encoding="utf-8")
    (target / "tools").mkdir()
    (target / "tools" / "init_config.py").write_text(
        "# old init", encoding="utf-8"
    )
    (target / "data").mkdir()
    (target / "data" / "log.txt").write_text("data", encoding="utf-8")
    (target / "config.json").write_text("old config", encoding="utf-8")
    (target / "21399689术语表.txt").write_text(
        "user glossary", encoding="utf-8"
    )
    (target / ".venv" / "Scripts").mkdir(parents=True)
    (target / ".venv" / "Scripts" / "python.exe").write_bytes(b"venv")
    (target / "requirements.txt").write_text(
        "old requirement\n", encoding="utf-8"
    )
    write_install_marker(target, {"version": "1.0.0"})
    return target


class FakeRunner:
    def __init__(self, venv_python: Path, fail_on: str = ""):
        self.venv_python = venv_python
        self.fail_on = fail_on
        self.commands = []

    def __call__(self, cmd, cwd=None):
        self.commands.append([str(item) for item in cmd])
        text = " ".join(str(item) for item in cmd)
        if "-m venv" in text:
            self.venv_python.parent.mkdir(parents=True, exist_ok=True)
            self.venv_python.write_bytes(b"new venv")
        if self.fail_on and self.fail_on in text:
            return subprocess.CompletedProcess(cmd, 1, "", "boom")
        return subprocess.CompletedProcess(cmd, 0, "", "")


def test_install_copies_payload_and_writes_marker(tmp_path):
    payload = make_payload(tmp_path)
    target = tmp_path / "target"
    runner = FakeRunner(target / ".venv" / "Scripts" / "python.exe")

    marker = install(payload, target, runner=runner)

    assert marker["version"] == "1.1.0"
    assert (target / "src" / "main.py").read_text(encoding="utf-8") == (
        "new code"
    )
    assert (target / "install.json").exists()
    assert read_update_marker(target) is None
    assert any("--no-index" in cmd for cmd in runner.commands)


def test_install_rolls_back_on_dependency_failure(tmp_path):
    payload = make_payload(tmp_path)
    target = make_installed_target(tmp_path)
    runner = FakeRunner(
        target / ".venv" / "Scripts" / "python.exe", fail_on="pip"
    )

    with pytest.raises(InstallerError):
        install(payload, target, runner=runner)

    assert (target / "src" / "main.py").read_text(encoding="utf-8") == (
        "old code"
    )
    assert (target / "config.json").read_text(encoding="utf-8") == (
        "old config"
    )
    assert (target / ".venv" / "Scripts" / "python.exe").read_bytes() == (
        b"venv"
    )
    assert (target / "data" / "log.txt").read_text(encoding="utf-8") == "data"
    assert read_install_marker(target)["version"] == "1.0.0"
    assert read_update_marker(target) is None


def test_update_preserves_data_and_glossary(tmp_path):
    payload = make_payload(tmp_path)
    target = make_installed_target(tmp_path)
    runner = FakeRunner(target / ".venv" / "Scripts" / "python.exe")

    marker = install(payload, target, runner=runner)

    assert marker["version"] == "1.1.0"
    assert (target / "src" / "main.py").read_text(encoding="utf-8") == (
        "new code"
    )
    assert (target / "data" / "log.txt").read_text(encoding="utf-8") == "data"
    assert (target / "21399689术语表.txt").read_text(
        encoding="utf-8"
    ) == "user glossary"


def test_recover_interrupted_update(tmp_path):
    target = make_installed_target(tmp_path)
    backup = backup_current(target, "1.0.0")
    (target / "src" / "main.py").write_text("broken new", encoding="utf-8")
    write_update_marker(
        target, {"backup": str(backup), "to_version": "1.1.0"}
    )

    assert recover_interrupted(target) is True
    assert (target / "src" / "main.py").read_text(encoding="utf-8") == (
        "old code"
    )
    assert read_update_marker(target) is None


def test_install_reinstalls_deps_when_venv_missing(tmp_path):
    payload = make_payload(tmp_path)
    target = make_installed_target(tmp_path)
    shutil.rmtree(target / ".venv")
    write_install_marker(
        target,
        {
            "version": "1.0.0",
            "requirements_hash": requirements_hash(
                payload / "code" / "requirements.txt"
            ),
        },
    )
    runner = FakeRunner(target / ".venv" / "Scripts" / "python.exe")

    install(payload, target, runner=runner)

    assert any("--no-index" in cmd for cmd in runner.commands)


def test_install_aborts_before_touching_files_when_locked(tmp_path):
    payload = make_payload(tmp_path)
    target = make_installed_target(tmp_path)
    holder = SingleInstanceLock(target / "data" / "bot.lock")
    assert holder.acquire() is True
    try:
        with pytest.raises(InstallerError, match="正在运行"):
            install(
                payload,
                target,
                runner=FakeRunner(
                    target / ".venv" / "Scripts" / "python.exe"
                ),
            )
        assert (target / "src" / "main.py").read_text(
            encoding="utf-8"
        ) == "old code"
    finally:
        holder.release()


def test_first_install_failure_cleans_up_and_allows_retry(tmp_path):
    payload = make_payload(tmp_path)
    target = tmp_path / "target"
    target.mkdir()
    (target / "unins000.exe").write_bytes(b"u")
    (target / "_install").mkdir()
    runner = FakeRunner(
        target / ".venv" / "Scripts" / "python.exe", fail_on="pip"
    )

    with pytest.raises(InstallerError):
        install(payload, target, runner=runner)

    assert not (target / "src").exists()
    assert not (target / ".venv").exists()
    assert (target / "unins000.exe").exists()
    validate_target(target)


def test_install_rolls_back_on_smoke_failure(tmp_path):
    payload = make_payload(tmp_path)
    target = make_installed_target(tmp_path)
    runner = FakeRunner(
        target / ".venv" / "Scripts" / "python.exe",
        fail_on="bilibili_api",
    )

    with pytest.raises(InstallerError):
        install(payload, target, runner=runner)

    assert (target / "src" / "main.py").read_text(
        encoding="utf-8"
    ) == "old code"
    assert (target / "config.json").read_text(encoding="utf-8") == (
        "old config"
    )
    assert read_install_marker(target)["version"] == "1.0.0"
    assert read_update_marker(target) is None


def test_install_skips_pip_when_hash_and_venv_match(tmp_path):
    payload = make_payload(tmp_path)
    target = make_installed_target(tmp_path)
    write_install_marker(
        target,
        {
            "version": "1.0.0",
            "requirements_hash": requirements_hash(
                payload / "code" / "requirements.txt"
            ),
        },
    )
    runner = FakeRunner(target / ".venv" / "Scripts" / "python.exe")

    install(payload, target, runner=runner)

    assert not any("--no-index" in cmd for cmd in runner.commands), runner.commands


def test_install_rebuilds_venv_when_python_changes(tmp_path):
    payload = make_payload(tmp_path)
    target = make_installed_target(tmp_path)
    write_install_marker(
        target,
        {
            "version": "1.0.0",
            "requirements_hash": requirements_hash(
                payload / "code" / "requirements.txt"
            ),
            "python_version": "3.11.0",
        },
    )
    runner = FakeRunner(target / ".venv" / "Scripts" / "python.exe")

    install(payload, target, runner=runner)

    assert any("-m venv" in " ".join(cmd) for cmd in runner.commands)
    assert any("--no-index" in cmd for cmd in runner.commands)


def test_rollback_failure_keeps_update_marker(tmp_path, monkeypatch):
    import packaging.installer.apply as apply_mod

    payload = make_payload(tmp_path)
    target = make_installed_target(tmp_path)
    runner = FakeRunner(
        target / ".venv" / "Scripts" / "python.exe", fail_on="pip"
    )

    def fail_restore(*args, **kwargs):
        raise OSError("locked")

    monkeypatch.setattr(apply_mod.core, "restore_backup", fail_restore)
    with pytest.raises(InstallerError, match="回滚"):
        install(payload, target, runner=runner)
    assert read_update_marker(target) is not None


def test_install_supports_chinese_target_path(tmp_path):
    payload = make_payload(tmp_path)
    target = tmp_path / "中文 安装目录"
    runner = FakeRunner(target / ".venv" / "Scripts" / "python.exe")

    marker = install(payload, target, runner=runner)

    assert marker["install_dir"] == str(target)
    assert (target / "src" / "main.py").exists()
