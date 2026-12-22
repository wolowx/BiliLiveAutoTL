# -*- coding: utf-8 -*-
"""组件管理：检查/安装 ffmpeg，查看本地翻译模型清单。

用法：
  python tools/components.py check
  python tools/components.py adopt --path D:\\ffmpeg.exe --version 9.0.2
  python tools/components.py install --url https://... --version 9.0.2 --sha256 ...
  python tools/components.py models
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

from src.components import (  # noqa: E402
    ComponentError,
    check_ffmpeg_update,
    download_to_file,
    extract_ffmpeg_executable,
    format_download_stats,
    install_ffmpeg,
    load_manifest_merged,
    managed_ffmpeg,
)


def _print_stats(done, total, speed, eta) -> None:
    print(
        "\r" + format_download_stats(done, total, speed, eta),
        end="",
        flush=True,
    )
from src.stream_source import ffmpeg_version, resolve_ffmpeg  # noqa: E402


def _read_config() -> dict:
    path = ROOT / "config.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _manifest_path(value: str | None) -> Path:
    if value:
        return Path(value)
    path = ROOT / "components.json"
    if path.exists():
        return path
    return ROOT / "components.example.json"


def _current_ffmpeg(cfg: dict) -> tuple[str, str]:
    try:
        path = resolve_ffmpeg(cfg)
    except Exception:
        return "", ""
    return path, ffmpeg_version(path)


def cmd_check(args) -> int:
    cfg = _read_config()
    path, current = _current_ffmpeg(cfg)
    manifest = load_manifest_merged(
        _manifest_path(args.manifest), ROOT / "components.example.json"
    )
    status = check_ffmpeg_update(current, manifest)

    print(f"当前 ffmpeg：{path or '未找到'}")
    print(f"当前版本：{current or '未知'}")
    print(f"清单最新：{status['latest']}")
    if status["update_available"]:
        print("状态：有新版本")
        if not status["url"] and not status["mirror"]:
            print("提示：components.json 里还没有下载地址，暂时无法自动安装")
    else:
        print("状态：已是最新")
    return 0


def cmd_adopt(args) -> int:
    target = install_ffmpeg(
        Path(args.path),
        args.version,
        verify=ffmpeg_version,
    )
    print(f"已安装：{target}")
    return 0


def _detect_archive(args) -> str:
    archive = str(getattr(args, "archive", "") or "").strip().lower()
    if archive:
        return archive
    urls = [str(getattr(args, "url", "") or "")]
    urls.extend(
        str(item)
        for item in (getattr(args, "mirror", None) or [])
        if item
    )
    for url in urls:
        path = url.split("?", 1)[0].lower()
        if path.endswith(".zip"):
            return "zip"
    return ""


def cmd_install(args) -> int:
    dest_dir = ROOT / "data" / "runtime" / "download"
    dest_dir.mkdir(parents=True, exist_ok=True)
    archive = _detect_archive(args)
    if archive and archive != "zip":
        raise ComponentError(f"不支持的 ffmpeg 压缩包格式: {archive}")
    with tempfile.TemporaryDirectory(dir=dest_dir) as temp_dir:
        dest = Path(temp_dir) / (
            "ffmpeg.zip" if archive == "zip" else "ffmpeg.exe"
        )
        download_to_file(
            args.url,
            dest,
            expected_sha256=args.sha256,
            expected_size=args.size or None,
            mirrors=getattr(args, "mirror", None),
            connections=4,
            resume=True,
            on_stats=_print_stats,
        )
        print()
        if archive == "zip":
            exe = Path(temp_dir) / "ffmpeg.exe"
            extract_ffmpeg_executable(dest, exe)
        else:
            exe = dest
        target = install_ffmpeg(
            exe,
            args.version,
            verify=ffmpeg_version,
        )
    print(f"已安装：{target}")
    return 0


def cmd_models(args) -> int:
    path = ROOT / "models.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ComponentError(f"读取 models.json 失败: {exc}") from exc
    models = data.get("models") or []
    print(f"{'模型':<38} {'大小':>7} {'显存':>7}  说明")
    for model in models:
        print(
            f"{str(model.get('id')):<38} "
            f"{model.get('size_gb', 0):>6.1f}G "
            f"{model.get('min_vram_gb', 0):>5}G  "
            f"{model.get('notes', '')}"
        )
    return 0


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command")

    check = sub.add_parser("check", help="检查 ffmpeg 更新")
    check.add_argument("--manifest", help="组件清单路径")
    check.set_defaults(func=cmd_check)

    adopt = sub.add_parser("adopt", help="导入已有的 ffmpeg")
    adopt.add_argument("--path", required=True)
    adopt.add_argument("--version", required=True)
    adopt.set_defaults(func=cmd_adopt)

    install = sub.add_parser("install", help="下载并安装 ffmpeg")
    install.add_argument("--url", required=True)
    install.add_argument("--mirror", action="append", default=[])
    install.add_argument("--version", required=True)
    install.add_argument("--sha256", default="")
    install.add_argument("--size", type=int, default=0)
    install.add_argument("--archive", default="")
    install.set_defaults(func=cmd_install)

    models = sub.add_parser("models", help="列出本地翻译模型清单")
    models.set_defaults(func=cmd_models)

    args = parser.parse_args()
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except ComponentError as exc:
        print(f"[组件] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
