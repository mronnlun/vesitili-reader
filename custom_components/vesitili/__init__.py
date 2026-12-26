"""Water consumption from Vaasan Vesi's Vesitili portal."""

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import VesitiliConfigEntry, VesitiliCoordinator
from .memory import ReadingMemory

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: VesitiliConfigEntry) -> bool:
    """Set up one consumption place."""
    coordinator = VesitiliCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: VesitiliConfigEntry) -> bool:
    """Unload one consumption place. Its statistics are kept."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: VesitiliConfigEntry) -> None:
    """Delete the remembered readings."""
    await ReadingMemory(hass, entry.entry_id).async_remove()
