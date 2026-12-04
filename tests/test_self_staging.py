"""v0.5.29: a multi-stage thermostat (the Bryant) gets a steady setpoint and
stages itself, instead of full-output on/off targets (own reading ± 3 °C).

Live 12-04: an on/off learning test sent 27.5 °C (own 24.4 + 3), the cloud
login then failed for six hours and the house reached 27.1 °C.
"""

import pytest

from custom_components.house_climate.controller import (
    ControlState,
    Device,
    Reading,
    control,
    self_staging_target,
)

UNIT = "climate.a"


@pytest.fixture
def config():
    return {
        "sensors": [
            {"entity_id": "sensor.a", "weight": 1},
            {"entity_id": "sensor.b", "weight": 1},
        ],
        "systems": [{"entity_id": UNIT, "preset": "manual", "self_staging": True}],
    }


def run(config, state, rooms, own, now, mode="heat", temperature=22, outdoor=8):
    return control(
        config,
        state,
        {"sensor.a": Reading(rooms[0]), "sensor.b": Reading(rooms[1])},
        {UNIT: Device(mode=mode, temperature=temperature, current_temperature=own)},
        now,
        outdoor=outdoor,
    )


def heat():
    return ControlState(mode="heat", active_mode="heat", setpoint=22)


def target_of(result):
    sent = [c[2]["temperature"] for c in result.commands if c[1] == "set_temperature"]
    return sent[-1] if sent else None


def test_steady_house_gets_setpoint_plus_sensor_offset(config):
    state = heat()
    result = run(config, state, (21.5, 22.5), 24.5, 10000)
    assert target_of(result) == 24.5
    assert not any(c[2].get("hvac_mode") == "off" for c in result.commands)
    assert "stages itself" in result.explanation


def test_cold_rooms_raise_the_setpoint_slowly_and_bounded(config):
    state = heat()
    targets = []
    for i in range(12 * 10):  # ten hours of 5-minute passes
        result = run(config, state, (20.5, 21.5), 23.5, 10000 + 300 * i)
        if (t := target_of(result)) is not None:
            targets.append(t)
    assert targets[0] == 24.5
    # Half a degree per degree-hour: about +1 °C after two hours, never past +2.
    assert state.stage_trim[UNIT] == pytest.approx(2.0)
    assert max(targets) == 26.5
    assert all(b - a <= 0.5 for a, b in zip(targets, targets[1:]))


def test_warm_house_lowers_the_setpoint_and_never_sends_off(config):
    state = heat()
    for i in range(12 * 4):
        result = run(config, state, (23.5, 24.5), 26.5, 10000 + 300 * i)
        assert not any(c[2].get("hvac_mode") == "off" for c in result.commands)
    assert state.stage_trim[UNIT] < -1
    target = state.setpoint + state.stage_bias[UNIT] + state.stage_trim[UNIT]
    assert target < 26.5  # below its own reading: the thermostat idles


def test_offset_and_total_are_bounded_even_with_a_wild_own_sensor(config):
    state = heat()
    for i in range(12 * 10):
        run(config, state, (19, 20), 35, 10000 + 300 * i)
    assert state.stage_bias[UNIT] == 4.0
    assert state.stage_trim[UNIT] == 2.0
    result = run(config, state, (19, 20), 35, 10000 + 300 * 200)
    assert target_of(result) in (None, 28.0)


def test_learning_test_is_a_small_step_not_a_burst():
    config = {"sensors": [{"entity_id": "sensor.a", "weight": 1}]}
    state = heat()
    device = Device(mode="heat", temperature=22, current_temperature=24.5)
    base, bias, trim = self_staging_target(
        config, state, UNIT, device, {"sensor.a": 22}, 22, "heat", 0, False
    )
    tested, _, _ = self_staging_target(
        config, state, UNIT, device, {"sensor.a": 22}, 22, "heat", 0, True
    )
    assert base == 24.5 and tested == 25.5
    cooled, _, _ = self_staging_target(
        config, state, UNIT, device, {"sensor.a": 22}, 22, "cool", 0, True
    )
    assert cooled == 23.5


def test_cool_mirrors(config):
    state = ControlState(mode="cool", active_mode="cool", setpoint=24)
    for i in range(12 * 3):
        run(config, state, (25, 26), 25.5, 10000 + 300 * i, mode="cool", outdoor=30)
    assert state.stage_trim[UNIT] < 0


def test_on_off_unit_unchanged(config):
    config["systems"][0]["self_staging"] = False
    state = heat()
    result = run(config, state, (20.5, 21.5), 23.5, 10000)
    assert target_of(result) == 26.5
