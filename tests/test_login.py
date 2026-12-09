# -*- coding: utf-8 -*-
import pytest

import src.login as login_mod
from src.credential_store import LoginError


def test_credential_path_uses_isolated_base_dir(tmp_path):
    assert login_mod.credential_path(tmp_path) == (
        tmp_path / "data" / "credential.json"
    )
    assert login_mod.credential_path() == login_mod.CRED_PATH


def test_confirm_or_check_accepts_pinned_identity():
    cfg = {"expected_uid": 1997288766, "expected_uname": "小号"}
    data = {"uid": 1997288766, "uname": "小号"}
    login_mod._confirm_or_check(cfg, data, 1997288766, "小号", None, False)


def test_confirm_or_check_rejects_wrong_account():
    cfg = {"expected_uid": 1997288766, "expected_uname": "小号"}
    data = {"uid": 1, "uname": "大号"}
    with pytest.raises(LoginError):
        login_mod._confirm_or_check(cfg, data, 1, "大号", None, False)


def test_confirm_or_check_requires_login_when_not_pinned():
    cfg = {}
    data = {"uid": 1, "uname": "某人"}
    with pytest.raises(LoginError):
        login_mod._confirm_or_check(cfg, data, 1, "某人", None, False)


def test_confirm_or_check_allows_new_identity(monkeypatch):
    cfg = {"expected_uid": 111, "expected_uname": "旧号"}
    data = {"uid": 222, "uname": "新号"}
    pinned = []
    monkeypatch.setattr(
        login_mod,
        "_pin_identity",
        lambda uid, uname, base_dir=None: pinned.append((uid, uname)),
    )
    monkeypatch.setattr("builtins.input", lambda prompt="": "yes")

    login_mod._confirm_or_check(
        cfg, data, 222, "新号", None, True, allow_new_identity=True
    )

    assert pinned == [(222, "新号")]
    assert cfg["expected_uid"] == 222
    assert cfg["expected_uname"] == "新号"


def test_confirm_or_check_new_identity_can_be_cancelled(monkeypatch):
    cfg = {"expected_uid": 111, "expected_uname": "旧号"}
    data = {"uid": 222, "uname": "新号"}
    pinned = []
    monkeypatch.setattr(
        login_mod,
        "_pin_identity",
        lambda uid, uname, base_dir=None: pinned.append((uid, uname)),
    )
    monkeypatch.setattr("builtins.input", lambda prompt="": "no")

    with pytest.raises(LoginError):
        login_mod._confirm_or_check(
            cfg, data, 222, "新号", None, True, allow_new_identity=True
        )

    assert pinned == []


async def test_force_login_drops_saved_credential(tmp_path, monkeypatch):
    cred_path = tmp_path / "credential.json"
    cred_path.write_text('{"sessdata": "old"}', encoding="utf-8")
    monkeypatch.setattr(login_mod, "CRED_PATH", cred_path)

    qr_calls = []

    async def fake_qr(notifier, base_dir=None):
        qr_calls.append(notifier)
        return {"uid": 7, "uname": "小号", "sessdata": "s"}

    monkeypatch.setattr(login_mod, "_qr_login", fake_qr)
    monkeypatch.setattr(login_mod, "_make_credential", lambda data: "cred")

    confirm_calls = []

    def fake_confirm(
        cfg,
        data,
        uid,
        uname,
        notifier,
        interactive,
        allow_new_identity=False,
        base_dir=None,
    ):
        confirm_calls.append((uid, uname, interactive, allow_new_identity))

    monkeypatch.setattr(login_mod, "_confirm_or_check", fake_confirm)

    cfg = {"expected_uid": 7, "expected_uname": "小号"}
    cred = await login_mod.ensure_login(
        cfg,
        None,
        interactive=True,
        force_login=True,
        allow_new_identity=True,
    )

    assert cred == "cred"
    assert len(qr_calls) == 1
    assert confirm_calls == [(7, "小号", True, True)]
    assert not cred_path.exists()
