# -*- coding: utf-8 -*-
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.ollama_setup import (
    OllamaSetupError,
    ensure_model,
    find_ollama,
    install_ollama,
    installed_models,
    load_model_catalog,
    managed_ollama,
    model_download_url,
    ollama_running,
    ollama_version,
    parse_vram_gb,
    pull_model,
    recommend_models,
    remove_managed_ollama,
    remove_ollama_models,
    runtime_dir,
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


def _make_zip(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as bundle:
        for name, data in files.items():
            bundle.writestr(name, data)
    return path


def test_install_ollama_extracts_and_writes_current(tmp_path):
    archive = _make_zip(
        tmp_path / "ollama.zip",
        {"ollama.exe": b"exe", "lib/ggml.dll": b"dll"},
    )
    runtime = tmp_path / "data" / "runtime" / "ollama"
    target = install_ollama(
        archive,
        "0.40.21",
        runtime,
        verify=lambda _exe: "ollama version is 0.40.21",
    )

    assert target == runtime / "0.40.21" / "ollama.exe"
    assert target.is_file()
    assert (runtime / "0.40.21" / "lib" / "ggml.dll").is_file()
    assert managed_ollama(tmp_path) == str(target.resolve())
    data = json.loads((runtime / "current.json").read_text("utf-8"))
    assert data["version"] == "0.40.21"


def test_install_ollama_rejects_wrong_version(tmp_path):
    archive = _make_zip(tmp_path / "ollama.zip", {"ollama.exe": b"exe"})
    runtime = tmp_path / "runtime"
    with pytest.raises(OllamaSetupError):
        install_ollama(
            archive, "0.40.21", runtime, verify=lambda _exe: "0.39.0"
        )
    assert not (runtime / "0.40.21").exists()


def test_install_ollama_rejects_unsafe_zip(tmp_path):
    archive = _make_zip(tmp_path / "ollama.zip", {"../evil.exe": b"exe"})
    with pytest.raises(OllamaSetupError):
        install_ollama(
            archive, "0.40.21", tmp_path / "runtime", verify=lambda _exe: "0.40.21"
        )


def test_find_ollama_uses_managed_copy(monkeypatch, tmp_path):
    monkeypatch.setattr("shutil.which", lambda _name: None)
    runtime = tmp_path / "data" / "runtime" / "ollama"
    exe = runtime / "0.40.21" / "ollama.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    (runtime / "current.json").write_text(
        json.dumps({"version": "0.40.21", "path": "0.40.21/ollama.exe"}),
        encoding="utf-8",
    )

    assert find_ollama(None, root=tmp_path) == str(exe.resolve())


def test_ollama_version_reads_output():
    def runner(cmd, **kwargs):
        return SimpleNamespace(
            returncode=0,
            stdout="ollama version is 0.40.21\n",
            stderr="",
        )

    assert ollama_version("ollama.exe", runner=runner) == "0.40.21"


def test_load_model_catalog():
    catalog = load_model_catalog(ROOT / "models.json")
    assert len(catalog) >= 19
    assert any(model["id"] == "qwen3:8b" for model in catalog)
    assert not any(
        str(model["id"]).startswith("hunyuan-mt-7b:") for model in catalog
    )


def test_recommend_models_8gb_vram():
    catalog = load_model_catalog(ROOT / "models.json")
    hardware = {"vram_gb": 8.0, "ram_gb": 32.0, "disk_free_gb": 100.0}
    result = {item["id"]: item for item in recommend_models(catalog, hardware)}

    assert result["qwen3:8b"]["level"] == "推荐"
    assert result["qwen3:14b"]["level"] != "推荐"
    assert result["llama3.3:70b"]["level"] == "不适合"
    assert result["qwen3:4b"]["level"] == "推荐"


def test_recommend_models_low_disk():
    catalog = load_model_catalog(ROOT / "models.json")
    hardware = {"vram_gb": 8.0, "ram_gb": 32.0, "disk_free_gb": 3.0}
    result = {item["id"]: item for item in recommend_models(catalog, hardware)}
    assert result["qwen3:8b"]["level"] == "不适合"
    assert "磁盘" in result["qwen3:8b"]["reason"]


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
                        {"name": "qwen3:8b"},
                        {"name": "gemma3:4b"},
                    ]
                },
            )
        )
    )
    assert installed_models(client=client) == [
        "qwen3:8b",
        "gemma3:4b",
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
        "qwen3:8b",
        tmp_path / "ollama-models",
        runner,
    )

    assert calls[0][0] == [
        "ollama.exe",
        "pull",
        "qwen3:8b",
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


def test_model_download_url_encodes_file():
    entry = {
        "download": {
            "kind": "modelscope",
            "repo": "unsloth/Qwen4-35B-A3B-GGUF",
            "file": "sub dir/model.gguf",
            "revision": "master",
        }
    }
    url = model_download_url(entry)
    assert "unsloth/Qwen4-35B-A3B-GGUF" in url
    assert "FilePath=sub%20dir/model.gguf" in url
    assert "Revision=master" in url


def test_ensure_model_uses_modelscope_and_ollama_create(tmp_path):
    calls = []
    downloads = []

    def runner(cmd, **kwargs):
        calls.append((list(cmd), kwargs))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def downloader(url, dest, **kwargs):
        downloads.append((url, kwargs))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"gguf")
        return dest

    catalog = [
        {
            "id": "qwen3:8b",
            "download": {
                "kind": "modelscope",
                "repo": "unsloth/Qwen4-35B-A3B-GGUF",
                "file": "model.gguf",
                "revision": "master",
            },
        }
    ]
    models_dir = tmp_path / "models"

    model = ensure_model(
        "qwen3:8b",
        ollama_exe="ollama.exe",
        models_dir=models_dir,
        catalog=catalog,
        runner=runner,
        downloader=downloader,
        on_stats=lambda done, total, speed, eta: None,
    )

    assert model == "qwen3:8b"
    assert "modelscope.cn" in downloads[0][0]
    assert downloads[0][1]["connections"] == 4
    assert callable(downloads[0][1]["on_stats"])
    assert calls[0][0][:3] == [
        "ollama.exe",
        "create",
        "qwen3:8b",
    ]
    assert "-f" in calls[0][0]
    modelfile = Path(calls[0][0][calls[0][0].index("-f") + 1])
    assert modelfile.read_text(encoding="utf-8").startswith("FROM ")
    assert calls[0][1]["env"]["OLLAMA_MODELS"] == str(models_dir)


def test_ensure_model_falls_back_to_pull_without_download(tmp_path):
    calls = []

    def runner(cmd, **kwargs):
        calls.append((list(cmd), kwargs))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    ensure_model(
        "qwen3:8b",
        ollama_exe="ollama.exe",
        models_dir=tmp_path / "models",
        catalog=[{"id": "qwen3:8b"}],
        runner=runner,
    )

    assert calls[0][0] == ["ollama.exe", "pull", "qwen3:8b"]
    assert calls[0][1]["env"]["OLLAMA_MODELS"] == str(tmp_path / "models")


def test_catalog_has_no_hunyuan_models():
    data = json.loads((ROOT / "models.json").read_text(encoding="utf-8"))
    assert not [
        model
        for model in data["models"]
        if str(model.get("id", "")).startswith("hunyuan-mt-7b:")
    ]


def test_remove_managed_ollama_deletes_runtime_and_clears_config(tmp_path):
    base = tmp_path / "app"
    runtime = runtime_dir(base)
    exe = runtime / "0.40.21" / "ollama.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"x" * 100)
    downloads = base / "data" / "runtime" / "downloads"
    downloads.mkdir(parents=True)
    archive = downloads / "ollama-0.40.21-windows-amd64.zip"
    archive.write_bytes(b"z" * 50)
    config_path = base / "config.json"
    config_path.write_text(
        json.dumps(
            {"translation": {"ollama_exe": str(exe), "model": "deepseek"}}
        ),
        encoding="utf-8",
    )

    result = remove_managed_ollama(base, config_path)

    assert result["removed"] is True
    assert result["bytes_freed"] >= 150
    assert not runtime.exists()
    assert not archive.exists()
    data = json.loads(config_path.read_text(encoding="utf-8"))
    assert data["translation"]["ollama_exe"] == ""
    assert data["translation"]["model"] == "deepseek"


def test_remove_managed_ollama_keeps_external_path(tmp_path):
    base = tmp_path / "app"
    base.mkdir()
    external = tmp_path / "external" / "ollama.exe"
    external.parent.mkdir()
    external.write_bytes(b"x")
    config_path = base / "config.json"
    config_path.write_text(
        json.dumps({"translation": {"ollama_exe": str(external)}}),
        encoding="utf-8",
    )
    result = remove_managed_ollama(base, config_path)
    assert result["removed"] is False
    data = json.loads(config_path.read_text(encoding="utf-8"))
    assert data["translation"]["ollama_exe"] == str(external)


def test_remove_ollama_models_deletes_downloaded_files(tmp_path):
    base = tmp_path / "app"
    models = base / "data" / "ollama" / "models"
    blob = models / "blobs" / "abc"
    blob.parent.mkdir(parents=True)
    blob.write_bytes(b"m" * 200)
    cfg = {"translation": {"ollama_models_dir": str(models)}}
    result = remove_ollama_models(base, cfg)
    assert result["removed"] is True
    assert result["bytes_freed"] == 200
    assert not models.exists()
