"""Learning a zone's temperature offset from how its linked sensor cycles.

The heat cycles are real ones: a thermometer next to a zone's RF remote, with
the zone at 19 °C in Heat, went 18.9 -> 22.0, 19.0 -> 22.1, 18.9 -> 22.1 and
19.0 -> 22.2 in about half an hour each. calibration.py has no Home Assistant
imports, so it is loaded on its own.

Run with `pytest` or `python tests/test_calibration.py`."""
import importlib.util
import json
from pathlib import Path

_PATH = Path(__file__).resolve().parents[1] / "custom_components" / "gree_zone" / "calibration.py"
_SPEC = importlib.util.spec_from_file_location("gree_zone_calibration", _PATH)
calibration = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(calibration)

Calibrator, HEAT, COOL = calibration.Calibrator, calibration.HEAT, calibration.COOL
Z = "zone"
REAL_HEAT_CYCLES = [(18.9, 22.0), (19.0, 22.1), (18.9, 22.1), (19.0, 22.2)]
MINUTE = 60


def learning(mode=HEAT, target=19.0, zone=Z):
    cal = Calibrator()
    cal.set_sensor(zone, "sensor.thermometer")
    cal.set_context(zone, mode, target)
    return cal


def run(cal, legs, start=0.0, leg=30 * MINUTE, zone=Z, lead=True):
    """Feed cycles as (start turn, stop turn) values, half an hour a leg, with the
    readings in between. Returns the samples that came out and the time after."""
    samples, when = [], start
    first, last = legs[0][0], legs[-1][1]
    readings = [first + (0.5 if legs[0][1] > first else -0.5)] if lead else []
    for begin, end in legs:
        readings += [begin, (begin + end) / 2, end]
    readings.append(last + (-0.5 if last > legs[-1][0] else 0.5))  # confirms the last turn
    for value in readings:
        sample = cal.add_reading(zone, when, round(value, 2))
        if sample is not None:
            samples.append(sample)
        when += leg / 2
    return samples, when


def test_clean_heat_cycles_are_learned():
    """Four cycles around 20.5 with a target of 19: the sensor reads 1.5 too much."""
    cal = learning()
    assert cal.offset(Z, HEAT) is None
    samples, _ = run(cal, REAL_HEAT_CYCLES)
    assert samples == [-1.45, -1.55, -1.5, -1.6]
    assert [value for _, value in cal.samples(Z, HEAT)] == samples
    assert cal.offset(Z, HEAT) == -1.5
    assert cal.offset(Z, COOL) is None and cal.samples(Z, COOL) == []
    assert cal.summary(Z) == {"heat": {"offset": -1.5, "samples": 4}, "cool": {"offset": None, "samples": 0}}
    # A sample is stamped with the time of its stop turn.
    assert [when for when, _ in cal.samples(Z, HEAT)] == [45 * MINUTE, 90 * MINUTE, 135 * MINUTE, 180 * MINUTE]


def test_an_offset_needs_three_agreeing_samples():
    cal = learning()
    run(cal, REAL_HEAT_CYCLES[:2])
    assert len(cal.samples(Z, HEAT)) == 2 and cal.offset(Z, HEAT) is None
    run(cal, REAL_HEAT_CYCLES[2:3], start=10_000, lead=False)
    assert len(cal.samples(Z, HEAT)) == 3 and cal.offset(Z, HEAT) == -1.5
    # Three samples that do not agree are no offset either.
    assert calibration.learned_offset([-1.5, -0.9, -0.2]) is None
    assert calibration.learned_offset([-1.5, -1.5, 0.4, 0.5]) is None
    assert calibration.learned_offset([]) is None


def test_a_stray_sample_does_not_move_the_offset():
    assert calibration.learned_offset([-1.45, -1.55, -1.5, -1.6]) == -1.5
    assert calibration.learned_offset([-1.45, -1.55, -1.5, -1.6, 0.8]) == -1.5
    assert calibration.learned_offset([-3.9, -1.45, -1.55, -1.5, -1.6]) == -1.5
    # The mean of the agreeing ones, to a tenth, and never -0.0.
    assert calibration.learned_offset([0.3, 0.4, 0.5, 2.0]) == 0.4
    assert str(calibration.learned_offset([-0.04, 0.0, -0.02])) == "0.0"


def test_a_slow_rise_is_not_a_cycle():
    """21.7 -> 24.2 in 2.3 hours is the sun on the house, not the unit."""
    cal = learning()
    samples, _ = run(cal, [(21.7, 24.2)], leg=2.3 * 3600)
    assert samples == [] and cal.samples(Z, HEAT) == []
    samples, _ = run(learning(), [(21.7, 24.2)], leg=2.0 * 3600)  # two hours still counts
    assert samples == [-3.95]


def test_a_small_or_huge_swing_is_not_a_cycle():
    """The unit swings the zone about 3 °C: twice the dead band of 1.5."""
    assert run(learning(), [(19.1, 21.0)])[0] == []     # 1.9: the zone was only topped up
    assert run(learning(), [(19.0, 21.3)])[0] == []     # 2.3
    assert run(learning(), [(19.0, 21.4)])[0] == [-1.2]  # 2.4 is the least
    assert run(learning(), [(19.0, 23.5)])[0] == [-2.25]  # 4.5 the most
    assert run(learning(), [(19.0, 23.6)])[0] == []     # 4.6


def test_cool_is_the_mirror_image():
    """In Cool a cycle is a peak and then a trough."""
    cal = learning(COOL, 22.0)
    samples, _ = run(cal, [(23.3, 20.3), (23.4, 20.2), (23.3, 20.2), (23.4, 20.3)])
    assert samples == [0.2, 0.2, 0.25, 0.15]
    assert cal.offset(Z, COOL) == 0.2 and cal.offset(Z, HEAT) is None
    # The way back up, from a trough to a peak, is not a cycle in Cool. And the
    # other way round in Heat.
    assert run(learning(COOL, 19.0), REAL_HEAT_CYCLES)[0] == [-1.5, -1.5, -1.55]
    assert run(learning(HEAT, 22.0), [(23.4, 20.3)])[0] == []


def test_the_first_reading_is_not_a_turning_point():
    """A stretch that starts in the middle of a leg: that leg has no start turn."""
    cal = learning()
    for when, value in enumerate([19.4, 20.8, 22.0, 21.6]):  # rising when the stretch starts
        assert cal.add_reading(Z, when * 600, value) is None
    assert cal.samples(Z, HEAT) == []
    # The first trough after it is a start turn, and its cycle counts.
    assert [cal.add_reading(Z, 5000 + n * 600, value) for n, value in enumerate([19.0, 22.1, 21.7])] == [None, None, -1.55]


def test_a_change_starts_the_turning_points_afresh_and_keeps_the_samples():
    for change in (
        lambda cal: cal.set_context(Z, HEAT, 20.0),           # another target
        lambda cal: cal.set_context(Z, COOL, 19.0),           # another mode
        lambda cal: cal.set_context(Z, None, 19.0),           # the zone closed, or the system off
        lambda cal: cal.set_context(Z, HEAT, 19.0, "°F"),     # anything else that is passed in
        lambda cal: cal.add_reading(Z, 0, None),              # the sensor went unavailable
    ):
        cal = learning()
        run(cal, REAL_HEAT_CYCLES[:3])
        assert cal.offset(Z, HEAT) == -1.5
        when = 20_000.0
        assert cal.add_reading(Z, when, 22.0) is None
        assert cal.add_reading(Z, when + 900, 19.0) is None   # a trough to start from
        change(cal)
        cal.set_context(Z, HEAT, 19.0)
        # The peak that follows has no start turn any more: no sample.
        assert cal.add_reading(Z, when + 1800, 22.1) is None
        assert cal.add_reading(Z, when + 2700, 21.5) is None
        assert len(cal.samples(Z, HEAT)) == 3 and cal.offset(Z, HEAT) == -1.5

    # The same without a change in between does give the sample.
    cal = learning()
    assert [cal.add_reading(Z, n * 900, value) for n, value in enumerate([22.0, 19.0, 22.1, 21.5])][-1] == -1.55
    # Telling the same again changes nothing.
    assert cal.set_context(Z, HEAT, 19.0) is False and cal.set_context(Z, HEAT, 19.5) is True


def test_a_zone_that_is_not_regulating_does_not_learn():
    cal = Calibrator()
    cal.set_sensor(Z, "sensor.thermometer")
    assert run(cal, REAL_HEAT_CYCLES)[0] == []                 # no context yet
    cal.set_context(Z, "dry", 19.0)
    assert run(cal, REAL_HEAT_CYCLES)[0] == []
    cal.set_context(Z, HEAT, None)                             # no target
    assert run(cal, REAL_HEAT_CYCLES)[0] == []
    assert cal.as_dict() == {"last_mode": None, "zones": {}}


def test_when_a_zone_regulates_on_its_own():
    regulating = calibration.regulating_mode
    assert regulating(True, HEAT, True) == HEAT
    assert regulating(True, COOL, True) == COOL
    assert regulating(False, HEAT, True) is None               # the system is off
    assert regulating(True, HEAT, False) is None               # the zone is closed
    for mode in ("dry", "fan_only", "auto", None):
        assert regulating(True, mode, True) is None
    # An always-open zone's damper follows the other zones while one is open.
    assert regulating(True, HEAT, True, always_on=True, others_open=True) is None
    assert regulating(True, HEAT, True, always_on=True, others_open=False) == HEAT
    assert regulating(True, COOL, True, always_on=False, others_open=True) == COOL


def test_the_last_ten_samples_are_kept():
    cal = learning()
    for n in range(13):
        run(cal, [(19.0 + n * 0.1, 22.0 + n * 0.1)], start=n * 10_000)
    kept = [value for _, value in cal.samples(Z, HEAT)]
    assert len(kept) == calibration.MAX_SAMPLES == 10
    assert kept[0] == -1.8 and kept[-1] == -2.7                # the oldest three are gone
    assert Calibrator({"zones": {Z: {"sensor": "s", "heat": [[n, -1.5] for n in range(25)]}}}).samples(Z, HEAT)[0] == (15.0, -1.5)


def test_another_sensor_drops_the_samples():
    cal = learning()
    run(cal, REAL_HEAT_CYCLES)
    other = "other zone"
    cal.set_sensor(other, "sensor.other")
    cal.set_context(other, HEAT, 19.0)
    run(cal, REAL_HEAT_CYCLES, zone=other)
    assert cal.set_sensor(Z, "sensor.thermometer") is False    # the same one: kept
    assert cal.offset(Z, HEAT) == -1.5
    assert cal.set_sensor(Z, "sensor.new") is True
    assert cal.samples(Z, HEAT) == [] and cal.offset(Z, HEAT) is None
    assert cal.offset(other, HEAT) == -1.5                     # the other zone is left alone
    assert cal.set_sensor(Z, "sensor.newer") is False          # nothing left to drop

    # All zones at once: one without a sensor any more loses its samples too.
    assert cal.set_sensors({Z: "sensor.newer"}) is True
    assert cal.as_dict()["zones"] == {}
    assert cal.set_sensors({Z: "sensor.newer"}) is False


def test_forgetting():
    cal = learning()
    cal.note_mode(HEAT)
    run(cal, REAL_HEAT_CYCLES)
    cal.forget()
    assert cal.as_dict() == {"last_mode": HEAT, "zones": {}}
    assert cal.applied_offset(Z, 0.3) == (0.3, "manual")
    # It learns again from there, from fresh turning points.
    cal.set_context(Z, HEAT, 19.0)
    assert run(cal, REAL_HEAT_CYCLES[:3])[0] == [-1.45, -1.55, -1.5]
    # A cycle that was under way when it was forgotten does not count.
    cal.add_reading(Z, 30_000, 22.0)
    cal.add_reading(Z, 30_900, 19.0)                           # a trough to start from
    cal.forget()
    assert cal.add_reading(Z, 31_800, 22.1) is None
    assert cal.add_reading(Z, 32_700, 21.5) is None and cal.samples(Z, HEAT) == []


def test_what_is_stored_comes_back():
    cal = learning()
    cal.note_mode(HEAT)
    run(cal, REAL_HEAT_CYCLES)
    stored = cal.as_dict()
    assert stored == {
        "last_mode": "heat",
        "zones": {
            Z: {
                "sensor": "sensor.thermometer",
                "heat": [[2700.0, -1.45], [5400.0, -1.55], [8100.0, -1.5], [10800.0, -1.6]],
                "cool": [],
            }
        },
    }
    again = Calibrator(json.loads(json.dumps(stored)))        # as plain JSON, like on disk
    assert again.as_dict() == stored
    assert again.offset(Z, HEAT) == -1.5 and again.last_mode == HEAT
    assert again.set_sensor(Z, "sensor.thermometer") is False
    # The turning points are not stored: after a restart a cycle starts afresh.
    again.set_context(Z, HEAT, 19.0)
    assert again.add_reading(Z, 20_000, 22.3) is None
    assert again.add_reading(Z, 20_900, 21.8) is None
    assert Calibrator(None).as_dict() == Calibrator({}).as_dict() == {"last_mode": None, "zones": {}}
    assert Calibrator({"last_mode": "dry"}).last_mode is None


def test_which_offset_is_applied():
    """The learned one of the mode the system regulates in, or last did. Else the manual one."""
    cal = learning()
    run(cal, REAL_HEAT_CYCLES)                                 # Heat is learned, Cool is not
    assert cal.applied_offset(Z, 0.3) == (0.3, "manual")       # no mode seen yet

    assert cal.note_mode(HEAT) is True and cal.note_mode(HEAT) is False
    assert cal.applied_offset(Z, 0.3) == (-1.5, "learned")
    assert cal.note_mode(None) is False                        # off, or Dry, Fan or Auto
    assert cal.last_mode == HEAT and cal.applied_offset(Z, 0.3) == (-1.5, "learned")
    assert cal.note_mode("dry") is False and cal.last_mode == HEAT

    assert cal.note_mode(COOL) is True                         # Cool has nothing learned:
    assert cal.applied_offset(Z, 0.3) == (0.3, "manual")       # not the offset of Heat
    cal.note_mode(None)
    assert cal.applied_offset(Z, 0.3) == (0.3, "manual")       # the last one was Cool

    cal.note_mode(HEAT)
    assert cal.applied_offset(Z, 0.3, enabled=False) == (0.3, "manual")
    assert cal.applied_offset("a zone without samples", 0.0) == (0.0, "manual")


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("ALL PASSED")
