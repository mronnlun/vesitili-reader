"""Reads the portal and writes water statistics."""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Any

from aiohttp import CookieJar
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import StatisticData, StatisticMeanType, StatisticMetaData
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    statistics_during_period,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfVolume
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import VolumeConverter

from .client import InvalidLogin, Meter, Reading, VesitiliClient, VesitiliError
from .const import CONF_CUSTOMER_NUMBER, CONF_HISTORY_IMPORTED, CONF_IMPORT_HISTORY, CONF_PLACE_NUMBER, DOMAIN
from .memory import ReadingMemory
from .totals import BlockTotal, block_totals

_LOGGER = logging.getLogger(__name__)

PORTAL_TIME_ZONE = "Europe/Helsinki"
UPDATE_INTERVAL = timedelta(hours=3)
FIRST_IMPORT = timedelta(days=7)
# Days that are read again on each update and split at the readings in between
SPLIT = timedelta(days=30)
# How far to go back from the last stored day after a long downtime
REREAD = timedelta(days=10)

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
        self._memory = ReadingMemory(hass, entry.entry_id)

    async def _async_setup(self) -> None:
        """Load the remembered readings."""
        await self._memory.async_load()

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
            stored = {
                start.astimezone(time_zone): total
                for start, total in (await self._async_stored_totals()).items()
            }
            start = await self._async_first_day(meter, list(stored), today)
            daily = await self._client.async_get_daily_readings(meter, start, today)
            if not daily:
                raise UpdateFailed("The portal has no recent meter readings")
            try:
                await self._async_past_evenings(meter, daily, today)
            finally:
                await self._memory.async_save()
            latest = await self._client.async_get_latest_reading(meter, daily[-1].time.date(), today)
        except InvalidLogin as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except VesitiliError as err:
            raise UpdateFailed(str(err)) from err

        if latest:
            self._memory.add(latest)
        self._memory.forget_before(start)
        await self._memory.async_save()

        midnight = datetime.combine(start, time(), time_zone)
        base = 0.0
        if not self._needs_history:
            base = next((total for at, total in reversed(stored.items()) if at < midnight), 0.0)
        self._store(
            block_totals(daily, list(self._memory.readings), base),
            base,
            [at for at in stored if at >= midnight],
            time_zone,
        )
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

    async def _async_past_evenings(self, meter: Meter, daily: list[Reading], today: date) -> None:
        """Get the last reading of recent days, once per day.

        Only for days that are followed by a newer first reading, so nothing more can arrive for them.
        """
        for first in daily[:-1]:
            day = first.time.date()
            if day < today - SPLIT or self._memory.is_complete(day):
                continue
            if last := await self._client.async_get_latest_reading(meter, day, day):
                self._memory.add(last)
            self._memory.set_complete(day)

    async def _async_stored_totals(self) -> dict[datetime, float]:
        """Return the stored running total at each start time, oldest first."""
        stored = await get_instance(self.hass).async_add_executor_job(
            statistics_during_period,
            self.hass,
            dt_util.utc_from_timestamp(0),
            None,
            {self._statistic_id},
            "hour",
            None,
            {"sum"},
        )
        return {
            dt_util.utc_from_timestamp(row["start"]): row["sum"] or 0.0
            for row in stored.get(self._statistic_id, [])
        }

    async def _async_first_day(self, meter: Meter, stored: list[datetime], today: date) -> date:
        """Return the first day to read."""
        if self._needs_history:
            return await self._client.async_get_oldest_date(meter)
        if not stored:
            return today - FIRST_IMPORT
        # Go further back after a long downtime, but never to before the first stored day.
        return max(stored[0].date(), min(today - SPLIT, stored[-1].date() - REREAD))

    def _store(
        self, blocks: list[BlockTotal], base: float, stored: list[datetime], time_zone: tzinfo
    ) -> None:
        """Write one row per block. A row with the same start replaces the stored one.

        Rows can't be deleted. A stored row that no longer starts a block, such as one for a whole day
        at midnight, gets the total of the block before it and so has no usage of its own.
        """
        new = {block.start.replace(tzinfo=time_zone): block for block in blocks}
        statistics = []
        total = base
        reading = None
        # Compared as UTC, because local times repeat when summer time ends
        for start in sorted({*new, *stored}, key=lambda start: start.timestamp()):
            if block := new.get(start):
                total, reading = block.total, block.reading
            statistics.append(StatisticData(start=start, state=reading, sum=total))
        metadata = StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name=f"Vaasan Vesi {self.config_entry.data[CONF_PLACE_NUMBER]}",
            source=DOMAIN,
            statistic_id=self._statistic_id,
            unit_class=VolumeConverter.UNIT_CLASS,
            unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        )
        _LOGGER.debug("Storing %s rows", len(statistics))
        async_add_external_statistics(self.hass, metadata, statistics)
