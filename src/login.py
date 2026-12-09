# -*- coding: utf-8 -*-
"""扫码登录与账号身份校验。

2026-10-19 实测：Web 端二维码在 bilibili-api-python 17.4.2 返回的 Credential
缺少 SESSDATA，因此固定使用 TV 端二维码（手机 B站 App 可扫）。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import ConfigError, load_config  # noqa: E402
from src.credential_store import (  # noqa: E402
    LoginError,
    check_identity,
    load_credential_data,
    save_credential_data,
)
from src.logging_setup import setup_logging  # noqa: E402
from src.notifier import Notifier  # noqa: E402

DATA_DIR = ROOT / "data"
CRED_PATH = DATA_DIR / "credential.json"
QR_PNG = DATA_DIR / "login_qr.png"


def data_dir_for(base_dir: Path | None = None) -> Path:
    return DATA_DIR if base_dir is None else Path(base_dir) / "data"


def credential_path(base_dir: Path | None = None) -> Path:
    if base_dir is None:
        return CRED_PATH
    return data_dir_for(base_dir) / "credential.json"

log = logging.getLogger("autotl.login")


def _make_credential(data: dict):
    from bilibili_api import Credential

    return Credential(
        sessdata=data.get("sessdata"),
        bili_jct=data.get("bili_jct"),
        buvid3=data.get("buvid3"),
        buvid4=data.get("buvid4"),
        dedeuserid=data.get("dedeuserid"),
        ac_time_value=data.get("ac_time_value"),
    )


def _data_from_credential(cred, uid: int, uname: str) -> dict:
    return {
        "sessdata": cred.sessdata,
        "bili_jct": cred.bili_jct,
        "buvid3": cred.buvid3,
        "buvid4": getattr(cred, "buvid4", None),
        "dedeuserid": cred.dedeuserid,
        "ac_time_value": getattr(cred, "ac_time_value", None),
        "uid": uid,
        "uname": uname,
    }


async def _fetch_identity(cred) -> tuple[int, str]:
    from bilibili_api import user

    info = await user.get_self_info(cred)
    return int(info["mid"]), str(info.get("name") or info.get("uname") or "")


def _config_path(base_dir: Path | None = None) -> Path:
    base = ROOT if base_dir is None else Path(base_dir)
    path = base / "config.json"
    example = base / "config.example.json"
    if not path.exists() and example.exists():
        shutil.copyfile(example, path)
    return path


def _pin_identity(uid: int, uname: str, base_dir: Path | None = None) -> None:
    path = _config_path(base_dir)
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    data["expected_uid"] = int(uid)
    data["expected_uname"] = uname
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _open_qr(qr, base_dir: Path | None = None) -> None:
    data_dir = data_dir_for(base_dir)
    qr_png = data_dir / "login_qr.png"
    data_dir.mkdir(parents=True, exist_ok=True)
    qr.get_qrcode_picture().to_file(str(qr_png))
    print(f"[login] 二维码已保存：{qr_png}", flush=True)
    try:
        if hasattr(os, "startfile"):
            os.startfile(str(qr_png))
    except Exception as exc:
        log.warning("自动打开二维码失败：%s", exc)


async def _qr_login(notifier, base_dir: Path | None = None) -> dict:
    from bilibili_api.login_v2 import QrCodeLogin, QrCodeLoginChannel, QrCodeLoginEvents

    qr_png = data_dir_for(base_dir) / "login_qr.png"
    while True:
        qr = QrCodeLogin(QrCodeLoginChannel.TV)
        await qr.generate_qrcode()
        _open_qr(qr, base_dir)
        print("[login] 请用小号 B站 App 扫码并确认…", flush=True)
        while True:
            await asyncio.sleep(2)
            state = await qr.check_state()
            if state == QrCodeLoginEvents.SCAN:
                print("[login] 已扫码，等待手机确认…", flush=True)
            elif state == QrCodeLoginEvents.CONF:
                print("[login] 已确认，正在完成登录…", flush=True)
            elif state == QrCodeLoginEvents.DONE:
                cred = qr.get_credential()
                uid, uname = await _fetch_identity(cred)
                data = _data_from_credential(cred, uid, uname)
                save_credential_data(credential_path(base_dir), data)
                try:
                    qr_png.unlink(missing_ok=True)
                except OSError:
                    pass
                print(f"[login] 登录成功：{uname}（UID {uid}）", flush=True)
                return data
            elif state == QrCodeLoginEvents.TIMEOUT:
                print("[login] 二维码过期，重新生成…", flush=True)
                break


def _confirm_or_check(
    cfg: dict,
    data: dict,
    uid: int,
    uname: str,
    notifier,
    interactive: bool,
    allow_new_identity: bool = False,
    base_dir: Path | None = None,
) -> None:
    expected_uid = int(cfg.get("expected_uid", 0) or 0)
    expected_uname = str(cfg.get("expected_uname", "") or "")
    if not allow_new_identity and (expected_uid or expected_uname):
        check_identity(data, expected_uid, expected_uname)
        return
    if not interactive:
        raise LoginError("还没有确认小号身份，请先运行 login.bat 或 change_account.bat")
    print(f"[login] 当前登录：{uname}（UID {uid}）", flush=True)
    answer = input("确认这是你的小号？输入 yes 继续：").strip().lower()
    if answer not in ("yes", "y", "是"):
        if notifier:
            notifier.notify("auth_error", "登录取消", "用户没有确认小号身份")
        raise LoginError("用户取消了登录")
    _pin_identity(uid, uname, base_dir=base_dir)
    cfg["expected_uid"] = int(uid)
    cfg["expected_uname"] = uname
    check_identity(data, uid, uname)


async def ensure_login(
    cfg: dict,
    notifier,
    interactive: bool = True,
    force_login: bool = False,
    allow_new_identity: bool = False,
    base_dir: Path | None = None,
):
    """返回可用的 Credential；失败抛 LoginError。

    base_dir 用于隔离试运行实例的凭据，默认沿用模块所在项目目录。
    """
    cred_path = credential_path(base_dir)
    if force_login:
        try:
            cred_path.unlink(missing_ok=True)
        except OSError:
            pass
        data = None
    else:
        data = load_credential_data(cred_path)
    if data:
        cred = _make_credential(data)
        try:
            valid = await cred.check_valid()
        except Exception as exc:
            log.warning("凭据校验异常：%s", exc)
            valid = False
        if valid:
            try:
                uid, uname = await _fetch_identity(cred)
            except Exception as exc:
                log.warning("读取账号身份失败：%s", exc)
            else:
                data["uid"], data["uname"] = uid, uname
                save_credential_data(cred_path, data)
                _confirm_or_check(
                    cfg,
                    data,
                    uid,
                    uname,
                    notifier,
                    interactive,
                    allow_new_identity,
                    base_dir=base_dir,
                )
                return cred
        if notifier:
            notifier.notify("auth_error", "登录失效", "小号凭据无效，需要重新扫码")
        log.warning("已保存的凭据无效")

    if not interactive:
        raise LoginError("小号登录无效，请先运行 login.bat 扫码")

    data = await _qr_login(notifier, base_dir=base_dir)
    uid = int(data["uid"])
    uname = str(data["uname"])
    _confirm_or_check(
        cfg,
        data,
        uid,
        uname,
        notifier,
        True,
        allow_new_identity,
        base_dir=base_dir,
    )
    return _make_credential(data)


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    parser = argparse.ArgumentParser()
    parser.add_argument("--login-only", action="store_true")
    parser.add_argument("--force", action="store_true", help="删除旧凭据并重新扫码")
    parser.add_argument(
        "--change-account",
        action="store_true",
        help="允许扫码更换小号并重新绑定身份",
    )
    args = parser.parse_args()

    try:
        cfg = load_config(ROOT)
    except ConfigError as exc:
        print(f"[config] {exc}", flush=True)
        return 2

    setup_logging(DATA_DIR, cfg)
    notifier = Notifier(cfg)
    try:
        asyncio.run(
            ensure_login(
                cfg,
                notifier,
                interactive=True,
                force_login=args.force or args.change_account,
                allow_new_identity=args.change_account,
            )
        )
    except LoginError as exc:
        log.error("登录失败：%s", exc)
        print(f"[login] 失败：{exc}", flush=True)
        return 3
    print("[login] 完成。", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
