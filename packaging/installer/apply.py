# -*- coding: utf-8 -*-
"""安装/更新编排：复制 payload、创建 venv、离线依赖、回滚。"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import time
from pathlib import Path

from packaging.installer import install_core as core


def _default_runner(cmd, cwd=None):
    return subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )


def _run(cmd, runner, cwd=None) -> None:
    result = runner(cmd, cwd=str(cwd) if cwd else None)
    code = getattr(result, "returncode", 0)
    if code != 0:
        stderr = str(getattr(result, "stderr", "") or "").strip()
        raise core.InstallerError(
            f"命令失败（{code}）：{' '.join(str(c) for c in cmd)}"
            + (f"\n{stderr}" if stderr else "")
        )


def _payload_version(payload: Path) -> str:
    for path in (Path(payload) / "code" / "VERSION", Path(payload) / "VERSION"):
        try:
            text = path.read_text(encoding="utf-8-sig").strip()
        except OSError:
            continue
        if text:
            return text
    return "0.0.0"


def ensure_venv(python: Path, venv: Path, runner) -> Path:
    venv = Path(venv)
    python = Path(python)
    if os.name == "nt":
        venv_python = venv / "Scripts" / "python.exe"
    else:
        venv_python = venv / "bin" / "python"
    if venv_python.is_file():
        return venv_python
    _run([str(python), "-m", "venv", str(venv)], runner)
    if not venv_python.is_file():
        raise core.InstallerError("创建 .venv 失败")
    return venv_python


def install_requirements(
    venv_python: Path,
    wheelhouse: Path,
    requirements: Path,
    runner,
) -> None:
    _run(
        [
            str(venv_python),
            "-m",
            "pip",
            "install",
            "--no-index",
            "--find-links",
            str(wheelhouse),
            "-r",
            str(requirements),
        ],
        runner,
    )


def run_smoke(venv_python: Path, target: Path, runner) -> None:
    _run(
        [
            str(venv_python),
            "-c",
            "import bilibili_api, httpx, openai, src.config; "
            "import json; json.load(open('config.json', encoding='utf-8'))",
        ],
        runner,
        cwd=target,
    )


def recover_interrupted(target: Path) -> bool:
    target = Path(target)
    marker = core.read_update_marker(target)
    if marker is None:
        return False
    backup = str(marker.get("backup") or "")
    if backup and Path(backup).is_dir():
        core.restore_backup(target, Path(backup))
    core.clear_update_marker(target)
    return True


def install(
    payload: Path,
    target: Path,
    *,
    runner=None,
    progress=None,
) -> dict:
    payload = Path(payload)
    target = Path(target)
    runner = runner or _default_runner
    notify = progress or (lambda _message: None)
    version = _payload_version(payload)

    core.validate_target(target)
    for lock in (
        target / "data" / "bot.lock",
        target / "data" / "gui.lock",
    ):
        if core.lock_held(lock):
            raise core.InstallerError(
                "机器人和设置窗口正在运行，请先关闭它们再更新"
            )
    if core.read_update_marker(target) is not None:
        recover_interrupted(target)

    old = core.read_install_marker(target)
    requirements = payload / "code" / "requirements.txt"
    requirement_hash = core.requirements_hash(requirements)
    backup = None
    if old is not None:
        notify("备份当前版本")
        backup = core.backup_current(
            target, str(old.get("version") or "unknown")
        )
    core.write_update_marker(
        target,
        {
            "from_version": str((old or {}).get("version") or ""),
            "to_version": version,
            "backup": str(backup) if backup is not None else "",
            "started_at": time.time(),
        },
    )

    try:
        notify("复制安装文件")
        core.copy_payload(payload, target, keep_existing=True)

        venv_dir = target / ".venv"
        current_python = platform.python_version()
        python_changed = (
            old is not None
            and str(old.get("python_version") or "")
            not in ("", current_python)
        )
        if python_changed:
            shutil.rmtree(venv_dir, ignore_errors=True)
        if os.name == "nt":
            venv_python_path = venv_dir / "Scripts" / "python.exe"
        else:
            venv_python_path = venv_dir / "bin" / "python"
        venv_existed = venv_python_path.is_file()
        python = target / "python" / "python.exe"
        venv_python = ensure_venv(python, venv_dir, runner)
        needs_deps = (
            old is None
            or old.get("requirements_hash") != requirement_hash
            or not venv_existed
            or python_changed
        )
        if needs_deps:
            notify("安装依赖")
            install_requirements(
                venv_python,
                target / "wheelhouse",
                target / "requirements.txt",
                runner,
            )

        notify("初始化配置")
        init_script = target / "tools" / "init_config.py"
        if init_script.is_file():
            _run([str(venv_python), str(init_script)], runner, cwd=target)

        notify("检查安装")
        run_smoke(venv_python, target, runner)

        marker = {
            "version": version,
            "install_dir": str(target),
            "python_version": platform.python_version(),
            "requirements_hash": requirement_hash,
            "installed_at": time.time(),
        }
        core.write_install_marker(target, marker)
        core.clear_update_marker(target)
        return marker
    except Exception as exc:
        restored = False
        restore_error = None
        if backup is not None:
            try:
                core.restore_backup(target, backup)
                restored = True
            except Exception as restore_exc:
                restore_error = restore_exc
        else:
            try:
                core.cleanup_failed_install(target)
                restored = True
            except Exception as cleanup_exc:
                restore_error = cleanup_exc
        if restored:
            core.clear_update_marker(target)
        if restore_error is not None:
            location = backup if backup is not None else target
            raise core.InstallerError(
                f"安装失败，且回滚/清理未完成：{restore_error}\n"
                f"备份位置：{location}"
            ) from exc
        if isinstance(exc, core.InstallerError):
            raise
        raise core.InstallerError(f"安装失败：{exc}") from exc
