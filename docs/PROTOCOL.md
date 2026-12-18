# Gree LE60-13/GH zone controller — protocol notes

Everything here was worked out against a real system: zone control interface
LE60-13/GH, wall panel, four RF remote/sensors LE60-13/C1, WiFi module
ME31-00/C13 running firmware code `362001062617` v1.27 (`U-W05SAV1.27.bin`).

## Transport

Standard Gree WiFi LAN protocol: JSON over UDP port 7000, payloads AES-128-ECB
encrypted (PKCS7), base64 in a `pack` field.

* Discovery: send `{"t":"scan"}`; the reply `pack` is encrypted with the generic
  key `a3K8Bx%2r8Y7#xDh` and contains
  `{"t":"dev","mid":"50","name":"GR-ZCntrlr_5000_02_xxxx_EC","ver":"V1.2.1","mac":"<12 hex>","subCnt":5,...}`.
  `subCnt > 0` marks a gateway.
  Note: **the reply has no `cid` field** (most Gree units send one). Clients that
  require it fail to discover this device.
* Bind: `{"mac":<mac>,"t":"bind","uid":0}` with the generic key, outer `"i":1`;
  reply `{"t":"bindOk","key":"<16 chars>"}`. The key is stable across binds and
  module reboots.
* Everything else is encrypted with the device key, outer
  `{"cid":"app","i":0,"pack":...,"t":"pack","tcid":<gateway mac>,"uid":0}`.

## Sub-units

Only the legacy **`subDev`** form of the sub-unit list works on this module
(the `subList` forms used by VRF gateways get no reply):

```json
{"cid":"<mac>","i":0,"mac":"<mac>","t":"subDev"}
```
reply:
```json
{"t":"subList","c":5,"list":[
  {"mac":"<mac>00","mid":"5000","name":"zone"},   // the ducted AC unit
  {"mac":"<mac>01","mid":"5001","name":"zone"},   // zone 1
  ... up to <mac>08
]}
```

* Status of a sub-unit: `{"cols":[...],"mac":"<sub mac>","t":"status"}` → `{"t":"dat","mac":"<sub mac>","cols":[...],"dat":[...]}`.
  Only the columns the module knows are returned.
* Command to a sub-unit: `{"opt":[...],"p":[...],"t":"cmd","sub":"<sub mac>"}` → `{"t":"res","r":200,...}`.
* Status of the gateway itself: `"mac":"<gateway mac>"`.
* Every sub-unit answers the info columns (`name`, `mid`, `hid`, `host`, `ver`) with
  the **controller's** values (`name` = `GR-ZCntrlr_…`, `mid` = `3017`), so only the
  sub-device list (`5000` AC unit, `5001` zone) or the MAC suffix (`00` = AC unit)
  tells them apart. The integration uses the suffix. The name, the model ids and
  the suffix are all fixed in the module firmware (v1.21, v1.27 and v1.28).
* No sub-unit answers `SetTem`, `TemRec`, `TemUn` or `Add0.5`. The AC unit and the
  gateway answer `StTem` and `StFahFlg` too, always 0.

## ⚠ Request size limit

**Keep every request at ≤ 20 columns.** (A careful probe — the one in the
`gree_custom` 5.0 integration — measures the real limit as 29: 30 columns return an
empty result.) With ~30 columns the module answers
with an empty list; with ~40+ it stops answering and **reboots** (its `time`
column resets to `2020-01-01 00:00:00`). Repeated reboots left it without a cloud
connection, which made the Gree+ app show the device "Off-line". The module
also copes poorly with bursts — space requests a few hundred ms apart.

## Columns that matter

| Where | Column | Meaning |
| --- | --- | --- |
| sub `00` (AC) | `Pow` | **whole-system power** (the panel's ON/OFF button). Zones keep their own `Pow` while it is off. |
| sub `00`, gateway, zones | `Mod` | mode — **1 Cool, 2 Heat, 3 Dry, 4 Fan, 5 Auto** (not the usual Gree 0 Auto … 4 Heat) |
| sub `00`, gateway, zones | `WdSpd` | fan — 0 Auto, 1 Low, 2 Med-Low, 3 Medium, 4 Med-High, 5 High, **6 Turbo** (Cool/Heat only). Dry forces 1. |
| sub `00` | `AllErr` | error flag |
| zone sub `0N` | `Pow` | zone open (1) / closed (0) |
| zone sub `0N` | `StTem` | zone setpoint, **°C − 16** (0 = 16 °C … 14 = 30 °C). Writable. |
| zone sub `0N` | `StFahFlg` | the setpoint's bit: the half degree in °C, and in °F which of two values. Writable; always write it with `StTem`, see below. |
| gateway | `StTem1`…`StTem8` | the same setpoints, all zones in one read (mirrors each zone's `StTem`) |
| gateway | `StFahFlg1`…`StFahFlg8` | each zone's bit (mirrors each zone's `StFahFlg`) |
| gateway | `Mod` + `StTem1..N` + `StFahFlg1..N` | read together for a consistent mode/setpoint snapshot |
| sub `00`, gateway, zones | `TemUnit` | unit of the controller and the wall panel: 0 °C, 1 °F. Write it to sub `00`; everything follows. |

The gateway's own `Pow` reads 0 while the system runs; it is not the system power.

### Full column table (firmware v1.27)

From the module firmware (`tools/firmware_fields.py`). The same table is in
v1.21 (subset) and v1.28 (identical).

```
Pow Mod StTem WdSpd EnSvSt StFahFlg HeatSvStTemMax CoolSvStTemMin TemUnit Dry OMod
Quier LowDeHumi HSvStTemMaxFlg CSvStTemMinFlg ColdMod ErWdVlv ErVavle RmType RmNum
WdVlvAllOnNum IndoorType AllErr Dred VavleAllOn Demand InProtocol NoD MasterPow
EnWdVlv1..8 StTem1..8 StFahFlg1..8 RmType1..8 RmNum1..8 EnValve1..8
IntProVer MainConProVer SubConProVer Tcloud AppTimer ElcErg ElcGear Elc1Kwh
AutoUpdate AutoComnCloud apssid appsw time lat lon mid country hid mac ver
HidSvrVer InHid InHidSvrVer
```

Observed values on a 4-zone system: `EnWdVlv1..4 = 1`, `EnValve1..4 = 1`
(5–8 = 0) — zone fitted and enabled, they do not follow the dampers (see
[Zone airflow](#zone-airflow-and-whether-the-unit-is-running)); `RmType1..4` = 1/14/7/8 and `RmNum1..4` = 0/1/0/2 —
the room-name preset and number chosen on the panel; `MasterPow` — the system
power, on the gateway (its own `Pow` stays 0); `IndoorType = 1`;
`InProtocol = 19`. Unused zones report `StTemN = 4`. The functions of the wall
panel (Quiet, X-Fan, Save and its limits, I-Demand, Holiday, Low Temperature
Dry) are in [Wall panel functions](#wall-panel-functions).

`tools/firmware_fields.py` also prints `Jan` … `Dec`: those are the month names
of the C library's date formatting, not columns.

## Temperature unit and the half-degree bit

`StTem` and `StFahFlg` work like `SetTem` and `TemRec` on other Gree units, in
both units (see `custom_components/gree_zone/temperature.py`):

* **°C:** the bit is the half degree. `StTem` 2 with the bit is 18.5 °C: written
  over WiFi, it was still there minutes later and after using the panel. The
  panel only shows whole degrees, so it shows 18.
* **°F:** `StTem` is the °C value rounded to a whole degree, and the bit is set
  when the exact °C value is at or above it. Checked on the panel: 64 °F =
  `StTem` 2 / bit 0, 66 °F = 3/0, 67 °F = 3/1, 70 °F = 5/1, 72 °F = 6/1.
* Writing only `StTem` **keeps the old bit**: `StTem` 6 sent while the bit was
  1 showed 72 °F, not 71. So write both together.
* `TemUnit` switches the unit: written to sub `00` over WiFi, the panel switched
  to °F and back. The setpoints keep their raw values.

## Wall-panel per-mode setpoint memory

The panel stores each zone's setpoint per mode and pushes them to the
controller when the mode is changed **on the panel**. A `Mod` change over WiFi
leaves the setpoints untouched (they carry over into the new mode). The module
exposes no per-mode setpoint fields, so a client that wants panel-like
behaviour must remember setpoints per mode itself — see the integration's
coordinator.

## Auto mode

In Auto (`Mod` 5) the controller sets every zone's `StTem` itself: 20 °C when
it heats and 25 °C when it cools, going by the temperature of the always-open
zone ([issue #1](https://github.com/Twintop/ha-gree-zone-controller/issues/1)).
A setpoint written over WiFi in Auto is accepted and then put back. Seen on
2026-11-25: zones set to 22, 22.5, 19.5 and 21 °C in Auto all read 20 °C again
13–20 s after the last change, and the same happened when all four were set to
22 °C a few minutes later. On entering Auto all zones showed 20 °C (and 25 °C
once). So the integration refuses zone setpoints in Auto, and its per-mode
memory neither learns Auto nor sends anything when switching to it.

## Wall panel functions

Mapped on 2026-12-18: each function was switched on the panel while the AC
unit (`00`), the gateway and the zones were read, and then written over WiFi
to sub `00` while someone watched the panel. The AC unit and the gateway
report each of these columns; the zones report `Demand` and `OMod` too.

| Panel | Column | Values | Modes the panel offers it in | Write over WiFi |
| --- | --- | --- | --- | --- |
| Quiet | `Quier` (sic) | 0 / 1; the panel writes 1 | Cool, Heat (not Dry, Fan) | works |
| X-Fan | `Dry` | 0 / 1 | Cool, Dry (not Fan) | works; put back in Heat |
| Save | `EnSvSt` | 0 / 1 | Cool, Heat, Dry, Fan; not with Auto | works |
| Save cool limit | `CoolSvStTemMin` + `CSvStTemMinFlg` | like `StTem` + bit: 8 = 24 °C | | works |
| Save heat limit | `HeatSvStTemMax` + `HSvStTemMaxFlg` | like `StTem` + bit: 14 = 30 °C | | works |
| I-Demand | `Demand` | 0 / 1 | Cool (not Heat, Dry, Fan) | put back |
| Holiday | `OMod` | 0 / 1 | Heat (not Cool, Dry, Fan) | put back |
| Low Temperature Dry | `LowDeHumi` | 0 / 1 | Dry (not Cool, Heat, Fan) | put back |

"Put back": the write is answered with r 200 and the column reads the new
value for 2–5 s (once up to 12 s), then the panel's own value again, and the
panel never shows the change. Same when sent to the gateway instead of `00`,
or together with `Mod` in one command.

The other way round does not hold: a write that is not put back is not proof
that the panel offers the function in that mode. Written over WiFi and read
8 s later in each mode (scripted, 2026-12-18), `Quier` 1 held
in Dry and Fan and `Dry` 1 held in Fan, although the panel greys those out.
The modes in the table are the ones the panel offers.

What each one does on this controller:

* **Quiet** keeps the fan speed (Low, High: `WdSpd` unchanged), except Turbo.
  On the panel, choosing Turbo turns Quiet off, and turning Quiet on from Turbo
  sets `WdSpd` 5 (High). Over WiFi, `Quier` 1 alone while `WdSpd` is 6 is put
  back; `WdSpd` 5 with `Quier` 1 in one command works.
* **I-Demand** sets every zone's `StTem` to 11 (27 °C) in Cool. When it goes
  off, the controller puts the zones' own setpoints back (23 °C here). A
  per-mode memory must not learn the 27 °C.
* **Save** limits the zone setpoints: in Cool none goes below the cool limit,
  in Heat none goes above the heat limit. With Save on, raising the cool limit
  to 24 °C moved every zone from 23 to 24 °C, from the panel and over WiFi
  alike, and the zones **stayed at 24** after the limit went back to 16 and
  Save was turned off. Limits of 16 °C (raw 0) are the panel's default.
* **Save and Auto exclude each other.** With Save on, the panel's mode list
  has no Auto, and a `Mod` 5 written over WiFi is refused: `Mod` stayed 1, but
  every zone's `StTem` went to 9 (25 °C, Auto's cooling value) and stayed
  there. `EnSvSt` 1 written in Auto made the controller leave Auto by itself,
  to Heat (`Mod` 2) with the zones at Auto's 20 °C. A per-mode memory that
  learns from what it reads then stores 20 °C for Heat. Save stays on through
  mode changes (Heat, Dry, Fan and back to Cool).
* **Holiday** makes the unit heat to 8 °C; the panel shows 8 °C as the target.
  The zones' `StTem` keep their values and nothing reports the 8 °C. Changing
  the mode on the panel turns Holiday off.
* **Dry** mode runs the fan at Low only: the panel refuses other speeds, and a
  `WdSpd` written over WiFi in Dry is put back to 1 within about 5 s.
* Fan mode offers none of these functions.

Not in the module at all (no column changed while they were switched on the
panel, and the firmware has no name for them): Fresh air and its levels,
Health, Clean remind (dirt level 01/02/03 with a number of hours), and the
panel settings Memory, Sound, Language, Lightness, Backlight time and Main or
subsidiary controller. The panel's Parameter View shows the outdoor
temperature; the module has no column for it.

Three columns of the table are still unexplained: `ColdMod`, `NoD` and `Dred`
(probably the demand-response input that Australian units have for AS/NZS
4755, not a panel setting). All three read 0.

## Message types handled by the module

LAN: `scan`, `pack` → `bind`, `status`, `cmd`, `subDev`, `setT`/`queryT`/`updateT`/`deleteT` (timers), `wlan`, `upgrade`.
Cloud adds `loginRes` and `dump` (periodic status push). There is no raw/transparent pass-through.

## Zone ambient temperatures

**Not available over WiFi.** No column exists in any released firmware
(v1.21, v1.27, v1.28) and there is no pass-through, so neither this
integration nor the Gree+ app can show them.

Where they travel (from the Gree installation manuals):

```
RF remote/sensor per zone ──radio──▶ zone control interface ──4-core cable──▶ wall panel
(LE60-13/C1, CR2450 coin cell,        (antenna; drives dampers)  12V/GND/RS-485   ("Ambient
 DIP switches = room number)                  │                                  temperature of zone")
                                              └──RS-485──▶ WiFi module (drops them)
```

Ways to get them, best first:

1. **Listen-only RS-485 tap on the wall-panel cable** (or the interface's spare
   *Wired Remote Controller 2* port) with an ESP32 + RS-485 transceiver running
   ESPHome. Gree's wired-controller bus is documented in
   [maxim-smirnov/gree-wired-proto](https://github.com/maxim-smirnov/gree-wired-proto):
   RS-485 on A/B, 12 V supply, 1200 baud 8N1, frames `7E 7E <src> <dst> 11 <len> <body…> <xor>`.
   Frame contents for this product still need decoding (correlate with the
   panel's readings).
2. The WiFi module's debug UART (Realtek AmebaZ): AT command `GATD=3` prints all
   RS-485 traffic between the interface and the module — a cheap way to see the
   frame format, though that link may not carry temperatures.
3. SDR (`rtl_433`) on the RF remotes — frequency and protocol undocumented.
4. Or simply a separate temperature sensor next to each RF remote.

## Zone airflow and whether the unit is running

**Not available over WiFi either.** The module does not report which zones
have air flowing, whether a damper is open, or whether the unit is heating or
cooling at all. Checked on 2026-10-18; don't chase it again.

How the zones behave (seen on this install, every zone has an RF remote with
**Use Sensor** on, so the remote's thermometer is the zone's sensor):

* A zone starts calling for air when its room is about **1.5 °C below** its
  target in Heat, or about **1.5 °C above** it in Cool. When it stops was not
  measured.
* The zone the panel calls the *always open zone* (zone 1 here) is always on,
  but **not always open**: its damper opens whenever any other zone opens, and
  when it calls itself. Don't turn it off over WiFi: the controller refuses, or
  the whole system shuts down.

The test: the same columns were read in three states, from the gateway, the AC
unit (`00`) and every zone:

1. Cool, two zones calling, so the dampers open.
2. Heat, every room 2.5–6 °C above its target, so nothing calling and every
   damper closed.
3. Heat, Downstairs set to 30 °C and the fan to High, with the heat confirmed
   running at the panel.

Only `WdSpd` changed (the fan setting from step 3). These stayed the same in all
three:

| Column | Value | What it is |
| --- | --- | --- |
| `EnWdVlv1..8`, `EnValve1..8` (and `EnValve` on each zone) | 1 for zones 1–4, 0 for 5–8 | zone fitted and enabled |
| `VavleAllOn` | 1 | a setting, not the damper state |
| `WdVlvAllOnNum` | 0 | |
| `Demand` | 0 | |
| `OMod`, `ColdMod`, `Dry` | 0 | |
| `ElcErg`, `ElcGear`, `Elc1Kwh` | 0 | energy, not reported |
| `ErWdVlv`, `ErVavle` | 0 | damper and valve errors |

**The unit keeps running for a few minutes after a call ends. That's normal.**
In step 3 the heat started at about 21:34, Downstairs went back to 18 °C at
21:35:46, and the heat stopped at about 21:40–21:41: roughly 6 minutes after it
started. That fits the minimum compressor run time of Gree inverter units,
plus the indoor fan's run-on in Heat. Over WiFi the settings were already back
(and the module can't show the unit running), so wait about 10 minutes before
looking for a stuck command.

To show airflow in Home Assistant anyway:

1. Estimate it from your own room thermometers with the rule above: a zone that
   is on is getting air when its room is 1.5 °C or more below its target in
   Heat (above it in Cool), and the always-on zone whenever any other zone is.
   A good estimate, not a reading: your thermometers are not the RF remotes.
2. The wall-panel cable, as for the zone temperatures above: the interface
   drives the dampers and talks to the panel over that RS-485 bus, so damper
   state likely travels there too.

## Gree cloud

The module does not use Gree's MQTT cloud. Its firmware (v1.27) has no MQTT
client. It looks up `<region>.dis.gree.com` (`gree_get_disip`), gets a data
server address from it (`[gree_cloud]datHost ... datHostPort ... protocol`), and
keeps a TCP socket to that server, encrypted with AES-ECB like the LAN protocol.
The Gree+ app controls the controller this way (checked on 2026-10-14 from a
phone on cellular only).

So a client that talks to Gree's MQTT broker cannot control it. The cloud-only
setup of `gree_custom` sent its bind over MQTT to the gateway MAC (v1 twice,
then v2) and got no reply.

The account's device list (`/App/GetDevsInRoomsOfHomeV2`) has one entry per
unit, all with the same key (the module's key):

| `mac` | `pmac` | `mid` | `name` (as set in the app) |
| --- | --- | --- | --- |
| `<gateway mac>` | empty | `50` | Zone Controller |
| `<gateway mac>00` | `<gateway mac>` | `5000` | Zone Controller |
| `<gateway mac>01` to `04` | `<gateway mac>` | `5001` | Zone1 to Zone4 |

`pmac` is the MAC of the gateway. `ver` is `V1.2.1`; `hid`, `prodModel` and
`subdivCode` are empty. Before
[#552](https://github.com/hass-gree/gree-climate/pull/552), `gree_custom`
(gree-climate 5.0) kept only the `...00` entry: its duplicate filter dropped the
others, because they share the key and their MAC does not end in `00`. Since
#552 (in every 5.0 release) it leaves out only the gateway and
keeps every sub-unit, and it uses the gateway (the `pmac`, which is also the
first 12 characters of each sub-unit MAC) as their MQTT controller. Control
still has to be local, because the module has no MQTT client. See
[`upstream/README.md`](../upstream/README.md).

Pairing the module with Gree+ again (wall panel: **Menu, Function, Reset WiFi,
Confirm**, or the reset button on the module) gives it a new local key; the
integration re-binds by itself. Removing the controller from the Gree+ account
does not affect local control: it stays on the WiFi and answers on the LAN.

## Firmware

Images are served by Gree's update servers:
`http://<server>/wifiModule/Lastversion?firmwareCode=362001062617`
(`au.grih.gree.com`/`eu.grih.gree.com`: v1.27 "bug fixes"; `test.grih.gree.com`:
v1.28 "mask faults"; `kfgrih.gree.com`: v1.21 "zone controller cloud control").
Release note for v1.27: "Commercial zone controller room number error fix".

## Upstream

This support was ported to [gree-climate](https://github.com/hass-gree/gree-climate)
(formerly RobHofmann/HomeAssistant-GreeClimateComponent, domain `gree_custom`)
and ships with gree-climate 5.0, its default version since 5.0.0. See
[`upstream/README.md`](../upstream/README.md).
