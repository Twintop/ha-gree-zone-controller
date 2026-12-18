"""Constants for the Gree Zone Controller integration."""
from __future__ import annotations

DOMAIN = "gree_zone"
PLATFORMS = ["binary_sensor", "climate", "number", "select", "switch"]

PORT = 7000
GENERIC_KEY = b"a3K8Bx%2r8Y7#xDh"
# The WiFi module drops (or reboots on) requests with much more than 20 columns.
MAX_COLS_PER_REQUEST = 20
SCAN_INTERVAL_SECONDS = 10

CONF_MAC = "mac"
CONF_KEY = "key"
CONF_AC_UNIT = "ac_unit"
CONF_ZONES = "zones"  # list of {"mac": ..., "name": ..., "always_on": bool}

# Option: learn the zone setpoints per mode and set them again on a mode change
# from Home Assistant, like the wall panel does.
CONF_SETPOINT_MEMORY = "setpoint_memory"
DEFAULT_SETPOINT_MEMORY = True

# Functions of the wall panel, on the AC unit (docs/PROTOCOL.md, Panel
# functions). The names are the firmware's own, typos included. Each is 1 when
# on. Quiet, X-Fan, Save and the Save limits can be set over WiFi. I-Demand,
# Holiday and Low Temperature Dry can only be read: a value written over WiFi
# is put back by the panel within a few seconds.
COL_QUIET = "Quier"
COL_XFAN = "Dry"
COL_SAVE = "EnSvSt"
# The Save limits are encoded like the zone setpoints, see temperature.py: in
# Cool a zone goes no lower than the cool limit, in Heat no higher than the
# heat limit.
SAVE_COOL_LIMIT = ("CoolSvStTemMin", "CSvStTemMinFlg")
SAVE_HEAT_LIMIT = ("HeatSvStTemMax", "HSvStTemMaxFlg")
COL_I_DEMAND = "Demand"
COL_HOLIDAY = "OMod"
COL_LOW_TEMP_DRY = "LowDeHumi"

# Field names come from the WiFi module firmware (U-W05SA v1.27) column table.
# TemUnit is the unit of the controller and the wall panel: 0 °C, 1 °F.
AC_COLS = [
    "Pow",
    "Mod",
    "WdSpd",
    "AllErr",
    "TemUnit",
    COL_QUIET,
    COL_XFAN,
    COL_SAVE,
    *SAVE_COOL_LIMIT,
    *SAVE_HEAT_LIMIT,
    COL_I_DEMAND,
    COL_HOLIDAY,
    COL_LOW_TEMP_DRY,
]
# Setpoints come from the gateway's StTem1..8 and StFahFlg1..8, see
# temperature.py for how StTem and its bit encode °C and °F.
ZONE_COLS = ["Pow"]

# The AC unit is the sub-unit whose MAC ends in 00, the others are the zones.
AC_UNIT_SUFFIX = "00"

# Mod values of this controller (not the usual Gree numbering).
MODE_COOL = 1
MODE_HEAT = 2
MODE_DRY = 3
MODE_FAN = 4
# In Auto the controller sets every zone's setpoint itself (20 °C to heat,
# 25 °C to cool) and overwrites a setpoint sent meanwhile within about 20 s, so
# zone setpoints are neither set nor remembered in Auto.
MODE_AUTO = 5

# WdSpd values with a rule of their own. Dry runs the fan at Low only: the
# controller puts any other speed back. Turbo and Quiet exclude each other.
FAN_LOW = 1
FAN_HIGH = 5
FAN_TURBO = 6

# The modes in which a function can be used. Outside them its entity is
# unavailable. From the wall panel and from writes over WiFi (2026-12-18): the
# panel greys Quiet out in Dry and Fan, and X-Fan in Fan; the controller puts
# X-Fan back in Heat. Save and Auto exclude each other: with Save on the
# controller refuses Auto, and Save turned on in Auto makes it leave Auto.
FUNCTION_MODES: dict[str, set[int]] = {
    COL_QUIET: {MODE_COOL, MODE_HEAT},
    COL_XFAN: {MODE_COOL, MODE_DRY},
    COL_SAVE: {MODE_COOL, MODE_HEAT, MODE_DRY, MODE_FAN},
}
