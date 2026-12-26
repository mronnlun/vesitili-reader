"""The integration in Home Assistant with a real recorder."""

from datetime import date, datetime, timedelta

import pytest
from homeassistant.components.energy.data import async_get_manager
from homeassistant.components.energy.validate import async_validate
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import StatisticData, StatisticMeanType, StatisticMetaData
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    list_statistic_ids,
    statistics_during_period,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from .conftest import CUSTOMER, METER, PLACE

TODAY = date(2026, 12, 26)
STATISTIC = f"vesitili:water_{PLACE}"


@pytest.fixture(autouse=True)
async def clock(ha, freezer):
    await ha.config.async_set_time_zone("Europe/Helsinki")
    freezer.move_to("2026-12-26 19:47:00+00:00")


async def setup(hass, history=False):
    entry = MockConfigEntry(
        domain="vesitili",
        unique_id=PLACE,
        data={"customer_number": CUSTOMER, "place_number": PLACE},
        options={"import_history": history},
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await async_wait_recording_done(hass)
    return entry


async def refresh(hass, entry):
    await entry.runtime_data.async_refresh()
    await async_wait_recording_done(hass)


async def daily(hass):
    """Return {day: usage} the way the Energy dashboard asks for it."""
    result = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        datetime(2019, 1, 1, tzinfo=dt_util.UTC),
        None,
        {STATISTIC},
        "day",
        None,
        {"change"},
    )
    return {
        dt_util.as_local(dt_util.utc_from_timestamp(row["start"])).date(): round(row["change"], 3)
        for row in result.get(STATISTIC, [])
    }


def last_days(portal, count, end=TODAY, first=100.0, step=0.5):
    portal.fill(end - timedelta(days=count - 1), [round(first + i * step, 3) for i in range(count)])


async def test_first_import_is_last_week_with_today_running(ha, portal):
    last_days(portal, 30)
    portal.latest = (datetime(2026, 12, 26, 19, 37, 45), 114.7)
    entry = await setup(ha)
    assert entry.state is ConfigEntryState.LOADED
    days = await daily(ha)
    assert list(days) == [TODAY - timedelta(days=i) for i in range(7, -1, -1)]
    assert days[TODAY] == 0.2
    assert set(list(days.values())[:-1]) == {0.5}


async def test_metadata_fits_energy_dashboard(ha, portal):
    last_days(portal, 10)
    await setup(ha)
    [meta] = await get_instance(ha).async_add_executor_job(list_statistic_ids, ha, {STATISTIC})
    assert meta["has_sum"] is True
    assert meta["unit_class"] == "volume"
    assert meta["statistics_unit_of_measurement"] == "m³"


async def test_repeated_refresh_changes_nothing(ha, portal):
    last_days(portal, 30)
    entry = await setup(ha)
    before = await daily(ha)
    for _ in range(3):
        await refresh(ha, entry)
    assert await daily(ha) == before


async def test_today_is_corrected_tomorrow(ha, portal, freezer):
    last_days(portal, 30)
    portal.latest = (datetime(2026, 12, 26, 11, 37, 45), 114.6)
    entry = await setup(ha)
    assert (await daily(ha))[TODAY] == 0.1

    freezer.move_to("2026-12-27 04:00:00+00:00")
    portal.fill(date(2026, 12, 27), [115.25])
    portal.latest = (datetime(2026, 12, 27, 3, 37, 45), 115.25)
    await refresh(ha, entry)
    days = await daily(ha)
    assert days[TODAY] == 0.75
    assert date(2026, 12, 27) not in days


async def test_catches_up_after_long_downtime(ha, portal, freezer):
    last_days(portal, 30)
    entry = await setup(ha)
    for _ in range(4):  # Enough stored days that the oldest ones are left alone
        freezer.tick(timedelta(days=1))
        day = dt_util.now().date()
        portal.fill(day, [100.0 + (day - date(2026, 11, 27)).days * 0.5])
        await refresh(ha, entry)
    freezer.tick(timedelta(days=60))
    portal.fill(date(2026, 12, 31), [round(117.0 + i, 3) for i in range(56)])
    await refresh(ha, entry)
    days = await daily(ha)
    expected = [date(2026, 12, 19) + timedelta(days=i) for i in range(len(days))]
    assert list(days) == expected
    assert days[date(2027, 2, 20)] == 1.0
    assert round(sum(days.values()), 3) == round(172.0 - portal.readings[date(2026, 12, 19)][1], 3)


async def test_missing_day_keeps_all_water(ha, portal):
    last_days(portal, 30)
    del portal.readings[date(2026, 12, 23)]
    await setup(ha)
    days = await daily(ha)
    assert days[date(2026, 12, 22)] == 1.0
    assert date(2026, 12, 23) not in days
    assert round(sum(days.values()), 3) == 3.5


async def test_old_history(ha, portal):
    last_days(portal, 1500, first=100.0)
    entry = await setup(ha, history=True)
    days = await daily(ha)
    assert len(days) == 1499
    assert set(days.values()) == {0.5}
    assert portal.ranges[0][0] == date(2020, 1, 1)
    # The old history is read once only
    portal.ranges.clear()
    await refresh(ha, entry)
    assert portal.ranges[0][0] == TODAY - timedelta(days=30)
    assert await daily(ha) == days


async def test_old_history_turned_on_later(ha, portal):
    last_days(portal, 400)
    entry = await setup(ha)
    assert len(await daily(ha)) == 7
    result = await ha.config_entries.options.async_init(entry.entry_id)
    await ha.config_entries.options.async_configure(result["flow_id"], {"import_history": True})
    await ha.async_block_till_done()
    await async_wait_recording_done(ha)
    days = await daily(ha)
    assert len(days) == 399
    assert set(days.values()) == {0.5}


async def test_removed_and_added_again(ha, portal):
    last_days(portal, 30)
    entry = await setup(ha)
    before = await daily(ha)
    await ha.config_entries.async_remove(entry.entry_id)
    await setup(ha)
    assert await daily(ha) == before


async def test_sensors(ha, portal):
    last_days(portal, 10)
    portal.latest = (datetime(2026, 12, 26, 19, 37, 45), 104.7)
    await setup(ha)
    states = {s.entity_id: s for s in ha.states.async_all("sensor")}
    reading = states["sensor.water_meter_meter_reading"]
    assert reading.state == "104.7"
    assert reading.attributes["unit_of_measurement"] == "m³"
    assert "state_class" not in reading.attributes
    assert states["sensor.water_meter_last_reading"].state == "2026-12-26T17:37:45+00:00"


async def test_portal_down_then_back(ha, portal):
    last_days(portal, 10)
    entry = await setup(ha)
    portal.fail_with = 503
    await refresh(ha, entry)
    assert ha.states.get("sensor.water_meter_meter_reading").state == "unavailable"
    portal.fail_with = None
    await refresh(ha, entry)
    assert ha.states.get("sensor.water_meter_meter_reading").state != "unavailable"


async def test_rejected_numbers_ask_to_sign_in_again(ha, portal):
    entry = MockConfigEntry(
        domain="vesitili", unique_id=PLACE, data={"customer_number": "1", "place_number": PLACE}
    )
    entry.add_to_hass(ha)
    await ha.config_entries.async_setup(entry.entry_id)
    await ha.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert [f["context"]["source"] for f in ha.config_entries.flow.async_progress()] == ["reauth"]


async def test_numbers_are_not_logged(ha, portal, caplog):
    caplog.set_level("DEBUG", logger="custom_components.vesitili")
    last_days(portal, 10)
    entry = await setup(ha)
    portal.fail_with = 503
    await refresh(ha, entry)
    text = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("custom_components"))
    assert CUSTOMER not in text and PLACE not in text and METER not in text


async def test_energy_dashboard_accepts_the_water_statistic(ha, portal):
    last_days(portal, 10)
    await setup(ha)
    assert await async_setup_component(ha, "energy", {})
    manager = await async_get_manager(ha)
    source = {
        "type": "water",
        "stat_energy_from": STATISTIC,
        "stat_cost": None,
        "entity_energy_price": None,
        "number_energy_price": None,
    }
    await manager.async_update({"energy_sources": [source]})
    result = (await async_validate(ha)).as_dict()
    assert result["energy_sources"] == [[]]


async def hourly(hass):
    """Return {(day of month, hour): (usage, total)} for every stored row."""
    result = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        datetime(2019, 1, 1, tzinfo=dt_util.UTC),
        None,
        {STATISTIC},
        "hour",
        None,
        {"change", "sum"},
    )
    rows = {}
    for row in result.get(STATISTIC, []):
        start = dt_util.as_local(dt_util.utc_from_timestamp(row["start"]))
        rows[start.replace(tzinfo=None)] = (round(row["change"], 3), round(row["sum"], 3))
    return rows


def used(rows, day):
    """Return {hour: usage} of one day, without empty rows."""
    return {start.hour: change for start, (change, _) in rows.items() if start.date() == day and change}


def evenings(portal, value=0.4):
    """Give every day but today a last reading at 19:37."""
    for day, (_, first) in portal.readings.items():
        if day < TODAY:
            portal.last[day] = ("19:37:45", round(first + value, 3))


async def store_old_layout(hass, portal, days):
    """Store the rows version 0.1.0 wrote: one per day at midnight."""
    zone = await dt_util.async_get_time_zone("Europe/Helsinki")
    metadata = StatisticMetaData(
        mean_type=StatisticMeanType.NONE,
        has_sum=True,
        name="Vaasan Vesi",
        source="vesitili",
        statistic_id=STATISTIC,
        unit_class="volume",
        unit_of_measurement="m³",
    )
    first = TODAY - timedelta(days=days)
    base = portal.readings[first][1]
    rows = []
    for i in range(days):
        day = first + timedelta(days=i)
        reading = portal.readings[day + timedelta(days=1)][1]
        rows.append(
            StatisticData(
                start=datetime(day.year, day.month, day.day, tzinfo=zone),
                state=reading,
                sum=round(reading - base, 3),
            )
        )
    async_add_external_statistics(hass, metadata, rows)
    await async_wait_recording_done(hass)


async def test_past_days_have_two_blocks(ha, portal):
    last_days(portal, 30)
    evenings(portal)
    await setup(ha)
    rows = await hourly(ha)
    assert used(rows, date(2026, 12, 24)) == {3: 0.4, 19: 0.1}
    assert set((await daily(ha)).values()) == {0.5}


async def test_today_gets_three_blocks_and_keeps_them(ha, portal, freezer):
    last_days(portal, 30)
    freezer.move_to("2026-12-26 10:00:00+00:00")
    portal.latest = (datetime(2026, 12, 26, 11, 37, 45), 114.7)
    entry = await setup(ha)
    assert used(await hourly(ha), TODAY) == {3: 0.2}

    freezer.move_to("2026-12-26 18:00:00+00:00")
    portal.latest = (datetime(2026, 12, 26, 19, 37, 45), 115.0)
    await refresh(ha, entry)
    assert used(await hourly(ha), TODAY) == {3: 0.2, 11: 0.3}

    # The portal no longer shows 11:37, also after Home Assistant has restarted
    freezer.move_to("2026-12-27 04:00:00+00:00")
    portal.last[TODAY] = ("19:37:45", 115.0)
    portal.fill(date(2026, 12, 27), [115.1])
    portal.latest = None
    await ha.config_entries.async_reload(entry.entry_id)
    await async_wait_recording_done(ha)
    assert used(await hourly(ha), TODAY) == {3: 0.2, 11: 0.3, 19: 0.1}
    assert (await daily(ha))[TODAY] == 0.6


async def test_each_past_day_is_asked_for_once(ha, portal, freezer):
    last_days(portal, 40)
    evenings(portal)
    entry = await setup(ha, history=True)
    single = [start for start, end in portal.period_requests if start < TODAY]
    assert single == [TODAY - timedelta(days=i) for i in range(30, 0, -1)]

    portal.period_requests.clear()
    await refresh(ha, entry)
    await ha.config_entries.async_reload(entry.entry_id)
    await async_wait_recording_done(ha)
    assert {start for start, _ in portal.period_requests} == {TODAY}


async def test_upgrade_splits_30_days_and_leaves_the_rest(ha, portal):
    last_days(portal, 400)
    evenings(portal)
    portal.latest = (datetime(2026, 12, 26, 19, 37, 45), round(portal.readings[TODAY][1] + 0.2, 3))
    await store_old_layout(ha, portal, 399)
    days_before, rows_before = await daily(ha), await hourly(ha)
    entry = await setup(ha)
    days, rows = await daily(ha), await hourly(ha)

    assert days == {**days_before, TODAY: 0.2}
    split = datetime(2026, 11, 26)
    assert {k: v for k, v in rows.items() if k < split} == {k: v for k, v in rows_before.items() if k < split}
    for i in range(1, 31):
        assert used(rows, TODAY - timedelta(days=i)) == {3: 0.4, 19: 0.1}
    totals = [total for _, total in rows.values()]
    assert totals == sorted(totals)

    await refresh(ha, entry)
    assert await hourly(ha) == rows


async def test_removed_and_added_again_keeps_totals_of_split_days(ha, portal, freezer):
    last_days(portal, 30)
    freezer.move_to("2026-12-26 10:00:00+00:00")
    portal.latest = (datetime(2026, 12, 26, 11, 37, 45), 114.7)
    entry = await setup(ha)
    freezer.move_to("2026-12-26 18:00:00+00:00")
    portal.latest = (datetime(2026, 12, 26, 19, 37, 45), 115.0)
    await refresh(ha, entry)
    before = await daily(ha)
    await ha.config_entries.async_remove(entry.entry_id)
    await setup(ha)
    # The 11:37 reading is gone, so its row must not keep any water of its own
    assert used(await hourly(ha), TODAY) == {3: 0.5}
    assert await daily(ha) == before


async def test_interrupted_split_continues(ha, portal, freezer):
    last_days(portal, 30)
    evenings(portal)
    portal.fail_period_after = 3
    entry = await setup(ha)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    portal.fail_period_after = None
    done = len(portal.period_requests)
    await ha.config_entries.async_reload(entry.entry_id)
    await async_wait_recording_done(ha)
    assert entry.state is ConfigEntryState.LOADED
    assert not set(portal.period_requests[:3]) & set(portal.period_requests[done:-1])
    assert set((await daily(ha)).values()) == {0.5}
