import pandas as pd

from petro_decline.downtime import downtime_months, uptime_fraction


def _index():
    return pd.date_range("2024-01-01", "2024-12-01", freq="MS")


def test_uptime_fraction_uses_calendar_hours():
    hours = pd.Series([744.0, 348.0], index=pd.DatetimeIndex(["2024-01-01", "2024-02-01"]))
    assert list(uptime_fraction(hours)) == [1.0, 0.5]


def test_low_hours_far_from_steam_is_downtime_but_a_steam_shut_in_is_not():
    index = _index()
    hours = pd.Series(700.0, index=index)
    hours["2024-03-01"] = 100.0  # pump change, no steam anywhere near
    hours["2024-08-01"] = 0.0  # being steamed
    hours["2024-09-01"] = 50.0  # soaking
    steam = pd.Series(0.0, index=index)
    steam["2024-08-01"] = 25_000.0

    assert list(downtime_months(hours, steam)) == [pd.Timestamp("2024-03-01")]


def test_wells_without_any_steam_reported_get_no_downtime_months():
    index = _index()
    hours = pd.Series(0.0, index=index)
    assert len(downtime_months(hours, pd.Series(0.0, index=index))) == 0
