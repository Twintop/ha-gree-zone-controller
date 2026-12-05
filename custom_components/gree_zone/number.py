"""Per-zone target temperatures."""
from __future__ import annotations

from typing import Any

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import GreeZoneCoordinator
from .entity import GreeZoneSetpointEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: GreeZoneCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(GreeZoneSetpoint(coordinator, zone) for zone in coordinator.zones)


class GreeZoneSetpoint(GreeZoneSetpointEntity, NumberEntity):
    """A zone's setpoint, in the controller's unit: half degrees in °C, whole in °F.

    Home Assistant shows it in the user's own unit.
    """

    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: GreeZoneCoordinator, zone: dict[str, Any]) -> None:
        super().__init__(coordinator, zone["mac"])
        self._attr_name = f"{zone['name']} target temperature"
        self._attr_unique_id = f"{zone['mac']}_target_temperature"

    @property
    def native_unit_of_measurement(self) -> str:
        return self.setpoint_unit

    @property
    def native_min_value(self) -> float:
        return self.setpoint_min

    @property
    def native_max_value(self) -> float:
        return self.setpoint_max

    @property
    def native_step(self) -> float:
        return self.setpoint_step

    @property
    def native_value(self) -> float | None:
        return self.setpoint

    async def async_set_native_value(self, value: float) -> None:
        await self.async_set_setpoint(value)
