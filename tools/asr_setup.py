# -*- coding: utf-8 -*-
"""ASR 运行时与模型安装工具。

用法：
  python tools/asr_setup.py status
  python tools/asr_setup.py install --flavor auto
  python tools/asr_setup.py install --flavor cpu
  python tools/asr_setup.py download-model
  python tools/asr_setup.py use-existing --python E:\\LiveTranslate\\.venv\\Scripts\\python.exe
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.asr_setup import (  # noqa: E402
    AsrSetupError,
    asr_model_status,
    asr_runtime_status,
    detect_nvidia_gpus,
    download_asr_model,
    ensure_asr_runtime,
    python_candidates,
    update_config_asr_paths,
)


def _read_config() -> dict:
    path = ROOT / "config.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _format_size(size: int) -> str:
    return f"{size / (1024 * 1024):.0f} MB"


def _asr_python(cfg: dict) -> list[str] | None:
    configured = str((cfg.get("asr") or {}).get("python_path") or "").strip()
    if configured and Path(configured).is_file():
        return [configured]
    status = asr_runtime_status(ROOT)
    if status["installed"]:
        return [status["python"]]
    candidates = python_candidates(ROOT)
    return candidates[0] if candidates else None


def cmd_status(args) -> int:
    cfg = _read_config()
    runtime = asr_runtime_status(ROOT)
    runtime_python = _asr_python(cfg)
    runtime_installed = bool(
        runtime_python and Path(runtime_python[0]).is_file()
    )
    managed = Path(runtime["python"])
    if runtime["installed"]:
        runtime_source = "项目管理的运行时"
    elif runtime_installed:
        runtime_source = "外部/现有环境"
    else:
        runtime_source = "未安装"

    configured_model = str(
        (cfg.get("asr") or {}).get("model_path") or ""
    ).strip()
    model_path = Path(configured_model) if configured_model else (
        ROOT / "data" / "models" / "iic--SenseVoiceSmall"
    )
    model = asr_model_status(model_path)
    gpus = detect_nvidia_gpus()

    print("显卡：", "；".join(gpus) if gpus else "未检测到 NVIDIA 显卡")
    print("ASR 运行时：", runtime_source)
    print("  类型：", runtime["flavor"] or ("外部" if runtime_installed else "未知"))
    print("  Python：", runtime_python[0] if runtime_python else "未找到")
    if managed.is_file():
        print("  项目内：", managed)
    print("ASR 模型：", "已安装" if model["installed"] else "未安装")
    print("  位置：", model["path"])
    if model["installed"]:
        print("  大小：", _format_size(model["size_bytes"]))
    if not runtime_installed:
        print("提示：运行 python tools/asr_setup.py install 安装运行时")
    if not model["installed"]:
        print("提示：运行 python tools/asr_setup.py download-model 下载模型")
    return 0


def cmd_install(args) -> int:
    gpus = detect_nvidia_gpus()
    flavor = args.flavor
    if flavor == "auto":
        flavor = "cuda" if gpus else "cpu"
    if flavor == "cuda" and not gpus:
        print("未检测到 NVIDIA 显卡，改用 CPU 版")
        flavor = "cpu"

    python_cmd = [args.python] if args.python else None
    print(f"安装 ASR 运行时（{flavor}）……")
    python = ensure_asr_runtime(
        ROOT,
        flavor,
        python_cmd=python_cmd,
        capture=False,
    )
    update_config_asr_paths(
        ROOT / "config.json",
        python_path=python,
    )
    print(f"完成：{python}")
    print("已写入 config.json 的 asr.python_path")
    return 0


def cmd_download_model(args) -> int:
    cfg = _read_config()
    python = _asr_python(cfg)
    if not python:
        raise AsrSetupError("找不到 ASR Python，请先安装运行时")
    print("下载 ASR 模型（约 897MB）……")
    model_path = download_asr_model(
        ROOT,
        python=python,
        model_id=args.model,
    )
    update_config_asr_paths(
        ROOT / "config.json",
        model_path=model_path,
    )
    print(f"完成：{model_path}")
    print("已写入 config.json 的 asr.model_path")
    return 0


def cmd_use_existing(args) -> int:
    python = Path(args.python)
    if not python.is_file():
        raise AsrSetupError(f"找不到 Python: {python}")
    update_config_asr_paths(
        ROOT / "config.json",
        python_path=python,
    )
    print(f"已使用现有环境：{python}")
    return 0


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command")

    status = sub.add_parser("status", help="查看 ASR 运行时/模型状态")
    status.set_defaults(func=cmd_status)

    install = sub.add_parser("install", help="安装 ASR 运行时")
    install.add_argument(
        "--flavor", choices=("auto", "cuda", "cpu"), default="auto"
    )
    install.add_argument("--python", help="用于创建 venv 的 Python 3.12")
    install.set_defaults(func=cmd_install)

    download = sub.add_parser("download-model", help="下载 ASR 模型")
    download.add_argument("--model", default="iic/SenseVoiceSmall")
    download.set_defaults(func=cmd_download_model)

    existing = sub.add_parser("use-existing", help="使用已有 ASR 环境")
    existing.add_argument("--python", required=True)
    existing.set_defaults(func=cmd_use_existing)

    args = parser.parse_args()
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except (AsrSetupError, subprocess.SubprocessError) as exc:
        print(f"[ASR] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
