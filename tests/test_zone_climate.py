"""Exercise gree_zone's zone climate entities (a zone with a temperature sensor
linked to it), and how they learn the sensor's offset, against the simulated
controller of test_setpoint_memory, with just enough more of Home Assistant
stubbed out to import the climate platform and the options flow.

Run with `pytest` or `python tests/test_zone_climate.py` (needs `cryptography`)."""
import asyncio
import copy
import enum
import sys
import types
from typing import Generic, TypeVar

# Its stubs come first: the coordinator is imported with them.
import test_setpoint_memory as base

T = TypeVar("T")


def extend(name, **attrs):
    """Add to a stub module of test_setpoint_memory, or make a new one."""
    mod = sys.modules.get(name)
    if mod is None or getattr(mod, "__file__", None):  # none yet, or the real one
        mod = sys.modules[name] = types.ModuleType(name)
    for key, value in attrs.items():
        mod.__dict__.setdefault(key, value)


class HVACMode(str, enum.Enum):
    OFF = "off"
    COOL = "cool"
    HEAT = "heat"
    DRY = "dry"
    FAN_ONLY = "fan_only"
    AUTO = "auto"


class ClimateEntityFeature(enum.IntFlag):
    TARGET_TEMPERATURE = 1
    FAN_MODE = 8
    TURN_OFF = 128
    TURN_ON = 256


class UnitOfTemperature:
    CELSIUS = "°C"
    FAHRENHEIT = "°F"


class ServiceValidationError(Exception):
    def __init__(self, translation_domain=None, translation_key=None, translation_placeholders=None):
        super().__init__(translation_key)
        self.translation_domain = translation_domain
        self.translation_key = translation_key
        self.translation_placeholders = translation_placeholders


class CoordinatorEntity(Generic[T]):
    hass = None

    def __init__(self, coordinator):
        self.coordinator = coordinator
        self.on_remove = []
        self.writes = 0

    @property
    def available(self):
        return True

    async def async_added_to_hass(self):
        pass

    def async_on_remove(self, func):
        self.on_remove.append(func)

    def async_write_ha_state(self):
        self.writes += 1


def async_track_state_change_event(hass, entity_ids, action):
    tracked = (list(entity_ids), action)
    hass.tracked.append(tracked)
    return lambda: hass.tracked.remove(tracked)


class Marker:
    """vol.Required and vol.Optional: a key of the form with its default."""

    def __init__(self, schema, default=None, description=None):
        self.schema, self.default, self.description = schema, default, description


class ConfigFlow:
    def __init_subclass__(cls, domain=None, **kwargs):
        super().__init_subclass__(**kwargs)


class OptionsFlow:
    config_entry = None

    def async_show_form(self, **kwargs):
        return {"type": "form", **kwargs}

    def async_create_entry(self, **kwargs):
        return {"type": "create_entry", **kwargs}


def config(*args, **kwargs):
    return kwargs


extend("homeassistant.components", __path__=[])
extend(
    "homeassistant.components.climate",
    ATTR_HVAC_MODE="hvac_mode",
    ClimateEntity=type("ClimateEntity", (), {}),
    ClimateEntityFeature=ClimateEntityFeature,
    HVACMode=HVACMode,
)
extend(
    "homeassistant.const",
    ATTR_TEMPERATURE="temperature",
    ATTR_UNIT_OF_MEASUREMENT="unit_of_measurement",
    STATE_UNAVAILABLE="unavailable",
    STATE_UNKNOWN="unknown",
    UnitOfTemperature=UnitOfTemperature,
)
extend(
    "homeassistant.config_entries",
    ConfigFlow=ConfigFlow,
    ConfigFlowResult=dict,
    OptionsFlow=OptionsFlow,
)
extend("homeassistant.core", callback=lambda func: func)
extend("homeassistant.exceptions", ServiceValidationError=ServiceValidationError)
# test_setpoint_memory may have stubbed it first: catch the one the code raises
ServiceValidationError = sys.modules["homeassistant.exceptions"].ServiceValidationError
extend("homeassistant.helpers.config_validation", multi_select=lambda options: options)
extend("homeassistant.helpers.device_registry", DeviceInfo=dict)
extend("homeassistant.helpers.entity_platform", AddEntitiesCallback=object)
extend("homeassistant.helpers.entity_registry", async_get=lambda hass: hass.registry)
extend("homeassistant.helpers.event", async_track_state_change_event=async_track_state_change_event)
extend(
    "homeassistant.helpers.selector",
    EntityFilterSelectorConfig=config,
    EntitySelector=config,
    EntitySelectorConfig=config,
    NumberSelector=config,
    NumberSelectorConfig=config,
    NumberSelectorMode=types.SimpleNamespace(BOX="box"),
)
extend("homeassistant.helpers.update_coordinator", CoordinatorEntity=CoordinatorEntity)

import gree_zone  # noqa: E402
from gree_zone import climate  # noqa: E402

# The options flow is imported with a stub of voluptuous, so the form comes back
# as a plain dict of its keys. The real voluptuous, if there is one, is put back.
_voluptuous = sys.modules.pop("voluptuous", None)
extend("voluptuous", Schema=lambda schema: schema, Required=Marker, Optional=Marker)
from gree_zone import config_flow  # noqa: E402

del sys.modules["voluptuous"]
if _voluptuous is not None:
    sys.modules["voluptuous"] = _voluptuous

AC, Z = base.AC, base.Z
MASTER = "sensor.master"
NOTHING_LEARNED = {"heat": {"offset": None, "samples": 0}, "cool": {"offset": None, "samples": 0}}
# Real cycles of a thermometer next to a zone's remote, the zone at 19 °C in Heat.
HEAT_CYCLES = [(18.9, 22.0), (19.0, 22.1), (18.9, 22.1), (19.0, 22.2)]
HEAT_SAMPLES = [-1.45, -1.55, -1.5, -1.6]


class FakeStore:
    """The store of the calibration: `disk` is what is on disk, per key. A
    delayed save is only written when its delay has passed: fire()."""

    disk: dict = {}

    def __init__(self, hass, version, key):
        self.key, self.pending = key, None

    async def async_load(self):
        return copy.deepcopy(self.disk.get(self.key))

    def async_delay_save(self, func, delay):
        self.pending = func

    def fire(self):
        if self.pending is not None:
            self.disk[self.key], self.pending = copy.deepcopy(self.pending()), None

    async def async_save(self, data):
        self.disk[self.key], self.pending = copy.deepcopy(data), None

    async def async_remove(self):
        self.disk.pop(self.key, None)


base.coord._CalibrationStore = FakeStore
STORE_KEY = "gree_zone.e1.calibration"


class State:
    def __init__(self, state, unit="°C", when=0.0):
        self.state, self.attributes = state, {"unit_of_measurement": unit}
        self.last_updated = types.SimpleNamespace(timestamp=lambda: when)


class Registry:
    """The entity registry: {(domain, platform, unique_id): entity_id}."""

    def __init__(self, entities=()):
        self.entities = {("climate", "gree_zone", unique_id): f"climate.{unique_id}" for unique_id in entities}

    def async_get_entity_id(self, domain, platform, unique_id):
        return self.entities.get((domain, platform, unique_id))

    def async_remove(self, entity_id):
        self.entities = {key: value for key, value in self.entities.items() if value != entity_id}


class Hass:
    def __init__(self, registered=()):
        self.data = {}
        self.sensors = {}
        self.states = types.SimpleNamespace(get=lambda entity_id: self.sensors.get(entity_id))
        self.tracked = []
        self.registry = Registry(registered)
        self.reloaded = []
        self.config_entries = types.SimpleNamespace(
            async_reload=self.async_reload, async_unload_platforms=self.async_unload_platforms
        )

    async def async_reload(self, entry_id):
        self.reloaded.append(entry_id)

    async def async_unload_platforms(self, entry, platforms):
        return True

    def report(self, sensor, value, when=0.0, unit="°C"):
        """A sensor gets a new state, and whoever tracks it is told."""
        state = self.sensors[sensor] = State(str(value), unit, when)
        for entity_ids, action in list(self.tracked):
            if sensor in entity_ids:
                action(types.SimpleNamespace(data={"new_state": state}))

    def cycles(self, sensor, legs, start=0.0, unit="°C"):
        """Report cycles as (start turn, stop turn), a quarter of an hour apart,
        and a last reading that confirms the last turn. Returns the time after."""
        first, last = legs[0][0], legs[-1][1]
        step = (0.5 if unit == "°C" else 1.0) * (1 if legs[0][1] > first else -1)
        values = [first + step]
        for begin, end in legs:
            values += [begin, end]
        values.append(last - step)
        for n, value in enumerate(values):
            self.report(sensor, round(value, 2), start + n * 900, unit)
        return start + len(values) * 900


def link(sensor, offset=0.0):
    return {"sensor": sensor, "offset": offset}


async def setup(links=None, unit=0, registered=(), options=None, stored=None, mode=1):
    """The controller in Cool, every zone open: 19, 20, 18 and 20 °C. z01 is always open."""
    dev = base.FakeController()
    dev.state[AC].update({"TemUnit": unit, "Mod": mode})
    dev.sent = []
    command = dev.command

    async def logged(target, values):
        dev.sent.append((target, dict(values)))
        await command(target, values)

    dev.command = logged
    entry = base.Entry()
    entry.options = {"zone_sensors": links or {}, **(options or {})}
    FakeStore.disk = {} if stored is None else {STORE_KEY: copy.deepcopy(stored)}
    coordinator = base.coord.GreeZoneCoordinator(object(), entry, dev)
    await coordinator.async_load_memory()
    await coordinator.async_load_calibration()
    await base.poll(coordinator)
    hass = Hass(registered)
    hass.data = {"gree_zone": {entry.entry_id: coordinator}}
    entities = []
    await climate.async_setup_entry(hass, entry, entities.extend)
    for entity in entities:
        entity.hass = hass
        await entity.async_added_to_hass()
    zones = {entity.sub_mac: entity for entity in entities[1:]}
    return dev, coordinator, hass, entities, zones


async def refused(call, key):
    try:
        await call
    except ServiceValidationError as err:
        assert (err.translation_domain, err.translation_key) == ("gree_zone", key), err.translation_key
        assert err.translation_placeholders["zone"] in Z
    else:
        raise AssertionError(f"{key} was not refused")


async def no_sensor():
    """Without a linked sensor there is the AC unit's climate entity and nothing else."""
    dev, coordinator, hass, entities, _ = await setup()
    assert [type(entity) for entity in entities] == [climate.GreeZoneClimate]
    assert hass.tracked == [] and dev.sent == []
    # Options from before this feature, and a zone whose sensor is not set.
    for options in ({}, {"setpoint_memory": True}, {"zone_sensors": {"z02": link(None, 0.5)}}):
        coordinator.entry.options = options
        assert coordinator.linked_sensors() == {}, options


def test_no_sensor_no_entity():
    asyncio.run(no_sensor())


async def one_per_linked_zone():
    _, coordinator, _, entities, zones = await setup({"z02": link(MASTER), "z04": link("sensor.office", 1.5)})
    assert [type(entity) for entity in entities] == [
        climate.GreeZoneClimate,
        climate.GreeZoneThermostat,
        climate.GreeZoneThermostat,
    ]
    assert sorted(zones) == ["z02", "z04"]
    master = zones["z02"]
    assert master._attr_unique_id == "z02_climate" and master._attr_name == "z02"
    assert master._attr_unique_id != entities[0]._attr_unique_id
    assert master.extra_state_attributes == {
        "temperature_sensor": MASTER,
        "sensor_temperature": None,
        "temperature_offset": 0.0,
        "offset_source": "manual",
        "calibration": NOTHING_LEARNED,
    }
    assert zones["z04"].extra_state_attributes["temperature_sensor"] == "sensor.office"
    assert zones["z04"].extra_state_attributes["temperature_offset"] == 1.5
    # The controller does not report whether the unit runs, and the sensor is not
    # the one it regulates on: the entity must not make an hvac_action up.
    assert "hvac_action" not in vars(climate.GreeZoneThermostat)
    assert not hasattr(master, "hvac_action")
    features = climate.GreeZoneThermostat._attr_supported_features
    assert features == (
        ClimateEntityFeature.TARGET_TEMPERATURE | ClimateEntityFeature.TURN_ON | ClimateEntityFeature.TURN_OFF
    )
    # A link to a zone the controller does not have is ignored.
    coordinator.entry.options = {"zone_sensors": {"z09": link("sensor.x"), "z03": link("sensor.y")}}
    assert coordinator.linked_sensors() == {"z03": "sensor.y"}


def test_one_entity_per_linked_zone():
    asyncio.run(one_per_linked_zone())


async def current_temperature():
    _, coordinator, hass, _, zones = await setup({"z02": link(MASTER, -0.4)})
    master = zones["z02"]
    assert master.temperature_unit == "°C"
    assert master.current_temperature is None          # the sensor has no state yet
    hass.sensors[MASTER] = State("21.63")
    assert master.current_temperature == 21.23         # 21.63 - 0.4
    hass.sensors[MASTER] = State("70.7", "°F")         # a sensor in °F: 21.5 °C
    assert master.current_temperature == 21.1
    # The sensor's own reading, in the entity's unit, is an attribute.
    assert master.extra_state_attributes["sensor_temperature"] == 21.5
    # The offset is read from the options when it is needed.
    coordinator.entry.options = {"zone_sensors": {"z02": link(MASTER, 1.0)}}
    assert master.current_temperature == 22.5
    assert master.extra_state_attributes["temperature_offset"] == 1.0


def test_current_temperature_with_offset():
    asyncio.run(current_temperature())


async def current_temperature_fahrenheit():
    """With the controller in °F the entity is in °F. The offset stays a difference in °C."""
    _, _, hass, _, zones = await setup({"z02": link(MASTER), "z03": link("sensor.alex", 0.5)}, unit=1)
    hass.sensors[MASTER] = hass.sensors["sensor.alex"] = State("21.5")
    assert zones["z02"].temperature_unit == zones["z03"].temperature_unit == "°F"
    assert zones["z02"].current_temperature == 70.7
    assert zones["z03"].current_temperature == 71.6    # 0.5 °C is 0.9 °F, not 32.9
    attributes = zones["z03"].extra_state_attributes
    assert (attributes["sensor_temperature"], attributes["temperature_offset"]) == (70.7, 0.5)
    hass.sensors["sensor.alex"] = State("70.7", "°F")
    assert zones["z03"].current_temperature == 71.6


def test_current_temperature_with_the_controller_in_fahrenheit():
    asyncio.run(current_temperature_fahrenheit())


async def sensor_unavailable():
    _, _, hass, _, zones = await setup({"z02": link(MASTER, 0.5)})
    master = zones["z02"]
    for state in ("unavailable", "unknown", "", "warm", "nan", "inf"):
        hass.sensors[MASTER] = State(state)
        assert master.current_temperature is None, state
    del hass.sensors[MASTER]
    assert master.current_temperature is None
    # The rest of the entity does not depend on the sensor.
    assert master.target_temperature == 20 and master.hvac_mode == HVACMode.COOL and master.available


def test_sensor_unavailable():
    asyncio.run(sensor_unavailable())


async def sensor_changes():
    """A new value of the sensor is written out at once, not at the next poll."""
    _, _, hass, _, zones = await setup({"z02": link(MASTER), "z03": link("sensor.alex")})
    assert [ids for ids, _ in hass.tracked] == [[MASTER], ["sensor.alex"]]
    master = zones["z02"]
    hass.report(MASTER, 21.4)
    assert (master.writes, zones["z03"].writes) == (1, 0)
    assert master.current_temperature == 21.4
    for stop in master.on_remove:                     # the entity is removed
        stop()
    assert [ids for ids, _ in hass.tracked] == [["sensor.alex"]]


def test_sensor_changes_are_followed():
    asyncio.run(sensor_changes())


async def target_temperature():
    dev, coordinator, _, _, zones = await setup({"z02": link(MASTER)})
    master = zones["z02"]
    assert master.target_temperature == 20
    assert (master.min_temp, master.max_temp, master.target_temperature_step) == (16, 30, 0.5)
    await master.async_set_temperature(temperature=21.5)
    # Both columns go out, to the zone, like the number entity sends them.
    assert dev.sent == [("z02", {"StTem": 5, "StFahFlg": 1})], dev.sent
    assert master.target_temperature == 21.5
    # The per-mode setpoint memory learns it like any other setpoint (Cool is Mod 1).
    assert coordinator.setpoint_memory["1"]["z02"] == {"StTem": 5, "StFahFlg": 1}
    await master.async_set_temperature(temperature=40)  # clamped like the number entity
    assert dev.state["z02"]["StTem"] == 14 and master.target_temperature == 30
    await master.async_set_temperature()                # nothing to set
    assert len(dev.sent) == 2


def test_target_temperature():
    asyncio.run(target_temperature())


async def target_temperature_fahrenheit():
    dev, _, _, _, zones = await setup({"z02": link(MASTER)}, unit=1)
    master = zones["z02"]
    assert master.target_temperature == 68             # 20 °C
    assert (master.min_temp, master.max_temp, master.target_temperature_step) == (61, 86, 1)
    await master.async_set_temperature(temperature=67)
    assert dev.sent == [("z02", {"StTem": 3, "StFahFlg": 1})], dev.sent
    assert master.target_temperature == 67


def test_target_temperature_with_the_controller_in_fahrenheit():
    asyncio.run(target_temperature_fahrenheit())


async def modes():
    """A zone shows the system's mode while the system is on and the zone is open."""
    dev, coordinator, _, _, zones = await setup({z: link(f"sensor.{z}") for z in Z})
    assert all(zone.hvac_mode == HVACMode.COOL for zone in zones.values())
    assert all(zone.hvac_modes == [HVACMode.OFF, HVACMode.COOL] for zone in zones.values())

    dev.state["z02"]["Pow"] = 0                        # closed on the panel
    dev.state["z01"]["Pow"] = 0                        # whatever the always-open zone reports
    await base.poll(coordinator, advance=30)
    assert zones["z02"].hvac_mode == HVACMode.OFF
    assert zones["z01"].hvac_mode == zones["z03"].hvac_mode == HVACMode.COOL

    dev.state[AC]["Mod"] = 2                           # the system goes to Heat
    await base.poll(coordinator, advance=30)
    assert zones["z03"].hvac_mode == HVACMode.HEAT and zones["z02"].hvac_mode == HVACMode.OFF
    assert zones["z02"].hvac_modes == [HVACMode.OFF, HVACMode.HEAT]

    dev.state[AC]["Pow"] = 0                           # the system is off: the mode is kept
    await base.poll(coordinator, advance=30)
    assert all(zone.hvac_mode == HVACMode.OFF for zone in zones.values())
    assert all(zone.hvac_modes == [HVACMode.OFF, HVACMode.HEAT] for zone in zones.values())

    dev.state[AC]["Mod"] = 9                           # a mode this integration does not know
    dev.state[AC]["Pow"] = 1
    await base.poll(coordinator, advance=30)
    assert zones["z03"].hvac_mode is None and zones["z03"].hvac_modes == [HVACMode.OFF]


def test_mode_follows_the_system():
    asyncio.run(modes())


async def open_and_close():
    """Off closes the zone, the system's mode opens it. The system is left alone."""
    dev, coordinator, _, _, zones = await setup({"z01": link("sensor.down"), "z02": link(MASTER)})
    master = zones["z02"]
    await master.async_set_hvac_mode(HVACMode.OFF)
    assert dev.sent == [("z02", {"Pow": 0})] and master.hvac_mode == HVACMode.OFF
    await master.async_set_hvac_mode(HVACMode.COOL)
    assert dev.sent[-1] == ("z02", {"Pow": 1}) and master.hvac_mode == HVACMode.COOL
    await master.async_turn_off()
    assert dev.sent[-1] == ("z02", {"Pow": 0}) and master.hvac_mode == HVACMode.OFF
    await master.async_turn_on()
    assert dev.sent[-1] == ("z02", {"Pow": 1}) and master.hvac_mode == HVACMode.COOL
    # Mode and temperature in one call, as climate.set_temperature can send them.
    await master.async_set_temperature(temperature=22, hvac_mode=HVACMode.OFF)
    assert dev.sent[-2:] == [("z02", {"Pow": 0}), ("z02", {"StTem": 6, "StFahFlg": 0})]
    # The always-open zone is open already: nothing is sent to it.
    count = len(dev.sent)
    await zones["z01"].async_turn_on()
    await zones["z01"].async_set_hvac_mode(HVACMode.COOL)
    assert len(dev.sent) == count
    assert all(target != AC for target, _ in dev.sent)
    assert dev.state[AC]["Pow"] == 1 and dev.state[AC]["Mod"] == 1

    # Closing a zone also works while the system is off.
    await master.async_turn_on()
    dev.state[AC]["Pow"] = 0                           # turned off on the panel
    await base.poll(coordinator, advance=30)
    assert master.hvac_mode == HVACMode.OFF and dev.state["z02"]["Pow"] == 1
    await master.async_set_hvac_mode(HVACMode.OFF)
    assert dev.sent[-1] == ("z02", {"Pow": 0}) and dev.state[AC]["Pow"] == 0


def test_off_closes_the_zone_and_the_mode_opens_it():
    asyncio.run(open_and_close())


async def refusals():
    dev, coordinator, _, _, zones = await setup({"z01": link("sensor.down"), "z02": link(MASTER)})
    downstairs, master = zones["z01"], zones["z02"]

    # 1. An always-open zone cannot be closed.
    await refused(downstairs.async_set_hvac_mode(HVACMode.OFF), "zone_always_open")
    await refused(downstairs.async_turn_off(), "zone_always_open")

    # 2. A zone has no mode of its own: only Off and the system's mode (Cool).
    for mode in (HVACMode.HEAT, HVACMode.DRY, HVACMode.FAN_ONLY, HVACMode.AUTO):
        await refused(master.async_set_hvac_mode(mode), "zone_has_no_mode")
    await refused(master.async_set_temperature(temperature=25, hvac_mode=HVACMode.HEAT), "zone_has_no_mode")
    assert master.target_temperature == 20             # and the temperature was not set either

    # 3. The system is off: a zone does not turn it on.
    dev.state[AC]["Pow"] = 0
    dev.state["z02"]["Pow"] = 0
    await base.poll(coordinator, advance=30)
    await refused(master.async_set_hvac_mode(HVACMode.COOL), "system_off")
    await refused(master.async_turn_on(), "system_off")
    await refused(downstairs.async_set_hvac_mode(HVACMode.COOL), "system_off")
    await refused(master.async_set_hvac_mode(HVACMode.HEAT), "zone_has_no_mode")

    assert dev.sent == [], dev.sent                    # nothing reached the controller
    assert dev.state[AC]["Pow"] == 0 and dev.state["z02"]["Pow"] == 0


def test_refusals():
    asyncio.run(refusals())


async def unlinking():
    """Setup takes the climate entity of a zone without a sensor out of the registry."""
    registered = ["ac00_climate", "z02_climate", "z03_climate"]
    _, _, hass, _, zones = await setup({"z03": link("sensor.alex")}, registered=registered)
    assert sorted(unique_id for _, _, unique_id in hass.registry.entities) == ["ac00_climate", "z03_climate"]
    assert sorted(zones) == ["z03"]
    _, _, hass, _, zones = await setup(registered=registered)
    assert [unique_id for _, _, unique_id in hass.registry.entities] == ["ac00_climate"]
    assert zones == {}


def test_unlinking_removes_the_entity():
    asyncio.run(unlinking())


async def options_updated():
    """A changed sensor link reloads the entry. Anything else only refreshes the entities."""
    _, coordinator, hass, _, _ = await setup({"z02": link(MASTER)})
    entry = coordinator.entry
    refreshed = []
    coordinator.async_update_listeners = lambda: refreshed.append(True)

    entry.options = {"setpoint_memory": False, "zone_sensors": {"z02": link(MASTER, 0.7)}}
    await gree_zone._async_options_updated(hass, entry)
    assert (len(refreshed), hass.reloaded) == (1, [])  # offset and memory are read when needed

    for links in ({"z02": link("sensor.other")}, {"z02": link(MASTER), "z03": link("sensor.alex")}, {}):
        hass.reloaded.clear()
        entry.options = {"zone_sensors": links}
        await gree_zone._async_options_updated(hass, entry)
        assert (len(refreshed), hass.reloaded) == (1, ["e1"]), links


def test_options_update_reloads_only_for_a_changed_link():
    asyncio.run(options_updated())


async def options_flow():
    """The form has zone_N_sensor and zone_N_offset; the options keep them per zone MAC."""
    entry = base.Entry()
    entry.options = {"setpoint_memory": False, "zone_sensors": {"z02": link(MASTER, -0.4)}}
    flow = config_flow.GreeZoneOptionsFlow()
    flow.config_entry = entry
    flow.hass = Hass()

    form = await flow.async_step_init()
    assert form["type"] == "form" and form["step_id"] == "init"
    fields = {marker.schema: marker for marker in form["data_schema"]}
    assert list(fields) == [
        "setpoint_memory",
        *(f"zone_{n}_{field}" for n in range(1, 5) for field in ("sensor", "offset")),
        "auto_calibration",
        "forget_calibration",
    ]
    assert fields["setpoint_memory"].default is False
    assert fields["auto_calibration"].default is False   # off unless it is turned on
    assert fields["forget_calibration"].default is False
    assert fields["zone_2_sensor"].description == {"suggested_value": MASTER}
    assert fields["zone_2_sensor"].default is None      # so the field can be emptied
    assert fields["zone_2_offset"].default == -0.4
    assert fields["zone_1_sensor"].description == {"suggested_value": None}
    assert fields["zone_1_offset"].default == 0.0
    assert form["description_placeholders"] == {"zones": "- Zone 1: z01\n- Zone 2: z02\n- Zone 3: z03\n- Zone 4: z04"}

    # Zone 2's sensor emptied, zone 3 linked, zone 4 has an offset but no sensor.
    result = await flow.async_step_init(
        {
            "setpoint_memory": False,
            "zone_1_offset": 0.0,
            "zone_2_offset": -0.4,
            "zone_3_sensor": "sensor.alex",
            "zone_3_offset": 0.30000000000000004,
            "zone_4_offset": 1.0,
            "auto_calibration": True,
            "forget_calibration": False,
        }
    )
    assert result == {
        "type": "create_entry",
        "data": {
            "setpoint_memory": False,
            "auto_calibration": True,
            "zone_sensors": {"z03": {"sensor": "sensor.alex", "offset": 0.3}},
        },
    }
    entry.options = result["data"]
    form = await flow.async_step_init()
    assert {marker.schema: marker for marker in form["data_schema"]}["auto_calibration"].default is True

    # An install from before this option: only the memory option, default on.
    entry.options = {}
    form = await flow.async_step_init()
    fields = {marker.schema: marker for marker in form["data_schema"]}
    assert fields["setpoint_memory"].default is True
    result = await flow.async_step_init({"setpoint_memory": True, **{f"zone_{n}_offset": 0.0 for n in range(1, 5)}})
    assert result["data"] == {"setpoint_memory": True, "auto_calibration": False, "zone_sensors": {}}


def test_options_flow():
    asyncio.run(options_flow())


CALIBRATING = {"auto_calibration": True}


def learned(sensor, samples=HEAT_SAMPLES):
    """What is on disk for a zone that has learned in Heat."""
    return {"sensor": sensor, "heat": [[float(n), sample] for n, sample in enumerate(samples)], "cool": []}


async def heating(links, **kwargs):
    """Like setup, with the system in Heat and every zone at 19 °C."""
    dev, coordinator, hass, entities, zones = await setup(links, mode=2, **kwargs)
    for zone in Z:
        dev.state[zone].update({"StTem": 3, "StFahFlg": 0})
    await base.poll(coordinator, advance=30)
    return dev, coordinator, hass, entities, zones


async def calibration_off():
    """It is off unless it is turned on: nothing is learned, and nothing is written."""
    _, coordinator, hass, _, zones = await heating({"z02": link(MASTER, 0.3)})
    hass.cycles(MASTER, HEAT_CYCLES)
    attributes = zones["z02"].extra_state_attributes
    assert coordinator.calibration.samples("z02", "heat") == []
    assert (attributes["temperature_offset"], attributes["offset_source"]) == (0.3, "manual")
    assert attributes["calibration"] == NOTHING_LEARNED
    assert FakeStore.disk == {} and coordinator._calibration_store.pending is None
    await gree_zone.async_unload_entry(hass, coordinator.entry)
    assert FakeStore.disk == {}                        # not even an empty file

    # What was learned while it was on is kept and shown, but not used and not added to.
    stored = {"last_mode": "heat", "zones": {"z02": learned(MASTER)}}
    _, coordinator, hass, _, zones = await heating({"z02": link(MASTER, 0.3)}, stored=stored)
    hass.cycles(MASTER, HEAT_CYCLES)
    attributes = zones["z02"].extra_state_attributes
    assert (attributes["temperature_offset"], attributes["offset_source"]) == (0.3, "manual")
    assert attributes["calibration"]["heat"] == {"offset": -1.5, "samples": 4}
    assert zones["z02"].current_temperature == 22.0    # 21.7 + 0.3
    assert FakeStore.disk == {STORE_KEY: stored} and coordinator._calibration_store.pending is None


def test_calibration_is_off_by_default():
    asyncio.run(calibration_off())


async def calibration_learns():
    """The sensor cycles around 20.5 with the zone at 19 in Heat: it reads 1.5 too much."""
    links = {"z02": link(MASTER, 0.3), "z03": link("sensor.alex")}
    _, coordinator, hass, _, zones = await heating(links, options=CALIBRATING)
    master, calibration, store = zones["z02"], coordinator.calibration, coordinator._calibration_store
    store.fire()                                       # the mode it regulates in is saved
    assert FakeStore.disk == {STORE_KEY: {"last_mode": "heat", "zones": {}}}
    after = hass.cycles(MASTER, HEAT_CYCLES[:2])
    assert [sample for _, sample in calibration.samples("z02", "heat")] == HEAT_SAMPLES[:2]
    attributes = master.extra_state_attributes       # two cycles are not enough yet
    assert (attributes["temperature_offset"], attributes["offset_source"]) == (0.3, "manual")
    assert attributes["calibration"]["heat"] == {"offset": None, "samples": 2}
    assert master.current_temperature == 21.9          # 21.6 + 0.3

    hass.cycles(MASTER, HEAT_CYCLES[2:], start=after)
    assert [sample for _, sample in calibration.samples("z02", "heat")] == HEAT_SAMPLES
    assert master.extra_state_attributes == {
        "temperature_sensor": MASTER,
        "sensor_temperature": 21.7,
        "temperature_offset": -1.5,
        "offset_source": "learned",
        "calibration": {"heat": {"offset": -1.5, "samples": 4}, "cool": {"offset": None, "samples": 0}},
    }
    assert master.current_temperature == 20.2          # 21.7 - 1.5
    assert master.writes == 12                         # every reading is shown at once
    # The other zone has its own sensor and its own calibration.
    assert zones["z03"].extra_state_attributes["calibration"] == NOTHING_LEARNED
    assert not hasattr(master, "hvac_action")          # still not made up

    # It is saved, with the sensor the samples belong to and the mode of the system.
    assert FakeStore.disk[STORE_KEY]["zones"] == {} and store.pending is not None
    store.fire()
    assert FakeStore.disk[STORE_KEY]["last_mode"] == "heat"
    assert list(FakeStore.disk[STORE_KEY]["zones"]) == ["z02"]
    saved = FakeStore.disk[STORE_KEY]["zones"]["z02"]
    assert saved["sensor"] == MASTER and saved["cool"] == []
    assert [sample for _, sample in saved["heat"]] == HEAT_SAMPLES
    assert [when for when, _ in saved["heat"]] == [1800.0, 3600.0, 7200.0, 9000.0]


def test_calibration_learns_from_the_cycles_of_the_sensor():
    asyncio.run(calibration_learns())


async def calibration_fahrenheit():
    """The calibration works in °C, whatever the controller and the sensor are in."""
    _, coordinator, hass, _, zones = await heating({"z02": link(MASTER)}, options=CALIBRATING, unit=1)
    master = zones["z02"]
    assert master.target_temperature == 66             # 18.89 °C
    hass.cycles(MASTER, [(66.0, 71.6)] * 3, unit="°F")  # 18.89 -> 22.0 °C
    assert [sample for _, sample in coordinator.calibration.samples("z02", "heat")] == [-1.555] * 3
    attributes = master.extra_state_attributes
    assert attributes["sensor_temperature"] == 70.6    # in the entity's unit
    assert (attributes["temperature_offset"], attributes["offset_source"]) == (-1.6, "learned")  # in °C
    assert master.current_temperature == 67.72         # 1.6 °C less is 2.88 °F less


def test_calibration_with_the_controller_in_fahrenheit():
    asyncio.run(calibration_fahrenheit())


async def calibration_resets():
    """Whatever changes what the zone is doing starts a cycle afresh. The samples stay."""

    async def nothing(dev, coordinator, hass, master, when):
        pass

    async def target_from_home_assistant(dev, coordinator, hass, master, when):
        await master.async_set_temperature(temperature=20)
        await master.async_set_temperature(temperature=19)

    def on_the_panel(target, column, value):
        async def change(dev, coordinator, hass, master, when):
            before = dev.state[target][column]
            for now in (value, before):
                dev.state[target][column] = now
                await base.poll(coordinator, advance=30)

        return change

    async def zone_from_home_assistant(dev, coordinator, hass, master, when):
        await master.async_turn_off()
        await master.async_turn_on()

    async def sensor_unavailable(dev, coordinator, hass, master, when):
        hass.report(MASTER, "unavailable", when)

    changes = {
        "nothing": nothing,
        "the target, from Home Assistant": target_from_home_assistant,
        "the target, on the panel": on_the_panel("z02", "StTem", 5),
        "the zone closed, from Home Assistant": zone_from_home_assistant,
        "the zone closed, on the panel": on_the_panel("z02", "Pow", 0),
        "the mode": on_the_panel(AC, "Mod", 1),
        "the system off": on_the_panel(AC, "Pow", 0),
        "the unit": on_the_panel(AC, "TemUnit", 1),
        "the sensor unavailable": sensor_unavailable,
    }
    for name, change in changes.items():
        dev, coordinator, hass, _, zones = await heating({"z02": link(MASTER)}, options=CALIBRATING)
        when = hass.cycles(MASTER, HEAT_CYCLES[:3])
        assert len(coordinator.calibration.samples("z02", "heat")) == 3, name
        hass.report(MASTER, 22.0, when)
        hass.report(MASTER, 19.0, when + 900)          # a trough: the start of a cycle
        await change(dev, coordinator, hass, zones["z02"], when + 1000)
        hass.report(MASTER, 22.1, when + 1800)         # the peak after it
        hass.report(MASTER, 21.5, when + 2700)
        samples = [sample for _, sample in coordinator.calibration.samples("z02", "heat")]
        # Only an undisturbed cycle gives its sample.
        assert samples == HEAT_SAMPLES[:3] + ([-1.55] if change is nothing else []), name
        assert coordinator.calibration.offset("z02", "heat") == -1.5, name


def test_a_change_starts_a_cycle_afresh():
    asyncio.run(calibration_resets())


async def calibration_paused():
    """Two more things that start a cycle afresh, each next to an undisturbed cycle."""

    async def unit_there_and_back(dev, coordinator):
        for unit in (1, 0):
            dev.state[AC]["TemUnit"] = unit
            await base.poll(coordinator, advance=30)

    async def learning_off_and_on(dev, coordinator):
        for learning in (False, True):
            coordinator.entry.options = {**coordinator.entry.options, "auto_calibration": learning}
            await base.poll(coordinator, advance=30)

    for change, samples in ((None, [-0.55]), (unit_there_and_back, []), (learning_off_and_on, [])):
        dev, coordinator, hass, _, _ = await heating({"z02": link(MASTER)}, options=CALIBRATING)
        # 20 °C is 68 °F: the zone's target is the same in both units.
        dev.state["z02"].update({"StTem": 4, "StFahFlg": 0})
        await base.poll(coordinator, advance=30)
        hass.report(MASTER, 22.0, 0)
        hass.report(MASTER, 19.0, 900)                 # a trough: the start of a cycle
        if change is not None:
            await change(dev, coordinator)
        hass.report(MASTER, 22.1, 1800)
        hass.report(MASTER, 21.5, 2700)
        assert [sample for _, sample in coordinator.calibration.samples("z02", "heat")] == samples, change


def test_the_unit_and_the_option_start_a_cycle_afresh():
    asyncio.run(calibration_paused())


async def calibration_always_open():
    """The always-open zone's damper follows the other zones while one of them is open."""
    links = {"z01": link("sensor.down"), "z02": link(MASTER)}
    dev, coordinator, hass, _, _ = await heating(links, options=CALIBRATING)
    calibration = coordinator.calibration
    when = hass.cycles("sensor.down", HEAT_CYCLES)
    hass.cycles(MASTER, HEAT_CYCLES)
    assert calibration.samples("z01", "heat") == [] and calibration.offset("z02", "heat") == -1.5

    for zone in Z[1:-1]:                               # all but one of the others closed
        dev.state[zone]["Pow"] = 0
    await base.poll(coordinator, advance=30)
    when = hass.cycles("sensor.down", HEAT_CYCLES, start=when)
    assert calibration.samples("z01", "heat") == []

    dev.state[Z[-1]]["Pow"] = 0                        # every other zone is closed
    await base.poll(coordinator, advance=30)
    when = hass.cycles("sensor.down", HEAT_CYCLES, start=when)
    assert calibration.offset("z01", "heat") == -1.5
    hass.cycles(MASTER, HEAT_CYCLES, start=when)       # a closed zone does not learn
    assert len(calibration.samples("z02", "heat")) == 4

    dev.state["z03"]["Pow"] = 1                        # and one opens again
    await base.poll(coordinator, advance=30)
    hass.cycles("sensor.down", HEAT_CYCLES, start=when)
    assert len(calibration.samples("z01", "heat")) == 4


def test_the_always_open_zone_learns_while_the_others_are_closed():
    asyncio.run(calibration_always_open())


async def calibration_other_sensor():
    """Samples belong to a zone's sensor. With another sensor, or none, they are dropped."""
    stored = {
        "last_mode": "heat",
        "zones": {"z02": learned("sensor.old"), "z03": learned("sensor.alex"), "z04": learned("sensor.office")},
    }
    links = {"z02": link(MASTER), "z03": link("sensor.alex")}
    for options in (CALIBRATING, None):                # also while nothing is learned
        _, coordinator, _, _, zones = await heating(links, options=options, stored=stored)
        calibration = coordinator.calibration
        assert calibration.samples("z02", "heat") == [] and calibration.samples("z04", "heat") == []
        assert calibration.offset("z03", "heat") == -1.5
        assert zones["z02"].extra_state_attributes["calibration"] == NOTHING_LEARNED
        coordinator._calibration_store.fire()
        assert FakeStore.disk == {STORE_KEY: {"last_mode": "heat", "zones": {"z03": learned("sensor.alex")}}}

    # The same sensors as before: nothing is dropped, and nothing is written.
    _, coordinator, _, _, _ = await heating({"z03": link("sensor.alex")}, stored={"zones": {"z03": learned("sensor.alex")}})
    assert coordinator._calibration_store.pending is None
    assert coordinator.calibration.offset("z03", "heat") == -1.5


def test_another_sensor_drops_what_was_learned():
    asyncio.run(calibration_other_sensor())


async def calibration_stored():
    """Unloading writes at once what a delayed save had not written yet; a reload reads it back."""
    _, coordinator, hass, _, _ = await heating({"z02": link(MASTER)}, options=CALIBRATING)
    hass.cycles(MASTER, HEAT_CYCLES)
    assert FakeStore.disk == {}
    assert await gree_zone.async_unload_entry(hass, coordinator.entry) is True
    assert hass.data["gree_zone"] == {}
    on_disk = FakeStore.disk[STORE_KEY]
    assert on_disk["last_mode"] == "heat" and [sample for _, sample in on_disk["zones"]["z02"]["heat"]] == HEAT_SAMPLES
    assert coordinator._calibration_store.pending is None

    # After a restart, with the system in Dry: the offset of Heat, the last mode it regulated in.
    _, coordinator, hass, _, zones = await setup({"z02": link(MASTER)}, options=CALIBRATING, stored=on_disk, mode=3)
    assert coordinator.calibration.as_dict() == on_disk
    attributes = zones["z02"].extra_state_attributes
    assert (attributes["temperature_offset"], attributes["offset_source"]) == (-1.5, "learned")
    assert coordinator._calibration_store.pending is None  # nothing new to write
    await gree_zone.async_unload_entry(hass, coordinator.entry)
    assert FakeStore.disk == {STORE_KEY: on_disk}

    # Removing the controller removes what was learned.
    await gree_zone.async_remove_entry(hass, coordinator.entry)
    assert FakeStore.disk == {}


def test_calibration_is_stored():
    asyncio.run(calibration_stored())


async def applied_offset():
    """The learned offset of the mode the system regulates in, or last did. Else the manual one."""
    stored = {"last_mode": "cool", "zones": {"z02": learned(MASTER)}}  # Heat is learned, Cool is not
    dev, coordinator, hass, _, zones = await setup({"z02": link(MASTER, 0.3)}, options=CALIBRATING, stored=stored, mode=3)
    hass.sensors[MASTER] = State("21.5")
    master = zones["z02"]

    def applied():
        attributes = master.extra_state_attributes
        return attributes["temperature_offset"], attributes["offset_source"], master.current_temperature

    async def panel(**values):
        dev.state[AC].update(values)
        await base.poll(coordinator, advance=30)

    manual, heat = (0.3, "manual", 21.8), (-1.5, "learned", 20.0)
    assert applied() == manual                          # Dry, and Cool was the last
    await panel(Mod=2)
    assert applied() == heat                            # Heat
    await panel(Pow=0)
    assert applied() == heat                            # off: Heat was the last
    await panel(Pow=1, Mod=3)
    assert applied() == heat                            # Dry: still Heat
    await panel(Mod=4)
    assert applied() == heat                            # Fan
    await panel(Mod=1)
    assert applied() == manual                          # Cool: not the offset of Heat
    await panel(Pow=0)
    assert applied() == manual                          # off: Cool was the last
    await panel(Mod=2)
    assert applied() == manual                          # set to Heat, but it does not run
    await panel(Pow=1)
    assert applied() == heat
    assert master.extra_state_attributes["calibration"]["heat"] == {"offset": -1.5, "samples": 4}

    # The last mode is kept over a restart.
    coordinator._calibration_store.fire()
    assert FakeStore.disk[STORE_KEY]["last_mode"] == "heat"

    # Learning turned off: the manual offset, whatever was learned.
    coordinator.entry.options = {**coordinator.entry.options, "auto_calibration": False}
    assert applied() == manual
    await panel(Mod=1)                                  # the mode is still followed,
    coordinator.entry.options = {**coordinator.entry.options, "auto_calibration": True}
    assert applied() == manual                          # so this is Cool
    assert coordinator._calibration_store.pending is None  # but not written while it is off


def test_which_offset_is_applied():
    asyncio.run(applied_offset())


async def forgetting():
    """The box in the options: it drops what was learned, now, and is not kept as an option."""
    stored = {"last_mode": "heat", "zones": {"z02": learned(MASTER), "z03": learned("sensor.alex")}}
    links = {"z02": link(MASTER), "z03": link("sensor.alex")}
    _, coordinator, hass, _, zones = await heating(links, options=CALIBRATING, stored=stored)
    flow = config_flow.GreeZoneOptionsFlow()
    flow.config_entry, flow.hass = coordinator.entry, hass
    answers = {
        "setpoint_memory": True,
        "auto_calibration": True,
        "zone_2_sensor": MASTER,
        "zone_3_sensor": "sensor.alex",
        "forget_calibration": False,
    }
    result = await flow.async_step_init(answers)
    assert coordinator.calibration.offset("z02", "heat") == -1.5
    assert FakeStore.disk == {STORE_KEY: stored}

    result = await flow.async_step_init({**answers, "forget_calibration": True})
    assert result["data"] == {
        "setpoint_memory": True,
        "auto_calibration": True,
        "zone_sensors": {"z02": link(MASTER), "z03": link("sensor.alex")},
    }
    assert zones["z02"].extra_state_attributes["calibration"] == NOTHING_LEARNED
    assert zones["z03"].extra_state_attributes["offset_source"] == "manual"
    # Written at once: a reload that follows reads it back before a delayed save.
    assert FakeStore.disk == {STORE_KEY: {"last_mode": "heat", "zones": {}}}
    assert coordinator._calibration_store.pending is None
    # It learns again from there.
    hass.cycles(MASTER, HEAT_CYCLES)
    assert coordinator.calibration.offset("z02", "heat") == -1.5

    # An entry that is not loaded has nothing to forget.
    flow.hass = Hass()
    await flow.async_step_init({**answers, "forget_calibration": True})


def test_forgetting_what_was_learned():
    asyncio.run(forgetting())


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_") and callable(test):
            test()
    print("ALL PASSED")
