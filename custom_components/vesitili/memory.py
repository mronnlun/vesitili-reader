"""Remembers readings that the portal stops showing."""

from collections.abc import Iterable
from datetime import date, datetime
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .client import Reading
from .const import DOMAIN


class ReadingMemory:
    """Readings after the first one of each day.

    The portal shows the first and the last reading of a day. One in between can only be seen while
    it is the newest, so it is kept here.
    """

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Initialize."""
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}", private=True)
        self._readings: dict[datetime, Reading] = {}
        self._complete: set[date] = set()

    @property
    def readings(self) -> Iterable[Reading]:
        """Return the remembered readings."""
        return self._readings.values()

    def add(self, reading: Reading) -> None:
        """Remember a reading."""
        self._readings[reading.time] = reading

    def is_complete(self, day: date) -> bool:
        """Return whether the last reading of a past day has been asked for."""
        return day in self._complete

    def set_complete(self, day: date) -> None:
        """Note that the last reading of a past day has been asked for."""
        self._complete.add(day)

    def forget_before(self, day: date) -> None:
        """Drop what is no longer needed."""
        self._readings = {time: r for time, r in self._readings.items() if time.date() >= day}
        self._complete = {d for d in self._complete if d >= day}

    async def async_load(self) -> None:
        """Read from disk."""
        if data := await self._store.async_load():
            for time, value, meter_number in data["readings"]:
                self.add(Reading(datetime.fromisoformat(time), value, meter_number))
            self._complete = {date.fromisoformat(day) for day in data["complete"]}

    async def async_save(self) -> None:
        """Write to disk."""
        await self._store.async_save(
            {
                "readings": [[r.time.isoformat(), r.value, r.meter_number] for r in self.readings],
                "complete": sorted(day.isoformat() for day in self._complete),
            }
        )

    async def async_remove(self) -> None:
        """Delete the file."""
        await self._store.async_remove()
