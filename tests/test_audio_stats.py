# -*- coding: utf-8 -*-
from src.audio_stats import recommend_from_levels


def test_recommend_from_levels_typical():
    result = recommend_from_levels({"20": -30, "90": -12}, -1, 10)
    assert result["recommended_gain_db"] == 4
    assert result["recommended_margin_db"] == 9
    assert result["recommended_floor_dbfs"] == -55
    assert result["gain_limited_by_peak"] is False


def test_recommend_from_levels_limits_gain_by_peak():
    result = recommend_from_levels({"20": -40, "90": -30}, -3, 10)
    assert result["recommended_gain_db"] == 12
    assert result["gain_limited_by_peak"] is True


def test_recommend_from_levels_handles_quiet_input():
    result = recommend_from_levels({"20": -60, "90": -50}, -20, 0)
    assert result["recommended_gain_db"] == 19
    assert result["recommended_margin_db"] == 5
