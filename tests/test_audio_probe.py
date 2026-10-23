# -*- coding: utf-8 -*-
import pytest

from tools.audio_probe import apply_overrides


def test_apply_overrides_uses_unsaved_room_and_gain():
    cfg = {"room_id": 1, "audio": {"gain_db": 0}}
    result = apply_overrides(cfg, room=24481463, gain_db=12)
    assert result["room_id"] == 24481463
    assert result["audio"]["gain_db"] == 12


def test_apply_overrides_keeps_saved_values_when_missing():
    cfg = {"room_id": 1, "audio": {"gain_db": 3}}
    result = apply_overrides(cfg)
    assert result["room_id"] == 1
    assert result["audio"]["gain_db"] == 3


@pytest.mark.parametrize(
    "room,gain,message",
    [
        (0, None, "直播间号"),
        (-1, None, "直播间号"),
        (None, 31, "音量增益"),
        (None, -31, "音量增益"),
    ],
)
def test_apply_overrides_rejects_invalid_values(room, gain, message):
    cfg = {"room_id": 1, "audio": {"gain_db": 0}}
    with pytest.raises(ValueError) as exc:
        apply_overrides(cfg, room=room, gain_db=gain)
    assert message in str(exc.value)
