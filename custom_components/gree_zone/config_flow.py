"""Config flow: discover the controller, bind, then name the zones. Options flow:
whether the zone setpoints are remembered per mode, and a temperature sensor
per zone."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, UnitOfTemperature
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv, selector

from .api import GreeZoneClient, GreeZoneError
from .const import (
    AC_UNIT_SUFFIX,
    CONF_AC_UNIT,
    CONF_AUTO_CALIBRATION,
    CONF_FORGET_CALIBRATION,
    CONF_KEY,
    CONF_MAC,
    CONF_OFFSET,
    CONF_SENSOR,
    CONF_SETPOINT_MEMORY,
    CONF_ZONE_SENSORS,
    CONF_ZONES,
    DEFAULT_AUTO_CALIBRATION,
    DEFAULT_SETPOINT_MEMORY,
    DOMAIN,
    MAX_OFFSET,
)

CONF_ALWAYS_ON = "always_on"

SENSOR_SELECTOR = selector.EntitySelector(
    selector.EntitySelectorConfig(
        filter=selector.EntityFilterSelectorConfig(domain="sensor", device_class="temperature")
    )
)
OFFSET_SELECTOR = selector.NumberSelector(
    selector.NumberSelectorConfig(
        min=-MAX_OFFSET,
        max=MAX_OFFSET,
        step=0.1,
        mode=selector.NumberSelectorMode.BOX,
        unit_of_measurement=UnitOfTemperature.CELSIUS,
    )
)


class GreeZoneConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self._zone_macs: list[str] = []

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> GreeZoneOptionsFlow:
        return GreeZoneOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST]
            try:
                client = GreeZoneClient(host)
                info = await client.scan()
                client.mac = info["mac"]
                key = await client.bind()
                subs = await client.sub_units()
            except (GreeZoneError, KeyError):
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(client.mac)
                self._abort_if_unique_id_configured(updates={CONF_HOST: host})
                # The AC unit is sub-unit 00, the zones are 01 to 08.
                macs = [s["mac"] for s in subs if "mac" in s]
                ac = [mac for mac in macs if mac.endswith(AC_UNIT_SUFFIX)]
                self._zone_macs = sorted(mac for mac in macs if not mac.endswith(AC_UNIT_SUFFIX))
                if not ac or not self._zone_macs:
                    errors["base"] = "no_zones"
                else:
                    self._data = {
                        CONF_HOST: host,
                        CONF_MAC: client.mac,
                        CONF_KEY: key,
                        CONF_AC_UNIT: ac[0],
                    }
                    return await self.async_step_zones()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_HOST): str}),
            errors=errors,
        )

    async def async_step_zones(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        labels = {f"zone_{n}": f"Zone {n}" for n in range(1, len(self._zone_macs) + 1)}
        if user_input is not None:
            always_on = user_input.get(CONF_ALWAYS_ON, [])
            self._data[CONF_ZONES] = [
                {"mac": mac, "name": user_input[field], "always_on": field in always_on}
                for field, mac in zip(labels, self._zone_macs)
            ]
            return self.async_create_entry(title="Gree Zone Controller", data=self._data)
        schema: dict[Any, Any] = {
            vol.Required(field, default=label): str for field, label in labels.items()
        }
        schema[vol.Optional(CONF_ALWAYS_ON, default=["zone_1"])] = cv.multi_select(labels)
        return self.async_show_form(step_id="zones", data_schema=vol.Schema(schema))


class GreeZoneOptionsFlow(OptionsFlow):
    """Remember the zone setpoints per mode, on by default. And per zone a
    temperature sensor with an offset: a zone with a sensor gets a climate entity.
    The offsets can be learned (off by default), and what was learned forgotten.

    The form has the fields zone_1_sensor and zone_1_offset, and so on, in the
    order of the zones. The options keep them per zone MAC.
    """

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        zones = dict(enumerate(self.config_entry.data[CONF_ZONES], start=1))
        if user_input is not None:
            if user_input.get(CONF_FORGET_CALIBRATION):
                # Not kept as an option: it is done now. The form is only there
                # for a loaded entry, so the coordinator is too.
                coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
                if coordinator is not None:
                    await coordinator.async_forget_calibration()
            return self.async_create_entry(
                data={
                    CONF_SETPOINT_MEMORY: user_input[CONF_SETPOINT_MEMORY],
                    CONF_AUTO_CALIBRATION: user_input.get(
                        CONF_AUTO_CALIBRATION, DEFAULT_AUTO_CALIBRATION
                    ),
                    # A zone whose sensor field was left empty is not linked.
                    CONF_ZONE_SENSORS: {
                        zone["mac"]: {
                            CONF_SENSOR: user_input[f"zone_{n}_sensor"],
                            CONF_OFFSET: round(user_input.get(f"zone_{n}_offset", 0.0), 1),
                        }
                        for n, zone in zones.items()
                        if user_input.get(f"zone_{n}_sensor")
                    },
                }
            )
        options = self.config_entry.options
        links = options.get(CONF_ZONE_SENSORS, {})
        schema: dict[Any, Any] = {
            vol.Required(
                CONF_SETPOINT_MEMORY,
                default=options.get(CONF_SETPOINT_MEMORY, DEFAULT_SETPOINT_MEMORY),
            ): bool
        }
        for n, zone in zones.items():
            link = links.get(zone["mac"], {})
            # A suggested value, not a default, so the field can be emptied.
            schema[
                vol.Optional(
                    f"zone_{n}_sensor", description={"suggested_value": link.get(CONF_SENSOR)}
                )
            ] = SENSOR_SELECTOR
            schema[
                vol.Optional(f"zone_{n}_offset", default=link.get(CONF_OFFSET, 0.0))
            ] = OFFSET_SELECTOR
        schema[
            vol.Required(
                CONF_AUTO_CALIBRATION,
                default=options.get(CONF_AUTO_CALIBRATION, DEFAULT_AUTO_CALIBRATION),
            )
        ] = bool
        schema[vol.Required(CONF_FORGET_CALIBRATION, default=False)] = bool
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(schema),
            description_placeholders={
                "zones": "\n".join(f"- Zone {n}: {zone['name']}" for n, zone in zones.items())
            },
        )
