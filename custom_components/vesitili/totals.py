"""Turn meter readings into running totals, one for each time between two readings."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise

from .client import Reading


@dataclass(frozen=True, slots=True)
class BlockTotal:
    """Usage up to the end of one block. The block starts in the hour of a reading."""

    start: datetime
    reading: float
    total: float


def _hour(reading: Reading) -> datetime:
    return reading.time.replace(minute=0, second=0, microsecond=0)


def _usage(current: Reading, following: Reading) -> float:
    used = following.value - current.value
    if current.meter_number == following.meter_number and used >= 0:
        return used
    # The meter was replaced or corrected, so its readings can't be compared.
    return max(current.consumption or 0.0, 0.0)


def _fitting(first: Reading, between: Sequence[Reading], following: Reading | None) -> list[Reading]:
    """Return the readings that split the time from first to following without changing its usage."""
    if following and (following.meter_number != first.meter_number or following.value < first.value):
        return []
    fitting: list[Reading] = []
    previous = first
    for reading in between:
        if (
            reading.meter_number == first.meter_number
            and _hour(reading) > _hour(previous)
            and reading.value >= previous.value
            and (following is None or (reading.time < following.time and reading.value <= following.value))
        ):
            fitting.append(reading)
            previous = reading
    return fitting


def block_totals(daily: Sequence[Reading], between: Sequence[Reading], base: float) -> list[BlockTotal]:
    """Return a running total for each block, starting from base.

    daily holds the first reading of each day, oldest first. between holds other known readings and
    only splits the days: a day's usage always runs from its first reading to the next day's first.
    Usage across days without readings goes to the last day that has one. The last day has its usage
    so far.
    """
    between = sorted(between, key=lambda reading: reading.time)
    readings: list[Reading] = []
    for first, following in zip(daily, [*daily[1:], None], strict=False):
        readings.append(first)
        readings += _fitting(first, [r for r in between if r.time > first.time], following)
    blocks = []
    total = base
    for current, following in pairwise(readings):
        total = round(total + _usage(current, following), 3)
        blocks.append(BlockTotal(_hour(current), following.value, total))
    return blocks
