"""System power, zone damper switches, and the wall panel's on/off functions."""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import COL_QUIET, COL_SAVE, COL_XFAN, DOMAIN
from .coordinator import GreeZoneCoordinator
from .entity import GreeZoneEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: GreeZoneCoordinator = hass.data[DOMAIN][entry.entry_id]
    functions = [
        GreeQuietSwitch(coordinator, COL_QUIET, "Quiet", "mdi:volume-low", "quiet"),
        GreeFunctionSwitch(coordinator, COL_XFAN, "X-Fan", "mdi:fan-clock", "xfan"),
        GreeFunctionSwitch(coordinator, COL_SAVE, "Save", "mdi:leaf", "save"),
    ]
    # Always-on zones get no switch: switching them off is refused by the
    # controller or shuts the whole system down. A function whose column the
    # module does not report (older firmware) gets no switch either.
    async_add_entities(
        [
            GreeSystemSwitch(coordinator),
            *(GreeZoneSwitch(coordinator, z) for z in coordinator.zones if not z["always_on"]),
            *(switch for switch in functions if switch.col in coordinator.ac_values),
        ]
    )


class GreeSystemSwitch(GreeZoneEntity, SwitchEntity):
    """Whole-system power. Zones keep their own setting while the system is off."""

    _attr_name = "System"
    _attr_icon = "mdi:power"

    def __init__(self, coordinator: GreeZoneCoordinator) -> None:
        super().__init__(coordinator, coordinator.ac_unit)
        self._attr_unique_id = f"{coordinator.ac_unit}_system"

    @property
    def is_on(self) -> bool | None:
        pow_ = self.values.get("Pow")
        return None if pow_ is None else pow_ == 1

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_command(self.sub_mac, {"Pow": 1})

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_command(self.sub_mac, {"Pow": 0})


class GreeFunctionSwitch(GreeZoneEntity, SwitchEntity):
    """A function of the wall panel that is on or off, set on the AC unit.

    Unavailable in the modes where the panel does not offer it.
    """

    def __init__(
        self, coordinator: GreeZoneCoordinator, col: str, name: str, icon: str, key: str
    ) -> None:
        super().__init__(coordinator, coordinator.ac_unit)
        self.col = col
        self._attr_name = name
        self._attr_icon = icon
        self._attr_unique_id = f"{coordinator.ac_unit}_{key}"

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.function_available(self.col)

    @property
    def is_on(self) -> bool | None:
        value = self.values.get(self.col)
        return None if value is None else bool(value)

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._async_set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._async_set(False)

    async def _async_set(self, on: bool) -> None:
        await self.coordinator.async_command(self.sub_mac, {self.col: int(on)})


class GreeQuietSwitch(GreeFunctionSwitch):
    """Quiet keeps the fan speed, except Turbo: then the fan goes to High."""

    async def _async_set(self, on: bool) -> None:
        await self.coordinator.async_set_quiet(on)


class GreeZoneSwitch(GreeZoneEntity, SwitchEntity):
    """Opens/closes one zone."""

    _attr_icon = "mdi:air-filter"

    def __init__(self, coordinator: GreeZoneCoordinator, zone: dict[str, Any]) -> None:
        super().__init__(coordinator, zone["mac"])
        self._attr_name = zone["name"]
        self._attr_unique_id = f"{zone['mac']}_zone"

    @property
    def is_on(self) -> bool | None:
        pow_ = self.values.get("Pow")
        return None if pow_ is None else pow_ == 1

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_command(self.sub_mac, {"Pow": 1})

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_command(self.sub_mac, {"Pow": 0})
