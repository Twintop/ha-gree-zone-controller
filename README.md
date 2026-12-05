# Gree Zone Controller for Home Assistant

Local control of the **Gree LE60-13/GH zone control system** (sold in Australia
and New Zealand, also under Seeley/Braemar) through its optional **ME31-00/C13
WiFi module**, using the same LAN protocol as the Gree+ app. No cloud.

The stock Home Assistant Gree integration treats every Gree device as a single
split-system AC. The zone controller is different: it is a *gateway* with one
sub-unit for the ducted AC and one per zone, it uses its own mode numbering and
its own column names, and its WiFi module is fragile. This integration handles
all of that. The same support is now also part of
[gree-climate](#gree-climate-50) 5.0, the custom Gree integration.

## Entities

| Entity | What it does |
| --- | --- |
| `climate` | AC power, mode (Cool / Heat / Dry / Fan / Auto) and fan speed (Auto, Low … High, Turbo in Cool/Heat). Attribute `setpoint_memory` shows the remembered per-mode setpoints, in the controller's unit. |
| `switch` **System** | Whole-system power. Zones keep their own on/off setting while the system is off, exactly like the wall panel. |
| `switch` per zone | Opens/closes the zone. Zones marked *always open* get no switch: turning them off is refused by the controller or shuts the whole system down. |
| `number` per zone | Zone target temperature in the controller's unit: 16–30 °C in half degrees, or 61–86 °F. Home Assistant shows it in your own unit. The wall panel shows only whole degrees in °C, so it shows 18 for 18.5. In Auto it can't be changed: see [Auto mode](#auto-mode). |
| `climate` per zone | Only for a zone you linked a temperature sensor to, see [Zone climate entities](#zone-climate-entities): the zone's target temperature and on/off, with your sensor's value as the current temperature. |
| `select` **Temperature unit** | °C or °F for the whole controller, wall panel included. |

### Per-mode setpoint memory

The wall panel remembers each zone's setpoint per mode and recalls them when
you change mode **on the panel**. Mode changes over WiFi (Gree+ app, Home
Assistant) bypass that, so the integration keeps its own copy:

* it learns each zone's setpoint per mode from every change, whether made in
  Home Assistant, on the panel or in the app;
* before Home Assistant changes the mode it snapshots the current setpoints
  under the outgoing mode, then sends the incoming mode's saved setpoints;
* it keeps the half-degree/°F bit with each setpoint, so 18.5 °C or 67 °F
  comes back exactly;
* the memory survives restarts (`.storage/gree_zone.<entry_id>.setpoints`).
  A memory saved by version 0.1 is converted when it is loaded.
* Auto is left out: the controller sets the setpoints itself there, so nothing
  is learned in Auto and nothing is sent when you switch to it. Auto values
  learned by version 0.2.1 or earlier are dropped when the memory is loaded.

A mode's values are learned once the system has run in that mode for one poll.

It is on by default. To turn it off, open the integration and choose
**Configure**, then untick **Remember zone setpoints per mode**. A mode change
then leaves the zone setpoints as they are. What was learned is kept, so
turning it on again carries on from there.

### Auto mode

In Auto the controller sets every zone's setpoint itself: 20 °C when it heats
and 25 °C when it cools, going by the temperature of the always-open zone. A
setpoint sent in Auto is put back within about 20 seconds. So in Auto the zone
target temperatures only show what the controller uses, and setting one is
refused with a message. Pick Cool, Heat, Dry or Fan to set them.

### Zone climate entities

The controller does not tell Home Assistant how warm a zone is (see below). If
you have a temperature sensor of your own in a zone, you can link it: open the
integration, choose **Configure** and pick the sensor for that zone. The zone
then gets a climate entity, next to its switch and its number:

* **Target temperature** is the zone's setpoint, the same one as the number.
  In Auto it can't be changed, see [Auto mode](#auto-mode).
* **Current temperature** is your sensor's value plus an offset.
* **Mode**: a zone has no mode of its own. It shows the system's mode while the
  system is on and the zone is open, and Off otherwise. Off closes the zone,
  the system's mode opens it. A zone does not turn the system on or off: with
  the system off, opening a zone from its climate entity is refused, and so is
  turning off an always-open zone.

Empty the sensor field again and the climate entity is gone.

**The temperature shown comes from your sensor, not from the controller.** The
controller keeps regulating each zone on the zone's own RF remote, and it does
that with a dead band: in Heat it starts roughly 1.5 °C below the target and
stops roughly 1.5 °C above it, in Cool the other way round. So even a perfect
sensor swings about 3 °C around the target, and yours sits in another spot and
reads something else than the remote. The value shown will not line up exactly
with when the unit starts and stops. For the same reason there is no heating /
cooling / idle state on these entities: the controller does not report it, and
it cannot be worked out from a sensor it does not regulate on.

The **offset** is there to line the two up. It is added to the sensor's value,
in °C: if your sensor reads 1.5 °C more than the remote, set −1.5. The
attributes show what is used: `temperature_sensor`, `sensor_temperature` (the
sensor's own value), `temperature_offset`, `offset_source` and `calibration`.

#### Learning the offset

With **Learn the temperature offsets** ticked (it is off by default), the
integration works the offset out itself, per zone, separately for Heat and for
Cool:

* It watches the sensor's value while the zone heats or cools on its own: the
  system on in Heat or Cool, the zone open, the target left alone. The value
  turns around when the unit starts and when it stops. Halfway between those
  two turning points is what the sensor reads when the remote reads the target,
  and the difference with the target is one sample of the offset.
* Only a clean cycle counts: a swing of about twice the dead band (2.4 to
  4.5 °C) from start to stop within two hours. Sun on the house, a slow drift,
  or a zone that was only topped up give no sample.
* An offset is learned once three samples agree to within 0.3 °C. The last ten
  samples are kept, so it follows the seasons. **It needs the zone to cycle on
  its own several times**, which can take days.
* **The always-open zone only learns while every other zone is closed.** While
  another zone is open its damper follows that zone, and its cycles say nothing
  about its own sensor.
* **A zone that never cycles keeps the manual offset**: a room that other heat
  keeps warm, or a mode you never use. The same goes for the time until enough
  was learned. The offset of one mode is never used for the other.
* While the system is off, or in Dry, Fan or Auto, the offset of the mode it
  last regulated in (Heat or Cool) is used.

What was learned belongs to the sensor: link another sensor to a zone and that
zone starts again. **Forget the learned offsets** in the same form drops
everything. Unticking **Learn the temperature offsets** goes back to the manual
offsets and keeps what was learned (`.storage/gree_zone.<entry_id>.calibration`).

### Not available: zone temperatures and airflow

The panel shows each zone's ambient temperature, but the WiFi module never
exposes it: no released firmware (v1.21, v1.27, v1.28) has a field for it and
there is no raw pass-through. See [docs/PROTOCOL.md](docs/PROTOCOL.md#zone-ambient-temperatures)
for where the values actually travel and the hardware options for reading them.
A sensor of your own can stand in for it, see [Zone climate entities](#zone-climate-entities).

The same goes for which zones have air flowing right now: the module reports
no damper state, and not whether the unit is heating or cooling at all. The
unit also keeps running for a few minutes after a zone stops calling, which is
normal. See [docs/PROTOCOL.md](docs/PROTOCOL.md#zone-airflow-and-whether-the-unit-is-running).

## Installation

1. Pair the zone controller's WiFi module with the Gree+ app as usual.
2. Install it, then restart Home Assistant:
   * **HACS:** open HACS, search for **Gree Zone Controller** and download it,
     or go straight to it:
     [open in HACS](https://my.home-assistant.io/redirect/hacs_repository/?owner=Twintop&repository=ha-gree-zone-controller&category=integration).
   * **HACS custom repository**, if the search does not find it: HACS → ⋮ →
     *Custom repositories* → add `https://github.com/Twintop/ha-gree-zone-controller`
     as an *Integration*, then download **Gree Zone Controller**.
   * **Manually:** copy `custom_components/gree_zone` into your Home Assistant
     `config/custom_components/` folder.
3. **Settings → Devices & services → Add integration → Gree Zone Controller**,
   enter the WiFi module's IP address, then name your zones and tick the
   always-open zone(s) (zone 1 by default).

Give the module a fixed IP (DHCP reservation).

## Notes

* Polls every 10 s with requests of at most 20 columns. **Larger requests make
  the WiFi module drop them, and much larger ones reboot it** (it then takes a
  while to reconnect to Gree's cloud) — please keep that limit if you extend
  this.
* New values are held in Home Assistant until the controller confirms them, so
  the UI doesn't bounce back while the controller is applying a change.
* If the module is re-paired in Gree+ and its key changes, the integration
  re-binds automatically.
* Local only. You can remove the controller from your Gree+ account after
  pairing, and local control keeps working. A cloud-only setup in another
  integration can't control it: the WiFi module uses an older Gree cloud
  protocol, not MQTT. See [docs/PROTOCOL.md](docs/PROTOCOL.md#gree-cloud).

## gree-climate 5.0

The zone controller support of this integration was ported to
[gree-climate](https://github.com/hass-gree/gree-climate) (formerly
RobHofmann/HomeAssistant-GreeClimateComponent, domain `gree_custom`). It ships
with gree-climate 5.0, its default version since 5.0.0 (1 December 2026): the
controller with its zones, zone switches and target temperatures, °C and °F,
half degrees, and the per-mode setpoint memory. All five pull requests are
merged: [#547](https://github.com/hass-gree/gree-climate/pull/547),
[#548](https://github.com/hass-gree/gree-climate/pull/548),
[#549](https://github.com/hass-gree/gree-climate/pull/549),
[#552](https://github.com/hass-gree/gree-climate/pull/552) and
[#566](https://github.com/hass-gree/gree-climate/pull/566). See
[upstream/README.md](upstream/README.md) for how the port went.

If you already use gree-climate for other Gree units, it can run the zone
controller too. Use one of the two for a controller, not both: each one polls
the fragile WiFi module.

## Repository layout

```
custom_components/gree_zone/   the integration
docs/PROTOCOL.md               everything known about the device and protocol
tests/                         setpoint-memory, zone climate and calibration tests against
                               a simulated controller, and the °C/°F conversions
tools/gree_probe.py            CLI to scan / bind / list sub-units / read / write columns
tools/firmware_fields.py       list the column names a module firmware supports
upstream/                      notes on the port to gree-climate 5.0 (merged)
```

Tests: `pip install cryptography pytest && pytest`.

Tested with: LE60-13/GH, WiFi module firmware `362001062617` v1.27
(`U-W05SAV1.27`), Home Assistant 2026.10.

## License

MIT, see [LICENSE](LICENSE).

Not affiliated with or endorsed by Gree. Gree and the Gree logo, used as the
integration's icon, are trademarks of Gree Electric Appliances, Inc. of Zhuhai.
