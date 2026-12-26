"""Readings to daily running totals."""

from datetime import date, datetime

from custom_components.vesitili.client import Reading
from custom_components.vesitili.totals import DayTotal, daily_totals


def r(day, hour, value, consumption=None, meter="A"):
    return Reading(datetime(2026, 12, day, hour, 37), value, meter, consumption)


def test_real_week_with_today_running():
    readings = [
        r(24, 3, 1141.857, 0.537),
        r(25, 3, 1142.394, 0.691),
        r(26, 11, 1143.085),
    ]
    assert daily_totals(readings, r(26, 19, 1143.506), 5.0) == [
        DayTotal(date(2026, 12, 24), 1142.394, 5.537),
        DayTotal(date(2026, 12, 25), 1143.085, 6.228),
        DayTotal(date(2026, 12, 26), 1143.506, 6.649),
    ]


def test_missing_days_go_to_last_day_with_a_reading():
    totals = daily_totals([r(17, 4, 100.0), r(19, 4, 101.187, 0.5), r(20, 4, 101.687)], None, 0.0)
    assert [(t.day.day, t.total) for t in totals] == [(17, 1.187), (19, 1.687)]


def test_no_newer_reading_means_no_row_for_last_day():
    last = r(26, 3, 10.0)
    assert daily_totals([last], None, 0.0) == []
    assert daily_totals([last], last, 0.0) == []


def test_new_meter_does_not_jump():
    readings = [r(1, 3, 900.0, 0.4), r(2, 3, 0.2, 0.3, "B"), r(3, 3, 0.5, None, "B")]
    assert [t.total for t in daily_totals(readings, None, 0.0)] == [0.4, 0.7]


def test_new_meter_without_portal_figure_counts_zero():
    readings = [r(1, 3, 900.0), r(2, 3, 0.2, 0.3, "B"), r(3, 3, 0.5, None, "B")]
    assert [t.total for t in daily_totals(readings, None, 0.0)] == [0.0, 0.3]


def test_lower_reading_never_reduces_total():
    assert [t.total for t in daily_totals([r(1, 3, 10.0), r(2, 3, 9.0)], None, 2.0)] == [2.0]


def test_empty():
    assert daily_totals([], None, 0.0) == []
