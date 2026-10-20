# -*- coding: utf-8 -*-
import sys

import pytest

from src.lock import SingleInstanceLock


pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows-only lock")


def test_second_lock_fails_until_released(tmp_path):
    path = tmp_path / "bot.lock"
    first = SingleInstanceLock(path)
    second = SingleInstanceLock(path)

    assert first.acquire() is True
    assert second.acquire() is False

    first.release()
    assert second.acquire() is True
    second.release()
