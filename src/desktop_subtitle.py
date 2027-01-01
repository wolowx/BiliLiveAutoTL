# -*- coding: utf-8 -*-
"""桌面字幕：配置读写与字幕窗口子进程管理。

字幕窗口是独立的 Tkinter 进程，由机器人按需启动；机器人把
“原文 + 译文”通过 stdin 以 JSON 行发送过去。设置窗口只读写
data/桌面字幕.json 的 enabled 字段，机器人在运行中约 1 秒内感知开关。
"""

from __future__ import annotations

import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

log = logging.getLogger("autotl.desktop_subtitle")

FILE_NAME = "桌面字幕.json"
DEFAULT_LINES = [
    {
        "type": "original",
        "enabled": True,
        "font_family": "Microsoft YaHei",
        "font_size": 24,
        "color": "#FFFFFF",
        "bold": False,
    },
    {
        "type": "translation",
        "enabled": True,
        "font_family": "Microsoft YaHei",
        "font_size": 28,
        "color": "#FFD700",
        "bold": True,
    },
]
DEFAULT_SETTINGS = {
    "version": 1,
    "enabled": False,
    "sentences": 1,
    "window_width": 1000,
    "line_spacing": 8,
    "bg_color": "#000000",
    "bg_opacity": 200,
    "border_radius": 8,
    "click_through": False,
    "auto_hide_timeout": 0,
    "window_x": None,
    "window_y": None,
    "lines": [dict(item) for item in DEFAULT_LINES],
}

def subtitle_path(base_dir: Path | str) -> Path:
    return Path(base_dir) / "data" / FILE_NAME


def _int_value(value, default: int, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def _color_value(value, default: str) -> str:
    text = str(value or "").strip()
    if (
        len(text) == 7
        and text.startswith("#")
        and all(ch in "0123456789abcdefABCDEF" for ch in text[1:])
    ):
        return text
    return default


def _coord_value(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _normalize_line(raw, default: dict) -> dict:
    item = raw if isinstance(raw, dict) else {}
    kind = str(item.get("type") or default["type"])
    if kind not in ("original", "translation"):
        kind = default["type"]
    return {
        "type": kind,
        "enabled": bool(item.get("enabled", default["enabled"])),
        "font_family": str(
            item.get("font_family") or default["font_family"]
        ),
        "font_size": _int_value(
            item.get("font_size"), default["font_size"], 8, 96
        ),
        "color": _color_value(item.get("color"), default["color"]),
        "bold": bool(item.get("bold", default.get("bold", False))),
    }


def normalize_settings(raw) -> dict:
    data = raw if isinstance(raw, dict) else {}
    settings = {
        "version": 1,
        "enabled": bool(data.get("enabled", False)),
        "sentences": _int_value(data.get("sentences"), 1, 1, 5),
        "window_width": _int_value(
            data.get("window_width"), 1000, 200, 3840
        ),
        "line_spacing": _int_value(data.get("line_spacing"), 8, 0, 40),
        "bg_color": _color_value(data.get("bg_color"), "#000000"),
        "bg_opacity": _int_value(data.get("bg_opacity"), 200, 0, 255),
        "border_radius": _int_value(
            data.get("border_radius"), 8, 0, 64
        ),
        "click_through": bool(data.get("click_through", False)),
        "auto_hide_timeout": _int_value(
            data.get("auto_hide_timeout"), 0, 0, 600
        ),
        "window_x": _coord_value(data.get("window_x")),
        "window_y": _coord_value(data.get("window_y")),
    }
    raw_lines = data.get("lines")
    defaults_by_type = {line["type"]: line for line in DEFAULT_LINES}
    lines = []
    if isinstance(raw_lines, list):
        for item in raw_lines:
            if not isinstance(item, dict):
                continue
            kind = str(item.get("type") or "")
            default = defaults_by_type.get(kind)
            if default is None:
                continue
            lines.append(_normalize_line(item, default))
    if not lines:
        lines = [dict(line) for line in DEFAULT_LINES]
    settings["lines"] = lines
    return settings


def load_settings(base_dir: Path | str) -> dict:
    path = subtitle_path(base_dir)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    return normalize_settings(raw)


def save_settings(base_dir: Path | str, data) -> dict:
    path = subtitle_path(base_dir)
    settings = normalize_settings(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".part")
    temp.write_text(
        json.dumps(settings, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temp.replace(path)
    return settings


def set_enabled(base_dir: Path | str, enabled: bool) -> dict:
    settings = load_settings(base_dir)
    settings["enabled"] = bool(enabled)
    return save_settings(base_dir, settings)


def update_position(base_dir: Path | str, x: int, y: int) -> dict:
    settings = load_settings(base_dir)
    settings["window_x"] = int(x)
    settings["window_y"] = int(y)
    return save_settings(base_dir, settings)


_SENTENCE_ENDINGS = "。．.!！?？…"


def ensure_subtitle_period(text: str) -> str:
    """桌面字幕固定保留句号：没有句末标点时补上“。”，不受发送设置影响。"""
    value = str(text or "").rstrip()
    if not value:
        return ""
    if value[-1] in _SENTENCE_ENDINGS:
        return value
    return value + "。"


def build_display_texts(
    settings: dict, sentences: list[tuple[str, str]]
) -> list[tuple[str, str]]:
    """按配置顺序返回 [(行类型, 显示文本)]，多句用 “ | ” 连接。"""
    result: list[tuple[str, str]] = []
    recent = list(sentences)
    count = settings.get("sentences", 1)
    try:
        count = max(1, int(count))
    except (TypeError, ValueError):
        count = 1
    recent = recent[-count:]
    for line in settings.get("lines", []):
        if not line.get("enabled", True):
            continue
        kind = line.get("type", "original")
        if kind == "original":
            texts = [str(orig or "") for orig, _trans in recent]
        elif kind == "translation":
            texts = [str(trans or "") for _orig, trans in recent]
        else:
            continue
        texts = [text for text in texts if text]
        result.append((kind, " | ".join(texts)))
    return result


def default_window_python() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe":
        window_exe = exe.with_name("pythonw.exe")
        if window_exe.is_file():
            return str(window_exe)
    return str(exe)


class SubtitleHost:
    """按运行期开关控制桌面字幕窗口，预先拉起隐藏窗口保证秒开。"""

    def __init__(
        self,
        base_dir: Path | str,
        *,
        script_path: Path | str | None = None,
        python_exe: str | None = None,
        poll_seconds: float = 0.1,
        popen=None,
        clock=None,
    ):
        self.base_dir = Path(base_dir)
        if script_path is None:
            script_path = (
                Path(__file__).resolve().parents[1]
                / "tools"
                / "desktop_subtitle.py"
            )
        self.script_path = Path(script_path)
        self.python_exe = python_exe or default_window_python()
        self.poll_seconds = max(0.05, float(poll_seconds))
        self._popen = popen or subprocess.Popen
        self._clock = clock or time.monotonic
        self._proc = None
        self._queue: queue.Queue | None = None
        self._writer: threading.Thread | None = None
        self._lock = threading.RLock()
        self._stopped = True
        self._next_spawn_at = 0.0
        self._shown = False
        self._settings_sent = None
        self._last_text: tuple[str, str] | None = None

    @property
    def running(self) -> bool:
        with self._lock:
            return self._alive()

    def _alive(self) -> bool:
        proc = self._proc
        if proc is None:
            return False
        try:
            return proc.poll() is None
        except Exception:
            return False

    def _reset_enabled(self) -> None:
        try:
            set_enabled(self.base_dir, False)
        except OSError as exc:
            log.warning("重置桌面字幕开关失败: %s", exc)

    def start(self) -> None:
        """机器人/试译启动时复位开关并预热隐藏字幕窗口（不显示）。"""
        with self._lock:
            self._stopped = False
            self._shown = False
            self._settings_sent = None
            self._last_text = None
            self._next_spawn_at = 0.0
        self._reset_enabled()
        self.poll()

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            self._shown = False
            self._last_text = None
        self._stop_process()
        self._reset_enabled()

    def _spawn(self) -> None:
        command = [
            self.python_exe,
            str(self.script_path),
            "--base-dir",
            str(self.base_dir),
        ]
        env = os.environ.copy()
        env.pop("DANMAKUBOT_WINDOW", None)
        env["PYTHONUTF8"] = "1"
        kwargs = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "cwd": str(self.base_dir),
            "env": env,
        }
        if os.name == "nt":
            kwargs["creationflags"] = getattr(
                subprocess, "CREATE_NO_WINDOW", 0
            )
        proc = self._popen(command, **kwargs)
        q: queue.Queue = queue.Queue(maxsize=100)
        thread = threading.Thread(
            target=self._writer_loop,
            args=(proc, q),
            name="desktop-subtitle-writer",
            daemon=True,
        )
        with self._lock:
            self._proc = proc
            self._queue = q
            self._writer = thread
        thread.start()

    def _writer_loop(self, proc, q: queue.Queue) -> None:
        try:
            while True:
                item = q.get()
                if item is None:
                    break
                try:
                    proc.stdin.write(item)
                    proc.stdin.flush()
                except Exception:
                    break
        finally:
            try:
                proc.stdin.close()
            except Exception:
                pass

    def _stop_process(self) -> None:
        with self._lock:
            proc = self._proc
            q = self._queue
            writer = self._writer
            self._proc = None
            self._queue = None
            self._writer = None
        if proc is None:
            return
        if q is not None:
            try:
                q.put_nowait(None)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(None)
                except Exception:
                    pass
        if writer is not None:
            writer.join(timeout=1.0)
        try:
            if proc.poll() is None:
                proc.wait(timeout=0.5)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass
            try:
                proc.wait(timeout=1.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def _send(self, payload: dict) -> bool:
        line = (
            json.dumps(payload, ensure_ascii=False) + "\n"
        ).encode("utf-8")
        with self._lock:
            if not self._alive() or self._queue is None:
                return False
            q = self._queue
        try:
            q.put_nowait(line)
        except queue.Full:
            try:
                q.get_nowait()
                q.put_nowait(line)
            except Exception:
                pass
        return True

    def _ensure_process(self, settings: dict) -> bool:
        with self._lock:
            if self._stopped:
                return False
            if self._alive():
                return True
            if self._clock() < self._next_spawn_at:
                return False
        self._stop_process()
        try:
            self._spawn()
        except Exception as exc:
            log.warning("启动桌面字幕窗口失败: %s", exc)
            self._next_spawn_at = self._clock() + 5.0
            return False
        with self._lock:
            self._shown = False
            self._settings_sent = None
        self._send({"type": "settings", "settings": settings})
        with self._lock:
            self._settings_sent = settings
            last = self._last_text
        if last is not None:
            self._send(
                {
                    "type": "text",
                    "original": last[0],
                    "translation": last[1],
                }
            )
        return True

    def poll(self) -> bool:
        """读取配置，维护预热进程并同步显示/隐藏；返回窗口当前是否开启。"""
        with self._lock:
            if self._stopped:
                return False
        settings = load_settings(self.base_dir)
        enabled = bool(settings.get("enabled", False))
        if not self._ensure_process(settings):
            return False
        with self._lock:
            same_settings = self._settings_sent == settings
            shown = self._shown
        if not same_settings:
            if self._send({"type": "settings", "settings": settings}):
                with self._lock:
                    self._settings_sent = settings
        if enabled != shown:
            if self._send({"type": "show" if enabled else "hide"}):
                with self._lock:
                    self._shown = enabled
        with self._lock:
            return enabled and self._alive()

    def push(self, original: str, translation: str) -> bool:
        """非阻塞推入一条字幕；隐藏的预热窗口也会缓存最新内容。"""
        original_text = str(original or "")
        translation_text = str(translation or "")
        with self._lock:
            self._last_text = (original_text, translation_text)
            if self._stopped or not self._alive():
                return False
        return self._send(
            {
                "type": "text",
                "original": original_text,
                "translation": translation_text,
            }
        )

    async def watch(self) -> None:
        """周期检查开关；由机器人的异步事件循环持有。"""
        import asyncio

        while not self._stopped:
            await asyncio.sleep(self.poll_seconds)
            try:
                self.poll()
            except Exception as exc:
                log.warning("检查桌面字幕开关失败: %s", exc)
