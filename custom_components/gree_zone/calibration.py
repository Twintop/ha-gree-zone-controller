"""Learn the temperature offset of a zone's linked sensor from how the zone cycles.

The controller regulates a zone on the zone's own RF remote, with a dead band:
in Heat it starts DEAD_BAND_C below the target and stops DEAD_BAND_C above it,
in Cool the other way round. The linked sensor sits somewhere else and reads
something else, but it turns around when the unit starts and stops. So over
one clean cycle, halfway between its two turning points is what the sensor
reads when the remote reads the target. The offset is what has to be added to
the sensor's reading to get there:

    sample = target - (start turn + stop turn) / 2

A cycle is a start turn and the stop turn after it: in Heat a trough and then
a peak, in Cool a peak and then a trough. It counts when it looks like the
controller's own cycle: a swing of about twice the dead band, in a reasonable
time, while the zone could cycle on its own (see regulating_mode) with an
unchanged target. A zone that is satisfied by other heat, drifts with the
weather or is driven by another zone gives no samples.

Everything here is in °C. An offset is what is ADDED to a sensor reading. Time
is passed in as a number of seconds (a Unix timestamp); nothing reads a clock.

No Home Assistant imports, so the tests and tools can load this file on its own.
"""
from __future__ import annotations

from collections.abc import Hashable, Iterable
import statistics
from typing import Any

# The controller starts this far before the target and stops this far past it.
DEAD_BAND_C = 1.5
# A turning point is confirmed once the reading has come back this far from it.
REVERSAL_C = 0.3
# A cycle swings the full band (2 x DEAD_BAND_C), give or take: 2.4 to 4.5 °C.
SWING_MIN = 0.8
SWING_MAX = 1.5
# From the start turn to the stop turn at most this long.
MAX_LEG_HOURS = 2.0
# Per zone and mode the last MAX_SAMPLES samples are kept. An offset is learned
# once MIN_AGREEING of them lie within AGREE_WITHIN_C of their median.
MAX_SAMPLES = 10
MIN_AGREEING = 3
AGREE_WITHIN_C = 0.3

HEAT, COOL = "heat", "cool"
MODES = (HEAT, COOL)
LEARNED, MANUAL = "learned", "manual"

# A turning point: when, value, "min" or "max".
Turn = tuple[float, float, str]
# A sample: when its cycle ended, and the offset that cycle gives.
Sample = tuple[float, float]


def regulating_mode(
    system_on: bool,
    mode: str | None,
    zone_open: bool,
    always_on: bool = False,
    others_open: bool = False,
) -> str | None:
    """The mode ("heat" or "cool") in which a zone cycles on its own now, or None.

    The system must be on, in Heat or Cool, with the zone open. An always-open
    zone only counts while every other zone is closed: otherwise its damper
    follows the other zones, and its cycles say nothing about its own sensor.
    """
    if not system_on or mode not in MODES or not zone_open:
        return None
    if always_on and others_open:
        return None
    return mode


class Tracker:
    """Turning points of a series of readings, by a zigzag with REVERSAL_C.

    The first reading is where the zigzag starts from. It is never a turning
    point itself: nobody knows what came before it.
    """

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._direction = 0
        self._extreme: tuple[float, float] | None = None
        # The last two turning points: a cycle is a start turn and a stop turn.
        self.turns: list[Turn] = []

    def add(self, when: float, value: float) -> Turn | None:
        """Take a reading. Returns the turning point it confirms, if any."""
        if self._extreme is None:
            self._extreme = (when, value)
            return None
        extreme_when, extreme = self._extreme
        turn: Turn | None = None
        if self._direction == 0:
            if abs(value - extreme) >= REVERSAL_C:
                self._direction = 1 if value > extreme else -1
                self._extreme = (when, value)
        elif self._direction > 0:
            if value > extreme:
                self._extreme = (when, value)
            elif extreme - value >= REVERSAL_C:
                turn = (extreme_when, extreme, "max")
                self._direction, self._extreme = -1, (when, value)
        elif value < extreme:
            self._extreme = (when, value)
        elif value - extreme >= REVERSAL_C:
            turn = (extreme_when, extreme, "min")
            self._direction, self._extreme = 1, (when, value)
        if turn is not None:
            self.turns = [*self.turns[-1:], turn]
        return turn


def cycle_sample(mode: str, start: Turn, stop: Turn, target_c: float) -> float | None:
    """The offset one cycle gives, or None when it is not a clean cycle.

    In Heat the start turn is a trough and the stop turn a peak, in Cool the
    other way round.
    """
    kinds = ("min", "max") if mode == HEAT else ("max", "min")
    if (start[2], stop[2]) != kinds:
        return None
    swing = abs(stop[1] - start[1])
    band = 2 * DEAD_BAND_C
    # A whisker of slack, so that a swing of exactly 2.4 °C is not lost to float noise.
    if not SWING_MIN * band - 1e-9 <= swing <= SWING_MAX * band + 1e-9:
        return None
    if stop[0] - start[0] > MAX_LEG_HOURS * 3600:
        return None
    return round(target_c - (start[1] + stop[1]) / 2, 3)


def learned_offset(samples: Iterable[float]) -> float | None:
    """The offset a set of samples agrees on, to a tenth of a degree, or None.

    At least MIN_AGREEING samples must lie within AGREE_WITHIN_C of the median
    of all of them. The answer is the mean of those, so a stray sample does not
    move it.
    """
    values = list(samples)
    if len(values) < MIN_AGREEING:
        return None
    median = statistics.median(values)
    agreeing = [value for value in values if abs(value - median) <= AGREE_WITHIN_C + 1e-9]
    if len(agreeing) < MIN_AGREEING:
        return None
    return round(statistics.fmean(agreeing), 1) + 0.0  # + 0.0: never -0.0


class Calibrator:
    """The samples and learned offsets of every zone of one controller.

    Use: set_sensor() for every zone that has a sensor, then set_context()
    whenever what a zone is doing may have changed, and add_reading() for every
    new reading of its sensor. note_mode() keeps track of the mode the system
    last regulated in. as_dict() is what to save; pass it back to the
    constructor after a restart. The turning-point trackers are not saved: a
    restart starts them afresh.
    """

    def __init__(self, stored: dict[str, Any] | None = None) -> None:
        stored = stored or {}
        last_mode = stored.get("last_mode")
        self.last_mode: str | None = last_mode if last_mode in MODES else None
        self._sensors: dict[str, str | None] = {}
        self._samples: dict[str, dict[str, list[Sample]]] = {}
        for zone, record in (stored.get("zones") or {}).items():
            self._sensors[zone] = record.get("sensor")
            self._samples[zone] = {
                mode: [(float(when), float(value)) for when, value in record.get(mode, [])][
                    -MAX_SAMPLES:
                ]
                for mode in MODES
            }
        self._trackers: dict[str, Tracker] = {}
        # Per zone (mode, target in °C, extra), or None while it is not learning.
        self._contexts: dict[str, tuple[str, float, tuple[Hashable, ...]] | None] = {}

    # --- what is stored ---

    def as_dict(self) -> dict[str, Any]:
        """Everything that is kept over a restart, as plain JSON types."""
        return {
            "last_mode": self.last_mode,
            "zones": {
                zone: {
                    "sensor": self._sensors.get(zone),
                    **{mode: [list(sample) for sample in samples[mode]] for mode in MODES},
                }
                for zone, samples in self._samples.items()
                if any(samples.values())
            },
        }

    def set_sensor(self, zone: str, sensor: str | None) -> bool:
        """Say which sensor a zone's readings come from (None: no sensor).

        The samples of a zone belong to one sensor: with another sensor, or
        without one, they are dropped. Returns True when samples were dropped.
        """
        dropped = self._sensors.get(zone) != sensor and any(self._zone(zone).values())
        if self._sensors.get(zone) != sensor:
            self._samples.pop(zone, None)
            self._trackers.pop(zone, None)
            self._contexts.pop(zone, None)
        if sensor is None:
            self._sensors.pop(zone, None)
        else:
            self._sensors[zone] = sensor
        return dropped

    def set_sensors(self, sensors: dict[str, str]) -> bool:
        """set_sensor() for every zone: the given ones, and None for all others.

        Returns True when samples were dropped.
        """
        zones = [*sensors, *(zone for zone in list(self._sensors) if zone not in sensors)]
        zones += [zone for zone in list(self._samples) if zone not in zones]
        dropped = [self.set_sensor(zone, sensors.get(zone)) for zone in zones]
        return any(dropped)

    def forget(self) -> None:
        """Drop every sample of every zone, and start the turning points afresh.

        What the zones are doing has not changed: they go on learning.
        """
        self._samples.clear()
        for tracker in self._trackers.values():
            tracker.reset()

    # --- learning ---

    def note_mode(self, mode: str | None) -> bool:
        """Tell the mode the system regulates in now ("heat", "cool" or None).

        None is for a system that is off or in another mode: the last Heat or
        Cool is then kept. Returns True when last_mode changed.
        """
        if mode not in MODES or mode == self.last_mode:
            return False
        self.last_mode = mode
        return True

    def set_context(
        self, zone: str, mode: str | None, target_c: float | None, *extra: Hashable
    ) -> bool:
        """Tell what a zone is doing: its regulating_mode() and its target in °C.

        Anything else that must stay the same during a cycle goes in extra. A
        change of any of it starts the zone's turning points afresh; the
        samples stay. With mode or target None the zone is not learning, and
        its readings are ignored. Returns True when the tracker was reset.
        """
        context = None if mode not in MODES or target_c is None else (str(mode), target_c, extra)
        if zone in self._contexts and self._contexts[zone] == context:
            return False
        self._contexts[zone] = context
        self._tracker(zone).reset()
        return True

    def add_reading(self, zone: str, when: float, value_c: float | None) -> float | None:
        """Take a reading of a zone's sensor, in °C, at time when (seconds).

        None is a reading that is not a number (the sensor is unavailable): it
        starts the turning points afresh. Returns the new sample when this
        reading completes a clean cycle, else None.
        """
        tracker = self._tracker(zone)
        if value_c is None:
            tracker.reset()
            return None
        context = self._contexts.get(zone)
        if context is None:
            return None
        if tracker.add(when, value_c) is None or len(tracker.turns) < 2:
            return None
        start, stop = tracker.turns
        mode, target_c, _ = context
        sample = cycle_sample(mode, start, stop, target_c)
        if sample is None:
            return None
        samples = self._zone(zone)[mode]
        samples.append((stop[0], sample))
        del samples[:-MAX_SAMPLES]
        return sample

    # --- what was learned ---

    def samples(self, zone: str, mode: str) -> list[Sample]:
        """The stored samples of a zone in a mode, oldest first: (when, offset)."""
        return list(self._samples.get(zone, {}).get(mode, []))

    def offset(self, zone: str, mode: str | None) -> float | None:
        """The learned offset of a zone in a mode, or None when there is none yet."""
        if mode not in MODES:
            return None
        return learned_offset(value for _, value in self.samples(zone, mode))

    def applied_offset(self, zone: str, manual: float, enabled: bool = True) -> tuple[float, str]:
        """The offset to add to a zone's reading now, and where it comes from.

        The learned offset of the mode the system regulates in, or last
        regulated in while it is off or in another mode. The manual offset
        when that mode has no learned offset (the other mode's is not used
        instead), or when learning is not enabled.
        """
        learned = self.offset(zone, self.last_mode) if enabled else None
        return (manual, MANUAL) if learned is None else (learned, LEARNED)

    def summary(self, zone: str) -> dict[str, dict[str, float | int | None]]:
        """Per mode the learned offset (or None) and the number of samples."""
        return {
            mode: {"offset": self.offset(zone, mode), "samples": len(self.samples(zone, mode))}
            for mode in MODES
        }

    # --- helpers ---

    def _zone(self, zone: str) -> dict[str, list[Sample]]:
        return self._samples.setdefault(zone, {mode: [] for mode in MODES})

    def _tracker(self, zone: str) -> Tracker:
        return self._trackers.setdefault(zone, Tracker())
