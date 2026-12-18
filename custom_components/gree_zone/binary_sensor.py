"""Functions of the wall panel that can be read but not set over WiFi.

A value written over WiFi is put back by the panel within a few seconds, so
these are only shown. Turn them on and off on the panel.
"""
from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import COL_HOLIDAY, COL_I_DEMAND, COL_LOW_TEMP_DRY, DOMAIN
from .coordinator import GreeZoneCoordinator
from .entity import GreeZoneEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: GreeZoneCoordinator = hass.data[DOMAIN][entry.entry_id]
    sensors = [
        # Cool only. The controller sets every zone to 27 °C while it is on.
        GreePanelFunction(coordinator, COL_I_DEMAND, "I-Demand", "mdi:flash-outline", "i_demand"),
        # Heat only: the unit heats to 8 °C, whatever the zone setpoints say.
        GreePanelFunction(coordinator, COL_HOLIDAY, "Holiday", "mdi:bag-suitcase", "holiday"),
        # Dry only
        GreePanelFunction(
            coordinator, COL_LOW_TEMP_DRY, "Low temperature dry", "mdi:water-percent", "low_temp_dry"
        ),
    ]
    # Only when the module reports the column (older firmware may not)
    async_add_entities(sensor for sensor in sensors if sensor.col in coordinator.ac_values)


class GreePanelFunction(GreeZoneEntity, BinarySensorEntity):
    """Whether a function of the wall panel is on."""

    def __init__(
        self, coordinator: GreeZoneCoordinator, col: str, name: str, icon: str, key: str
    ) -> None:
        super().__init__(coordinator, coordinator.ac_unit)
        self.col = col
        self._attr_name = name
        self._attr_icon = icon
        self._attr_unique_id = f"{coordinator.ac_unit}_{key}"

    @property
    def is_on(self) -> bool | None:
        value = self.values.get(self.col)
        return None if value is None else bool(value)
