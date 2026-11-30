"""Value-change and actual HVAC activity tracking, independent of HA metadata."""

from statistics import median

from .const import (
    CADENCE_GAPS,
    CADENCE_MIN_GAPS,
    CADENCE_SLOW_INTERVALS,
    COMMAND_DEFAULTS,
)


class Reporting:
    """Keep numeric changes and the union of observed heating/cooling intervals.

    Frozen status latches until a value change. Unknown states and repeated reports
    do not reset the clock. Downtime is never counted as observed HVAC runtime.
    """

    def __init__(self, saved=None):
        saved = saved or {}
        self.sensors = saved.get("sensors", {})
        self.intervals = saved.get("intervals", [])
        self.actions = {}
        self.observed_at = None
        self.cadence = ReportCadence(saved.get("cadence"))
        # v0.5.25: checks recorded before rejected commands were recognised
        # counted a command the unit never took as a contradiction; start over.
        self.checks = CommandChecks(
            saved.get("checks") if saved.get("checks_version") == 2 else None,
            saved.get("rejected"),
            saved.get("limits"),
        )

    def activity(self, now, actions, window):
        if self.observed_at is not None and any(self.actions.values()):
            self.add_interval(self.observed_at, now)
        self.observed_at = now
        self.actions.update(actions)
        self.intervals = [
            [max(start, now - window), end]
            for start, end in self.intervals
            if end > now - window
        ]

    def add_interval(self, start, end):
        if end <= start:
            return
        intervals = sorted([*self.intervals, [start, end]])
        self.intervals = []
        for start, end in intervals:
            if self.intervals and start <= self.intervals[-1][1]:
                self.intervals[-1][1] = max(end, self.intervals[-1][1])
            else:
                self.intervals.append([start, end])

    def observe(self, sensor, value, now):
        if value is None:
            return
        previous = self.sensors.get(sensor)
        if previous is None or previous["value"] != value:
            self.sensors[sensor] = {"value": value, "changed": now, "frozen": False}

    def frozen(self, sensor, now, window):
        if not (state := self.sensors.get(sensor)):
            return False
        start = max(state["changed"], now - window)
        runtime = sum(max(0, end - max(begin, start)) for begin, end in self.intervals)
        if now - state["changed"] >= window and runtime >= 3600:
            state["frozen"] = True
        return state["frozen"]

    def to_dict(self):
        return {
            "sensors": self.sensors,
            "intervals": self.intervals,
            "cadence": self.cadence.to_dict(),
            "checks": self.checks.to_dict(),
            "checks_version": 2,
            "rejected": self.checks.rejected,
            "limits": self.checks.limits,
        }


class ReportCadence:
    """Per-system gaps between successive device reports (v0.5.23).

    A report time is the device's own fetch timestamp when one is configured,
    else the climate entity's `last_reported`. Only a later time adds a gap, so
    repeated writes of one fetch (command echoes) never shorten the cadence.
    """

    def __init__(self, saved=None):
        self.systems = {
            key: {"last": value.get("last"), "gaps": list(value.get("gaps", []))}
            for key, value in (saved or {}).items()
        }

    def observe(self, key, reported):
        if reported is None:
            return
        state = self.systems.setdefault(key, {"last": None, "gaps": []})
        last = state["last"]
        if last is not None and reported > last:
            state["gaps"] = [*state["gaps"], reported - last][-CADENCE_GAPS:]
        if last is None or reported > last:
            state["last"] = reported

    def status(self, key, trust, interval_minutes):
        """(slow, reason): forced by `trust`, else the median gap decides.

        Fewer than CADENCE_MIN_GAPS gaps count as slow: trusting an unknown
        cloud device is what cost two days of learning in November 2026.
        """
        gaps = self.systems.get(key, {}).get("gaps", [])
        reason = {"mode": trust, "gaps": len(gaps)}
        if gaps:
            reason["median_gap_s"] = round(median(gaps))
        if trust in ("slow", "fresh"):
            return trust == "slow", {**reason, "mode": f"forced {trust}"}
        if len(gaps) < CADENCE_MIN_GAPS:
            return True, {**reason, "bootstrap": True}
        return median(gaps) > CADENCE_SLOW_INTERVALS * interval_minutes * 60, reason

    def to_dict(self):
        return self.systems


class CommandChecks:
    """Fresh reports cross-checking command labels; suspends contradicted labels.

    Each distinct fresh report is one check. Above the suspend rate over the
    last checks (with a minimum count) command labels are suspended until the
    rate falls below the clear rate, or (v0.5.25) the last `command_clear_run`
    checks all agree; a clear by that run keeps only the run, so one later
    contradiction does not suspend again at once.

    `rejected` (v0.5.25) holds, per system and commanded mode, the report time
    at which a fresh report showed a command in that mode was not taken (the
    unit kept another setting). Cleared when a later report shows one taken.

    `limits` (v0.5.28) learns the setpoint a unit accepts per mode. Live 11-28:
    the Bryant took heat setpoints up to 25 °C and kept its old one (21.5 °C)
    for every 25.5-27 °C target, so it idled all night at a 20 °C house. A
    refused target past the best accepted one sets a limit at that accepted
    target (or one step inside the refused one); a target taken at or past the
    refused one, or `setpoint_limit_hours` without a refusal, clears it.
    """

    def __init__(self, saved=None, rejected=None, limits=None):
        self.systems = {
            key: {
                "results": list(value.get("results", [])),
                "suspended": bool(value.get("suspended", False)),
                "checked": value.get("checked"),
            }
            for key, value in (saved or {}).items()
        }
        # The state before each system's last check, for `retract` (not saved).
        self.undo = {}
        self.rejected = {
            key: dict(modes) for key, modes in (rejected or {}).items() if modes
        }
        self.limits = {
            key: {mode: dict(entry) for mode, entry in modes.items()}
            for key, modes in (limits or {}).items()
            if modes
        }

    def check(self, key, reported, contradicted, settings=None):
        """Record one cross-check of the report at `reported`; once per report."""
        settings = {**COMMAND_DEFAULTS, **(settings or {})}
        state = self.systems.setdefault(
            key, {"results": [], "suspended": False, "checked": None}
        )
        if state["checked"] is not None and reported <= state["checked"]:
            return
        self.undo[key] = {
            "reported": reported,
            "checked": state["checked"],
            "results": list(state["results"]),
            "suspended": state["suspended"],
        }
        state["checked"] = reported
        state["results"] = [*state["results"], bool(contradicted)][
            -settings["command_checks"] :
        ]
        rate = self.rate(key)
        run = settings["command_clear_run"]
        clean_run = len(state["results"]) >= run and not any(state["results"][-run:])
        if state["suspended"] and clean_run:
            state["suspended"] = False
            state["results"] = state["results"][-run:]
        elif (
            len(state["results"]) >= settings["command_min_checks"]
            and rate > settings["command_suspend_rate"]
        ):
            state["suspended"] = True
        elif rate < settings["command_clear_rate"]:
            state["suspended"] = False

    def retract(self, key, reported):
        """Undo the check of the report at `reported` if it was the last one
        (a later look at the same report showed the command was refused)."""
        undo = self.undo.get(key)
        if undo is None or undo["reported"] != reported:
            return
        state = self.systems[key]
        state["checked"] = undo["checked"]
        state["results"] = undo["results"]
        state["suspended"] = undo["suspended"]
        del self.undo[key]

    def verdict(self, key, mode, reported, taken):
        """A fresh report at `reported` showed a command in `mode` taken or not."""
        modes = self.rejected.setdefault(key, {})
        if taken:
            modes.pop(mode, None)
        else:
            modes[mode] = reported
        if not modes:
            self.rejected.pop(key, None)

    def setpoint(self, key, mode, target, taken, now):
        """A fresh report showed a heat/cool `target` taken or refused."""
        if mode not in ("heat", "cool") or target is None:
            return
        direction = 1 if mode == "heat" else -1
        entry = self.limits.setdefault(key, {}).setdefault(
            mode, {"accepted": None, "refused": None, "refused_at": None}
        )
        accepted, refused = entry["accepted"], entry["refused"]
        if taken:
            if accepted is None or direction * (target - accepted) > 0:
                entry["accepted"] = target
            if refused is not None and direction * (target - refused) >= 0:
                entry["refused"] = entry["refused_at"] = None
        else:
            if refused is None or direction * (target - refused) < 0:
                entry["refused"] = target
            entry["refused_at"] = now
            if accepted is not None and direction * (accepted - target) >= 0:
                entry["accepted"] = None

    def limit(self, key, mode, now, step=0.5, hours=24):
        """The setpoint not to pass in `mode`, or None."""
        entry = self.limits.get(key, {}).get(mode)
        if not entry or entry["refused"] is None:
            return None
        if now - entry["refused_at"] > hours * 3600:
            entry["refused"] = entry["refused_at"] = None
            return None
        if entry["accepted"] is not None:
            return entry["accepted"]
        direction = 1 if mode == "heat" else -1
        return entry["refused"] - direction * step

    def is_rejected(self, key, mode):
        return mode in self.rejected.get(key, {})

    def rate(self, key):
        results = self.systems.get(key, {}).get("results", [])
        return sum(results) / len(results) if results else 0.0

    def suspended(self, key):
        return self.systems.get(key, {}).get("suspended", False)

    def status(self, key):
        results = self.systems.get(key, {}).get("results", [])
        return {
            "checks": len(results),
            "rate": round(self.rate(key), 3),
            "suspended": self.suspended(key),
            **(
                {"rejected_modes": sorted(self.rejected[key])}
                if self.rejected.get(key)
                else {}
            ),
            **(
                {
                    "setpoint_limits": {
                        mode: entry
                        for mode, entry in self.limits[key].items()
                        if entry["refused"] is not None
                    }
                }
                if any(
                    e["refused"] is not None for e in self.limits.get(key, {}).values()
                )
                else {}
            ),
        }

    def to_dict(self):
        return self.systems
