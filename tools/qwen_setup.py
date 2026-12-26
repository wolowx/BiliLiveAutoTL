# -*- coding: utf-8 -*-
"""千问本地模型 Qwen4-35B-A3B：一键下载、配置与删除。

用法：
  python tools/qwen_setup.py status
  python tools/qwen_setup.py check
  python tools/qwen_setup.py install
  python tools/qwen_setup.py delete
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.qwen_setup import (  # noqa: E402
    QWEN4_REQUIRED_FREE_BYTES,
    Qwen4SetupError,
    _format_progress,
    check_qwen4_hardware,
    choose_qwen4_install_dir,
    install_qwen4,
    qwen4_status,
    remove_qwen4,
)


def _print_stats(done, total, speed, eta) -> None:
    print("\r" + _format_progress(done, total, speed, eta), end="", flush=True)


def _base(args) -> Path:
    return Path(args.base_dir).resolve() if args.base_dir else ROOT


def cmd_status(args) -> int:
    base = _base(args)
    status = qwen4_status(base)
    print("千问模型：", "已安装" if status["installed"] else "未安装")
    print("  安装目录：", status["install_dir"] or "未配置")
    if status["installed"]:
        print(f"  占用空间：{status['size_bytes'] / (1024 ** 3):.1f}GB")
    print("自动启动配置：", "已配置" if status["configured"] else "未配置")
    scheme = status.get("scheme")
    if scheme:
        print(
            "翻译方案：",
            scheme.get("name"),
            "（当前方案）" if status["scheme_active"] else "（未选中）",
        )
    else:
        print("翻译方案：未创建")
    return 0


def cmd_check(args) -> int:
    base = _base(args)
    result = check_qwen4_hardware(base)
    hardware = result["hardware"]
    print(
        "显卡：",
        "；".join(hardware.get("gpus") or []) or "未检测到 NVIDIA 显卡",
    )
    print(
        f"显存：{float(hardware.get('vram_gb') or 0):.1f}GB，"
        f"内存：{float(hardware.get('ram_gb') or 0):.1f}GB"
    )
    choice = choose_qwen4_install_dir(base)
    if choice["ok"]:
        where = "项目所在盘" if not choice["fallback"] else "其他磁盘"
        print(
            f"磁盘：可用 {choice['free_bytes'] / (1024 ** 3):.1f}GB，"
            f"将安装到 {where}：{choice['path']}"
        )
    else:
        print(
            "磁盘：没有磁盘满足约 52GB 安装空间"
            f"（至少需要 {QWEN4_REQUIRED_FREE_BYTES / (1024 ** 3):.0f}GB）"
        )
    if result["ok"] and choice["ok"]:
        print("结论：符合要求，可以下载安装。")
        return 0
    print("结论：不符合要求。")
    for problem in result["problems"]:
        print("  -", problem)
    if not choice["ok"]:
        print("  - 磁盘空间不足")
    return 2


def cmd_install(args) -> int:
    base = _base(args)
    install_dir = Path(args.install_dir) if args.install_dir else None
    if install_dir is None:
        choice = choose_qwen4_install_dir(base)
        if not choice["ok"]:
            raise Qwen4SetupError(
                "磁盘空间不足：所有磁盘剩余空间都不够约 52GB"
                f"（至少需要约 {QWEN4_REQUIRED_FREE_BYTES / (1024 ** 3):.0f}GB）。"
            )
        install_dir = choice["path"]
        if choice["fallback"]:
            print(
                f"项目所在盘空间不足，已自动选择：{install_dir}"
                f"（剩余 {choice['free_bytes'] / (1024 ** 3):.1f}GB）"
            )
    print(f"安装目录：{install_dir}")
    try:
        result = install_qwen4(
            base,
            install_dir,
            log=print,
            on_stats=_print_stats,
            check_hardware=not args.skip_hardware_check,
        )
    except KeyboardInterrupt:
        print("\n已中断，已下载文件会保留，下次可继续下载。")
        return 130
    print(
        f"完成：已占用 {result['size_bytes'] / (1024 ** 3):.1f}GB，"
        "启动机器人时会自动启动该模型。"
    )
    return 0


def cmd_delete(args) -> int:
    base = _base(args)
    result = remove_qwen4(
        base,
        install_dir=Path(args.install_dir) if args.install_dir else None,
    )
    if result["removed_schemes"]:
        print("已删除翻译方案：", "、".join(result["removed_schemes"]))
    if result["deleted"]:
        print(
            f"已删除模型文件：{result['install_dir']}"
            f"（释放 {result['bytes_freed'] / (1024 ** 3):.1f}GB）"
        )
    elif result["delete_error"]:
        raise Qwen4SetupError(
            f"删除模型文件失败：{result['delete_error']}。"
            "请先关闭机器人或占用文件的程序。"
        )
    else:
        print("没有找到可删除的千问模型文件。")
    print("已清除自动启动配置。")
    return 0


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-dir", default="")
    sub = parser.add_subparsers(dest="command")

    status = sub.add_parser("status", help="查看千问模型安装状态")
    status.set_defaults(func=cmd_status)

    check = sub.add_parser("check", help="检查本机配置和磁盘空间")
    check.set_defaults(func=cmd_check)

    install = sub.add_parser("install", help="下载并配置千问模型")
    install.add_argument("--install-dir", default="")
    install.add_argument(
        "--skip-hardware-check",
        action="store_true",
        help="跳过内存/显存检查（界面已检查过时使用）",
    )
    install.set_defaults(func=cmd_install)

    delete = sub.add_parser("delete", help="删除千问模型和配置")
    delete.add_argument("--install-dir", default="")
    delete.set_defaults(func=cmd_delete)

    args = parser.parse_args()
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except Qwen4SetupError as exc:
        print(f"[千问模型] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
