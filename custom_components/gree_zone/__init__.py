"""The Gree Zone Controller integration."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .api import GreeZoneClient
from .const import CONF_KEY, CONF_MAC, DOMAIN, PLATFORMS
from .coordinator import GreeZoneCoordinator, calibration_store


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    client = GreeZoneClient(entry.data[CONF_HOST], entry.data[CONF_MAC], entry.data[CONF_KEY])
    coordinator = GreeZoneCoordinator(hass, entry, client)
    await coordinator.async_load_memory()
    await coordinator.async_load_calibration()
    await coordinator.async_config_entry_first_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The coordinator reads the options when it needs them; refresh the entities.

    A sensor that is linked to a zone, or unlinked from it, adds or removes
    that zone's climate entity, so that needs a reload.
    """
    coordinator: GreeZoneCoordinator = hass.data[DOMAIN][entry.entry_id]
    if coordinator.linked_sensors() != coordinator.sensor_links:
        await hass.config_entries.async_reload(entry.entry_id)
    else:
        coordinator.async_update_listeners()


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        coordinator: GreeZoneCoordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.async_save_calibration()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """The controller is removed: what was learned about its sensors goes too."""
    await calibration_store(hass, entry.entry_id).async_remove()
