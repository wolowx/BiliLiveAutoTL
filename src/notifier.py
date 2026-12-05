# -*- coding: utf-8 -*-
"""Windows 弹窗通知：优先 winotify，失败退回 PowerShell Toast。"""

from __future__ import annotations

import logging
import subprocess
import sys
import time
from typing import Protocol

log = logging.getLogger(__name__)

APP_ID = "BiliLiveAutoTL"

ALLOWED_EVENTS = {
    "startup",
    "live_start",
    "live_end",
    "auth_error",
    "send_failure",
    "send_stopped",
    "pipeline_error",
    "dry_run",
    "translation_failure",
    "repeat_translation",
}


class ToastBackend(Protocol):
    def show(self, title: str, message: str, duration: str) -> None: ...


class WinotifyBackend:
    def show(self, title: str, message: str, duration: str) -> None:
        from winotify import Notification

        Notification(
            app_id=APP_ID,
            title=title,
            msg=message,
            duration=duration if duration in ("short", "long") else "short",
        ).show()


def _xml_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


class PowerShellBackend:
    """不依赖第三方库的兜底 Toast；失败只写日志。"""

    def show(self, title: str, message: str, duration: str) -> None:
        if sys.platform != "win32":
            return
        safe_title = _xml_escape(title).replace("'", "''")
        safe_message = _xml_escape(message).replace("'", "''")
        script = f"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
$template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$texts = $template.GetElementsByTagName('text')
$texts.Item(0).AppendChild($template.CreateTextNode('{safe_title}')) | Out-Null
$texts.Item(1).AppendChild($template.CreateTextNode('{safe_message}')) | Out-Null
$toast = [Windows.UI.Notifications.ToastNotification]::new($template)
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('{APP_ID}').Show($toast)
"""
        try:
            result = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    script,
                ],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if result.returncode != 0:
                log.warning("PowerShell toast failed: %s", (result.stderr or "").strip()[:200])
        except Exception as exc:
            log.warning("PowerShell toast failed: %s", exc)


def _default_backend() -> ToastBackend:
    try:
        import winotify  # noqa: F401

        return WinotifyBackend()
    except Exception:
        return PowerShellBackend()


class Notifier:
    def __init__(self, cfg: dict, backend: ToastBackend | None = None, clock=None):
        notify_cfg = cfg.get("notify", {}) if isinstance(cfg, dict) else {}
        self.enabled = bool(notify_cfg.get("enabled", True))
        self.duration = str(notify_cfg.get("duration", "short"))
        self.dedupe_seconds = float(notify_cfg.get("dedupe_seconds", 300))
        self.backend = backend if backend is not None else _default_backend()
        self.fallback = PowerShellBackend()
        self.clock = clock or time.monotonic
        self._last_sent: dict[str, float] = {}

    def notify(self, event: str, title: str, message: str) -> None:
        if not self.enabled or event not in ALLOWED_EVENTS:
            return
        now = self.clock()
        last = self._last_sent.get(event)
        if last is not None and now - last < self.dedupe_seconds:
            return
        self._last_sent[event] = now

        try:
            self.backend.show(title, message, self.duration)
            return
        except Exception as exc:
            log.warning("toast backend failed: %s", exc)

        try:
            self.fallback.show(title, message, self.duration)
        except Exception as exc:
            log.error("toast fallback failed: %s", exc)
