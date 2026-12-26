"""Readings to running totals."""

from datetime import datetime

from custom_components.vesitili.client import Reading
from custom_components.vesitili.totals import BlockTotal, block_totals


def r(day, hour, value, consumption=None, meter="A"):
    return Reading(datetime(2026, 12, day, hour, 37), value, meter, consumption)


def rows(*args):
    return [(b.start.day, b.start.hour, b.total) for b in block_totals(*args)]


def test_three_blocks_a_day():
    daily = [r(24, 3, 10.0, 1.0), r(25, 3, 11.0)]
    between = [r(24, 11, 10.2), r(24, 19, 10.9), r(25, 11, 11.3)]
    assert block_totals(daily, between, 5.0) == [
        BlockTotal(datetime(2026, 12, 24, 3), 10.2, 5.2),
        BlockTotal(datetime(2026, 12, 24, 11), 10.9, 5.9),
        BlockTotal(datetime(2026, 12, 24, 19), 11.0, 6.0),
        BlockTotal(datetime(2026, 12, 25, 3), 11.3, 6.3),
    ]


def test_real_days_with_first_and_last_reading():
    daily = [r(24, 3, 1141.857, 0.537), r(25, 3, 1142.394, 0.691), r(26, 11, 1143.085)]
    between = [r(24, 19, 1142.338), r(25, 19, 1143.013), r(26, 19, 1143.506)]
    assert rows(daily, between, 0.0) == [
        (24, 3, 0.481),
        (24, 19, 0.537),
        (25, 3, 1.156),
        (25, 19, 1.228),
        (26, 11, 1.649),
    ]


def test_day_without_readings_between_is_one_block():
    assert rows([r(1, 3, 1.0), r(2, 3, 1.5), r(3, 3, 2.5)], [], 0.0) == [(1, 3, 0.5), (2, 3, 1.5)]


def test_missing_days_go_to_last_day_with_a_reading():
    daily = [r(17, 4, 100.0), r(19, 4, 101.187, 0.5), r(20, 4, 101.687)]
    assert rows(daily, [r(17, 20, 100.4)], 0.0) == [(17, 4, 0.4), (17, 20, 1.187), (19, 4, 1.687)]


def test_no_newer_reading_means_no_block():
    last = r(26, 3, 10.0)
    assert block_totals([last], [], 0.0) == []
    assert block_totals([last], [last], 0.0) == []


def test_reading_given_twice_counts_once():
    daily = [r(1, 3, 1.0), r(2, 3, 2.0)]
    assert rows(daily, [r(1, 11, 1.4), r(1, 3, 1.0), r(1, 11, 1.4)], 0.0) == [(1, 3, 0.4), (1, 11, 1.0)]


def test_new_meter_does_not_jump():
    daily = [r(1, 3, 900.0, 0.4), r(2, 3, 0.2, 0.3, "B"), r(3, 3, 0.5, None, "B")]
    assert rows(daily, [], 0.0) == [(1, 3, 0.4), (2, 3, 0.7)]


def test_new_meter_day_is_not_split():
    daily = [r(1, 3, 900.0, 0.4), r(2, 3, 0.2, 0.3, "B"), r(3, 3, 0.5, None, "B")]
    between = [r(1, 11, 900.3), r(1, 19, 0.1, None, "B"), r(2, 19, 0.4, None, "B")]
    assert rows(daily, between, 0.0) == [(1, 3, 0.4), (2, 3, 0.6), (2, 19, 0.7)]


def test_new_meter_without_portal_figure_counts_zero():
    daily = [r(1, 3, 900.0), r(2, 3, 0.2, 0.3, "B"), r(3, 3, 0.5, None, "B")]
    assert rows(daily, [], 0.0) == [(1, 3, 0.0), (2, 3, 0.3)]


def test_reading_between_that_does_not_fit_is_ignored():
    daily = [r(1, 3, 10.0), r(2, 3, 11.0)]
    assert rows(daily, [r(1, 11, 9.0), r(1, 19, 12.0)], 0.0) == [(1, 3, 1.0)]
    assert rows(daily, [r(1, 11, 10.8), r(1, 19, 10.5)], 0.0) == [(1, 3, 0.8), (1, 11, 1.0)]


def test_lower_reading_never_reduces_total():
    assert rows([r(1, 3, 10.0), r(2, 3, 9.0)], [], 2.0) == [(1, 3, 2.0)]


def test_empty():
    assert block_totals([], [], 0.0) == []
