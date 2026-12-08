# -*- coding: utf-8 -*-
"""项目自带 Python 3.12：检测、检查更新、静默安装。

用法：
  python tools/python_setup.py status
  python tools/python_setup.py check
  python tools/python_setup.py install
  python tools/python_setup.py install --url https://... --sha256 ...
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.asr_setup import python_candidates  # noqa: E402
from src.components import (  # noqa: E402
    ComponentError,
    download_to_file,
    format_download_stats,
    load_manifest,
)


def _print_stats(done, total, speed, eta) -> None:
    print(
        "\r" + format_download_stats(done, total, speed, eta),
        end="",
        flush=True,
    )
from src.python_runtime import (  # noqa: E402
    PythonSetupError,
    check_python_update,
    install_python,
    managed_python,
    python_status,
)

MANIFEST = ROOT / "components.json"
FALLBACK_MANIFEST = ROOT / "components.example.json"


def _manifest() -> dict:
    path = MANIFEST if MANIFEST.is_file() else FALLBACK_MANIFEST
    return load_manifest(path)


def cmd_status(args) -> int:
    status = python_status(ROOT)
    print("项目 Python：", "已安装" if status["installed"] else "未安装")
    print("  路径：", status["path"])
    print("  版本：", status["version"] or "未知")
    print("系统候选：")
    for candidate in python_candidates(ROOT):
        print("  ", " ".join(candidate))
    return 0


def cmd_check(args) -> int:
    manifest = _manifest()
    status = python_status(ROOT)
    current = status["version"] if status["installed"] else ""
    result = check_python_update(current, manifest)
    print("当前版本：", result["current"] or "未安装")
    print("清单最新：", result["latest"])
    print(
        "状态：",
        "有新版本" if result["update_available"] else "已是最新",
    )
    if result["update_available"] and not result["url"]:
        print("提示：components.json 里 python.url 为空，无法自动下载")
    return 0


def cmd_install(args) -> int:
    manifest = _manifest()
    entry = manifest.get("python") or {}
    url = args.url or str(entry.get("url") or "")
    sha256 = args.sha256 or str(entry.get("sha256") or "")
    size = args.size or int(entry.get("size") or 0)
    if not url:
        raise PythonSetupError("components.json 里没有 python.url")

    dest_dir = ROOT / "data" / "runtime" / "download"
    dest_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest_dir) as temp_dir:
        installer = Path(temp_dir) / "python-installer.exe"
        print("下载 Python 安装包……")
        download_to_file(
            url,
            installer,
            expected_sha256=sha256,
            expected_size=size or None,
            mirrors=entry.get("mirror"),
            connections=4,
            resume=True,
            on_stats=_print_stats,
        )
        print()
        print("静默安装到", managed_python(ROOT).parent)
        python = install_python(
            installer,
            managed_python(ROOT).parent,
            capture=False,
        )
    print("完成：", python)
    return 0


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command")

    status = sub.add_parser("status", help="查看项目 Python 状态")
    status.set_defaults(func=cmd_status)

    check = sub.add_parser("check", help="检查 Python 更新")
    check.set_defaults(func=cmd_check)

    install = sub.add_parser("install", help="下载并安装 Python 3.12")
    install.add_argument("--url")
    install.add_argument("--sha256", default="")
    install.add_argument("--size", type=int, default=0)
    install.set_defaults(func=cmd_install)

    args = parser.parse_args()
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except (PythonSetupError, ComponentError) as exc:
        print(f"[Python] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
