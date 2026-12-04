import pandas as pd
import pytest

from petro_decline.steam import format_schedule, parse_schedule, st53_sor_for_month, steam_episodes


def _series(values: dict[str, float], start="2022-01", end="2023-12") -> pd.Series:
    index = pd.date_range(f"{start}-01", f"{end}-01", freq="MS")
    s = pd.Series(0.0, index=index)
    for month, v in values.items():
        s[pd.Timestamp(f"{month}-01")] = v
    return s


def test_consecutive_steam_months_form_one_episode():
    steam = _series({"2022-03": 20_000, "2022-04": 30_000, "2022-06": 5_000, "2023-01": 40_000})
    episodes = steam_episodes(steam)

    assert len(episodes) == 2  # a one-month pause doesn't split an episode
    assert episodes[0].start == pd.Timestamp("2022-03-01")
    assert episodes[0].end == pd.Timestamp("2022-06-01")
    assert episodes[0].volume == 55_000
    assert episodes[0].schedule == [(0, 20_000.0), (1, 30_000.0), (3, 5_000.0)]


def test_schedule_round_trips_through_text():
    schedule = [(0, 1234.5), (2, 10.0)]
    assert parse_schedule(format_schedule(schedule)) == schedule
    assert parse_schedule(float("nan")) == []


def test_st53_sor_uses_trailing_twelve_months():
    months = pd.date_range("2024-01-01", "2025-12-01", freq="MS")
    st53 = pd.DataFrame({"Month": months, "bitumen_m3_per_day": 100.0, "steam_m3_per_day": [300.0] * 12 + [400.0] * 12})
    assert st53_sor_for_month(st53, pd.Timestamp("2024-12-01")) == pytest.approx(3.0)
    assert st53_sor_for_month(st53, pd.Timestamp("2025-12-01")) == pytest.approx(4.0)
