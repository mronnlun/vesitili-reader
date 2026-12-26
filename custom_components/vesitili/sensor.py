"""Sensors for the newest meter reading."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription
from homeassistant.const import EntityCategory, UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_PLACE_NUMBER, DOMAIN
from .coordinator import LatestReading, VesitiliConfigEntry, VesitiliCoordinator

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class VesitiliSensorDescription(SensorEntityDescription):
    """Describes a sensor."""

    value_fn: Callable[[LatestReading], float | datetime]


SENSORS = (
    # No state class: water usage comes from the statistic, and a second source would count it twice.
    VesitiliSensorDescription(
        key="meter_reading",
        translation_key="meter_reading",
        device_class=SensorDeviceClass.WATER,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        suggested_display_precision=3,
        value_fn=lambda latest: latest.value,
    ),
    VesitiliSensorDescription(
        key="last_reading",
        translation_key="last_reading",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda latest: latest.time,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: VesitiliConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the sensors."""
    async_add_entities(VesitiliSensor(entry.runtime_data, description) for description in SENSORS)


class VesitiliSensor(CoordinatorEntity[VesitiliCoordinator], SensorEntity):
    """A value from the newest meter reading."""

    _attr_has_entity_name = True
    entity_description: VesitiliSensorDescription

    def __init__(self, coordinator: VesitiliCoordinator, description: VesitiliSensorDescription) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self.entity_description = description
        place = coordinator.config_entry.data[CONF_PLACE_NUMBER]
        self._attr_unique_id = f"{place}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, place)}, translation_key="water_meter", manufacturer="Vaasan Vesi"
        )

    @property
    def native_value(self) -> float | datetime:
        """Return the value."""
        return self.entity_description.value_fn(self.coordinator.data)
