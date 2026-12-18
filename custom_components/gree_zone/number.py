"""Per-zone target temperatures, and the limits of the wall panel's Save function."""
from __future__ import annotations

from typing import Any

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SAVE_COOL_LIMIT, SAVE_HEAT_LIMIT
from .coordinator import GreeZoneCoordinator
from .entity import GreeZoneEntity
from .temperature import MAX_C, MAX_F, MIN_C, MIN_F, UNIT_F, to_unit


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: GreeZoneCoordinator = hass.data[DOMAIN][entry.entry_id]
    limits = [
        GreeSaveLimit(coordinator, SAVE_COOL_LIMIT, "Save cool limit", "save_cool_limit"),
        GreeSaveLimit(coordinator, SAVE_HEAT_LIMIT, "Save heat limit", "save_heat_limit"),
    ]
    async_add_entities(
        [
            *(GreeZoneSetpoint(coordinator, zone) for zone in coordinator.zones),
            # Only when the module reports them (older firmware may not)
            *(limit for limit in limits if limit.cols[0] in coordinator.ac_values),
        ]
    )


class GreeZoneSetpoint(GreeZoneEntity, NumberEntity):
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
    def _fahrenheit(self) -> bool:
        return self.coordinator.temperature_unit == UNIT_F

    @property
    def native_unit_of_measurement(self) -> str:
        return UnitOfTemperature.FAHRENHEIT if self._fahrenheit else UnitOfTemperature.CELSIUS

    @property
    def native_min_value(self) -> float:
        # Save raises it to the cool limit in Cool
        return self.coordinator.setpoint_range()[0]

    @property
    def native_max_value(self) -> float:
        # Save lowers it to the heat limit in Heat
        return self.coordinator.setpoint_range()[1]

    @property
    def native_step(self) -> float:
        return 1 if self._fahrenheit else 0.5

    @property
    def native_value(self) -> float | None:
        raw = self.values.get("StTem")
        if raw is None:
            return None
        return to_unit(raw, self.values.get("StFahFlg", 0), self.coordinator.temperature_unit)

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_setpoint(self.sub_mac, value)


class GreeSaveLimit(GreeZoneEntity, NumberEntity):
    """A limit of Save, in the controller's unit, in whole degrees like the panel.

    Cool limit: in Cool with Save on, no zone goes below it. Heat limit: in
    Heat with Save on, no zone goes above it. With Save on, the controller
    moves zone setpoints outside a new limit onto it, for good.
    """

    _attr_device_class = NumberDeviceClass.TEMPERATURE
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_step = 1

    def __init__(
        self, coordinator: GreeZoneCoordinator, cols: tuple[str, str], name: str, key: str
    ) -> None:
        super().__init__(coordinator, coordinator.ac_unit)
        self.cols = cols
        self._attr_name = name
        self._attr_icon = "mdi:leaf"
        self._attr_unique_id = f"{coordinator.ac_unit}_{key}"

    @property
    def _fahrenheit(self) -> bool:
        return self.coordinator.temperature_unit == UNIT_F

    @property
    def native_unit_of_measurement(self) -> str:
        return UnitOfTemperature.FAHRENHEIT if self._fahrenheit else UnitOfTemperature.CELSIUS

    @property
    def native_min_value(self) -> float:
        return MIN_F if self._fahrenheit else MIN_C

    @property
    def native_max_value(self) -> float:
        return MAX_F if self._fahrenheit else MAX_C

    @property
    def native_value(self) -> float | None:
        return self.coordinator.save_limit(self.cols)

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_save_limit(self.cols, value)
