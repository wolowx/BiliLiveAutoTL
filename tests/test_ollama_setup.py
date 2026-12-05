# -*- coding: utf-8 -*-
import json
from pathlib import Path
from types import SimpleNamespace

from src.ollama_setup import (
    find_ollama,
    installed_models,
    load_model_catalog,
    ollama_running,
    parse_vram_gb,
    pull_model,
    recommend_models,
)


ROOT = Path(__file__).resolve().parents[1]


def test_parse_vram_gb():
    assert parse_vram_gb("NVIDIA GeForce RTX 4060 Laptop GPU, 8188 MiB") == 8.0
    assert parse_vram_gb("no gpu") == 0.0


def test_find_ollama_prefers_configured_path(tmp_path):
    exe = tmp_path / "ollama.exe"
    exe.write_bytes(b"")
    cfg = {"translation": {"ollama_exe": str(exe)}}
    assert find_ollama(cfg, root=tmp_path) == str(exe)


def test_load_model_catalog():
    catalog = load_model_catalog(ROOT / "models.json")
    assert len(catalog) >= 20
    assert any(model["id"] == "hunyuan-mt-7b:q5_k_m" for model in catalog)


def test_recommend_models_8gb_vram():
    catalog = load_model_catalog(ROOT / "models.json")
    hardware = {"vram_gb": 8.0, "ram_gb": 32.0, "disk_free_gb": 100.0}
    result = {item["id"]: item for item in recommend_models(catalog, hardware)}

    assert result["hunyuan-mt-7b:q5_k_m"]["level"] == "推荐"
    assert result["hunyuan-mt-7b:q8_0"]["level"] != "推荐"
    assert result["llama3.3:70b"]["level"] == "不适合"
    assert result["qwen3:4b"]["level"] == "推荐"


def test_recommend_models_low_disk():
    catalog = load_model_catalog(ROOT / "models.json")
    hardware = {"vram_gb": 8.0, "ram_gb": 32.0, "disk_free_gb": 3.0}
    result = {item["id"]: item for item in recommend_models(catalog, hardware)}
    assert result["hunyuan-mt-7b:q5_k_m"]["level"] == "不适合"
    assert "磁盘" in result["hunyuan-mt-7b:q5_k_m"]["reason"]


def test_ollama_running_true_and_false():
    import httpx

    def online(request):
        return httpx.Response(200, json={"version": "0.5.0"})

    def offline(request):
        raise httpx.ConnectError("offline")

    assert ollama_running(httpx.Client(transport=httpx.MockTransport(online)))
    assert not ollama_running(
        httpx.Client(transport=httpx.MockTransport(offline))
    )


def test_installed_models_reads_local_api():
    import httpx

    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={
                    "models": [
                        {"name": "hunyuan-mt-7b:q5_k_m"},
                        {"name": "qwen3:8b"},
                    ]
                },
            )
        )
    )
    assert installed_models(client=client) == [
        "hunyuan-mt-7b:q5_k_m",
        "qwen3:8b",
    ]


def test_installed_models_returns_empty_when_offline():
    import httpx

    def handler(request):
        raise httpx.ConnectError("offline")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert installed_models(client=client) == []


def test_pull_model_sets_models_dir(tmp_path):
    calls = []

    def runner(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    pull_model(
        "ollama.exe",
        "hunyuan-mt-7b:q5_k_m",
        tmp_path / "ollama-models",
        runner,
    )

    assert calls[0][0] == [
        "ollama.exe",
        "pull",
        "hunyuan-mt-7b:q5_k_m",
    ]
    assert calls[0][1]["env"]["OLLAMA_MODELS"] == str(
        tmp_path / "ollama-models"
    )


def test_update_config_ollama_paths(tmp_path):
    from src.ollama_setup import update_config_ollama

    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps({"translation": {"model": "deepseek-flash"}}),
        encoding="utf-8",
    )
    update_config_ollama(
        config_path,
        exe=tmp_path / "ollama.exe",
        models_dir=tmp_path / "models",
    )
    data = json.loads(config_path.read_text(encoding="utf-8"))
    assert data["translation"]["model"] == "deepseek-flash"
    assert data["translation"]["ollama_exe"].endswith("ollama.exe")
    assert data["translation"]["ollama_models_dir"].endswith("models")


def test_catalog_json_is_valid():
    data = json.loads((ROOT / "models.json").read_text(encoding="utf-8"))
    assert data["version"] >= 1
    assert isinstance(data["models"], list)
