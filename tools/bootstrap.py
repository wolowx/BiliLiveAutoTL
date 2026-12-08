# -*- coding: utf-8 -*-
"""首次运行：创建机器人 .venv、安装核心依赖、生成配置文件。"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.asr_setup import PIP_INDEX, python_candidates  # noqa: E402


class BootstrapError(Exception):
    pass


def bot_python(root: Path | None = None) -> Path:
    base = Path(root or ROOT)
    if os.name == "nt":
        return base / ".venv" / "Scripts" / "python.exe"
    return base / ".venv" / "bin" / "python"


def python_version_ok(cmd: list[str], runner=subprocess.run) -> bool:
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
    if getattr(proc, "returncode", 1) != 0:
        return False
    return str(getattr(proc, "stdout", "") or "").strip().startswith("3.12")


def _run_checked(runner, cmd, *, capture: bool = False, cwd: Path | None = None) -> None:
    kwargs = {"capture_output": True, "text": True} if capture else {}
    if cwd is not None:
        kwargs["cwd"] = str(cwd)
    proc = runner(cmd, **kwargs)
    if getattr(proc, "returncode", 1) != 0:
        stderr = getattr(proc, "stderr", "") or ""
        raise BootstrapError(
            f"命令失败（{getattr(proc, 'returncode', '?')}）：{' '.join(cmd)}\n{stderr}"
        )


def ensure_bot_venv(
    root: Path | None = None,
    *,
    python_cmd: list[str] | None = None,
    runner=subprocess.run,
    capture: bool = False,
) -> Path:
    base = Path(root or ROOT)
    if python_cmd is None:
        for candidate in python_candidates(base):
            if python_version_ok(candidate, runner):
                python_cmd = candidate
                break
    if not python_cmd:
        raise BootstrapError(
            "找不到 Python 3.12；请先安装 Python 3.12（或运行 python tools/python_setup.py install）"
        )
    if not python_version_ok(python_cmd, runner):
        raise BootstrapError("Python 版本不是 3.12，无法创建机器人环境")

    python = bot_python(base)
    if not python.is_file():
        _run_checked(
            runner,
            [*python_cmd, "-m", "venv", str(base / ".venv")],
            capture=capture,
            cwd=base,
        )

    requirements = base / "requirements.txt"
    if not requirements.is_file():
        requirements = ROOT / "requirements.txt"
    if not requirements.is_file():
        raise BootstrapError(f"找不到依赖文件: {requirements}")

    _run_checked(
        runner,
        [
            str(python),
            "-m",
            "pip",
            "install",
            "--upgrade",
            "pip",
            "-i",
            PIP_INDEX,
        ],
        capture=capture,
        cwd=base,
    )
    _run_checked(
        runner,
        [
            str(python),
            "-m",
            "pip",
            "install",
            "-r",
            str(requirements),
            "-i",
            PIP_INDEX,
        ],
        capture=capture,
        cwd=base,
    )
    _run_checked(
        runner,
        [
            str(python),
            "-c",
            "import bilibili_api, httpx, openai; print('ok')",
        ],
        capture=capture,
        cwd=base,
    )
    return python


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    try:
        python = ensure_bot_venv()
    except BootstrapError as exc:
        print(f"[bootstrap] {exc}", file=sys.stderr)
        return 2

    init_script = ROOT / "tools" / "init_config.py"
    if init_script.is_file():
        subprocess.run([str(python), str(init_script)], check=False)

    print()
    print(f"机器人环境已就绪：{python}")
    print("下一步：")
    print("  1. 双击 DanmakuBot.bat 打开设置")
    print("  2. 在“组件”页安装 ASR 运行时和模型（约 6GB）")
    print("  3. 用 login.bat 扫码登录小号")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
