# -*- coding: utf-8 -*-
import json
import os
from pathlib import Path

import pytest

from packaging.installer.install_core import (
    InstallerError,
    backup_current,
    compare_versions,
    copy_payload,
    lock_held,
    parse_version,
    read_install_marker,
    requirements_hash,
    restore_backup,
    validate_target,
    write_install_marker,
)


def test_parse_version_and_compare():
    assert parse_version("1.2.3") == (1, 2, 3)
    assert compare_versions("1.2.3", "1.2.4") < 0
    assert compare_versions("1.10.0", "1.9.9") > 0
    assert compare_versions("1.0", "1.0.0") == 0


def test_validate_target_accepts_empty_and_marker(tmp_path):
    validate_target(tmp_path)
    write_install_marker(tmp_path, {"version": "1.0.0"})
    validate_target(tmp_path)


def test_validate_target_rejects_nonempty_without_marker(tmp_path):
    (tmp_path / "random.txt").write_text("x", encoding="utf-8")
    with pytest.raises(InstallerError, match="空目录"):
        validate_target(tmp_path)


def test_validate_target_ignores_inno_uninstaller_files(tmp_path):
    (tmp_path / "unins000.exe").write_bytes(b"")
    (tmp_path / "unins000.dat").write_bytes(b"")
    (tmp_path / "_install").mkdir()
    validate_target(tmp_path)


def test_requirements_hash_changes(tmp_path):
    req = tmp_path / "requirements.txt"
    req.write_text("a==1\n", encoding="utf-8")
    first = requirements_hash(req)
    req.write_text("a==2\n", encoding="utf-8")
    assert requirements_hash(req) != first
    assert requirements_hash(tmp_path / "missing.txt") == ""


@pytest.mark.skipif(os.name != "nt", reason="Windows lock only")
def test_lock_held_for_real_locked_file(tmp_path):
    from src.lock import SingleInstanceLock

    lock = tmp_path / "bot.lock"
    lock.write_bytes(b"\0")
    holder = SingleInstanceLock(lock)
    assert holder.acquire() is True
    try:
        assert lock_held(lock) is True
    finally:
        holder.release()
    assert lock_held(lock) is False


def make_target(tmp_path):
    target = tmp_path / "target"
    (target / "src").mkdir(parents=True)
    (target / "src" / "main.py").write_text("old code", encoding="utf-8")
    (target / "data").mkdir()
    (target / "data" / "log.txt").write_text("data", encoding="utf-8")
    (target / "config.json").write_text("old config", encoding="utf-8")
    (target / "21399689术语表.txt").write_text(
        "user glossary", encoding="utf-8"
    )
    (target / ".venv" / "Scripts").mkdir(parents=True)
    (target / ".venv" / "Scripts" / "python.exe").write_bytes(b"venv")
    write_install_marker(target, {"version": "1.0.0"})
    return target


def test_backup_and_restore_keep_user_files(tmp_path):
    target = make_target(tmp_path)
    backup = backup_current(target, "1.0.0")

    (target / "src" / "main.py").write_text("new code", encoding="utf-8")
    (target / "config.json").write_text("new config", encoding="utf-8")
    (target / ".venv" / "Scripts" / "python.exe").write_bytes(b"new venv")

    restore_backup(target, backup)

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
    assert (target / "21399689术语表.txt").read_text(
        encoding="utf-8"
    ) == "user glossary"
    assert read_install_marker(target)["version"] == "1.0.0"


def test_backup_keeps_only_latest(tmp_path):
    target = make_target(tmp_path)
    old = target / "backup" / "0.9.0"
    old.mkdir(parents=True)
    backup_current(target, "1.0.0")
    assert not old.exists()
    assert (target / "backup" / "1.0.0").exists()


def test_copy_payload_copies_glossary_seed_when_missing(tmp_path):
    payload = tmp_path / "payload"
    (payload / "code").mkdir(parents=True)
    (payload / "code" / "21399689术语表.txt").write_text(
        "seed glossary", encoding="utf-8"
    )
    target = tmp_path / "target"
    copy_payload(payload, target)
    assert (target / "21399689术语表.txt").read_text(
        encoding="utf-8"
    ) == "seed glossary"


def test_copy_payload_does_not_overwrite_user_files(tmp_path):
    payload = tmp_path / "payload"
    (payload / "code" / "src").mkdir(parents=True)
    (payload / "code" / "src" / "main.py").write_text(
        "new code", encoding="utf-8"
    )
    (payload / "code" / "config.json").write_text(
        "payload config", encoding="utf-8"
    )
    (payload / "code" / "21399689术语表.txt").write_text(
        "seed glossary", encoding="utf-8"
    )
    (payload / "python").mkdir()
    (payload / "python" / "python.exe").write_bytes(b"python")
    (payload / "wheelhouse").mkdir()
    (payload / "wheelhouse" / "x.whl").write_bytes(b"whl")
    (payload / "installer").mkdir()
    (payload / "installer" / "installer_gui.py").write_text(
        "# helper", encoding="utf-8"
    )

    target = make_target(tmp_path)
    copy_payload(payload, target, keep_existing=True)

    assert (target / "src" / "main.py").read_text(encoding="utf-8") == (
        "new code"
    )
    assert (target / "config.json").read_text(encoding="utf-8") == (
        "old config"
    )
    assert (target / "21399689术语表.txt").read_text(
        encoding="utf-8"
    ) == "user glossary"
    assert (target / "data" / "log.txt").read_text(encoding="utf-8") == "data"
    assert (target / "python" / "python.exe").read_bytes() == b"python"
    assert (target / "wheelhouse" / "x.whl").read_bytes() == b"whl"
    assert (target / "installer" / "installer_gui.py").exists()


def test_copy_payload_removes_stale_code_and_wheelhouse(tmp_path):
    payload = tmp_path / "payload"
    (payload / "code" / "src").mkdir(parents=True)
    (payload / "code" / "src" / "new.py").write_text("new", encoding="utf-8")
    (payload / "wheelhouse").mkdir()
    (payload / "wheelhouse" / "new.whl").write_bytes(b"new")

    target = tmp_path / "target"
    (target / "src").mkdir(parents=True)
    (target / "src" / "old.py").write_text("old", encoding="utf-8")
    (target / "README.md").write_text("old readme", encoding="utf-8")
    (target / "wheelhouse").mkdir()
    (target / "wheelhouse" / "old.whl").write_bytes(b"old")

    copy_payload(payload, target)

    assert not (target / "src" / "old.py").exists()
    assert (target / "src" / "new.py").exists()
    assert not (target / "README.md").exists()
    assert not (target / "wheelhouse" / "old.whl").exists()
    assert (target / "wheelhouse" / "new.whl").exists()


def test_cleanup_failed_install_removes_code_keeps_inno_and_data(tmp_path):
    from packaging.installer.install_core import cleanup_failed_install

    target = tmp_path / "target"
    (target / "src").mkdir(parents=True)
    (target / "src" / "main.py").write_text("x", encoding="utf-8")
    (target / ".venv" / "Scripts").mkdir(parents=True)
    (target / ".venv" / "Scripts" / "python.exe").write_bytes(b"v")
    (target / "python").mkdir()
    (target / "python" / "python.exe").write_bytes(b"p")
    (target / "wheelhouse").mkdir()
    (target / "wheelhouse" / "x.whl").write_bytes(b"w")
    (target / "installer").mkdir()
    (target / "installer" / "x.py").write_text("i", encoding="utf-8")
    (target / "unins000.exe").write_bytes(b"u")
    (target / "_install").mkdir()
    (target / "data").mkdir()
    (target / "data" / "log.txt").write_text("data", encoding="utf-8")

    cleanup_failed_install(target)

    assert not (target / "src").exists()
    assert not (target / ".venv").exists()
    assert not (target / "python").exists()
    assert not (target / "wheelhouse").exists()
    assert not (target / "installer").exists()
    assert (target / "unins000.exe").exists()
    assert (target / "_install").exists()
    assert (target / "data" / "log.txt").exists()


def test_installer_script_has_keep_components_uninstall_choice():
    script = (
        Path(__file__).resolve().parents[1]
        / "packaging"
        / "installer.iss"
    ).read_text(encoding="utf-8")
    assert "保留相关组件和配置" in script
    assert "KeepBox.Checked := True" in script
    assert "UninstallDeleteAll := not KeepBox.Checked" in script
    assert "/UNINSTALLPROMPT" in script
    assert "UpdateUninstallRegistryEntry" in script
    assert "DelTree(ExpandConstant('{app}'), True, True, True)" in script
