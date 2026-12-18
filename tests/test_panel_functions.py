"""The wall panel's functions: Quiet, X-Fan, Save and its limits, and I-Demand.

Uses the simulated controller and the Home Assistant stubs of
test_setpoint_memory.py. What the fake does follows what the real controller
did on 2026-12-18 (docs/PROTOCOL.md, Panel functions).
"""
import asyncio

# First: it puts the Home Assistant stubs and custom_components in place
from test_setpoint_memory import AC, Z, Entry, FakeController, Refused, coord, poll

from gree_zone.const import AC_COLS, MAX_COLS_PER_REQUEST  # noqa: I001

COOL, HEAT, DRY, FAN, AUTO = 1, 2, 3, 4, 5


class PanelController(FakeController):
    """Adds the panel functions, and records every command."""

    def __init__(self):
        super().__init__()
        self.state[AC].update(
            {
                "Quier": 0, "Dry": 0, "EnSvSt": 0, "Demand": 0, "OMod": 0, "LowDeHumi": 0,
                "CoolSvStTemMin": 0, "CSvStTemMinFlg": 0, "HeatSvStTemMax": 0, "HSvStTemMaxFlg": 0,
            }
        )
        self.commands = []
        self.real = None  # the zone setpoints I-Demand puts back

    async def status(self, target, cols):
        res = await super().status(target, cols)
        if target == self.mac and "Demand" in cols:  # the gateway mirrors Demand too
            res["Demand"] = self.state[AC]["Demand"]
        return res

    async def command(self, target, values):
        self.commands.append((target, list(values.items())))
        await super().command(target, values)

    def panel_i_demand(self, on, restore=True):
        """I-Demand on the panel: every zone to 27 °C in Cool, and back when off."""
        self.state[AC]["Demand"] = int(on)
        if on:
            self.real = {z: dict(self.state[z]) for z in Z}
            for z in Z:
                self.state[z].update({"StTem": 11, "StFahFlg": 0})
        elif restore:
            for z in Z:
                self.state[z].update({k: self.real[z][k] for k in ("StTem", "StFahFlg")})


def raws(slot):
    return {z: setpoint["StTem"] for z, setpoint in slot.items()}


async def started(dev=None):
    dev = dev or PanelController()
    c = coord.GreeZoneCoordinator(object(), Entry(), dev)
    await c.async_load_memory()
    await poll(c)
    await poll(c, advance=25)
    return dev, c


def test_the_ac_unit_is_read_in_one_request():
    assert len(AC_COLS) <= MAX_COLS_PER_REQUEST, AC_COLS
    for col in ("Quier", "Dry", "EnSvSt", "CoolSvStTemMin", "HeatSvStTemMax", "Demand", "OMod", "LowDeHumi"):
        assert col in AC_COLS, col


async def i_demand():
    dev, c = await started()
    cool = raws(c.setpoint_memory["1"])
    assert cool == dict(zip(Z, [3, 4, 2, 4])), c.setpoint_memory

    dev.panel_i_demand(True)                    # every zone to 27 °C
    await poll(c, advance=10)
    await poll(c, advance=25)
    assert raws(c.setpoint_memory["1"]) == cool, "learned the 27 °C of I-Demand"
    assert c.data["z02"]["StTem"] == 11         # but shown, it is what the controller does

    try:
        await c.async_set_setpoint("z02", 22)
    except Refused as err:
        assert err.translation_key == "i_demand_sets_setpoints", err.translation_key
        assert err.translation_placeholders == {"zone": "z02"}
    else:
        raise AssertionError("a setpoint was sent while I-Demand is on")

    # The panel lets I-Demand go before the setpoints come back: not learned either
    dev.panel_i_demand(False, restore=False)
    await poll(c, advance=10)
    assert raws(c.setpoint_memory["1"]) == cool, c.setpoint_memory
    dev.panel_i_demand(False)
    await poll(c, advance=10)
    await poll(c, advance=10)
    assert raws(c.setpoint_memory["1"]) == cool, c.setpoint_memory
    dev.state["z03"]["StTem"] = 6               # a real change afterwards is learned
    await poll(c, advance=10)
    assert c.setpoint_memory["1"]["z03"]["StTem"] == 6, c.setpoint_memory


async def i_demand_then_mode_change():
    """A mode change from HA while I-Demand is on does not snapshot the 27 °C."""
    dev, c = await started()
    dev.panel_i_demand(True)
    await poll(c, advance=10)
    await c.async_set_mode(HEAT)
    assert raws(c.setpoint_memory["1"]) == dict(zip(Z, [3, 4, 2, 4])), c.setpoint_memory


def test_i_demand():
    asyncio.run(i_demand())


def test_i_demand_then_mode_change():
    asyncio.run(i_demand_then_mode_change())


async def quiet_and_turbo():
    dev, c = await started()
    dev.state[AC]["WdSpd"] = 6                  # Turbo
    await poll(c, advance=10)
    dev.commands.clear()
    await c.async_set_quiet(True)               # the controller refuses Quiet in Turbo
    assert dev.commands == [(AC, [("WdSpd", 5), ("Quier", 1)])], dev.commands
    assert (dev.state[AC]["WdSpd"], dev.state[AC]["Quier"]) == (5, 1)

    await poll(c, advance=25)
    dev.commands.clear()
    await c.async_set_fan_speed(3)              # another speed keeps Quiet
    assert dev.commands == [(AC, [("WdSpd", 3)])], dev.commands
    await poll(c, advance=25)
    dev.commands.clear()
    await c.async_set_fan_speed(6)              # Turbo turns it off, as on the panel
    assert dev.commands == [(AC, [("Quier", 0), ("WdSpd", 6)])], dev.commands

    await poll(c, advance=25)
    dev.state[AC]["WdSpd"] = 2
    await poll(c, advance=10)
    dev.commands.clear()
    await c.async_set_quiet(True)               # outside Turbo only Quiet goes out
    await c.async_set_quiet(False)
    assert dev.commands == [(AC, [("Quier", 1)]), (AC, [("Quier", 0)])], dev.commands


def test_quiet_and_turbo():
    asyncio.run(quiet_and_turbo())


async def function_modes():
    dev, c = await started()
    seen = {}
    for mode in (COOL, HEAT, DRY, FAN, AUTO):
        dev.state[AC]["Mod"] = mode
        await poll(c, advance=10)
        seen[mode] = (
            c.function_available("Quier"),
            c.function_available("Dry"),
            c.function_available("EnSvSt"),
        )
    assert seen == {
        COOL: (True, True, True),
        HEAT: (True, False, True),
        DRY: (False, True, True),
        FAN: (False, False, True),
        AUTO: (False, False, False),            # Save turned on in Auto leaves Auto
    }, seen


async def save_and_auto():
    """With Save on, the controller refuses Auto, so it is not offered."""
    dev, c = await started()
    assert c.auto_available
    dev.state[AC]["EnSvSt"] = 1
    await poll(c, advance=10)
    assert not c.auto_available
    for mode in (HEAT, DRY, FAN):                # Save stays on through mode changes
        dev.state[AC]["Mod"] = mode
        await poll(c, advance=10)
        assert not c.auto_available, mode


def test_save_and_auto():
    asyncio.run(save_and_auto())


def test_function_modes():
    asyncio.run(function_modes())


async def save_limits():
    dev, c = await started()
    assert c.setpoint_range() == (16, 30)
    assert c.save_limit(coord.SAVE_COOL_LIMIT) == 16

    await c.async_set_save_limit(coord.SAVE_COOL_LIMIT, 24)
    assert (dev.state[AC]["CoolSvStTemMin"], dev.state[AC]["CSvStTemMinFlg"]) == (8, 0)
    await c.async_set_save_limit(coord.SAVE_HEAT_LIMIT, 20)
    assert (dev.state[AC]["HeatSvStTemMax"], dev.state[AC]["HSvStTemMaxFlg"]) == (4, 0)
    await poll(c, advance=25)
    assert c.save_limit(coord.SAVE_COOL_LIMIT) == 24
    assert c.setpoint_range() == (16, 30), "Save is off: the limits do nothing"

    dev.state[AC]["EnSvSt"] = 1
    await poll(c, advance=10)
    assert c.setpoint_range() == (24, 30)       # Cool: no lower than the cool limit
    dev.state[AC]["Mod"] = HEAT
    await poll(c, advance=10)
    assert c.setpoint_range() == (16, 20)       # Heat: no higher than the heat limit
    dev.state[AC]["Mod"] = DRY
    await poll(c, advance=10)
    assert c.setpoint_range() == (16, 30)

    dev.state[AC]["TemUnit"] = 1                # °F: the same columns, read in °F
    dev.state[AC]["Mod"] = COOL
    await poll(c, advance=10)
    assert c.save_limit(coord.SAVE_COOL_LIMIT) == 75
    assert c.setpoint_range() == (75, 86), c.setpoint_range()
    await c.async_set_save_limit(coord.SAVE_COOL_LIMIT, 72)
    assert (dev.state[AC]["CoolSvStTemMin"], dev.state[AC]["CSvStTemMinFlg"]) == (6, 1)


def test_save_limits():
    asyncio.run(save_limits())


if __name__ == "__main__":
    test_the_ac_unit_is_read_in_one_request()
    test_i_demand()
    test_i_demand_then_mode_change()
    test_quiet_and_turbo()
    test_function_modes()
    test_save_and_auto()
    test_save_limits()
    print("ALL PASSED")
