# -*- coding: utf-8 -*-
import json

from src.app_info import read_version, version_label


def test_read_version_prefers_install_marker(tmp_path):
    (tmp_path / "VERSION").write_text("1.2.3\n", encoding="utf-8")
    (tmp_path / "install.json").write_text(
        json.dumps({"version": "1.3.0"}), encoding="utf-8"
    )
    assert read_version(tmp_path) == "1.3.0"
    assert version_label(tmp_path) == "版本 1.3.0"


def test_read_version_falls_back_to_version_file(tmp_path):
    (tmp_path / "VERSION").write_text("1.2.3\n", encoding="utf-8")
    assert read_version(tmp_path) == "1.2.3"


def test_read_version_ignores_bad_install_marker(tmp_path):
    (tmp_path / "install.json").write_text("not json", encoding="utf-8")
    (tmp_path / "VERSION").write_text("1.2.3\n", encoding="utf-8")
    assert read_version(tmp_path) == "1.2.3"


def test_read_version_falls_back_to_commit(tmp_path):
    assert read_version(tmp_path).startswith("commit")


def test_parse_release_version_accepts_v_prefix():
    from src.app_info import parse_release_version

    assert parse_release_version("v1.0.5") == (1, 0, 5)
    assert parse_release_version("1.2") == (1, 2)


def test_check_for_update_reports_newer_release():
    from src.app_info import RELEASES_URL, check_for_update

    def fake_fetch(*, timeout=8.0):
        return {"latest": "1.0.5", "tag": "v1.0.5", "url": RELEASES_URL}

    result = check_for_update("1.0.4", fetcher=fake_fetch)
    assert result["current"] == "1.0.4"
    assert result["latest"] == "1.0.5"
    assert result["update_available"] is True
    assert result["url"] == RELEASES_URL


def test_check_for_update_reports_latest_when_same_or_newer():
    from src.app_info import RELEASES_URL, check_for_update

    def fake_fetch(*, timeout=8.0):
        return {"latest": "1.0.5", "tag": "v1.0.5", "url": RELEASES_URL}

    assert check_for_update("1.0.5", fetcher=fake_fetch)["update_available"] is False
    assert check_for_update("1.0.6", fetcher=fake_fetch)["update_available"] is False


def test_fetch_latest_release_parses_release_redirect(monkeypatch):
    from src import app_info

    captured = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def geturl(self):
            return (
                "https://github.com/wolowx/BiliLiveAutoTL/releases/tag/v1.2.3"
            )

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["timeout"] = timeout
        captured["ua"] = request.get_header("User-agent")
        return FakeResponse()

    monkeypatch.setattr(app_info.urllib.request, "urlopen", fake_urlopen)
    release = app_info.fetch_latest_release(timeout=3.0)
    assert release["latest"] == "1.2.3"
    assert release["url"] == app_info.RELEASES_URL
    assert captured["timeout"] == 3.0
    assert captured["url"] == app_info.LATEST_RELEASE_URL
    assert captured["ua"]


def test_fetch_latest_release_wraps_errors(monkeypatch):
    from src import app_info

    def fake_urlopen(request, timeout):
        raise OSError("network down")

    monkeypatch.setattr(app_info.urllib.request, "urlopen", fake_urlopen)
    try:
        app_info.fetch_latest_release()
    except app_info.UpdateCheckError as exc:
        assert "network down" in str(exc)
    else:
        raise AssertionError("expected UpdateCheckError")
