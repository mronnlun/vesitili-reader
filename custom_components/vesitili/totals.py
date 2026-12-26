"""Turn meter readings into one running total per day."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from itertools import pairwise

from .client import Reading


@dataclass(frozen=True, slots=True)
class DayTotal:
    """Usage up to the end of one day."""

    day: date
    reading: float
    total: float


def _usage(current: Reading, following: Reading) -> float:
    used = following.value - current.value
    if current.meter_number == following.meter_number and used >= 0:
        return used
    # The meter was replaced or corrected, so its readings can't be compared.
    return max(current.consumption or 0.0, 0.0)


def daily_totals(daily: Sequence[Reading], latest: Reading | None, base: float) -> list[DayTotal]:
    """Return a running total for each day, starting from base.

    daily holds the first reading of each day, oldest first. A day's usage runs until the next
    reading, so usage across days without readings goes to the last day that has one. latest is the
    newest reading of all and gives the last day its usage so far.
    """
    readings = list(daily)
    if readings and latest and latest.time > readings[-1].time:
        readings.append(latest)
    totals = []
    total = base
    for current, following in pairwise(readings):
        total = round(total + _usage(current, following), 3)
        totals.append(DayTotal(current.time.date(), following.value, total))
    return totals
