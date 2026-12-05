# -*- coding: utf-8 -*-
"""Ollama 本地翻译：检测、按硬件推荐模型、下载模型。

用法：
  python tools/ollama_setup.py status
  python tools/ollama_setup.py models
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

from src.ollama_setup import (  # noqa: E402
    DEFAULT_MODELS_DIR,
    OllamaSetupError,
    find_ollama,
    hardware_info,
    installed_models,
    load_model_catalog,
    ollama_running,
    pull_model,
    recommend_models,
    update_config_ollama,
)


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
    if exe:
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
    pull_model(exe, args.model, models_dir)
    update_config_ollama(
        ROOT / "config.json",
        exe=Path(exe),
        models_dir=models_dir,
    )
    print("完成，已写入 config.json 的 ollama_exe / ollama_models_dir")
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
