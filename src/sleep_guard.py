# -*- coding: utf-8 -*-
"""运行期间阻止 Windows 自动睡眠。"""

from __future__ import annotations

import ctypes
import logging
import sys

log = logging.getLogger(__name__)

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def _set_execution_state(flags: int) -> int:
    if sys.platform != "win32":
        return 0
    return ctypes.windll.kernel32.SetThreadExecutionState(flags)


class SleepGuard:
    def __init__(self):
        self._active = False

    def start(self) -> None:
        if self._active:
            return
        _set_execution_state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        self._active = True

    def stop(self) -> None:
        if not self._active:
            return
        _set_execution_state(ES_CONTINUOUS)
        self._active = False
