# -*- coding: utf-8 -*-
"""Windows 进程辅助：按可执行文件路径结束占用某目录的进程。"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path


def terminate_processes_under(root: Path | str, wait_timeout: float = 10.0) -> int:
    """结束可执行文件位于 root 目录下的进程，并等待它们退出。

    只匹配 ExecutablePath 前缀，不会影响目录之外的程序。
    """
    if os.name != "nt":
        return 0
    script = (
        "$prefix = $env:AUTOTL_TARGET_DIR.TrimEnd('\\') + '\\'; "
        "$procs = @(Get-CimInstance Win32_Process | Where-Object { "
        "$_.ExecutablePath -and $_.ExecutablePath.StartsWith("
        "$prefix, [System.StringComparison]::OrdinalIgnoreCase) }); "
        "foreach ($p in $procs) { "
        "Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }; "
        "foreach ($p in $procs) { "
        f"Wait-Process -Id $p.ProcessId -Timeout {int(wait_timeout)} "
        "-ErrorAction SilentlyContinue }; "
        "$procs.Count"
    )
    env = os.environ.copy()
    env["AUTOTL_TARGET_DIR"] = str(root)
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            env=env,
            capture_output=True,
            text=True,
            timeout=max(20, int(wait_timeout) + 15),
            check=False,
        )
    except Exception:
        return 0
    try:
        return int(str(proc.stdout).strip().splitlines()[-1])
    except (ValueError, IndexError):
        return 0
