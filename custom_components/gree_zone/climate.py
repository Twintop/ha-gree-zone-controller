"""The ducted AC unit behind the zone controller, and the zones that have a
temperature sensor linked to them."""
from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_TEMPERATURE,
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event

from .const import DOMAIN
from .coordinator import GreeZoneCoordinator
from .entity import GreeZoneEntity, GreeZoneSetpointEntity
from .temperature import UNIT_C, sensor_to_unit, to_unit

# Mod values as used by this controller (NOT the usual Gree numbering);
# mapped by cycling the wall panel through its modes.
MOD_TO_HVAC: dict[int, HVACMode] = {
    1: HVACMode.COOL,
    2: HVACMode.HEAT,
    3: HVACMode.DRY,
    4: HVACMode.FAN_ONLY,
    5: HVACMode.AUTO,
}
HVAC_TO_MOD = {v: k for k, v in MOD_TO_HVAC.items()}

FAN_MODES: dict[int, str] = {
    0: "auto",
    1: "low",
    2: "medium_low",
    3: "medium",
    4: "medium_high",
    5: "high",
    6: "turbo",
}
FAN_TO_SPD = {v: k for k, v in FAN_MODES.items()}
# The panel only offers Turbo in Cool and Heat.
TURBO_MODES = {HVACMode.COOL, HVACMode.HEAT}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: GreeZoneCoordinator = hass.data[DOMAIN][entry.entry_id]
    links = coordinator.sensor_links
    # A zone has a climate entity only while a temperature sensor is linked to
    # it. Unlinking the sensor takes the entity out of the registry again.
    registry = er.async_get(hass)
    for zone in coordinator.zones:
        if zone["mac"] in links:
            continue
        entity_id = registry.async_get_entity_id("climate", DOMAIN, zone_unique_id(zone))
        if entity_id is not None:
            registry.async_remove(entity_id)
    async_add_entities(
        [
            GreeZoneClimate(coordinator),
            *(
                GreeZoneThermostat(coordinator, zone, links[zone["mac"]])
                for zone in coordinator.zones
                if zone["mac"] in links
            ),
        ]
    )


def zone_unique_id(zone: dict[str, Any]) -> str:
    """Unique id of a zone's climate entity."""
    return f"{zone['mac']}_climate"


class GreeZoneClimate(GreeZoneEntity, ClimateEntity):
    """Power, mode and fan speed of the ducted unit."""

    _attr_name = None  # use the device name
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_hvac_modes = [HVACMode.OFF, *MOD_TO_HVAC.values()]
    _attr_supported_features = (
        ClimateEntityFeature.FAN_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _enable_turn_on_off_backwards_compatibility = False

    def __init__(self, coordinator: GreeZoneCoordinator) -> None:
        super().__init__(coordinator, coordinator.ac_unit)
        self._attr_unique_id = f"{coordinator.ac_unit}_climate"

    @property
    def hvac_mode(self) -> HVACMode | None:
        if self.values.get("Pow") == 0:
            return HVACMode.OFF
        return MOD_TO_HVAC.get(self.values.get("Mod"))

    @property
    def fan_modes(self) -> list[str]:
        if self.hvac_mode in TURBO_MODES or self.fan_mode == "turbo":
            return list(FAN_MODES.values())
        return [mode for mode in FAN_MODES.values() if mode != "turbo"]

    @property
    def fan_mode(self) -> str | None:
        return FAN_MODES.get(self.values.get("WdSpd"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attributes: dict[str, Any] = {
            "raw_mode": self.values.get("Mod"),
            "error_code": self.values.get("AllErr"),
        }
        if not self.coordinator.memory_enabled:
            return attributes
        names = {zone["mac"]: zone["name"] for zone in self.coordinator.zones}
        unit = self.coordinator.temperature_unit
        attributes["setpoint_memory"] = {
            MOD_TO_HVAC[int(mode)].value: {
                names.get(mac, mac): to_unit(setpoint["StTem"], setpoint.get("StFahFlg", 0), unit)
                for mac, setpoint in zones.items()
            }
            for mode, zones in self.coordinator.setpoint_memory.items()
            if int(mode) in MOD_TO_HVAC
        }
        return attributes

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode == HVACMode.OFF:
            await self.coordinator.async_command(self.sub_mac, {"Pow": 0})
        else:
            await self.coordinator.async_set_mode(HVAC_TO_MOD[hvac_mode])

    async def async_set_fan_mode(self, fan_mode: str) -> None:
        await self.coordinator.async_command(self.sub_mac, {"WdSpd": FAN_TO_SPD[fan_mode]})

    async def async_turn_on(self) -> None:
        await self.coordinator.async_command(self.sub_mac, {"Pow": 1})

    async def async_turn_off(self) -> None:
        await self.coordinator.async_command(self.sub_mac, {"Pow": 0})


class GreeZoneThermostat(GreeZoneSetpointEntity, ClimateEntity):
    """A zone with a temperature sensor linked to it.

    The target temperature is the zone's setpoint. The current temperature is
    the linked sensor's value plus the zone's offset, in the controller's unit.
    The offset is the one from the options, or the one that calibration.py
    learned from how the sensor's value cycles.

    A zone has no mode of its own: it shows the system's mode while the system
    is on and the zone is open, and Off otherwise. Off closes the zone, the
    system's mode opens it. Neither turns the system on or off.

    There is no hvac_action. The controller does not report whether the unit
    runs, and the linked sensor is not the one the controller regulates on
    (that is the zone's RF remote), so the temperatures do not tell either.
    """

    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _enable_turn_on_off_backwards_compatibility = False

    def __init__(
        self, coordinator: GreeZoneCoordinator, zone: dict[str, Any], sensor: str
    ) -> None:
        super().__init__(coordinator, zone["mac"])
        self._zone = zone
        self._sensor = sensor
        self._attr_name = zone["name"]
        self._attr_unique_id = zone_unique_id(zone)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_track_state_change_event(self.hass, [self._sensor], self._async_sensor_changed)
        )

    @callback
    def _async_sensor_changed(self, event: Any) -> None:
        """Show the new reading at once, and let the calibration learn from it."""
        state = event.data.get("new_state")
        when = 0.0 if state is None else state.last_updated.timestamp()
        self.coordinator.calibration_reading(self.sub_mac, when, self._reading(state, 0.0, UNIT_C))
        self.async_write_ha_state()

    def _reading(self, state: Any, offset: float, unit: int | None) -> float | None:
        """A state of the linked sensor in a unit of the controller, plus an
        offset in °C. None when it is not a temperature."""
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        return sensor_to_unit(
            state.state, state.attributes.get(ATTR_UNIT_OF_MEASUREMENT), offset, unit
        )

    @property
    def _system(self) -> dict[str, Any]:
        return (self.coordinator.data or {}).get(self.coordinator.ac_unit, {})

    @property
    def _system_mode(self) -> HVACMode | None:
        """The mode of the unit. The controller keeps it while the system is off."""
        return MOD_TO_HVAC.get(self._system.get("Mod"))

    @property
    def _system_off(self) -> bool:
        return self._system.get("Pow") == 0

    @property
    def _open(self) -> bool:
        return self._zone["always_on"] or self.values.get("Pow") == 1

    @property
    def temperature_unit(self) -> str:
        return self.setpoint_unit

    @property
    def min_temp(self) -> float:
        return self.setpoint_min

    @property
    def max_temp(self) -> float:
        return self.setpoint_max

    @property
    def target_temperature_step(self) -> float:
        return self.setpoint_step

    @property
    def target_temperature(self) -> float | None:
        return self.setpoint

    @property
    def current_temperature(self) -> float | None:
        offset, _source = self.coordinator.applied_offset(self.sub_mac)
        return self._reading(
            self.hass.states.get(self._sensor), offset, self.coordinator.temperature_unit
        )

    @property
    def hvac_modes(self) -> list[HVACMode]:
        mode = self._system_mode
        return [HVACMode.OFF] if mode is None else [HVACMode.OFF, mode]

    @property
    def hvac_mode(self) -> HVACMode | None:
        if self._system_off or not self._open:
            return HVACMode.OFF
        return self._system_mode

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The sensor, its own reading in the entity's unit, and the offset that
        is added to it: in °C, learned or manual. The calibration is per mode the
        learned offset in °C, if there is one, and the number of samples."""
        offset, source = self.coordinator.applied_offset(self.sub_mac)
        return {
            "temperature_sensor": self._sensor,
            "sensor_temperature": self._reading(
                self.hass.states.get(self._sensor), 0.0, self.coordinator.temperature_unit
            ),
            "temperature_offset": offset,
            "offset_source": source,
            "calibration": self.coordinator.calibration.summary(self.sub_mac),
        }

    def _refuse(self, key: str) -> ServiceValidationError:
        return ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key=key,
            translation_placeholders={"zone": self._zone["name"]},
        )

    async def async_set_temperature(self, **kwargs: Any) -> None:
        if (hvac_mode := kwargs.get(ATTR_HVAC_MODE)) is not None:
            await self.async_set_hvac_mode(hvac_mode)
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is not None:
            await self.async_set_setpoint(temperature)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode == HVACMode.OFF:
            await self.async_turn_off()
        elif hvac_mode != self._system_mode:
            raise self._refuse("zone_has_no_mode")
        else:
            await self.async_turn_on()

    async def async_turn_on(self) -> None:
        """Open the zone. It does not turn the system on."""
        if self._system_off:
            raise self._refuse("system_off")
        if not self._zone["always_on"]:
            await self.coordinator.async_command(self.sub_mac, {"Pow": 1})

    async def async_turn_off(self) -> None:
        """Close the zone. An always-open zone cannot be closed."""
        if self._zone["always_on"]:
            raise self._refuse("zone_always_open")
        await self.coordinator.async_command(self.sub_mac, {"Pow": 0})
