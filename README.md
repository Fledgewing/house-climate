# House Climate

A Home Assistant custom integration that makes several HVAC systems act as one house thermostat. Version 0.5.29 targets Home Assistant 2026.10 and Python 3.14.2+, with temperatures in °C.

The setpoint is the center of the smallest predicted temperature band across the counted rooms.
The default `objective: "band"` minimizes the largest priority-scaled room deviation from it,
with a small squared-error tie-break and the existing switching/movement costs. Counted rooms
are active-priority rooms with at least `minor_weight_share` (default 5%) of the available
weight. When every counted reading is within setpoint ± `comfort_band/2` (default ±0.5 °C),
hold the committed on/off state. Outside it, allocation decides, and uncertain units get due
learning tests even when allocation stays zero. A 45-minute prediction uses learned room
responses, outdoor losses, extra heat sources, solar gain and drift. Options retain the
previous average-and-spread objective as `objective: "variance"`.

Each target is relative to that system's **own temperature sensor**: non-modulating heat requests its reading +3 °C and zero heat its reading −3 °C, mirrored for cooling. A warm living-room sensor therefore cannot silently disable the system best able to heat colder rooms. For modulating systems, positive effort q requests the own reading + q × run margin in heat, mirrored in cool: low output stays close to the own sensor instead of bursting on/off. Zero effort uses the fixed **off margin** (`off_margin`, default 3 °C), below the own reading for heat and above for cool, to prevent a cooling/heating own sensor from crossing the off target between passes. This margin is tunable, never learned, and clamped to device limits. Off targets receive no dither or rounding carry. Coarse-target systems allocate on/off output; the per-system **Modulating target** option overrides the default inference (target step below 0.5 °C). Non-modulating on targets use fixed **on margin** (`on_margin`, default 3 °C), rounded away from the reading and refreshed each pass, including steady tests. Modulating on targets retain at least one step of clearance. Rounding cannot reverse the allocated on/off decision. Commanded demand reserves cycling transitions; reported action confirms starts and extends protection. Device limits, target steps, effort hysteresis, dwell, shared mode selection and outdoor vetoes remain. Only changed commands are sent, including required hold presets. `last_decision` names which systems run or stay low and the rooms driving that choice.

## Install

In **HACS → Custom repositories**, add `https://github.com/Fledgewing/house-climate` with type **Integration**. Download **House Climate**, restart Home Assistant, then go to **Settings → Devices & services → Add integration** and select **House Climate**.

Alternatively, manually copy `custom_components/house_climate` from this repository into `/config/custom_components/house_climate` on your Home Assistant host, restart Home Assistant, then add **House Climate** from **Settings → Devices & services → Add integration**.

## Configure

1. Select the room temperature sensors and climate entities to control. Any number of systems is supported. No entity IDs are preselected; temperature sensors are filtered by device class and HVAC systems by domain.
2. Give each sensor a positive weight and, optionally, a zone label. Zone labels are descriptive; weights determine the mean.
3. Set a required hold preset such as `manual` for each system if your device needs one. Room effects are learned automatically.
4. Select outdoor temperature or fallback weather for learning, plus optional solar power and occupancy sources, then review the tunables. Temperatures must use °C; solar sensors in W, kW or MW are converted to kW.

Use the integration's **Configure** options to add or remove sensors and systems, change weights or required presets, and edit tunables. Added sensors count in the house mean immediately, start with neutral learning priors, and learn independently; removed sensors lose their model rows. Removing a system stops controlling it and leaves its last device settings in place.

Defaults: 5-minute control interval, 45-minute prediction horizon, 1 °C modulating run margin,
fixed 3 °C non-modulating on/off margins, effort hysteresis 0.05 and 5-minute effort dwell.
For `band`, each forecast deviation is scaled by its active weight divided by the largest
counted weight. The cost is `max(q × |T_hat − S|) + 0.1 × sum(q × (T_hat − S)²) / n`,
plus switching and movement costs. Binary systems evaluate off/on; modulating systems
also evaluate a 0.05 effort grid. Mean-error integral bias is unused in this objective.

For `variance`, `average_weight` (λ, default 1, range 0.01–10) balances weighted variance
against squared mean error. Its mean integral gain is 0.001 per interval, scaled by λ/(1+λ),
with reachability anti-windup and a ±1 °C bias limit. The fan learner follows `average_weight`
unless `fan_reward_lambda` is explicitly set; this remains independent of objective selection.
Legacy PI gains, house offset clamps and slew settings remain readable and unused.

Automatic mode retains its 1 °C deadband and 60-minute heat/cool dwell. Cooling is vetoed below 10 °C outdoors; heating above 24 °C.
Since 0.5.25 it **coasts**: past the dead band it keeps its current mode (the units idle above
the setpoint) instead of switching heat to cool or off, while the outdoor temperature rules out
the other mode, or the outdoor air brings the house back on its own and the house is less
than dead band + **coast margin** (`coast_margin`, 1 °C) past the setpoint. Heat then resumes
as soon as the house drops below the setpoint rather than a full dead band below it. Unknown
outdoor temperature keeps the old switch; a coast margin of 0 restores it. The other way round
(0.5.26), a spell in the other mode or off ends as soon as the house is back inside the dead band
(cool while the outdoor air cools the house: below setpoint + dead band; off: past the setpoint),
and at once when the outdoor temperature rules out the current mode (heat, idle, instead of off). Since 0.5.27 no learning test starts, and a running one ends, once the house mean is a dead band past the setpoint in the test's direction, even if one room is still on the other side. Explicit heat/cool requests take effect immediately, subject to the outdoor veto. Starts and stops obey cycling protection on scheduled and immediate passes. Explicit House off and outdoor vetoes still stop operation.

Version 0.5.29 adds **Stages itself** (`self_staging`, per system) for multi-stage thermostats
such as a Bryant/Carrier Infinity. Instead of full-output on/off targets (own reading ± 3 °C),
the unit gets a steady setpoint and picks its own stage from how far its sensor is from it:
house setpoint + the learned offset of its own sensor from the house mean (averaged over
`stage_offset_hours`, 6 h; at most `stage_offset_limit`, 4 °C) + a slow trim that centres the
room spread on the setpoint (`stage_trim_gain`, 0.5 °C per °C-hour; at most `stage_trim_limit`,
2 °C). A learning test adds `stage_test_step` (1 °C) within the trim limit instead of a
full-output hour. Cycling holds, dither and the rounding carry do not apply; a setpoint within
¾ step of the current one is kept, and the unit is never commanded off in heat or cool, so a
lost cloud connection leaves a sane setpoint.

Version 0.5.28 learns which setpoints a slow cloud-read unit accepts: when a fresh report
shows the unit in the commanded mode but still at another setpoint, targets past the best one
it took are not sent again (heat: a ceiling, cool: a floor) for `setpoint_limit_hours` (24 h)
or until a target past the limit is taken. The limit shows as `setpoint_limits` in the
system's contradictions diagnostics.

Version 0.5.25 does not trust a command a slow cloud-read unit refused: when a report made
after a command shows the unit kept another setting, that report is not counted against the
command labels, and commands in that mode stay unlabelled until a later report shows one taken.
A suspension of command labels now also clears after **4 agreeing reports in a row**
(`command_clear_run`), and the cross-check record kept before 0.5.25 is started over once.

Version 0.5.24 keeps a slow cloud-read unit's clear commands labelled between its reports
(learning windows completed again) and stops it learning an inflated thermostat hysteresis;
see [Slow cloud reporters](#slow-cloud-reporters-learning-from-commands-0523), 0.5.24 notes.

Version 0.5.23 learns slow cloud-read units' effort from House Climate's own clear commands
and, where neither a command nor a fresh report is clear, from the rooms' response; see
[Slow cloud reporters](#slow-cloud-reporters-learning-from-commands-0523).

Version 0.5.22 adds optional per-system **duct temperature probes** and a **Run sensor** as
the learning truth for units whose reported action is unreliable; see
[Local run sensor and duct probes](#local-run-sensor-and-duct-probes-0522).

Version 0.5.21 adds the **Learning background drift per window** option
(`learning_drift`, default **0**, unchanged behaviour). With 0 the integrated fit assumes a
constant background. When slow unmodeled heat or loss (sun, people, other heaters, drafts)
decides when the house needs heat, that assumption biases every learned unit effect toward
zero: the unit runs exactly when the house is losing heat faster than modeled. A positive
value makes the background a random walk whose variance grows by that many RLS units per
learning window, so the effect is learned from on/off contrasts instead of absolute levels.
**1** recovers simulated effects within 25% under such a loop, but learns weather slopes
and changed effects more slowly and discards slow exogenous variation; see
[DESIGN.md](DESIGN.md#v0521-closed-loop-bias-and-background-drift). Changing it keeps all
fitted learning, so an already biased fit needs **Reset learning** to benefit.

Version 0.5.20 preserves thermal learning through automatic heat/cool switches.
Intervals with an old-mode action or pending mode acknowledgement are withheld from
learning, including integrated and lagged windows. Same-mode units finishing their runs
retain signed runtime evidence. Challenger resets cannot reuse old comparison scores;
a replacement needs sustained varied evidence and a meaningful prediction improvement.
Restart storage retains fitted coefficients, covariance, counts and disturbance evidence.
On upgrade, an archived fit can be restored when retained observations establish that it
is better; overwritten or evicted learning cannot be reconstructed. Ordinary operation
continues learning, including persistent changes in room response.

## Local run sensor and duct probes (0.5.22)

Some cloud-read units report an `hvac_action` that is stale or contradictory. On 2026-11-21 a
Bryant Evolution Connex read through Carrier's cloud said `heating` for over 76 minutes while
the same snapshot said the indoor unit was off with zero airflow, and `idle` while rooms
warmed. Learning took that as evidence that heating cools the house. Its blower also runs
almost continuously, so "blower running" says nothing either.

Each system's step of **Configure** has optional local sensors that replace the device's
reported action as the truth for that unit's **learning** effort. Control, cycling protection
and fan learning still use the device's reported state. Leaving them empty keeps the previous
behaviour; setting, changing or clearing them keeps all learning.

### Duct probes (recommended)

- **Supply duct temperature**: a probe in the supply plenum, after the coil and any heat strips.
- **Return duct temperature** (optional): a probe in the return duct, before the filter. When
  empty, the return is the system's own `current_temperature` (its thermostat's indoor
  reading). To use a room instead, pick that room's sensor here.

The effort is signed and continuous, from ΔT = supply − return:

| ΔT | Effort |
| --- | --- |
| within ±**ΔT dead band** (`delta_deadband`, default 2 °C) | 0 (blower only, probe offsets) |
| positive | ΔT / **ΔT at full heating** (`delta_full_heat`, default 15 °C), at most +1 |
| negative | ΔT / **ΔT at full cooling** (`delta_full_cool`, default 10 °C), at least −1 |

Typical readings: heating +8…+20 °C (more with electric strips), blower only 0 ± 2, cooling
−8…−12, a defrost in heat mode briefly negative. The sign comes from the air, not from the
device's mode, so a defrost counts as removing heat and a stale cloud mode cannot flip it. A
variable-speed unit at part load gives a proportional fraction, so effects are learned per
full effort. This assumes roughly constant airflow (true for a blower that always runs); if
the blower slows with capacity, part load reads a little high. Effort is capped at ±1: it is
per full unit capacity, and the controller also caps efforts at 1, so strips beyond a full
ΔT saturate rather than count extra. The probes are sampled on each update of either probe,
of the system (fallback return), and on each controller tick, and integrated over the
interval; no extra smoothing is applied.

A probe that is unavailable, unknown, or has neither changed nor reported for longer than
**Sensor stale after** (`stale_after`, default 720 minutes) makes that unit's intervals
uncertain: they are withheld from learning like a mode transition, unless a trusted run
sensor is also set (below). There is never a fallback to the device's reported action.

### Run sensor

**Run sensor** selects a local sensor that shows whether the unit is really running:

- a `binary_sensor` (on = running), or
- a numeric `sensor` (power or current) with **Run threshold** (default 50): running when the
  value is above the threshold, in the sensor's own unit (W, kW, A …), for example a smart
  circuit monitor on the heat pump's circuit (compressor on/off).

On its own it gives on/off evidence: running in heat mode is heating (+1), in cool mode
cooling (−1), not running idle. In `heat_cool`/`auto` the direction is the House's selected
direction (`active_mode`). Running while the device reports off, fan or dry is uncertain. An
unavailable or stale run sensor withholds the interval, like a probe.

### Both set

ΔT decides the effort. The run sensor is a cross-check and the fallback:

- probes trusted → ΔT effort. If the run sensor disagrees (off with ΔT outside the dead band,
  for example strips on a separate circuit, or on with ΔT inside it, for example a compressor
  start), ΔT still wins and `disagreement` is set;
- probes unavailable/stale, run sensor trusted → the run sensor rule above;
- neither trusted → no evidence for that interval.

### Attributes

`climate.house` shows `action_sources` for each unit: `source` (`delta_t`, `run_sensor` or
`device`), the resulting `action` (a number for ΔT), and as configured `supply`, `return`,
`delta_t`, `effort`, `supply_sensor`, `return_sensor`, `running`, `disagreement`, `problem`
(why there is no evidence), `delta_problem`/`run_problem` (each source's own problem) and the
device's reported `device_action` and `mode`.

### Hardware: two DS18B20 probes on an ESP32 (ESPHome)

Use waterproof stainless DS18B20 probes on one 1-Wire bus (data pin with a 4.7 kΩ pull-up to
3.3 V). Drill a small hole in the supply plenum downstream of the coil and strips (out of the
line of sight of the strips' radiant heat), and one in the return duct before the filter.
Insert the probe tips into the airstream and seal both holes airtight with foil HVAC tape.

```yaml
esphome:
  name: hvac-ducts
esp32:
  board: esp32dev
wifi:
  ssid: !secret wifi_ssid
  password: !secret wifi_password
api:
one_wire:
  - platform: gpio
    pin: GPIO4
sensor:
  - platform: dallas_temp
    address: 0x1c0000031edd2a28  # from the ESPHome log
    name: Supply air
    update_interval: 10s
  - platform: dallas_temp
    address: 0x5e0000031e1a7f28
    name: Return air
    update_interval: 10s
```

Pick `sensor.hvac_ducts_supply_air` and `sensor.hvac_ducts_return_air` in the system's step.
With a circuit monitor on the heat pump's circuit, set it as **Run sensor** too: it keeps
learning going while the ESP32 is offline and flags strips running on another circuit.

## Slow cloud reporters: learning from commands (0.5.23)

Some cloud-read units refresh their state only every hour or two. A Bryant Evolution Connex
read through Carrier's cloud (ha_carrier) fetched new data about every two hours on
2026-11-22, and every setpoint write re-published the *old* `heating` with an old
temperature. Learning from such an action is learning from the past. Without local sensors
(above), House Climate now tags such a unit as a **slow reporter** and learns its effort
from what it can be sure of instead.

Each system's step of **Configure** has:

| Option | Default | Meaning |
| --- | --- | --- |
| **Reported action trust** (`report_trust`) | `auto` | `auto` measures the unit's report cadence: slow when the median gap between its last 48 real reports is above three control intervals (15 min at the default 5), and slow until six gaps are measured. `fresh` always trusts the report (the previous behaviour); `slow` always treats it as slow. |
| **Report timestamp sensor** (`report_timestamp_sensor`) | empty | A sensor whose state is the unit's last real data fetch time. Freshness and the auto cadence then come from it; empty uses the climate entity's own last report time. |
| **Fresh report window** (`report_fresh_minutes`) | 5 | A slow unit's reported action is fact for this many minutes after its report time. |
| **Learn from clear commands** (`command_effort`) | on | Learn a slow unit's effort from the command House Climate sent when it is clearly on or off. |
| **Learn from the rooms' response** (`latent_effort`) | on | Label time that neither a clear command nor a fresh report covers from how the rooms' temperatures moved (latent effort, below). |

**Carrier / Bryant (ha_carrier):** set **Report timestamp sensor** to the integration's
"all data last updated" timestamp sensor, for example
`sensor.living_room_home_all_data_last_updated` (a diagnostic entity, disabled by default:
enable it first). The climate entity's own update time is not usable: command echoes rewrite
it without a new fetch. The websocket timestamp sensor is unavailable when the websocket never
delivers. The indoor/outdoor unit status sensors are frozen on that integration and are not
used.

For a slow unit, each interval's learning effort comes from the first of:

1. a local duct probe or run sensor (above), when configured and trusted;
2. the last **clear command**: House Climate's own on and off targets sit 3 °C from the
   thermostat's reading, so a confirmed target at least 1.5 °C past the estimated
   thermostat reading in the heating/cooling direction is on (+1 heat, −1 cool), at least
   1.0 °C behind it, or mode off, is off (0). The thermostat's reading is an explicitly
   stored `own_sensor` room sensor when set (never a sensor matched on the unit's own
   device, which arrives through the same slow fetch), else its last report moved by the
   house mean's change since then, and that move widens the margins. A command counts once the unit echoes its mode and
   target (within 0.3 °C, for units that round through °F) (or within 2 minutes of sending it) and nobody changed it outside House Climate.
   Transitions are modelled, not skipped: after an on, 0 for a 2-minute start delay and never
   within 5 minutes of the last stop; after an off, 0.5 for a 3-minute tail, then 0;
3. a **fresh report** (within the fresh window), with the usual mode checks;
4. the **latent effort** from the rooms' response (below), filled in about 45 minutes later;
5. otherwise nothing: that time is not learned from. An unlabelled span no longer clears
   the learning windows; it only keeps the windows that contain it from being used until it
   is filled in or has passed. A commanded off span (for example a morning with the unit
   off) stays fully learned.

A unit with local sensors configured that are unavailable or stale uses step 2 too, but never
its reported action. Units that report promptly (`fresh`, or measured fast) are unchanged.

0.5.23 changes learning only (0.5.24 changes a slow unit's thermostat hysteresis, below). Control sees every report of a slow unit exactly as in
0.5.22 (thermostat hysteresis, starts, cycling protection, steady tests). For learning, its
own climate row is learned only from fresh reports (the row is kept).

**Contradiction check:** every fresh report is compared with a settled command label (more
than 5 minutes past the start delay or stop tail). When over 30% of the last 20 checks (at
least 10) disagree, for example a lockout, a hold or a utility curtailment, command labels are
suspended for that unit, a repair issue is raised, and learning uses only its fresh reports
until the rate falls below 10%.

**Latent effort:** a modulating unit's on targets sit only 0–1 °C above the room, so most of
its commands are unclear. The rooms still show whether it ran. In 15-minute blocks House
Climate compares each room's warming or cooling rate, after the modelled outdoor, sun,
background and other units' effects, with how that room responded in blocks whose effort
*was* known (a probe, run sensor, clear command or fresh report): those blocks calibrate
each room's share, offset, noise and the response delay (0–30 minutes). An unlabelled block
gets a label only when the rooms agree on a clear answer: off when the estimate is within
±0.25 of 0, on when it is at least 0.75 in the mode's direction, with a small standard
error and a consistent fit across rooms (a single sunny or draughty room fails it). It
starts after 12 known-on and 12 known-off blocks in the last 7 days with at least 3 rooms
that respond clearly, and never while another unit is also unlabelled. Labels arrive about
45 minutes late, so while it is active the averaged learning windows are evaluated 45
minutes late too. Latent labels fill learning windows but **never raise confidence**: a
window holding any latent time adds no confidence count and does not tighten the
uncertainty confidence is judged on, and room calibration never learns from latent blocks.

**0.5.24:** on 2026-11-22 a slow Bryant's clear on commands turned "unclear" about 30 minutes
after each report, so no learning window completed all evening. Two fixes and one control
change:

- The thermostat hysteresis of a slow unit (how far past its reading the target must be
  before it runs) is no longer learned from transitions seen up to two hours late, which
  made it look about 1.5 °C wide. Both learning and control now use only transitions seen
  cleanly: an idle report and a running report at the same target, both fresh and at most
  the fresh report window apart. Until there are four such points the **Thermostat
  hysteresis** setting (0.5 °C) is used. Units that report promptly keep their learned
  hysteresis as before.
- The house-mean move since a stale report no longer widens the "on" margin when it is in
  the commanded direction (the house warming under a heat command is the command working,
  and the estimate already includes it). A move against the command, and the "off" test,
  widen it by half its size, at most 0.5 °C (it was the full size, either way).
- A unit already labelled running stays on while its estimated reading is at least 0.5 °C
  short of the target *and* the house is still warming (cooling) at 0.01 °C per 5 min or
  more over the last 15 minutes, as its thermostat latches until it reaches the target.
  Once the house flattens, that time is left unlabelled.
- A fresh report of the unit running at a small, unclear gap keeps the command's on label
  instead of dropping it (the thermostat runs with its target just above its reading); a
  fresh report of it idle or off labels it off. Only reports made after the command count,
  and each fresh report is checked against the label in effect when it was made.

The House thermostat's `action_sources` attribute (and the learning sensors' attributes)
now update in the UI as they change; before, the frontend could keep showing `{}`. They are
also rounded to 4 significant digits, and **House learning** shows per room only each
unit's and source's effect, effective effect, confidence and effective samples (no
interaction/lag terms, saved-model coefficients or per-room disturbed copy), so its
attributes stay under Home Assistant's 16 KB recorder limit.

When a cloud unit's reading arrives before its report timestamp sensor updates, its
command label is kept until the timestamp arrives (at most 10 minutes) instead of being
estimated from the previous report.

`climate.house` `action_sources` shows, for a slow unit: `source` (`command`, `report`,
`latent` while waiting for its late label, or none), `slow` and `slow_reason` (mode, measured gaps, median gap), `report_age_s`,
`report_fresh`, `command` (`mode`, `target`, `own_est`, `own_source`, `correction`, `gap`,
`class`, `since`, `transition`, and `reason` when unconfirmed), `contradictions` (`checks`,
`rate`, `suspended`), `latent` (`u_hat`, `se`, `chi2`, `label`, `block`, `delay_min`,
`anchors_on`, `anchors_off`, `rooms`, `ready`) and `coverage_24h`: the share of the last 24 h
labelled by each source (`latent` once filled in), `skipped`, and `windows` (share with an
accepted learning window). Coverage is the number to watch.

The start delay, restart guard and stop tail (2, 5 and 3 minutes), the 1.5/1.0 °C margins
the check settings and the 15-minute latent block are configuration constants
(`COMMAND_DEFAULTS` in `const.py`), not UI options. Existing learning is kept; nothing is
reset, and stored data from 0.5.22 loads unchanged.

## Steady operation and cycling protection

Defaults are `min_run_minutes=10`, `min_off_minutes=5` and `max_starts_per_hour=3`.
Options expose global defaults and optional per-system overrides. Commands reserve starts immediately; **reported `hvac_action` transitions**, including
changes between control passes, confirm them without double counting. With known idle action reports, pending starts
keep demand on until acknowledged, then minimum run counts from the later report. Store retains start/stop clocks and the rolling
hour of starts. Recorder history seeds them before control, and a reload keeps those clocks.
Without evidence, the first known action begins a conservative observation period.

The joint objective adds `switch_penalty=0.05` per start/stop and
`effort_change_penalty=0.005` per absolute effort change. These tunables discourage
switching unless the predicted objective improvement justifies it. Exploration and
rounding obey the same protection. Physical units can still stop themselves; the integration
constrains its demand commands using the action evidence it receives.

`comfort_band=1` means ±0.5 °C about the House setpoint. When **every counted
filtered room reading** lies inside that band, each unit keeps its commanded
on/off state and can only modulate. If even one room is outside, the objective may start or
stop units to improve balance—even if the house average is already in band. This is
separate from the heat/cool mode `deadband`.

`climate.house` exposes `cycling[system_entity]` with `starts_last_hour`, `run_minutes`
and `off_minutes`. `last_decision` explains “held on/off for cycling protection”. If an
off hold cannot be achieved within the device's target limits, or there is no temperature
reference, the unit is commanded off. An on hold with no reference keeps its existing target.
Fixed House heat/cool modes always command that direction; only `heat_cool` selects between them.

The ten-minute run default is conservative relative to the [EA Technology/DECC study](https://www.gov.uk/government/publications/heat-pump-performance-effects-of-cycling),
which found rapid cycling harmed performance. [Trane documents a five-minute compressor off delay](https://www.trane.com/residential/en/resources/glossary/hvac-short-cycling/),
and [Mysa documents three cycles/hour for heat pumps](https://getmysa.gorgias.help/en-US/understanding-heating-or-cooling-delays-3619484).
These are configurable defaults, not universal compressor specifications.

## Room priority modes

`select.house_priority_mode` selects a named set of room weights. The initial **balance**
mode preserves your existing weights on upgrade. For example, create **night**, **day**
and **guests** to reduce guest-room priority overnight and give those rooms equal priority
when occupied. Weights are positive relative priorities; 1 and 3 mean a room contributes
one third as much as the other room.

In **Configure**, use **Priority mode action** to add, edit, rename or delete a mode.
**configure** follows the usual sensor/system wizard and edits the active mode's weights;
**edit** lets you choose another mode. Add/edit saves after the last sensor's weights;
rename/delete saves immediately. The last mode cannot be deleted. New modes start with weights of 1; newly added sensors get
weight 1 in every mode unless you edit it, and removing a sensor removes it from every mode.
If the active mode is deleted, the first remaining mode becomes active.

Selecting a mode runs control immediately and persists across restarts. It updates the house
mean, joint thermal allocation, fan rewards and the `minor_weight_share` health threshold. Spread
remains the range of eligible room temperatures. Mode changes preserve thermal learning and
fan room statistics; fan preferences are recomputed under the selected weights.
`climate.house` attributes `priority_mode` and `priority_weights` show the current priorities,
and `last_decision` names the mode. The existing `active_mode` attribute still means heat/cool.

There is no built-in scheduler. Use ordinary Home Assistant automations calling
`select.select_option`. After creating modes named **day** and **night**, for example:

```yaml
alias: House room priorities by time
triggers:
  - trigger: time
    at: "07:00:00"
    id: day
  - trigger: time
    at: "22:00:00"
    id: night
actions:
  - action: select.select_option
    target:
      entity_id: select.house_priority_mode
    data:
      option: "{{ trigger.id }}"
```

A manual override is simply selecting a mode (for example **guests**) in the UI or with the
same action. It remains selected until another selection, including the next scheduled one.
Disable or condition the automation if you want the override to outlast the next schedule.

## Warmer / colder

Set the mode on `climate.house` to **heat**, **cool**, or **heat_cool** (automatic heat/cool selection). Its target starts at 21 °C and is restored after restart. The thermostat card's +/− buttons adjust the house target in 0.5 °C steps.

Press `button.house_warmer` or `button.house_colder` to change the same target by ±0.5 °C. A target or mode change runs joint allocation immediately; repeated presses retain effort dwell and do not accumulate integral or rounding corrections. **Off** turns all available systems off.

`switch.house_climate_control` enables control by default. Turning it off observes and records without sending any commands, including off, fan and vane commands. Turning it back on immediately re-applies the house settings. The switch state survives restarts.

`sensor.house_temperature`, `sensor.house_temperature_spread`, and one `sensor.house_<system>_offset` per system explain the current readings and adjustments. `climate.house` exposes `last_decision`, the readings used, and the selected mode. Entity IDs shown here are the defaults generated by Home Assistant; renamed or conflicting IDs may differ.

Version 0.2.1 detects frozen sensors: a numeric value unchanged for `frozen_after` hours
(default **4**, tunable in options) is marked **not reporting** when systems have actually
heated or cooled for at least one hour of that window. Idle systems alone never trigger this.
Value-change clocks and observed activity persist in the Store; recorder history seeds startup
when available, so HA restarts and repeated identical reports cannot make old values fresh.
A sensor automatically rejoins on its first value change. If its registered device also exposes
a timestamp entity ending in `_last_seen`, an age beyond `stale_after` independently excludes
it until that timestamp becomes fresh. No device protocol or fixed entity IDs are required.

Not-reporting sensors are excluded from house temperature, balancing, exploration confidence,
and learning; their learning rows remain unchanged. Home Assistant Repairs names each affected
sensor and its last real change and asks you to check its battery. `climate.house` exposes
`not_reporting` details and includes them in `last_decision`; repairs clear on recovery.

Changes made directly on physical systems are noted in `last_decision` and re-asserted at the next interval. Sensors older than the configurable stale limit (default 720 minutes / 12 hours), unknown, unavailable, or nonnumeric are excluded. With no usable house sensors, targets fall back to the house setpoint, subject to cycling protection; a system with no positive learned reach receives no new start for thermal benefit. If a device lacks its own sensor reading, its target uses the house mean as a proxy and the decision explains this fallback. An unavailable system or failed service call does not block the others.

## Online learning and visibility

Each room learns `ΔT = a × Δ + Σ [(b + g × Δ) × signed_runtime_fraction + h × lagged_runtime] + Σ [(e + g × Δ) × source_effort + h × lagged_source] + c × solar_kW + d` using recursive least squares. HVAC action changes are integrated between passes; commands are never substituted for measured runtime.

In v0.5.12, production learning defaults to rolling **60-minute integrated observations**. Configure `learning_window_minutes` in the tunables step (15–240 minutes, step 1). Changing it preserves learned coefficients and covariances, including challenger and saved models; observation windows refill after reload. It sums temperature changes and every regressor over the same window, then normalizes to one configured interval. Raw room endpoints, after the existing transient/reporting checks, avoid shifting the response relative to runtime with a control median. Control still uses filtered readings. The rate filter allows one minute of small quantized movement while checking cumulative movement against a minute-old anchor, avoiding quarantine merely because reports arrive seconds apart. Missing or rejected intervals discard that room's incomplete window; restart and pause begin new windows. This lets slow, report-on-change sensors contribute their accumulated warming rather than mostly zero per-pass changes.

Every b starts at 0.03 °C per interval. Interactions and lag terms keep their existing priors; background drift has zero mean and covariance **0.0001**, so an unconstrained constant cannot readily substitute for outdoor loss and HVAC heat. Integrated extra-source covariance starts at 0.01 to prevent nearly constant source inputs from acting as another free intercept. Measured rows use their own fitted effects instead of mixing in other rooms' thermostat-sensor response. Overlapping windows earn only elapsed/window fractional activity credit. Forgetting (default 0.998) uses that same fractional clock. Confidence is bounded by both `n/(n+24)` and the squared steady effect divided by its squared effect plus posterior variance; runtime alone cannot certify a tiny, poorly identified effect. On upgrade, physical coefficient means are retained, background drift returns to zero, and old per-pass covariance/count evidence is reopened. Saved regimes receive the same migration.

While a system's least-confident active, weighted room is below `explore_threshold` (default 0.8), it gets a ±0.5 °C two-hour square-wave exploration offset, with different phases per system. The amplitude fades to zero at that threshold and perturbs bounded effort. `last_decision` says **exploring** and explains room-level allocation tradeoffs.

Steady learning runs are selected by **room-level posterior uncertainty**, weighted by the
active priority mode. Short allocator runs do not postpone them. After `excite_after_minutes`
(default **120**) without a steady test, the most uncertain eligible system can run at full,
constant effort for `excite_minutes` (default **60**). A completed steady normal run
supplies the same evidence; a short normal run or nonzero allocation cannot postpone a due
test. An idle unit gets first turn when several are due. Each candidate is checked independently.
The other systems retain their allocated efforts; dither is suspended. A due test overrides
allocation when a counted room is outside the comfort band on the side the mode can help
(too cold in heat, too hot in cool). Inside the band, hold the committed state. Cycling
protection, hand control, availability, House mode and device limits still apply.

Forecasts never refuse a test start. Protection uses each counted room's filtered measured
reading: abort after a strict crossing of setpoint + `test_overshoot` (default **1.5 °C**)
in heat, mirrored below setpoint in cool. A room already beyond that limit at test start
gets a ceiling of its starting reading + **0.3 °C** (minus in cool). Do not stop before the
unit's minimum run, including protection extended by reported starts. A measured ceiling
abort counts as this period's attempt: next eligibility is abort time plus
`excite_after_minutes`. It is recorded separately from steady learning evidence and
survives restart. A test that never starts stays due on the next pass. Learning still
uses reported heating/cooling, including protected device run completion.
A test times out after twice its configured duration if observed steady runtime never completes.
`explore_threshold=0` disables exploration. The decision explains
“testing <unit> for <n> min to learn its effect on <rooms>”.

Every system and binary/proportional extra source also has a learned delayed effect `h`.
Its input is the time-weighted mean effort over the preceding `lag_minutes` (default **60**),
excluding the current interval. `lag_prior` defaults to **0.01** covariance with zero mean.
Forecasts include the known past and the candidate effort entering that window, including
outage thermostat predictions. The steady effect is `b + g × Δ + h` (or `e + g × Δ + h`
for sources); system heating effects retain the nonnegative clamp. Bounded effort history
survives restarts; gaps contribute zero lag feature and no lag learning credit. The v0.5.11 evidence migration described above also applies to saved regimes.

Read `sensor.house_learning` for overall confidence percent (the mean across room/system pairs). Reported system/source effects are in **°C/h**, scaled by `60 / interval_minutes` (×12 at 5 minutes, ×15 at 4 minutes). Internal coefficients, storage and control remain per interval. The top-level `units` attribute is `{"effects": "°C per hour of full effort", "confidence": "%"}`. Under its attributes:

- `systems` → system entity → room sensor: `b` is the fixed effect in °C/h at full effort; `g` is its learned slope in °C/h per °C of outdoor-minus-room temperature; `h` is its delayed effect in °C/h; `steady_std` is posterior uncertainty in the steady effect in °C/h; `blended_b` (°C/h) includes the fixed-part prior blend, temperature interaction and delayed effect; `effective_effect` also applies the nonnegative heat clamp; `influence` is the dimensionless nonnegative normalized control weight (sums to 1 per system when reach is positive); `confidence` is percent; `effective_samples` is the activity count.
- `experiments` → system entity: `uncertainty_score`, `last_steady_test`, `next_eligible` (Unix timestamps for the latter two), `skip_reason` (for example "cycling hold", "reading beyond test ceiling: Parent Room", "not uncertain enough", or "no counted room needs heat"; null when selected/eligible), and `blocked_by` (room entity ID), `blocked_reading` / `blocked_ceiling` (°C), and `blocked_at` (Unix timestamp). The last ceiling-stop record stays available until that unit starts its next test; these fields are null before a stop or after a new test starts.
- `sensors` → room sensor: `a` is heat loss, `c` sun gain in °C/interval/kW, `d` background drift, `fit_error` is the forgetting-weighted RMS prediction error in °C, and `samples` counts valid updates.

Press `button.house_reset_learning` to clear the model and confidence back to neutral priors. It retains the house target, mode and control state and starts learning again. Adding a sensor can restart exploration while that room learns. Confidence measures runtime evidence; learning needs distinct system operation to identify separate effects.

Learning requires outdoor temperature, known HVAC actions, and both temperature endpoints. Missing/stale room readings skip that row; missing outdoor context or a missing system action skips the interval. With no solar source selected its input is zero; a configured missing solar reading or unsupported unit skips the interval. Control continues with the current learned/prior blend during gaps.

## Extra heat, disturbances and pausing learning (0.5.1)

In **Configure**, select optional **Extra heat source entities**, then choose **binary**
(on/off states) or **power** for each. Power inputs use an **on above W** threshold,
default **10 W**; W, kW and MW are supported. These entities are only observed. For
example, a blower switch can indicate an insert running, or a plug power sensor can
indicate a portable heater. Choose an indication that reliably tracks the heat source.
Power sources also offer **Response: proportional** (v0.5.7). Use it for devices such
as an always-running server whose heat varies with its draw. Effort is power in kW,
with zero effort at or below the threshold (a standby floor). The default **on_off**
response preserves existing sources' behavior. Adding, removing or reordering sources
preserves the rest of the thermal model; changing response resets that source's learned
effects because their units change.

Each source adds a learned effect `e` for every room, starting at zero with broad
covariance. Its input is the fraction of the interval it was on, or the time-weighted
mean kW for proportional sources, including power changes between control passes. `sensor.house_learning` exposes `sources → source entity → room`
with fixed `e` and delayed `h` (°C/h at full-on, or °C/h per kW), temperature slope `g`
(°C/h per °C of outdoor-minus-room temperature, additionally per kW for proportional sources),
signed `effective_effect` (°C/h, additionally per kW for proportional sources) at current outdoor/filtered room temperatures, confidence percent and
effective samples. Each source also exposes its `response` and current `effort` (0/1
or kW; null when unknown). Configured
sources are part of the thermal prediction: their operation does not itself discard
thermal samples or fan experiments. Missing source observations skip the thermal interval.
Control continues responding to measured room temperatures.

Unconfigured heat or cooling is detected separately for each room after its mean HVAC
runtime confidence reaches **50%**. A residual outside
`max(0.3 °C, disturbance_sigma × fit_error)` per configured interval for
`disturbance_intervals` consecutive intervals in the same direction marks the room
**disturbed**. Defaults are **3 sigma**, **2 intervals** to flag, and
**3 within-bound intervals** to clear. A newly added source gets time to learn before
its active intervals can flag rooms. Other rooms keep learning; disturbed temperatures
remain in control. Only disturbed members with weight share at least
`minor_weight_share` (default **5%**) invalidate fan experiments; minor disturbed members
are excluded from rewards. `climate.house.disturbed` identifies the rooms and direction,
and `last_decision` says, for example, “unexplained heat in Guest Bedroom; not learning
from it”. Every RLS innovation is clipped to the same bound, including before confidence
reaches 50%, and clipped residuals update fit error so outliers cannot inflate the bound.
Set `disturbance_sigma` to **0** to disable detection and clipping.

`switch.house_learning` defaults to **on**. Turn it off to freeze thermal updates and
fan learning while temperature control continues using the current model. Set
`learning_pause_hours` to **0** (default) to pause until you turn it back on, or choose a
positive duration to auto-resume on the first control pass after the deadline. The switch
and absolute resume deadline survive restarts, including a deadline that expires while
HA is stopped. Resuming starts a fresh interval and fan hold; no paused time is learned.
The switch's `resume_at` and the thermostat's `learning_enabled` / `learning_resume_at`
attributes expose the status.

Inactivity clocks for thermal excitation persist in Store. Unknown clocks are seeded
from retained recorder heating/cooling history before control initializes them; an idle
restart therefore does not erase an earlier run. With no Store or recorder evidence,
observation begins at startup. Downtime never counts as observed runtime.

The seeded ten-day source simulation heats two of three rooms on nine random evenings
(295 full-on five-minute intervals). Mean absolute HVAC coefficient error is
**0.000144 °C/interval** with the source modeled, **0.005379** with it unconfigured and
disturbance protection enabled, versus **0.227647** with protection disabled. Learned
source effects are **0.85005 / 0.69999 / −0.00010**, against truth **0.85 / 0.70 / 0**.
Protection flags each heated room for **286/295** source-on intervals and never flags the
unaffected room; the modeled-source run has no flags. These are deterministic simulated
results, not measured house performance.

## Fan and vane learning (0.3.0)

House Climate also learns which fan and vane/swing settings reduce weighted room temperature
variance while keeping the weighted house mean on your setpoint. It reads each climate entity's
own `fan_modes` and `swing_modes` at runtime. Systems without either list have no corresponding
action. In v0.3.2, `learn_exclude_modes` in Configure is comma-separated text, default **auto**,
matched case-insensitively with whitespace trimmed. It excludes modes from both fan and swing
learning: auto lets the unit choose its own setting, mixing rewards the bandit cannot attribute.
Other advertised modes, including `swing`, remain learnable. An action with every mode excluded
is left alone. A system on an excluded mode moves to a learnable arm at the next scheduler
decision, using that window's one change. Excluded saved arms and choices are dropped on load.
Every learnable option starts equally; no speed or vane position is assumed to be better.

A contextual UCB bandit learns separately for each system and action type, heat/cool mode,
5 °C outdoor band, and running/idle status. It explores untried options, then balances measured
reward with further exploration. Each arm stores per-room mean error versus setpoint and
mean squared error, weighted by observed seconds across clean hold windows. Under the current
normalized weights, reward is `−(Σ w·E[e²] − (Σ w·E[e])²) − λ·(Σ w·E[e])²`.
These statistics survive priority changes and rewards are recomputed before choosing an arm.
There is no fan-statistic forgetting (as in v0.3.2). Legacy scalar-only arms load with empty
room statistics and zero samples so they can relearn; thermal learning is retained.
`fan_reward_lambda` defaults to following `average_weight` (**1** on new installs); an explicit fan override, including zero, is retained. `fan_hold_minutes` defaults to **30 minutes**; a single
global schedule holds each experiment before measuring and selecting the next action. Only one
action of one system changes at a time. Required hold presets continue to be re-asserted.

Windows containing sensor transients, missing/stale/not-reporting members, mode switches or user
setpoint changes are discarded, including events between control passes. Changes of the selected
context also discard a window. Outdoor context is required. The learner and selected settings
persist; restarts begin a fresh full hold without treating downtime as evidence.

`switch.house_fan_control` defaults to **on**. Turn it off to leave fan and vane settings alone
while temperature control continues. `switch.house_climate_control` off suppresses all commands.
Both switch states persist. Outside changes to selected fan/vane settings are re-asserted through
the same global schedule; outside-change notices use the existing two-minute echo grace period.

`sensor.house_fan_learning` shows evidence confidence as a percentage. Attributes under
`systems → system entity → fan/swing → context` show the current sampled `best` setting and
`options` with each option's current `mean_reward`, `samples` and `rooms` error statistics. Context keys are `heat|0|1`, for example:
heat, 0–5 °C outdoors, running. Confidence averages `n/(n+10)` across contexts, with `n` the least
sampled option's count; it measures coverage, not statistical certainty. `last_decision` on both
this sensor and the house thermostat explains exploration, the best setting so far, or re-assertion.
The reset-learning button resets fan/vane learning too.

Quiet hours are optional and **OFF by default**: no fan limits apply unless you enable
`quiet_hours_enabled` in Configure. `quiet_start` defaults to **22:00**, `quiet_end` to **07:00**,
using Home Assistant local time and supporting midnight crossings (end exclusive; equal times
mean no quiet window). Each system's optional `quiet_max_fan` selector comes from its advertised
fan modes. During quiet hours, options after that maximum in list order are excluded, with no
exception for `auto`. Outside quiet hours all learnable modes are eligible. With no maximum
selected there is no quiet cap. A quiet cap takes effect on the first pass inside the window,
interrupting the current experiment and discarding its sample, with at most one action changed
per pass; vanes have no quiet restriction.

## State and recording

The integration persists the target, mode, integrators, offsets, and last mode-switch time in Home Assistant's `Store`, with `RestoreEntity` as a thermostat-state fallback. Each interval records every member sensor (including unavailable/stale readings), outdoor temperature, solar power, occupancy, and each system's observed mode, target, offset, and HVAC action. Observations are taken before commands. Records older than 30 days are pruned on each control run. Data lives in `.storage/house_climate.<entry_id>` under the HA config directory.

The Store also persists model coefficients, covariance, confidence counts and fit errors. Restarting retains learning and begins a fresh runtime interval rather than guessing what happened while HA was stopped. Config-entry version 4 stores named priority modes and migrates missing `average_weight` to **1.0**, preserving explicit fan overrides. Version 3 introduced named priority modes. Upgrades preserve existing sensor weights in balance, remove obsolete v1 room mappings, and retain other settings and control state. The active priority mode is stored alongside control state.

## Development

```sh
uv sync --group dev
.venv/bin/pytest -q tests
uv run ruff check custom_components tests
uv run ruff format custom_components tests
```

The dev group pins `pytest-homeassistant-custom-component==0.13.375`, which targets HA 2026.10.4. The controller, thermal learner and `fans.py` have no Home Assistant imports. Tests include a seeded two-day, six-room simulation with the real controller, nonuniform system effects, day/night weather, solar and cycling thermostats. Every learned b must be within 0.003 °C/interval of truth; the house mean must stay within 0.5 °C throughout day two, with lower final spread than learning disabled and over 80% mean learning confidence. Steadier operation can leave some pairs exploring longer.

Fan tests include a separate seeded physical-house simulation with three anonymous fan options,
5-minute physical steps and 600 half-hour experiments. The bandit must discover the setting that
reduces equilibrium spread from 4.0 °C to 0.6 °C, select it in over 90% of the final 100 windows,
and keep the mean within 0.05 °C of target. HA tests verify commands, hold timing, switches,
outside changes, skipped windows, options and Store reloads.


The four-hour noisy cycling regression compares the same two-room plant and seeded readings,
with one-minute passes and a restart midway. Unconstrained allocation toggles on every pass.

| Metric | Unconstrained | Protected |
|---|---:|---:|
| On/off changes | 240 | 18 |
| Starts | 120 | 9 |
| Shortest completed run | 1 min | 11 min |
| Shortest completed off interval | 1 min | 13 min |
| Maximum starts in a rolling hour | 30 | 3 |
| Mean absolute house-average error | 0.0720 °C | 0.0748 °C |
| Mean max−min room spread | 1.8495 °C | 1.8500 °C |

The shared-sensor 12-hour replay now reaches mean **22.6444 °C** (target 22.5) and weighted
standard deviation **0.4362 °C**. The late-sensor replay starts B after the initial five-minute
off hold and ends at **0.8361 °C** weighted standard deviation, versus **2.4516 °C** for the
frozen v0.4.1 comparison. The original fractional-duty two-day benchmark reaches final
max−min spread **0.6888 °C** (v0.5.2: **0.1512 °C**), with day-two mean
**20.5269–21.2575 °C**, target 21 °C. Its old exact-spread bound changes to 0.75 °C to reflect
the intentional comfort swing; coefficient accuracy and the ±0.5 °C mean check remain.
These are deterministic simulations, not measured house performance. `DESIGN.md` records
historical v0.5.2 results and the current test changes.

## Lasting room changes

Each room learns a fast challenger alongside its protected active model. A lasting
change can become the new normal after the challenger predicts at least 30% better
in 80% of the two-hour blocks over 24 hours, with evidence across day/night and every
system running/idle. Brief heater use and recurring evening heat do not qualify.
The previous model is saved, including all its learning; up to three saved models
are kept per room, evicting the one that has gone longest without fitting. Returning
to a proven saved model needs only four hours of evidence. All models and evidence
survive restarts.

Each room sensor creates controls named after that sensor:

- **Accept new normal**: use the challenger immediately and save the previous model.
- **Relearn room**: restart that room's active learning, keeping saved models.
- **Temporary change**: hold the current model and pause room learning and automatic
  model changes. Turn it off manually, or configure `temporary_hours` for auto-off
  (default 0 means manual). Ordinary temperature control continues.

Options expose `regime_margin` (default 0.30), `regime_hours` (24),
`regime_return_hours` (4), and `temporary_hours` (0). Windows use complete two-hour
blocks; missing data or insufficient runtime/day-night variety can delay a switch.
A warning repair appears after 12 hours of continuous disturbance, suggesting
**Accept new normal** if the room has changed. It clears on a switch or recovery.

`sensor.house_learning` includes each room's active model, saved models with last-fit
timestamps, and challenger advantage in percent. Positive advantage means the
challenger predicts better. Removing a room sensor removes its controls and models.

In the seeded simulations, a permanent window change and a week of portable AC
were accepted after 24 h 10 min. Removing the AC restored the unchanged original
model after 4 h; bringing the AC back a week later reused its saved model after 4 h.
A two-hour heater and nightly unconfigured stove caused no switches.

## Average versus balance (0.5.6)

With `objective: "variance"`, Configure's **Average vs balance (lower = keep rooms even, higher = hold the average on the setpoint)** controls the legacy allocator independently of fan learning. Existing installations migrate to 1.0; choose 0.2 manually to favor balance. This is a soft objective, not a maximum room-gap guarantee. A finite weight still trades some spread for mean improvement, and weak room reach can leave cold rooms cold.

The deterministic 12-hour weak-basement replay starts at 25/20.2/20.2 °C with setpoint 22.5 °C and weights 1:2:2. A's room effects are 0.83/0.03/0.09 and B's 0.37/0.02/0.09 °C per five-minute full-output interval. Because live heat losses were not supplied, the fixture assumes outdoor 7 °C, loss coefficients 0.01/0.000758/0.003409 per interval, a fixed known model and continuous actuators. These are simulated results, not a fitted forecast for the real house. Spread below is normalized weighted RMS deviation (the square root of J's spread term).

| λ | Living °C | Cold rooms °C | Average °C | Weighted RMS spread °C | Peak integral bias °C |
|---|---:|---|---:|---:|---:|
| 1 | 24.166 | 20.061 / 19.704 | 20.739 | 1.721 | 0 |
| 0.5 | 22.567 | 19.874 / 19.044 | 20.081 | 1.298 | 0 |
| 0.2 | 20.886 | 19.690 / 18.377 | 19.404 | 0.946 | 0 |
| 0.1 | 20.094 | 19.606 / 18.072 | 19.090 | 0.850 | 0 |

At 0.2 the weighted spread is 45% smaller than at 1, and the integral-on replay exactly matches integral-off. The average remains 3.10 °C below setpoint. The final living-to-cold gaps are 1.20/2.51 °C; a 0.5 °C gap cannot be promised by this objective or these assumed losses.


## Temperature-dependent effects (0.5.8)

Each system and observed source now learns a fixed effect plus a temperature slope,
`fixed + g × (outdoor − room)`. This lets heat pumps learn weaker output in colder weather
and fans learn cooling or warming from outdoor air, without a predefined device curve.
Systems retain the nonnegative heating-effect clamp; source effects can have either sign.
Forecasts hold the starting temperature difference throughout the horizon so allocation
stays affine in effort. Outage thermostat predictions update the difference each simulated step.

The **Temperature interaction prior covariance** option (`interaction_prior`, default
**0.0001**) keeps slopes near zero until there is enough variation in temperature difference.
All slopes start at zero. Upgrading preserves fitted effects, full covariance, counts and
main/challenger/saved models, inserting the new columns without resetting learning.
Changing a source's response units resets both its fixed and interaction columns.

Seeded simulations learn heat-pump **g=0.01189690** (truth 0.012), with held-out prediction
RMSE **0.00053412 °C** versus **0.01787796 °C** for fixed-only learning. A whole-house fan
learns **g=0.01992620** (truth 0.02), with fixed effect **−0.00093106** (truth 0).
With constant temperature difference, **g=−0.0000027515** and allocated effort differs
from the old model by less than **1e−9**. These are deterministic simulations; see
[DESIGN.md](DESIGN.md) for conditions and migration details.

## Delayed-response regression (0.5.9)

A seeded plant with a pure 40-minute delay and true steady response **0.300 °C/hour**
learns **0.294 °C/hour** with the lag model, versus **0.015 °C/hour** with the v0.5.8
same-interval model. The learned forecast makes the allocator use the unit for the cold room.
Tests also cover a full 60-minute steady experiment after repeated five-minute allocator runs,
confidence growth, measured ceiling safety, short-run eligibility, migration and source response changes.


## v0.5.11 cycling and recorder regression

A commanded start reserves a start immediately, even while `hvac_action` still says idle.
Its later heating report confirms that reservation and extends the minimum run from
the reported start, without counting the same start twice. Stops likewise protect both
command and report times. Separate rolling command/report quotas prevent delayed
reports from releasing a start slot early. Conservative command reservations survive
service failure and restart. Explicit House off still takes effect immediately.

On/off hysteresis uses the committed command as the reference for the existing
switch cost: a change must improve the thermal objective by more than the switch
penalty plus effort movement cost. If every counted room is in the comfort band,
retain that committed state. Minimum run/off and starts/hour remain hard bounds
after feedback, exploration and target rounding. A confirmed autonomous thermostat
stop also enforces the off delay before another call.

The bundled `tests/data/night-1104.txt` regression checks the real room inputs with
a thermostat whose action reports lag commands by one pass. It also independently
fits 48-minute warming rates to measured heating fractions and outdoor difference.
See DESIGN.md's v0.5.11 section for estimates, ablations and limits of this export.


## v0.5.12 learning window

The night regression now replays production learning at 60 minutes with the same
acceptance limits. Independent OLS remains a separate 48-minute reference. Steady
heating effects in °C/hour (fresh / small prior) are living 1.271 / 1.271,
downstairs 0.541 / 0.541, guest 0.528 / 0.527, parent 1.290 / 1.289,
Annabelle 1.531 / 1.530, Wesley/Gabriel 1.709 / 1.708. Every room stays within
35% of OLS and below 20% confidence. The controller replay makes 12 starts,
with minimum run/off times of 16/12 minutes (excluding the initial off period).
Mean absolute house error is 0.3724 °C versus 0.2719 recorded; mean room spread
is 2.7940 °C versus 2.9343 recorded. Both remain within the existing +0.2 °C limits.


## v0.5.13 jitter-tolerant learning

Learning temperatures now use a time-weighted trailing mean (`learning_average_minutes`,
default 10, configurable from 1–60 in options). All inputs shift earlier by half
that span to keep temperature and effort aligned. Control keeps its robust median.
Each sensor learns a persisted jitter scale; only movement beyond four scales
opens a transient. Short excursions exclude their own duration; more than a
quarter-window of excursion time withholds the observation. Quantized steps and
ordinary jitter stay in the mean and do not produce “sensor transient ignored”.

The two-minute ±0.5 °C night replay completes 162 windows for both Parent and
Wesley/Gabriel, earning 7.653 Bryant effective samples each. Their learned Bryant
effects are 1.275 and 1.659 °C/hour, versus independent references 1.344 and 1.774.
Tests also cover a flagged/excluded 3 °C ten-minute spike, a discarded thirty-minute
excursion, quantized last-value averaging, alignment, and old filter state loading.
See DESIGN.md for timing, masks, noise-scale adaptation and acceptance details.


## v0.5.14 experiment safety and evidence

This historical forecast gate and immediate retry policy is superseded by v0.5.18's
measured ceilings and attempt cooldowns described above.

Steady tests judge the unit's added heat/cooling against its baseline allocation, so an
already warm room with negligible unit reach cannot veto learning through unrelated drift.
Room-specific blocker diagnostics explain real safety vetoes. Due tests override balance
allocation, including brief normal operation; failed or aborted attempts retry on the next
pass instead of resetting the evidence deadline. Regressions cover both heat and cool,
two successive 60-minute tests under balance restraint, and the supplied November 5
19:14 room temperatures. The replay uses representative under-learned effects and drift
because the live fitted model and priority weights were not supplied.


## v0.5.15 off targets and delayed starts

Off demand now uses a fixed, configurable `off_margin=3.0` °C relative to each
unit's own sensor, mirrored for cooling, without dither. If device limits cannot
produce an off-side target, House Climate sends HVAC off. On targets are unchanged.
A reported start while commanded off is counted and evaluated immediately: if it
violates minimum off time or is unwanted, House Climate sends a holding off target
and reports “unrequested start stopped”. A commanded start reported late receives
its full minimum run from that report. Tests include the November 5 22:13–22:28
own-sensor replay and five/fifteen-minute acknowledgement delays, alongside the
November 4 recorder and noisy cycling regressions.


## v0.5.17 on targets and protected run completion

Non-modulating units now receive their own reading plus `on_margin=3.0` °C for
heat (minus for cool), rounded away to the target step and clamped to device limits.
Each pass refreshes that clearance while House Climate wants the unit on, including
minimum-run holds and steady tests. This prevents ordinary own-sensor movement
between cloud reports from ending a run early. Modulating units retain their
proportional targets, with at least one device step of required-on clearance.
Both margins are configurable under Tunables.

A unit still heating/cooling after House Climate's off command can be completing
its own minimum run or protection. House Climate keeps its off target, sends no
extra commands, and explains “<unit> finishing its own run”. This continuation
counts no new start; learning still uses the reported heating/cooling. A new
idle-to-heating/cooling transition while commanded off remains an unrequested start.
Commanded state governs hysteresis and comfort holds.


## v0.5.18 centered comfort band

`objective` is selectable in the tunables: **band** (new default) or **variance** (legacy J).
The 13:03 November 6 regression, using explicitly documented confidence assumptions within
the supplied 2–12% range, reduces the 45-minute weighted maximum deviation from **1.67000 °C**
without heat to **1.56232 °C** with Bryant heat. Band starts it; variance stays off.
The exact saved model was not supplied: raw effects without the confidence blend instead
predict **2.01250 °C** on. DESIGN.md and `tests/test_band.py` record both cases.
Tests cover the cool mirror, minor hot Office comfort hold, no helpful counted room,
forecast-independent test starts, minimum-run measured aborts and persistent retry timing.
The November 4 replay and cycling checks retain their original acceptance limits.


## v0.5.19 mode changes and test-stop history

Every non-off unit mode command is followed by its target in the same pass,
including immediate House mode/setpoint changes. This handles thermostats with
separate stored heat/cool targets even when the old reported target matches the
new target. A delayed mode acknowledgement with the old target does not produce
a “changed outside house control” note.

The learning sensor's `experiments` attribute retains the last room ceiling stop
(room, reading, ceiling and `blocked_at` Unix timestamp) until the unit's next test starts.
