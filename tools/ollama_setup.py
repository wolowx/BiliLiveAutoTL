# -*- coding: utf-8 -*-
"""Ollama 本地翻译：检测、按硬件推荐模型、下载模型。

用法：
  python tools/ollama_setup.py status
  python tools/ollama_setup.py models
  python tools/ollama_setup.py install
  python tools/ollama_setup.py pull --model hunyuan-mt-7b:q5_k_m
  python tools/ollama_setup.py use-existing --exe E:\\Ollama\\ollama.exe
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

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
from src.ollama_setup import (  # noqa: E402
    DEFAULT_MODELS_DIR,
    OllamaSetupError,
    ensure_model,
    find_ollama,
    hardware_info,
    install_ollama,
    installed_models,
    load_model_catalog,
    managed_ollama,
    ollama_running,
    ollama_version,
    pull_model,
    recommend_models,
    update_config_ollama,
)
from src.model_schemes import add_local_scheme  # noqa: E402


def _read_config() -> dict:
    path = ROOT / "config.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def cmd_status(args) -> int:
    cfg = _read_config()
    exe = find_ollama(cfg, ROOT)
    hardware = hardware_info(ROOT)
    print("Ollama：", exe or "未安装")
    print(
        "显卡：",
        "；".join(hardware["gpus"]) if hardware["gpus"] else "未检测到 NVIDIA 显卡",
    )
    print(f"显存：{hardware['vram_gb']:.0f} GB")
    print(f"内存：{hardware['ram_gb']:.0f} GB")
    print(f"磁盘剩余：{hardware['disk_free_gb']:.0f} GB")
    managed = managed_ollama(ROOT)
    if managed:
        print("项目托管的绿色版：", managed)
    if exe:
        try:
            print("版本：", ollama_version(exe) or "未知")
        except OllamaSetupError:
            pass
        if ollama_running():
            models = installed_models(exe)
            print("已安装模型：", "、".join(models) if models else "无")
        else:
            print("已安装模型：Ollama 未运行（启动后可查看）")
    print(f"模型下载目录：{DEFAULT_MODELS_DIR}")
    return 0


def cmd_models(args) -> int:
    catalog = load_model_catalog(ROOT / "models.json")
    hardware = hardware_info(ROOT)
    print(
        f"当前配置：显存 {hardware['vram_gb']:.0f} GB，"
        f"内存 {hardware['ram_gb']:.0f} GB，"
        f"磁盘剩余 {hardware['disk_free_gb']:.0f} GB"
    )
    print()
    for item in recommend_models(catalog, hardware):
        print(
            f"[{item['level']}] {item['id']}  "
            f"约 {item['size_gb']:.1f}GB  {item['reason']}"
        )
    return 0


def cmd_pull(args) -> int:
    cfg = _read_config()
    exe = args.exe or find_ollama(cfg, ROOT)
    if not exe:
        raise OllamaSetupError(
            "找不到 Ollama，请先安装 https://ollama.com/download"
        )
    models_dir = Path(args.models_dir) if args.models_dir else DEFAULT_MODELS_DIR
    print(f"下载模型 {args.model} 到 {models_dir} ……")
    catalog = load_model_catalog(ROOT / "models.json")
    ensure_model(
        args.model,
        ollama_exe=exe,
        models_dir=models_dir,
        catalog=catalog,
        on_stats=_print_stats,
    )
    print()
    update_config_ollama(
        ROOT / "config.json",
        exe=Path(exe),
        models_dir=models_dir,
    )
    try:
        scheme, added = add_local_scheme(ROOT, args.model)
    except Exception as exc:
        print(f"注意：模型已下载，但自动添加翻译方案失败：{exc}")
    else:
        if added:
            print(
                f"已自动添加翻译方案：{scheme['name']}"
                f"（模型 {scheme['model']}）"
            )
        else:
            print(
                f"翻译方案已存在：{scheme['name']}"
                f"（模型 {scheme['model']}）"
            )
    print("完成，已写入 config.json 的 ollama_exe / ollama_models_dir")
    return 0


def _ollama_manifest() -> dict:
    path = ROOT / "components.json"
    data = {}
    if path.is_file():
        try:
            data = load_manifest(path)
        except ComponentError:
            data = {}
    entry = data.get("ollama")
    if not isinstance(entry, dict):
        try:
            entry = load_manifest(
                ROOT / "components.example.json"
            ).get("ollama")
        except ComponentError as exc:
            raise OllamaSetupError(f"读取组件清单失败: {exc}") from exc
    if not isinstance(entry, dict):
        raise OllamaSetupError("组件清单里没有 ollama 配置")
    return entry


def cmd_install(args) -> int:
    entry = _ollama_manifest()
    version = str(entry.get("latest") or "").strip()
    url = str(entry.get("url") or entry.get("mirror") or "").strip()
    if not version:
        raise OllamaSetupError("components.json 缺少 ollama.latest")
    if not url:
        raise OllamaSetupError(
            "components.json 里 ollama.url 为空，无法自动下载"
        )
    size = int(entry.get("size") or 0)
    archive = (
        ROOT
        / "data"
        / "runtime"
        / "downloads"
        / f"ollama-{version}-windows-amd64.zip"
    )
    print(f"下载 Ollama {version} 绿色版……")
    print(f"地址：{url}")
    download_to_file(
        url,
        archive,
        expected_sha256=str(entry.get("sha256") or ""),
        expected_size=size or None,
        mirrors=entry.get("mirror"),
        connections=4,
        resume=True,
        on_stats=_print_stats,
    )
    print()
    print("解压并安装到 data/runtime/ollama ……")
    exe = install_ollama(archive, version)
    update_config_ollama(ROOT / "config.json", exe=exe)
    print(f"完成：{exe}")
    print("已写入 config.json 的 ollama_exe")
    return 0


def cmd_use_existing(args) -> int:
    exe = Path(args.exe)
    if not exe.is_file():
        raise OllamaSetupError(f"找不到 Ollama: {exe}")
    update_config_ollama(ROOT / "config.json", exe=exe)
    print(f"已使用现有 Ollama：{exe}")
    return 0


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command")

    status = sub.add_parser("status", help="查看 Ollama 和硬件状态")
    status.set_defaults(func=cmd_status)

    models = sub.add_parser("models", help="按本机硬件推荐本地模型")
    models.set_defaults(func=cmd_models)

    install = sub.add_parser("install", help="下载并安装 Ollama 绿色版")
    install.set_defaults(func=cmd_install)

    pull = sub.add_parser("pull", help="下载一个本地模型")
    pull.add_argument("--model", required=True)
    pull.add_argument("--exe")
    pull.add_argument("--models-dir")
    pull.set_defaults(func=cmd_pull)

    existing = sub.add_parser("use-existing", help="使用已有 Ollama")
    existing.add_argument("--exe", required=True)
    existing.set_defaults(func=cmd_use_existing)

    args = parser.parse_args()
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except OllamaSetupError as exc:
        print(f"[Ollama] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
