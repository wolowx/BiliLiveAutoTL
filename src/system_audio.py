# -*- coding: utf-8 -*-
"""Windows WASAPI Loopback 系统声音采集。

用于声纹采集和“系统声音试译”。部分设备跟随/错误恢复思路参考
LiveTranslate（MIT License）的 audio_capture.py，并改写为懒加载依赖。
pyaudiowpatch 严禁在模块顶层 import，只在真正启动采集时加载。
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from pathlib import Path
from typing import Callable, Iterator

import numpy as np

log = logging.getLogger("autotl.system_audio")

_MISSING_DEP_MESSAGE = (
    "缺少系统内录依赖 PyAudioWPatch，请运行 install.bat 或执行 pip install PyAudioWPatch"
)


def _import_pyaudiowpatch():
    try:
        import pyaudiowpatch as pyaudio
    except ImportError as exc:
        raise RuntimeError(_MISSING_DEP_MESSAGE) from exc
    return pyaudio


def system_audio_ready() -> tuple[bool, str]:
    """检查系统内录依赖是否可用。"""
    try:
        _import_pyaudiowpatch()
    except RuntimeError as exc:
        return False, str(exc)
    return True, ""


def _wasapi_info(pa):
    for index in range(pa.get_host_api_count()):
        info = pa.get_host_api_info_by_index(index)
        if "WASAPI" in str(info.get("name") or ""):
            return info
    return None


def _default_output_name(pa) -> str:
    wasapi = _wasapi_info(pa)
    if wasapi is None:
        return ""
    try:
        default_idx = wasapi.get("defaultOutputDevice")
        dev = pa.get_device_info_by_index(int(default_idx))
        return str(dev.get("name") or "")
    except Exception:
        return ""


def list_output_devices() -> list[str]:
    """列出 WASAPI 播放输出设备名称，供 GUI 选择系统内录来源。"""
    pyaudio = _import_pyaudiowpatch()
    pa = pyaudio.PyAudio()
    try:
        wasapi = _wasapi_info(pa)
        devices: list[str] = []
        if wasapi is None:
            return devices
        wasapi_index = wasapi.get("index")
        for index in range(pa.get_device_count()):
            dev = pa.get_device_info_by_index(index)
            if (
                dev.get("hostApi") == wasapi_index
                and int(dev.get("maxOutputChannels") or 0) > 0
                and not bool(dev.get("isLoopbackDevice", False))
            ):
                name = str(dev.get("name") or "").strip()
                if name and name not in devices:
                    devices.append(name)
        return devices
    finally:
        try:
            pa.terminate()
        except Exception:
            pass


def _find_loopback_device(
    pa,
    *,
    device_name: str | None = None,
    device_index: int | None = None,
):
    """根据设备名/索引或当前默认输出，找到对应的 WASAPI Loopback 设备。"""
    if device_index is not None:
        try:
            return pa.get_device_info_by_index(int(device_index))
        except Exception as exc:
            raise RuntimeError(f"找不到系统音频设备索引 {device_index}: {exc}") from exc

    wasapi = _wasapi_info(pa)
    loops = []
    if wasapi is not None:
        wasapi_index = wasapi.get("index")
        for index in range(pa.get_device_count()):
            dev = pa.get_device_info_by_index(index)
            if (
                dev.get("hostApi") == wasapi_index
                and bool(dev.get("isLoopbackDevice", False))
            ):
                loops.append(dev)

    target = str(device_name or "").strip()
    if target:
        for dev in loops:
            if target in str(dev.get("name") or "") or str(
                dev.get("name") or ""
            ) == target:
                return dev
        raise RuntimeError(f"未找到系统输出设备：{target}")

    default_name = _default_output_name(pa)
    if default_name:
        for dev in loops:
            if default_name in str(dev.get("name") or ""):
                return dev
    if loops:
        return loops[0]

    # 某些 PyAudioWPatch 版本可直接返回默认 loopback 设备
    getter = getattr(pa, "get_default_wasapi_loopback", None)
    if callable(getter):
        try:
            return getter()
        except Exception:
            pass
    raise RuntimeError("未找到可用的系统音频输出设备，请确认已连接耳机或扬声器")


def to_16k_mono_float32(
    raw_bytes: bytes,
    src_rate: int,
    channels: int,
    *,
    is_float32: bool = False,
) -> np.ndarray:
    """将多声道高采样率系统音频转换为 16kHz 单声道 float32 [-1.0, 1.0]。"""
    if not raw_bytes:
        return np.empty(0, dtype=np.float32)
    if is_float32:
        samples = np.frombuffer(raw_bytes, dtype="<f4").astype(np.float32)
    else:
        samples = (
            np.frombuffer(raw_bytes, dtype="<i2").astype(np.float32)
            / 32768.0
        )
    if samples.size == 0:
        return samples
    channels = max(1, int(channels))
    if channels > 1:
        usable = (samples.size // channels) * channels
        if usable == 0:
            return np.empty(0, dtype=np.float32)
        reshaped = samples[:usable].reshape(-1, channels)
        # 兼容 5.1 / 7.1 游戏耳机：浏览器与播放器立体声输出在前置左/右声道
        samples = reshaped[:, : min(2, channels)].mean(axis=1)
    src_rate = max(8000, int(src_rate))
    if src_rate == 16000:
        return np.clip(samples, -1.0, 1.0).astype(np.float32)
    ratio = src_rate / 16000.0
    if ratio > 1.05:
        k = max(2, int(round(ratio)))
        kernel = np.ones(k, dtype=np.float32) / float(k)
        samples = np.convolve(samples, kernel, mode="same")
    out_len = int(round(samples.size / ratio))
    if out_len <= 0:
        return np.empty(0, dtype=np.float32)
    x_old = np.linspace(0.0, 1.0, num=samples.size, endpoint=False)
    x_new = np.linspace(0.0, 1.0, num=out_len, endpoint=False)
    resampled = np.interp(x_new, x_old, samples)
    return np.clip(resampled, -1.0, 1.0).astype(np.float32)


class SystemAudioCapture:
    """WASAPI Loopback 捕获线程：输出 16kHz 单声道 float32 音频块。

    - 默认跟随系统默认播放设备；设备变化时重新打开 loopback。
    - 读取失败自动重启流。
    - 没有音频数据时由上层生成静音帧，保持超时与取消响应。
    """

    def __init__(
        self,
        *,
        device_name: str | None = None,
        device_index: int | None = None,
        sample_rate: int = 16000,
        chunk_ms: int = 100,
        follow_default: bool = True,
        device_check_interval: float = 2.0,
        queue_size: int = 64,
    ):
        self.sample_rate = max(8000, int(sample_rate or 16000))
        self.chunk_ms = max(20, int(chunk_ms or 100))
        self.device_name = (
            str(device_name).strip() or None if device_name is not None else None
        )
        self.device_index = device_index
        self.follow_default = bool(follow_default)
        self.device_check_interval = max(0.5, float(device_check_interval or 2.0))
        self.audio_queue: queue.Queue[np.ndarray] = queue.Queue(
            maxsize=max(4, int(queue_size or 64))
        )
        self._lock = threading.Lock()
        self._pyaudio = None
        self._pa = None
        self._stream = None
        self._running = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._native_rate = 48000
        self._native_channels = 2
        self._native_chunk = 4800
        self._use_float = False
        self._current_loopback_name = ""

    def start(self) -> None:
        with self._lock:
            if self._running:
                return
            pyaudio = _import_pyaudiowpatch()
            self._pyaudio = pyaudio
            self._pa = pyaudio.PyAudio()
            try:
                self._open_stream_locked()
            except Exception:
                self._close_stream_locked()
                try:
                    self._pa.terminate()
                except Exception:
                    pass
                self._pa = None
                raise
            self._stop_event.clear()
            self._running = True
            self._thread = threading.Thread(
                target=self._read_loop,
                name="autotl-system-audio",
                daemon=True,
            )
            self._thread.start()
        log.info(
            "系统音频采集已启动：%s（%sHz / %sch -> %sHz）",
            self._current_loopback_name,
            self._native_rate,
            self._native_channels,
            self.sample_rate,
        )

    def _open_stream_locked(self) -> None:
        pa = self._pa
        pyaudio = self._pyaudio
        loopback = _find_loopback_device(
            pa,
            device_name=self.device_name,
            device_index=self.device_index,
        )
        self._native_rate = int(loopback.get("defaultSampleRate") or 48000)
        self._native_channels = max(
            1, int(loopback.get("maxInputChannels") or 2)
        )
        self._native_chunk = max(
            256, int(self._native_rate * self.chunk_ms / 1000)
        )
        self._current_loopback_name = str(loopback.get("name") or "")
        index = int(loopback["index"])
        try:
            self._stream = pa.open(
                format=pyaudio.paInt16,
                channels=self._native_channels,
                rate=self._native_rate,
                frames_per_buffer=self._native_chunk,
                input=True,
                input_device_index=index,
            )
            self._use_float = False
        except Exception:
            self._stream = pa.open(
                format=pyaudio.paFloat32,
                channels=self._native_channels,
                rate=self._native_rate,
                frames_per_buffer=self._native_chunk,
                input=True,
                input_device_index=index,
            )
            self._use_float = True

    def _close_stream_locked(self) -> None:
        stream = self._stream
        self._stream = None
        if stream is None:
            return
        try:
            stream.stop_stream()
        except Exception:
            pass
        try:
            stream.close()
        except Exception:
            pass

    def _query_current_default(self) -> str:
        pyaudio = self._pyaudio
        if pyaudio is None:
            return ""
        pa = None
        try:
            pa = pyaudio.PyAudio()
            return _default_output_name(pa)
        except Exception:
            return ""
        finally:
            if pa is not None:
                try:
                    pa.terminate()
                except Exception:
                    pass

    def _follow_default_if_needed(self) -> None:
        if not self.follow_default:
            return
        if self.device_name is not None or self.device_index is not None:
            return
        current = self._query_current_default()
        if not current:
            return
        if (
            self._current_loopback_name
            and current not in self._current_loopback_name
        ):
            log.info(
                "系统默认输出设备变化：%s -> %s，正在重启系统音频采集",
                self._current_loopback_name,
                current,
            )
            with self._lock:
                self._close_stream_locked()
                try:
                    self._open_stream_locked()
                except Exception as exc:
                    log.warning("切换系统默认输出设备失败: %s", exc)
                else:
                    self._clear_queue()

    def _clear_queue(self) -> None:
        while True:
            try:
                self.audio_queue.get_nowait()
            except queue.Empty:
                break

    def _restart_stream(self) -> None:
        with self._lock:
            self._close_stream_locked()
            try:
                self._open_stream_locked()
            except Exception as exc:
                log.warning("系统音频流重启失败: %s", exc)
            else:
                self._clear_queue()

    def _read_loop(self) -> None:
        last_device_check = time.monotonic()
        while self._running and not self._stop_event.is_set():
            now = time.monotonic()
            if (
                self.follow_default
                and self.device_name is None
                and self.device_index is None
                and now - last_device_check >= self.device_check_interval
            ):
                last_device_check = now
                self._follow_default_if_needed()

            data = None
            read_error = None
            missing_stream = False
            with self._lock:
                stream = self._stream
                native_chunk = self._native_chunk
                if stream is None:
                    missing_stream = True
                else:
                    try:
                        if stream.get_read_available() >= native_chunk:
                            data = stream.read(
                                native_chunk, exception_on_overflow=False
                            )
                    except Exception as exc:
                        read_error = exc
            if missing_stream:
                time.sleep(0.5)
                self._restart_stream()
                continue
            if read_error is not None:
                log.warning(
                    "系统音频读取异常（设备可能已切换）：%s", read_error
                )
                time.sleep(0.2)
                self._restart_stream()
                continue
            if not data:
                time.sleep(0.005)
                continue
            audio = to_16k_mono_float32(
                data,
                self._native_rate,
                self._native_channels,
                is_float32=self._use_float,
            )
            if audio.size == 0:
                continue
            try:
                self.audio_queue.put_nowait(audio)
            except queue.Full:
                try:
                    self.audio_queue.get_nowait()
                except queue.Empty:
                    pass
                try:
                    self.audio_queue.put_nowait(audio)
                except queue.Full:
                    pass

    def get_audio(self, timeout: float = 0.2) -> np.ndarray | None:
        try:
            return self.audio_queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def stop(self) -> None:
        self._stop_event.set()
        self._running = False
        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=3)
        with self._lock:
            self._close_stream_locked()
            pa = self._pa
            self._pa = None
            if pa is not None:
                try:
                    pa.terminate()
                except Exception:
                    pass


def iter_system_audio_16k(
    stop_event: threading.Event,
    *,
    device_index: int | None = None,
    device_name: str | None = None,
    chunk_ms: int = 100,
    follow_default: bool = True,
    capture_factory: Callable[..., SystemAudioCapture] | None = None,
) -> Iterator[np.ndarray]:
    """实时内录系统扬声器/耳机输出，产出 16kHz 单声道 float32 音频块。"""
    chunk_ms = max(20, int(chunk_ms or 100))
    silent_chunk = np.zeros(
        int(16000 * chunk_ms / 1000), dtype=np.float32
    )
    if capture_factory is not None:
        capture = capture_factory(
            device_name=device_name,
            device_index=device_index,
            sample_rate=16000,
            chunk_ms=chunk_ms,
            follow_default=follow_default,
        )
    else:
        capture = SystemAudioCapture(
            device_name=device_name,
            device_index=device_index,
            sample_rate=16000,
            chunk_ms=chunk_ms,
            follow_default=follow_default,
        )
    capture.start()
    try:
        while not stop_event.is_set():
            try:
                audio = capture.get_audio(timeout=0.2)
            except Exception:
                audio = None
            if stop_event.is_set():
                break
            if audio is None or audio.size == 0:
                # 录播暂停无时钟推送时补静音帧，保证超时检测与取消按钮即时响应
                yield silent_chunk
                continue
            yield np.asarray(audio, dtype=np.float32)
    finally:
        try:
            capture.stop()
        except Exception:
            pass
