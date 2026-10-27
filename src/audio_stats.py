# -*- coding: utf-8 -*-
"""音频电平统计与建议值，供测量工具和机器人运行时共用。"""

from __future__ import annotations


def recommend_from_levels(
    percentiles_dbfs: dict,
    peak_dbfs: float,
    current_gain_db: float,
) -> dict:
    """根据底噪/人声/峰值给出增益、灵敏度和门限建议。"""
    noise = float(percentiles_dbfs.get("20", -55.0))
    speech = float(percentiles_dbfs.get("90", noise))
    current_gain = float(current_gain_db)
    desired_delta = -18.0 - speech
    headroom_delta = -1.0 - float(peak_dbfs)
    delta = min(desired_delta, headroom_delta)
    gain = int(round(current_gain + delta))
    gain = max(-30, min(30, gain))
    margin = int(round((speech - noise) / 2.0))
    margin = max(4, min(10, margin))
    return {
        "recommended_gain_db": gain,
        "recommended_margin_db": margin,
        "recommended_floor_dbfs": -55,
        "gain_limited_by_peak": headroom_delta < desired_delta,
    }
