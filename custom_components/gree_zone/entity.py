"""Base entity for the Gree Zone Controller."""
from __future__ import annotations

from typing import Any

from homeassistant.const import UnitOfTemperature
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import GreeZoneCoordinator
from .temperature import MAX_C, MAX_F, MIN_C, MIN_F, UNIT_F, to_unit


class GreeZoneEntity(CoordinatorEntity[GreeZoneCoordinator]):
    """An entity backed by one sub-unit of the zone controller."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: GreeZoneCoordinator, sub_mac: str) -> None:
        super().__init__(coordinator)
        self.sub_mac = sub_mac
        gateway = coordinator.client.mac
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, gateway)},
            name="Gree Zone Controller",
            manufacturer="Gree",
            model="LE60-13/GH zone controller",
        )

    @property
    def values(self) -> dict[str, Any]:
        return (self.coordinator.data or {}).get(self.sub_mac, {})

    @property
    def available(self) -> bool:
        return super().available and bool(self.values)


class GreeZoneSetpointEntity(GreeZoneEntity):
    """A zone entity that shows and sets the zone's setpoint.

    The setpoint is in the controller's unit: half degrees in °C, whole in °F.
    Home Assistant shows it in the user's own unit.
    """

    @property
    def _fahrenheit(self) -> bool:
        return self.coordinator.temperature_unit == UNIT_F

    @property
    def setpoint_unit(self) -> str:
        return UnitOfTemperature.FAHRENHEIT if self._fahrenheit else UnitOfTemperature.CELSIUS

    @property
    def setpoint_min(self) -> float:
        return MIN_F if self._fahrenheit else MIN_C

    @property
    def setpoint_max(self) -> float:
        return MAX_F if self._fahrenheit else MAX_C

    @property
    def setpoint_step(self) -> float:
        return 1 if self._fahrenheit else 0.5

    @property
    def setpoint(self) -> float | None:
        raw = self.values.get("StTem")
        if raw is None:
            return None
        return to_unit(raw, self.values.get("StFahFlg", 0), self.coordinator.temperature_unit)

    async def async_set_setpoint(self, value: float) -> None:
        await self.coordinator.async_set_setpoint(self.sub_mac, value)
