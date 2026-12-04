"""Well downtime from Petrinex Hours: low months that aren't decline.

A month's oil volume drops for two very different reasons: the reservoir is
giving less (decline), or the well simply wasn't running for part of the month
(a workover, a pump change, a facility trip). Petrinex reports the hours each
well was on production, so the second case can be told apart from the first.

A month counts as downtime when the well ran for less than `MIN_UPTIME` of the
calendar month *and* no steam went into it within `STEAM_BUFFER_MONTHS` either
side. The steam check matters: in CSS a well is meant to be off while it is
being steamed and soaking, and that gap is what separates one cycle from the
next, so stimulation shut-ins must not be smoothed over.

Downtime months are treated like plant outages: interpolated before peak
detection (so the recovery from a pump change isn't read as a re-steam) and
left out of the decline fits.
"""

from __future__ import annotations

import pandas as pd

MIN_UPTIME = 0.5  # fraction of calendar hours
STEAM_BUFFER_MONTHS = 2  # injection plus soak can run a month or two either side of the steam month


def uptime_fraction(hours: pd.Series) -> pd.Series:
    """Hours on production as a fraction of each month's calendar hours, 0 to 1."""
    calendar_hours = pd.Series(hours.index.days_in_month * 24, index=hours.index, dtype=float)
    return (hours / calendar_hours).clip(lower=0.0, upper=1.0)


def downtime_months(hours: pd.Series, steam: pd.Series, min_uptime: float = MIN_UPTIME) -> pd.DatetimeIndex:
    """Months of non-stimulation downtime for one well.

    Args:
        hours: hours on production per month (0 for months with no OIL row).
        steam: steam injected per month, same index. A well with no steam
            reported anywhere in the window gets no downtime months, since
            its stimulation shut-ins can't be told apart from other downtime.
        min_uptime: months running less than this fraction of the month are candidates.

    Returns:
        The months to mask.
    """
    if hours.isna().all() or steam.sum() <= 0:
        return pd.DatetimeIndex([])
    window = 2 * STEAM_BUFFER_MONTHS + 1
    near_steam = steam.rolling(window, center=True, min_periods=1).sum() > 0
    low = uptime_fraction(hours.fillna(0.0)) < min_uptime
    return hours.index[low & ~near_steam]
