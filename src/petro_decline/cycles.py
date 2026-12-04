"""Cycle detection: find each steam re-stimulation in a well's monthly oil series.

A re-steam shows up as a local peak in the series (rate jumps, then declines
until the next stimulation). Prominence is judged relative to each candidate
peak's own height rather than the well's all-time max: cycle size commonly
fades over a well's life, so a global yardstick silently merges the later,
smaller cycles into the one before them.

Detection only draws boundaries. Fitting lives in decline.py.

Two ways of drawing them:

* `detect_steam_cycles` (preferred): for a well whose own steam injection is
  in Petrinex, each steam episode *is* a cycle. The cycle starts at the oil
  peak just after the episode and runs to the month before the next episode
  starts, and it carries that episode's steam volume. Nothing is inferred.
* `detect_cycles`: for wells with no steam reported through their own
  wellbore (common at Mahihkan, where much of the steam now goes in through
  dedicated injectors), cycles are inferred from peaks in the oil series alone.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from scipy.signal import find_peaks

from petro_decline.steam import SteamEpisode, steam_episodes

SHORT_CYCLE_MONTHS = 6  # cycles shorter than this are flagged for review
MIN_WELL_VOLUME_M3 = 50  # wells whose OIL never exceeds this are skipped, detection would just be fitting noise


@dataclass(frozen=True)
class DetectionSettings:
    """Peak-detection knobs. The defaults are the original starting guesses."""

    min_spacing_months: int = 4
    min_relative_prominence: float = 0.4
    near_miss_lower: float = 0.3  # peaks between this and min_relative_prominence are logged as near misses

    # A real re-steam takes the well offline for the injection and soak
    # (4-6 weeks plus soak), so the months just before the new peak should be
    # at or near zero. If set, a peak only counts when the lowest of the
    # previous `steam_gap_lookback_months` months is at most this fraction of
    # the peak. None means no gap is required.
    steam_gap_max_fraction: float | None = None
    steam_gap_lookback_months: int = 3


DEFAULT_SETTINGS = DetectionSettings()


def passes_volume_filter(series: pd.Series) -> bool:
    """True if a well's OIL exceeds MIN_WELL_VOLUME_M3 in at least one month."""
    return series.max() > MIN_WELL_VOLUME_M3


def _month_span(start: pd.Timestamp, end: pd.Timestamp) -> int:
    """Inclusive number of months from start to end."""
    return (end.year - start.year) * 12 + (end.month - start.month) + 1


def _has_steam_gap(values, peak: int, settings: DetectionSettings) -> bool:
    before = values[max(0, peak - settings.steam_gap_lookback_months) : peak]
    return before.size > 0 and before.min() <= settings.steam_gap_max_fraction * values[peak]


def detect_cycles(series: pd.Series, settings: DetectionSettings = DEFAULT_SETTINGS) -> dict:
    """Detect cycle starts in an OIL series.

    The series' first month is always the start of the first observed cycle
    (scipy can't call it a peak with no earlier neighbour). That first
    segment is left-censored for any well already producing when the data
    begins, and it runs from the well's first reported month, often a rising
    value, to the first detected re-stimulation, so it is flagged as a
    startup ramp rather than a decline cycle.

    Returns a dict:
      cycle_starts: accepted cycle start months
      near_misses: rejected peaks with relative prominence in
          [near_miss_lower, min_relative_prominence)
      cycles: one row per cycle with start, end, duration_months,
          short_cycle, is_final_cycle (right-censored, the well may still be
          mid-cycle) and is_startup_ramp
    """
    values = series.to_numpy()
    index = series.index

    if values.max() == 0:
        cycle_starts = [index[0]]
        near_misses = []
    else:
        # tiny prominence floor just so scipy computes prominences; filtering is relative, below
        peak_indices, properties = find_peaks(values, distance=settings.min_spacing_months, prominence=1e-6)
        relative_prominence = properties["prominences"] / values[peak_indices]

        accepted = peak_indices[relative_prominence >= settings.min_relative_prominence]
        near_miss = peak_indices[
            (relative_prominence >= settings.near_miss_lower) & (relative_prominence < settings.min_relative_prominence)
        ]

        if settings.steam_gap_max_fraction is not None:
            accepted = accepted[[_has_steam_gap(values, int(i), settings) for i in accepted]]

        # index[0] is a forced start, so find_peaks' spacing never applied to it;
        # merge a first peak that lands too close into the forced first cycle
        if len(accepted) > 0 and accepted[0] < settings.min_spacing_months:
            accepted = accepted[1:]

        cycle_starts = sorted({index[0]} | {index[i] for i in accepted})
        near_misses = sorted(index[i] for i in near_miss)

    cycles = []
    for i, start in enumerate(cycle_starts):
        is_final_cycle = i == len(cycle_starts) - 1
        end = index[-1] if is_final_cycle else cycle_starts[i + 1] - pd.DateOffset(months=1)
        duration_months = _month_span(start, end)
        cycles.append(
            {
                "start": start,
                "end": end,
                "duration_months": duration_months,
                "short_cycle": duration_months < SHORT_CYCLE_MONTHS,
                "is_final_cycle": is_final_cycle,
                "is_startup_ramp": i == 0,
            }
        )

    return {"cycle_starts": cycle_starts, "near_misses": near_misses, "cycles": cycles}


PEAK_SEARCH_MONTHS = 6  # the oil peak after a steam episode lands within this many months of its end


def detect_steam_cycles(oil: pd.Series, steam: pd.Series) -> dict:
    """Cycles anchored on the well's own steam episodes.

    Args:
        oil: monthly oil (m3), complete monthly index.
        steam: monthly steam injected (CWE m3) on the same index.

    Returns:
        The same shape as `detect_cycles` (cycle_starts, near_misses = [],
        cycles), where every cycle row also has steam_m3, steam_start,
        steam_end, steam_lead_months (steam start to peak) and steam_schedule
        ((months after steam start, m3) pairs). Production before the first
        episode is the left-censored startup segment, flagged is_startup_ramp
        like `detect_cycles`' first segment. An episode with no oil after it
        yet (still soaking at the end of the data) gives no cycle.
    """
    index = oil.index
    episodes = steam_episodes(steam)
    raw = []
    for i, episode in enumerate(episodes):
        next_start = episodes[i + 1].start if i + 1 < len(episodes) else None
        window = oil[(oil.index > episode.end) & (oil.index <= episode.end + pd.DateOffset(months=PEAK_SEARCH_MONTHS))]
        if next_start is not None:
            window = window[window.index < next_start]
        if window.empty or window.max() <= 0:
            continue
        raw.append((window.idxmax(), episode, next_start))

    cycles = []
    first_start = raw[0][0] if raw else None
    if first_start is None or first_start > index[0]:
        end = index[-1] if first_start is None else first_start - pd.DateOffset(months=1)
        cycles.append(_cycle_row(index[0], end, is_startup_ramp=True, is_final=first_start is None))

    for j, (peak, episode, next_start) in enumerate(raw):
        is_final = j == len(raw) - 1
        if is_final:
            end = index[-1] if next_start is None else next_start - pd.DateOffset(months=1)
        else:
            end = raw[j + 1][1].start - pd.DateOffset(months=1)
        end = min(end, index[-1])
        row = _cycle_row(peak, end, is_startup_ramp=False, is_final=is_final and next_start is None)
        row.update(_steam_fields(episode, peak))
        cycles.append(row)

    return {"cycle_starts": [c["start"] for c in cycles], "near_misses": [], "cycles": cycles}


def _cycle_row(start: pd.Timestamp, end: pd.Timestamp, is_startup_ramp: bool, is_final: bool) -> dict:
    duration = _month_span(start, end)
    return {
        "start": start,
        "end": end,
        "duration_months": duration,
        "short_cycle": duration < SHORT_CYCLE_MONTHS,
        "is_final_cycle": is_final,
        "is_startup_ramp": is_startup_ramp,
    }


def _steam_fields(episode: SteamEpisode, peak: pd.Timestamp) -> dict:
    return {
        "steam_m3": episode.volume,
        "steam_start": episode.start,
        "steam_end": episode.end,
        "steam_lead_months": _month_span(episode.start, peak) - 1,
        "steam_schedule": episode.schedule,
    }
