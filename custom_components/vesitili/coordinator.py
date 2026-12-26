"""Reads the portal and writes daily water statistics."""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from aiohttp import CookieJar
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import StatisticData, StatisticMeanType, StatisticMetaData
from homeassistant.components.recorder.statistics import async_add_external_statistics, get_last_statistics
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfVolume
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import VolumeConverter

from .client import InvalidLogin, Meter, VesitiliClient, VesitiliError
from .const import CONF_CUSTOMER_NUMBER, CONF_HISTORY_IMPORTED, CONF_IMPORT_HISTORY, CONF_PLACE_NUMBER, DOMAIN
from .totals import DayTotal, daily_totals

_LOGGER = logging.getLogger(__name__)

PORTAL_TIME_ZONE = "Europe/Helsinki"
UPDATE_INTERVAL = timedelta(hours=3)
FIRST_IMPORT = timedelta(days=7)
# Stored days that are read again on each update, in case the portal corrects them
REREAD_DAYS = 10

type VesitiliConfigEntry = ConfigEntry[VesitiliCoordinator]


@dataclass(frozen=True, slots=True)
class LatestReading:
    """The newest meter reading."""

    time: datetime
    value: float


def create_client(hass: HomeAssistant, numbers: Mapping[str, Any]) -> VesitiliClient:
    """Return a client with its own cookies."""
    session = async_create_clientsession(hass, cookie_jar=CookieJar())
    return VesitiliClient(session, numbers[CONF_CUSTOMER_NUMBER], numbers[CONF_PLACE_NUMBER])


class VesitiliCoordinator(DataUpdateCoordinator[LatestReading]):
    """Keeps the water statistic and the newest reading up to date."""

    config_entry: VesitiliConfigEntry

    def __init__(self, hass: HomeAssistant, entry: VesitiliConfigEntry) -> None:
        """Initialize."""
        super().__init__(hass, _LOGGER, config_entry=entry, name="Vesitili", update_interval=UPDATE_INTERVAL)
        self._client = create_client(hass, entry.data)
        self._statistic_id = f"{DOMAIN}:water_{entry.data[CONF_PLACE_NUMBER]}".lower()
        self._history_queued = False

    async def _async_update_data(self) -> LatestReading:
        time_zone = await dt_util.async_get_time_zone(PORTAL_TIME_ZONE)
        assert time_zone
        today = dt_util.now(time_zone).date()
        if self.hass.state is CoreState.running:
            # The recorder's queue stands still during startup, so only wait for it after that.
            await get_instance(self.hass).async_block_till_done()
        self._remember_history()

        try:
            await self._client.async_login()
            meter = await self._client.async_get_meter()
            start, base = await self._async_starting_point(meter, today)
            daily = await self._client.async_get_daily_readings(meter, start, today)
            if not daily:
                raise UpdateFailed("The portal has no recent meter readings")
            latest = await self._client.async_get_latest_reading(meter, daily[-1].time.date(), today)
        except InvalidLogin as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except VesitiliError as err:
            raise UpdateFailed(str(err)) from err

        self._store(daily_totals(daily, latest, base), time_zone)
        self._history_queued = self._needs_history

        newest = latest if latest and latest.time > daily[-1].time else daily[-1]
        return LatestReading(newest.time.replace(tzinfo=time_zone), newest.value)

    @property
    def _needs_history(self) -> bool:
        entry = self.config_entry
        return bool(entry.options.get(CONF_IMPORT_HISTORY) and not entry.data.get(CONF_HISTORY_IMPORTED))

    def _remember_history(self) -> None:
        """Note that the old history is stored.

        This happens one update later than the import. If Home Assistant stops before the recorder
        has saved the history, it is imported again.
        """
        if self._history_queued:
            self._history_queued = False
            entry = self.config_entry
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_HISTORY_IMPORTED: True}
            )

    async def _async_starting_point(self, meter: Meter, today: date) -> tuple[date, float]:
        """Return the first day to read and the running total before it."""
        if self._needs_history:
            return await self._client.async_get_oldest_date(meter), 0.0

        stored = await get_instance(self.hass).async_add_executor_job(
            get_last_statistics, self.hass, REREAD_DAYS, self._statistic_id, False, {"sum"}
        )
        rows = stored.get(self._statistic_id)
        if not rows:
            return today - FIRST_IMPORT, 0.0
        oldest = rows[-1]
        time_zone = await dt_util.async_get_time_zone(PORTAL_TIME_ZONE)
        day = dt_util.utc_from_timestamp(oldest["start"]).astimezone(time_zone).date()
        if len(rows) < REREAD_DAYS:
            # This is everything there is, so count it again from the beginning.
            return day, 0.0
        return day + timedelta(days=1), oldest["sum"] or 0.0

    def _store(self, totals: list[DayTotal], time_zone: Any) -> None:
        """Write one row per day. A row with the same start replaces the stored one."""
        metadata = StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name=f"Vaasan Vesi {self.config_entry.data[CONF_PLACE_NUMBER]}",
            source=DOMAIN,
            statistic_id=self._statistic_id,
            unit_class=VolumeConverter.UNIT_CLASS,
            unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        )
        statistics = [
            StatisticData(
                start=datetime.combine(item.day, time(), time_zone), state=item.reading, sum=item.total
            )
            for item in totals
        ]
        _LOGGER.debug("Storing %s days", len(statistics))
        async_add_external_statistics(self.hass, metadata, statistics)
