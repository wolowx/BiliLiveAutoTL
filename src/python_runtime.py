# -*- coding: utf-8 -*-
"""项目自带的 Python 3.12：检测与静默安装。"""

from __future__ import annotations

import logging
import os
import subprocess
from pathlib import Path

from src.asr_setup import python_candidates
from src.components import compare_versions, parse_version

log = logging.getLogger("autotl.python_runtime")

ROOT = Path(__file__).resolve().parents[1]
TARGET_VERSION = "3.12"


class PythonSetupError(Exception):
    pass


def managed_python(root: Path | None = None) -> Path:
    base = Path(root or ROOT)
    if os.name == "nt":
        return base / "data" / "runtime" / "python312" / "python.exe"
    return base / "data" / "runtime" / "python312" / "bin" / "python3"


def _read_version(python: Path, runner=subprocess.run) -> str:
    try:
        proc = runner(
            [
                str(python),
                "-c",
                "import sys; print('.'.join(map(str, sys.version_info[:3])))",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except Exception:
        return ""
    if getattr(proc, "returncode", 1) != 0:
        return ""
    return str(getattr(proc, "stdout", "") or "").strip()


def _is_312(cmd: list[str], runner=subprocess.run) -> bool:
    try:
        proc = runner(
            [
                *cmd,
                "-c",
                "import sys; print('.'.join(map(str, sys.version_info[:2])))",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except Exception:
        return False
    return str(getattr(proc, "stdout", "") or "").strip().startswith("3.12")


def find_python312(root: Path | None = None, runner=subprocess.run):
    for candidate in python_candidates(root):
        if _is_312(candidate, runner):
            return candidate
    return None


def python_status(root: Path | None = None, version_reader=None) -> dict:
    base = Path(root or ROOT)
    if os.name == "nt":
        candidates = (
            (managed_python(base), "managed"),
            (base / "python" / "python.exe", "bundled"),
            (base / ".venv" / "Scripts" / "python.exe", "venv"),
        )
    else:
        candidates = (
            (managed_python(base), "managed"),
            (base / "python" / "bin" / "python3", "bundled"),
            (base / ".venv" / "bin" / "python", "venv"),
        )
    reader = version_reader or _read_version
    for path, source in candidates:
        if not path.is_file():
            continue
        return {
            "installed": True,
            "path": str(path),
            "version": reader(path),
            "source": source,
        }
    return {
        "installed": False,
        "path": str(managed_python(base)),
        "version": "",
        "source": "none",
    }


def install_python(
    installer: Path,
    target: Path | None = None,
    *,
    runner=subprocess.run,
    verify=None,
    capture: bool = True,
) -> Path:
    installer = Path(installer)
    if not installer.is_file():
        raise PythonSetupError(f"找不到 Python 安装包: {installer}")
    target = Path(target or managed_python().parent)
    target.mkdir(parents=True, exist_ok=True)

    cmd = [
        str(installer),
        "/quiet",
        "InstallAllUsers=0",
        "PrependPath=0",
        "Include_test=0",
        f"TargetDir={target}",
    ]
    kwargs = {"capture_output": True, "text": True} if capture else {}
    proc = runner(cmd, **kwargs)
    if getattr(proc, "returncode", 1) != 0:
        raise PythonSetupError(f"Python 安装失败（{getattr(proc, 'returncode', '?')}）")

    python = target / ("python.exe" if os.name == "nt" else "bin/python3")
    if not python.is_file():
        raise PythonSetupError(f"安装完成后找不到 Python: {python}")

    version = (verify or _read_version)(python)
    try:
        parsed = parse_version(version)
    except Exception as exc:
        raise PythonSetupError(f"无法识别 Python 版本: {version!r}") from exc
    if parsed[:2] != tuple(int(part) for part in TARGET_VERSION.split(".")):
        raise PythonSetupError(
            f"Python 版本不符：需要 {TARGET_VERSION}.x，实际 {version}"
        )
    log.info("Python 已安装：%s（%s）", python, version)
    return python


def check_python_update(current_version: str, manifest: dict) -> dict:
    entry = manifest.get("python")
    if not isinstance(entry, dict) or not entry.get("latest"):
        raise PythonSetupError("组件清单里没有 python.latest")
    latest = str(entry["latest"])
    current = str(current_version or "").strip()
    update = True if not current else compare_versions(latest, current) > 0
    return {
        "current": current,
        "latest": latest,
        "update_available": update,
        "url": str(entry.get("url") or ""),
        "sha256": str(entry.get("sha256") or ""),
        "size": int(entry.get("size") or 0),
    }
