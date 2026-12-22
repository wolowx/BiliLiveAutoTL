# -*- coding: utf-8 -*-
import hashlib
import json
import zipfile

import httpx
import pytest

from src.components import (
    ComponentError,
    check_ffmpeg_update,
    compare_versions,
    download_to_file,
    extract_ffmpeg_executable,
    install_ffmpeg,
    load_manifest,
    load_manifest_merged,
    managed_ffmpeg,
    parse_version,
)


def test_parse_version_from_ffmpeg_line():
    assert parse_version(
        "ffmpeg version 9.0.2-essentials_build-www.gyan.dev Copyright"
    ) == (9, 0, 2)


def test_parse_version_short_form():
    assert parse_version("7.1") == (7, 1)


def test_parse_version_rejects_empty():
    with pytest.raises(ComponentError):
        parse_version("unknown")


def test_compare_versions():
    assert compare_versions("9.0.2", "9.0.2") == 0
    assert compare_versions("9.0.2", "9.1.0") == -1
    assert compare_versions("9.1.0", "9.0.2") == 1
    assert compare_versions("7.1", "7.1.3") == -1


def write_manifest(tmp_path, data):
    path = tmp_path / "components.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def manifest_data(latest="9.1.0"):
    return {
        "version": 1,
        "ffmpeg": {
            "latest": latest,
            "released": "2026-12-20",
            "url": "https://example.com/ffmpeg.exe",
            "sha256": "a" * 64,
            "size": 10,
        },
    }


def test_load_manifest_valid(tmp_path):
    data = load_manifest(write_manifest(tmp_path, manifest_data()))
    assert data["ffmpeg"]["latest"] == "9.1.0"


def test_load_manifest_requires_latest(tmp_path):
    data = manifest_data()
    del data["ffmpeg"]["latest"]
    with pytest.raises(ComponentError):
        load_manifest(write_manifest(tmp_path, data))


def test_load_manifest_validates_ollama(tmp_path):
    data = manifest_data()
    data["ollama"] = {
        "latest": "0.40.21",
        "url": "https://example.com/ollama.zip",
        "sha256": "",
        "size": 10,
    }
    loaded = load_manifest(write_manifest(tmp_path, data))
    assert loaded["ollama"]["latest"] == "0.40.21"

    data["ollama"]["sha256"] = "xyz"
    with pytest.raises(ComponentError):
        load_manifest(write_manifest(tmp_path, data))


def test_load_manifest_rejects_bad_sha256(tmp_path):
    data = manifest_data()
    data["ffmpeg"]["sha256"] = "xyz"
    with pytest.raises(ComponentError):
        load_manifest(write_manifest(tmp_path, data))


def test_check_ffmpeg_update_available(tmp_path):
    manifest = load_manifest(write_manifest(tmp_path, manifest_data()))
    status = check_ffmpeg_update("9.0.2", manifest)
    assert status["current"] == "9.0.2"
    assert status["latest"] == "9.1.0"
    assert status["update_available"] is True


def test_check_ffmpeg_update_not_needed(tmp_path):
    manifest = load_manifest(write_manifest(tmp_path, manifest_data("9.0.2")))
    status = check_ffmpeg_update("9.0.2", manifest)
    assert status["update_available"] is False


def test_check_ffmpeg_update_without_current(tmp_path):
    manifest = load_manifest(write_manifest(tmp_path, manifest_data("9.0.2")))
    status = check_ffmpeg_update("", manifest)
    assert status["update_available"] is True


def test_check_ffmpeg_update_uses_live_version_and_sha(tmp_path):
    data = manifest_data("9.1")
    data["ffmpeg"].update(
        {
            "url": "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
            "mirror": "https://github.com/GyanD/codexffmpeg/releases/download/{version}/ffmpeg-{version}-essentials_build.zip",
            "sha256": "a" * 64,
            "size": 123,
            "version_url": "https://www.gyan.dev/ffmpeg/builds/release-version",
            "sha256_url": "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip.sha256",
            "archive": "zip",
        }
    )
    manifest = load_manifest(write_manifest(tmp_path, data))
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if "release-version" in str(request.url):
            return httpx.Response(200, text="9.2\n")
        if "sha256" in str(request.url):
            return httpx.Response(200, text="b" * 64 + "\n")
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    status = check_ffmpeg_update("9.1", manifest, client=client)
    assert len(seen) == 2
    assert status["latest"] == "9.2"
    assert status["update_available"] is True
    assert status["sha256"] == "b" * 64
    assert status["size"] == 0
    assert status["archive"] == "zip"
    assert status["mirror"] == (
        "https://github.com/GyanD/codexffmpeg/releases/download/"
        "9.2/ffmpeg-9.2-essentials_build.zip"
    )


def test_load_manifest_merged_fills_old_ffmpeg_source(tmp_path):
    old = manifest_data("9.0.2")
    old["ffmpeg"].update(url="", mirror="", sha256="", size=0)
    path = write_manifest(tmp_path, old)
    example = json_files_root() / "components.example.json"
    merged = load_manifest_merged(path, example)
    ffmpeg = merged["ffmpeg"]
    assert ffmpeg["version_url"].startswith("https://www.gyan.dev/")
    assert ffmpeg["url"].endswith("ffmpeg-release-essentials.zip")
    assert ffmpeg["mirror"].startswith("https://github.com/GyanD/")
    assert ffmpeg["archive"] == "zip"
    assert ffmpeg["sha256"]


def test_extract_ffmpeg_executable_from_zip(tmp_path):
    archive = tmp_path / "ffmpeg.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("ffmpeg-9.1-essentials_build/README.txt", "readme")
        bundle.writestr(
            "ffmpeg-9.1-essentials_build/bin/ffmpeg.exe", b"exe-bytes"
        )
    dest = tmp_path / "out" / "ffmpeg.exe"
    assert extract_ffmpeg_executable(archive, dest) == dest
    assert dest.read_bytes() == b"exe-bytes"


def test_install_ffmpeg_writes_managed_current(tmp_path):
    source = tmp_path / "downloaded.exe"
    source.write_bytes(b"ffmpeg-binary")
    runtime = tmp_path / "runtime"

    path = install_ffmpeg(
        source,
        "9.0.2",
        runtime,
        verify=lambda _path: "ffmpeg version 9.0.2-essentials_build",
    )

    assert path.exists()
    assert managed_ffmpeg(runtime) == str(path)
    current = json.loads((runtime / "current.json").read_text(encoding="utf-8"))
    assert current["version"] == "9.0.2"
    assert current["path"] == "ffmpeg/9.0.2/ffmpeg.exe"


def test_install_ffmpeg_rejects_version_mismatch(tmp_path):
    source = tmp_path / "downloaded.exe"
    source.write_bytes(b"ffmpeg-binary")
    runtime = tmp_path / "runtime"

    with pytest.raises(ComponentError):
        install_ffmpeg(
            source,
            "9.1.0",
            runtime,
            verify=lambda _path: "ffmpeg version 9.0.2-essentials_build",
        )
    assert managed_ffmpeg(runtime) is None
    assert not (runtime / "ffmpeg" / "9.1.0").exists()


def _install_version(tmp_path, runtime, version):
    source = tmp_path / f"ffmpeg-{version}.exe"
    source.write_bytes(f"ffmpeg-{version}".encode("utf-8"))
    return install_ffmpeg(
        source,
        version,
        runtime,
        verify=lambda _path, value=version: f"ffmpeg version {value}",
    )


def test_install_ffmpeg_keeps_only_previous_version(tmp_path):
    runtime = tmp_path / "runtime"
    _install_version(tmp_path, runtime, "9.0.2")
    _install_version(tmp_path, runtime, "9.1.0")
    current = json.loads(
        (runtime / "current.json").read_text(encoding="utf-8")
    )
    assert current["version"] == "9.1.0"
    assert current["previous"]["version"] == "9.0.2"
    assert current["previous"]["path"] == "ffmpeg/9.0.2/ffmpeg.exe"
    assert (runtime / "ffmpeg" / "9.0.2" / "ffmpeg.exe").is_file()

    _install_version(tmp_path, runtime, "9.2.0")
    current = json.loads(
        (runtime / "current.json").read_text(encoding="utf-8")
    )
    assert current["version"] == "9.2.0"
    assert current["previous"]["version"] == "9.1.0"
    assert (runtime / "ffmpeg" / "9.2.0" / "ffmpeg.exe").is_file()
    assert (runtime / "ffmpeg" / "9.1.0" / "ffmpeg.exe").is_file()
    assert not (runtime / "ffmpeg" / "9.0.2").exists()
    assert managed_ffmpeg(runtime) == str(
        (runtime / "ffmpeg" / "9.2.0" / "ffmpeg.exe").resolve()
    )


def test_managed_ffmpeg_falls_back_to_previous_when_current_missing(
    tmp_path,
):
    runtime = tmp_path / "runtime"
    _install_version(tmp_path, runtime, "9.0.2")
    _install_version(tmp_path, runtime, "9.1.0")
    current_exe = runtime / "ffmpeg" / "9.1.0" / "ffmpeg.exe"
    current_exe.unlink()

    fallback = runtime / "ffmpeg" / "9.0.2" / "ffmpeg.exe"
    assert managed_ffmpeg(runtime) == str(fallback.resolve())


def test_failed_ffmpeg_update_keeps_current_and_backup(tmp_path):
    runtime = tmp_path / "runtime"
    _install_version(tmp_path, runtime, "9.0.2")
    _install_version(tmp_path, runtime, "9.1.0")
    bad_source = tmp_path / "bad.exe"
    bad_source.write_bytes(b"bad")

    with pytest.raises(ComponentError):
        install_ffmpeg(
            bad_source,
            "9.2.0",
            runtime,
            verify=lambda _path: "ffmpeg version 9.1.0",
        )

    current = json.loads(
        (runtime / "current.json").read_text(encoding="utf-8")
    )
    assert current["version"] == "9.1.0"
    assert current["previous"]["version"] == "9.0.2"
    assert not (runtime / "ffmpeg" / "9.2.0").exists()
    assert managed_ffmpeg(runtime) == str(
        (runtime / "ffmpeg" / "9.1.0" / "ffmpeg.exe").resolve()
    )


def test_managed_ffmpeg_returns_none_when_missing(tmp_path):
    assert managed_ffmpeg(tmp_path / "runtime") is None


def test_download_to_file_verifies_sha256(tmp_path):
    payload = b"hello ffmpeg"
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=payload)
        )
    )
    dest = tmp_path / "ffmpeg.exe"

    download_to_file(
        "https://example.com/ffmpeg.exe",
        dest,
        expected_sha256=hashlib.sha256(payload).hexdigest(),
        expected_size=len(payload),
        client=client,
    )

    assert dest.read_bytes() == payload


def test_download_to_file_rejects_bad_sha256(tmp_path):
    payload = b"hello ffmpeg"
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=payload)
        )
    )
    dest = tmp_path / "ffmpeg.exe"

    with pytest.raises(ComponentError):
        download_to_file(
            "https://example.com/ffmpeg.exe",
            dest,
            expected_sha256="0" * 64,
            expected_size=len(payload),
            client=client,
        )

    assert not dest.exists()


def test_example_manifest_is_valid():
    path = json_files_root() / "components.example.json"
    data = load_manifest(path)
    assert data["ffmpeg"]["latest"] == "9.1"
    assert data["ffmpeg"]["version_url"].startswith("https://www.gyan.dev/")
    assert data["ffmpeg"]["url"].endswith("ffmpeg-release-essentials.zip")
    assert data["ffmpeg"]["archive"] == "zip"
    assert data["ffmpeg"]["sha256"]


def test_model_catalog_has_many_large_models():
    path = json_files_root() / "models.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    models = data["models"]
    assert len(models) >= 15
    ids = {model["id"] for model in models}
    assert len(ids) == len(models)
    for model in models:
        assert model["id"]
        assert model["name"]
        assert model["size_gb"] > 0
        assert model["min_vram_gb"] >= 0
        assert model["min_ram_gb"] >= 0
    assert any(model["min_vram_gb"] >= 24 for model in models)


def json_files_root():
    from pathlib import Path

    return Path(__file__).resolve().parents[1]


def test_example_manifest_has_fast_python_mirror():
    data = load_manifest(json_files_root() / "components.example.json")
    python = data["python"]
    assert "huaweicloud.com" in python["url"]
    assert (
        python["sha256"]
        == "67b5635e80ea51072b87941312d00ec8927c4db9ba18938f7ad2d27b328b95fb"
    )
    assert python["size"] == 26964224
    assert data["ollama"]["mirror"].startswith("https://gh-proxy.com/")
    assert (
        data["ollama"]["sha256"]
        == "fa72024c5efea1161a595d09838e045f2a100feb8ab0c01f4d5b3c9d92c64130"
    )


def test_requirements_use_domestic_indexes():
    root = json_files_root()
    for name in (
        "requirements.txt",
        "requirements-asr-cuda.txt",
        "requirements-asr-cpu.txt",
    ):
        text = (root / name).read_text(encoding="utf-8")
        assert "pypi.tuna.tsinghua.edu.cn" in text
    cuda = (root / "requirements-asr-cuda.txt").read_text(encoding="utf-8")
    cpu = (root / "requirements-asr-cpu.txt").read_text(encoding="utf-8")
    assert "mirrors.nju.edu.cn/pytorch/whl/cu126" in cuda
    assert "mirrors.nju.edu.cn/pytorch/whl/cpu" in cpu


def test_download_to_file_falls_back_to_mirror(tmp_path):
    payload = b"mirror-data"

    def handler(request):
        if request.url.path == "/bad":
            return httpx.Response(500)
        return httpx.Response(200, content=payload)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    dest = tmp_path / "component.bin"

    download_to_file(
        "https://example.com/bad",
        dest,
        mirrors=["https://example.com/good"],
        client=client,
        connections=1,
    )
    assert dest.read_bytes() == payload


def test_download_to_file_resumes_partial(tmp_path):
    payload = b"0123456789"
    part = tmp_path / "component.bin.part"
    part.write_bytes(payload[:5])
    (tmp_path / "component.bin.part.url").write_text(
        "https://example.com/file", encoding="utf-8"
    )
    seen_ranges = []

    def handler(request):
        header = request.headers.get("range", "")
        seen_ranges.append(header)
        if header == "bytes=5-":
            return httpx.Response(
                206,
                headers={"Content-Range": "bytes 5-9/10"},
                content=payload[5:],
            )
        return httpx.Response(200, content=payload)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    dest = tmp_path / "component.bin"

    download_to_file(
        "https://example.com/file",
        dest,
        expected_size=len(payload),
        client=client,
        connections=1,
        resume=True,
    )
    assert dest.read_bytes() == payload
    assert "bytes=5-" in seen_ranges


def test_download_to_file_parallel_ranges(tmp_path, monkeypatch):
    import src.components as components

    monkeypatch.setattr(components, "_PARALLEL_MIN_BYTES", 1)
    payload = bytes(range(256)) * 64
    ranges = []

    def handler(request):
        header = request.headers.get("range", "")
        ranges.append(header)
        if not header.startswith("bytes="):
            return httpx.Response(200, content=payload)
        spec = header[len("bytes=") :]
        start_text, end_text = spec.split("-", 1)
        start = int(start_text)
        end = int(end_text) if end_text else len(payload) - 1
        end = min(end, len(payload) - 1)
        if start > end:
            return httpx.Response(416)
        body = payload[start : end + 1]
        return httpx.Response(
            206,
            headers={
                "Content-Range": f"bytes {start}-{end}/{len(payload)}"
            },
            content=body,
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    dest = tmp_path / "component.bin"

    download_to_file(
        "https://example.com/ranges",
        dest,
        expected_size=len(payload),
        client=client,
        connections=4,
    )
    assert dest.read_bytes() == payload
    part_ranges = [item for item in ranges if item and item != "bytes=0-0"]
    assert len(part_ranges) >= 4


def test_download_to_file_reports_stats(tmp_path):
    payload = b"x" * 1000
    stats = []

    def handler(request):
        return httpx.Response(200, content=payload)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    dest = tmp_path / "component.bin"

    download_to_file(
        "https://example.com/stats",
        dest,
        client=client,
        connections=1,
        on_stats=lambda done, total, speed, eta: stats.append(
            (done, total)
        ),
    )
    assert stats
    assert stats[-1] == (len(payload), len(payload))
