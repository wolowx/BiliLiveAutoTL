# -*- coding: utf-8 -*-
"""Milestone 0: 验证 bilibili-api-python 能否发送直播弹幕。

用法：
  .venv\\Scripts\\python.exe tools\\spike_send_danmaku.py --room 24481463

凭据保存在 data/credential.json；不存在或失效时弹出二维码扫码。
脚本不会打印 Cookie / SESSDATA / bili_jct。
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
CRED_PATH = DATA / "credential.json"
QR_PNG = DATA / "login_qr.png"


def log(msg: str):
    print(msg, flush=True)


def load_saved() -> dict | None:
    if not CRED_PATH.exists():
        return None
    try:
        return json.loads(CRED_PATH.read_text(encoding="utf-8"))
    except Exception as e:
        log(f"[warn] 凭据文件读取失败：{e}")
        return None


def make_credential(data: dict):
    from bilibili_api import Credential

    return Credential(
        sessdata=data.get("sessdata"),
        bili_jct=data.get("bili_jct"),
        buvid3=data.get("buvid3"),
        buvid4=data.get("buvid4"),
        dedeuserid=data.get("dedeuserid"),
        ac_time_value=data.get("ac_time_value"),
    )


async def fetch_identity(cred):
    from bilibili_api import user

    info = await user.get_self_info(cred)
    # /x/space/myinfo 返回的是 name，不是 uname
    return int(info["mid"]), str(info.get("uname") or info.get("name") or "")


async def qr_login() -> dict:
    from bilibili_api.login_v2 import QrCodeLogin, QrCodeLoginEvents, QrCodeLoginChannel

    DATA.mkdir(parents=True, exist_ok=True)
    while True:
        # 网页端二维码在当前 B站 返回里拿不到 SESSDATA，改用 TV 端二维码；
        # 手机 B站 App 同样可以扫码确认。
        qr = QrCodeLogin(QrCodeLoginChannel.TV)
        await qr.generate_qrcode()
        try:
            qr.get_qrcode_picture().to_file(str(QR_PNG))
            log(f"[login] 二维码已保存：{QR_PNG}")
            try:
                os.startfile(str(QR_PNG))  # Windows 默认看图程序打开
            except Exception:
                log("[login] 自动打开图片失败，请手动打开上面的路径")
        except Exception as e:
            log(f"[warn] 二维码图片保存失败：{e}")
            log(qr.get_qrcode_terminal())

        log("[login] 请用小号 B站 App 扫码，并在手机上确认登录…")
        while True:
            await asyncio.sleep(2)
            state = await qr.check_state()
            if state == QrCodeLoginEvents.SCAN:
                log("[login] 已扫码，等待手机确认…")
            elif state == QrCodeLoginEvents.CONF:
                log("[login] 已确认，正在完成登录…")
            elif state == QrCodeLoginEvents.DONE:
                cred = qr.get_credential()
                uid, uname = await fetch_identity(cred)
                data = {
                    "sessdata": cred.sessdata,
                    "bili_jct": cred.bili_jct,
                    "buvid3": cred.buvid3,
                    "buvid4": getattr(cred, "buvid4", None),
                    "dedeuserid": cred.dedeuserid,
                    "ac_time_value": getattr(cred, "ac_time_value", None),
                    "uid": uid,
                    "uname": uname,
                }
                DATA.mkdir(parents=True, exist_ok=True)
                CRED_PATH.write_text(
                    json.dumps(data, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                log(f"[login] 登录成功：{uname}（UID {uid}），凭据已保存")
                return data
            elif state == QrCodeLoginEvents.TIMEOUT:
                log("[login] 二维码过期，重新生成…")
                break


async def send_test(room_id: int, text: str):
    from bilibili_api import live
    from bilibili_api.utils.danmaku import Danmaku

    saved = load_saved()
    if saved:
        try:
            cred = make_credential(saved)
            uid, uname = await fetch_identity(cred)
            saved["uid"], saved["uname"] = uid, uname
            CRED_PATH.write_text(
                json.dumps(saved, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            log(f"[cred] 使用已保存的凭据：{uname}（UID {uid}）")
        except Exception as e:
            log(f"[warn] 已保存凭据无效，重新扫码：{type(e).__name__}: {e}")
            saved = None

    if not saved:
        saved = await qr_login()
        cred = make_credential(saved)

    room = live.LiveRoom(room_display_id=room_id, credential=cred)
    dm = Danmaku(text=text)
    log(f"[send] 目标房间 {room_id}，内容：{text}")
    try:
        result = await room.send_danmaku(danmaku=dm)
        ok = False
        send_from_me = None
        if isinstance(result, dict):
            if result.get("code") == 0:
                ok = True
            mode_info = result.get("mode_info") or {}
            extra = mode_info.get("extra") or ""
            if extra:
                try:
                    extra_obj = json.loads(extra)
                    send_from_me = extra_obj.get("send_from_me")
                    if send_from_me is True:
                        ok = True
                except Exception:
                    pass
        if ok:
            log(f"[send] SUCCESS：API 发送成功（send_from_me={send_from_me}）")
            return 0
        log("[send] FAILED：返回里没有成功标志")
        return 1
    except Exception as e:
        log(f"[send] FAILED：{type(e).__name__}: {e}")
        return 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--room", type=int, default=24481463)
    parser.add_argument("--text", default="【API测试】你好")
    args = parser.parse_args()

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    raise SystemExit(asyncio.run(send_test(args.room, args.text)))


if __name__ == "__main__":
    main()
