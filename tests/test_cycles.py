"""Unit tests for src/petro_decline/cycles.py."""

from __future__ import annotations

import pandas as pd

from petro_decline.cycles import DetectionSettings, detect_cycles, passes_volume_filter


def _series(values) -> pd.Series:
    return pd.Series(values, index=pd.date_range("2022-01-01", periods=len(values), freq="MS"), dtype=float)


# two re-steams: production drops to zero, then jumps back up
SAWTOOTH = [100, 80, 60, 45, 35, 25, 0, 120, 90, 65, 45, 30, 20, 0, 110, 80, 60, 40, 30, 20, 15, 10, 8, 6]


def test_detects_each_restart_peak():
    result = detect_cycles(_series(SAWTOOTH))

    starts = [d.strftime("%Y-%m") for d in result["cycle_starts"]]
    assert starts == ["2022-01", "2022-08", "2023-03"]


def test_first_cycle_is_startup_ramp_and_last_is_final():
    cycles = detect_cycles(_series(SAWTOOTH))["cycles"]

    assert [c["is_startup_ramp"] for c in cycles] == [True, False, False]
    assert [c["is_final_cycle"] for c in cycles] == [False, False, True]
    assert [c["duration_months"] for c in cycles] == [7, 7, 10]


def test_flat_zero_series_is_a_single_cycle():
    result = detect_cycles(_series([0.0] * 12))
    assert len(result["cycles"]) == 1


def test_peaks_closer_than_min_spacing_collapse_to_one():
    # 120 at month 7 and 118 at month 9, only 2 months apart; the taller one wins
    values = [100, 80, 60, 40, 30, 20, 0, 120, 60, 118, 70, 40, 30, 20, 10, 8]
    starts = detect_cycles(_series(values))["cycle_starts"]

    assert len(starts) == 2


def test_short_cycles_are_flagged():
    cycles = detect_cycles(_series(SAWTOOTH))["cycles"]
    assert not any(c["short_cycle"] for c in cycles)

    quick = [100, 60, 30, 0, 110, 60, 30, 0, 100, 60, 30, 20, 10, 8, 5, 3]
    flagged = detect_cycles(_series(quick))["cycles"]
    assert any(c["short_cycle"] for c in flagged)


def test_steam_gap_rule_rejects_a_hump_with_no_dip_before_it():
    # production sags to 20 and bumps to 45: prominent enough to count, but no near-zero month beforehand
    hump = [100, 80, 60, 40, 30, 20, 45, 40, 30, 25, 20, 15, 12, 10]

    assert len(detect_cycles(_series(hump))["cycle_starts"]) == 2
    strict = DetectionSettings(steam_gap_max_fraction=0.25)
    assert len(detect_cycles(_series(hump), strict)["cycle_starts"]) == 1


def test_steam_gap_rule_keeps_a_restart_after_a_zero_month():
    strict = DetectionSettings(steam_gap_max_fraction=0.25)
    starts = detect_cycles(_series(SAWTOOTH), strict)["cycle_starts"]

    assert len(starts) == 3


def test_volume_filter():
    assert passes_volume_filter(_series([10, 60, 20]))
    assert not passes_volume_filter(_series([10, 30, 20]))


def test_steam_cycles_start_at_the_peak_after_each_episode_and_carry_its_steam():
    from petro_decline.cycles import detect_steam_cycles

    index = pd.date_range("2022-01-01", "2023-12-01", freq="MS")
    oil = pd.Series(100.0, index=index)
    steam = pd.Series(0.0, index=index)
    # episode 1: Mar-Apr 2022 (oil off), peak Jun 2022
    steam["2022-03-01"], steam["2022-04-01"] = 20_000.0, 10_000.0
    oil["2022-03-01"] = oil["2022-04-01"] = 0.0
    oil["2022-05-01"], oil["2022-06-01"] = 500.0, 900.0
    # episode 2: Jan 2023, peak Feb 2023
    steam["2023-01-01"] = 15_000.0
    oil["2023-01-01"], oil["2023-02-01"] = 0.0, 800.0

    cycles = detect_steam_cycles(oil, steam)["cycles"]

    assert [c["is_startup_ramp"] for c in cycles] == [True, False, False]
    first, second = cycles[1], cycles[2]
    assert first["start"] == pd.Timestamp("2022-06-01")
    assert first["end"] == pd.Timestamp("2022-12-01")  # month before the next episode
    assert first["steam_m3"] == 30_000.0
    assert first["steam_lead_months"] == 3  # Mar steam start -> Jun peak
    assert second["start"] == pd.Timestamp("2023-02-01")
    assert second["end"] == pd.Timestamp("2023-12-01")
    assert second["is_final_cycle"]


def test_an_episode_with_no_oil_after_it_yet_gives_no_cycle():
    from petro_decline.cycles import detect_steam_cycles

    index = pd.date_range("2022-01-01", "2022-12-01", freq="MS")
    oil = pd.Series(100.0, index=index)
    steam = pd.Series(0.0, index=index)
    steam["2022-11-01"] = 20_000.0
    oil["2022-11-01"] = oil["2022-12-01"] = 0.0

    cycles = detect_steam_cycles(oil, steam)["cycles"]
    assert len(cycles) == 1 and cycles[0]["is_startup_ramp"]
