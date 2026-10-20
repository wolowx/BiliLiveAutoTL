# -*- coding: utf-8 -*-
"""Windows 单实例文件锁。"""

from __future__ import annotations

import msvcrt
from pathlib import Path


class SingleInstanceLock:
    """用 msvcrt 锁住 lock 文件的第一个字节；进程退出时系统自动释放。"""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._fh = None
        self._locked = False

    def acquire(self) -> bool:
        if self._locked:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+b")
        try:
            fh.seek(0, 2)
            if fh.tell() == 0:
                fh.write(b"\0")
                fh.flush()
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            fh.close()
            return False
        self._fh = fh
        self._locked = True
        return True

    def release(self) -> None:
        if not self._locked or self._fh is None:
            return
        try:
            self._fh.seek(0)
            msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        try:
            self._fh.close()
        except OSError:
            pass
        self._fh = None
        self._locked = False

    def __enter__(self) -> "SingleInstanceLock":
        if not self.acquire():
            raise RuntimeError("另一个实例已经在运行")
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.release()
        return False
