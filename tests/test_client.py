"""The portal client against the fake portal."""

from datetime import date, datetime
from itertools import pairwise

import aiohttp
import pytest

from custom_components.vesitili.client import (
    InvalidLogin,
    NoRemoteMeter,
    VesitiliClient,
    VesitiliError,
)

from .conftest import CUSTOMER, METER, PLACE


@pytest.fixture
async def session(socket_enabled):
    async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as session:
        yield session


@pytest.fixture
async def client(session, portal_url):
    return VesitiliClient(session, CUSTOMER, PLACE, base_url=portal_url)


async def test_login_and_meter(client, portal):
    await client.async_login()
    meter = await client.async_get_meter()
    assert portal.logins == 1
    assert meter.number == METER


async def test_wrong_number_is_invalid_login(session, portal_url):
    with pytest.raises(InvalidLogin):
        await VesitiliClient(session, CUSTOMER, "999", base_url=portal_url).async_login()


async def test_no_remote_meter(client, portal):
    portal.remote = False
    await client.async_login()
    with pytest.raises(NoRemoteMeter):
        await client.async_get_meter()


async def test_daily_readings_skip_placeholders(client, portal):
    portal.fill(date(2026, 12, 20), [10.0, 10.5])
    portal.fill(date(2026, 12, 23), [11.5], time="11:37:45")
    await client.async_login()
    meter = await client.async_get_meter()
    readings = await client.async_get_daily_readings(meter, date(2026, 12, 19), date(2026, 12, 24))
    assert [(r.time, r.value) for r in readings] == [
        (datetime(2026, 12, 20, 3, 37, 45), 10.0),
        (datetime(2026, 12, 21, 3, 37, 45), 10.5),
        (datetime(2026, 12, 23, 11, 37, 45), 11.5),
    ]
    assert readings[0].consumption == 0.5
    assert readings[1].consumption is None


async def test_long_ranges_are_split_without_overlap(client, portal):
    await client.async_login()
    meter = await client.async_get_meter()
    await client.async_get_daily_readings(meter, date(2020, 1, 1), date(2026, 12, 26))
    assert portal.ranges[0][0] == date(2020, 1, 1)
    assert portal.ranges[-1][1] == date(2026, 12, 26)
    for (_, end), (start, _) in pairwise(portal.ranges):
        assert (start - end).days == 1


async def test_latest_reading(client, portal):
    portal.fill(date(2026, 12, 26), [1143.085])
    portal.latest = (datetime(2026, 12, 26, 19, 37, 45), 1143.506)
    await client.async_login()
    meter = await client.async_get_meter()
    latest = await client.async_get_latest_reading(meter, date(2026, 12, 26), date(2026, 12, 26))
    assert latest.value == 1143.506
    assert latest.time == datetime(2026, 12, 26, 19, 37, 45)
    portal.latest = None
    assert await client.async_get_latest_reading(meter, date(2026, 12, 26), date(2026, 12, 26)) is None


@pytest.mark.parametrize(
    ("answer", "expected"),
    [("19.05.2014", date(2020, 1, 1)), ("01.02.2023", date(2023, 2, 1)), (None, date(2020, 1, 1))],
)
async def test_oldest_date(client, portal, answer, expected):
    portal.payer_start = answer
    await client.async_login()
    assert await client.async_get_oldest_date(await client.async_get_meter()) == expected


async def test_server_error(client, portal):
    await client.async_login()
    portal.fail_with = 503
    with pytest.raises(VesitiliError):
        await client.async_get_meter()


async def test_unreachable(session):
    with pytest.raises(VesitiliError):
        await VesitiliClient(session, CUSTOMER, PLACE, base_url="http://127.0.0.1:1").async_login()
