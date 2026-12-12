# -*- coding: utf-8 -*-
"""安装器里的可选 ASR 步骤：安装运行时、下载模型、取消清理。"""

from __future__ import annotations

import shutil
import subprocess
import threading
from pathlib import Path

from packaging.installer.install_core import InstallerError

MODEL_RELATIVE = Path("data") / "models" / "iic--SenseVoiceSmall"


def cleanup_partial(target: Path) -> None:
    target = Path(target)
    for path in (
        target / "data" / "asr-venv",
        target / MODEL_RELATIVE,
        target / "data" / "asr.json",
    ):
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
        except OSError:
            pass


def _run_stream(cmd, target, on_line, cancel, popen) -> bool:
    proc = popen(
        cmd,
        cwd=str(target),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    try:
        for line in proc.stdout or []:
            if cancel.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except Exception:
                    proc.kill()
                    proc.wait()
                return False
            on_line(line.rstrip())
    finally:
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass
    if proc.wait() != 0:
        raise InstallerError(f"ASR 安装失败（code={proc.returncode}）")
    return True


def run_asr(
    target: Path,
    python: Path,
    on_line=lambda _line: None,
    cancel=None,
    popen=subprocess.Popen,
) -> bool:
    target = Path(target)
    python = Path(python)
    if cancel is None:
        cancel = threading.Event()
    if cancel.is_set():
        cleanup_partial(target)
        return False

    commands = [
        [
            str(python),
            str(target / "tools" / "asr_setup.py"),
            "install",
            "--flavor",
            "auto",
            "--python",
            str(python),
        ],
        [
            str(python),
            str(target / "tools" / "asr_setup.py"),
            "download-model",
        ],
    ]
    try:
        for cmd in commands:
            if not _run_stream(cmd, target, on_line, cancel, popen):
                cleanup_partial(target)
                return False
    except InstallerError:
        cleanup_partial(target)
        raise
    except Exception as exc:
        cleanup_partial(target)
        raise InstallerError(f"ASR 安装失败：{exc}") from exc
    return True
