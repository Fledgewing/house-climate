"""Selector-based configuration for arbitrary sensors and systems."""

from copy import deepcopy

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector

from .const import (
    DEFAULT_RUN_THRESHOLD,
    DEFAULTS,
    DELTA_DEFAULTS,
    DOMAIN,
    REPORT_DEFAULTS,
    REPORT_TRUST,
)
from .priority import modes


def entities(domain, multiple=False, device_class=None):
    config = {"domain": domain, "multiple": multiple}
    if device_class is not None:
        config["device_class"] = device_class
    return selector.EntitySelector(selector.EntitySelectorConfig(**config))


def number(low, high, step=0.1):
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=low, max=high, step=step, mode=selector.NumberSelectorMode.BOX
        )
    )


class HouseSteps:
    """Shared wizard; selecting a new list adds/removes members in options."""

    async def async_step_user(self, user_input=None):
        if not hasattr(self, "settings"):
            self.settings = deepcopy(DEFAULTS)
        errors = {}
        if user_input and user_input.get("priority_action", "configure") != "configure":
            self.mode_action = user_input["priority_action"]
            return await self.async_step_priority()

        if user_input is not None:
            own_ids = {
                entity.entity_id
                for entity in er.async_get(self.hass).entities.values()
                if entity.platform == DOMAIN
            }
            if not user_input["sensors"] or not user_input["systems"]:
                errors["base"] = "empty_selection"
            elif own_ids.intersection(
                user_input["sensors"]
                + user_input["systems"]
                + user_input.get("extra_heat_sources", [])
            ):
                errors["base"] = "self_reference"
            else:
                old = {s["entity_id"]: s for s in self.settings["sensors"]}
                self.settings["sensors"] = [
                    old.get(s, {"entity_id": s, "weight": 1.0, "zone": ""})
                    for s in dict.fromkeys(user_input["sensors"])
                ]
                self.settings["priority_modes"] = modes(self.settings)
                old = {s["entity_id"]: s for s in self.settings["systems"]}
                self.settings["systems"] = [
                    old.get(s, {"entity_id": s, "preset": ""})
                    for s in dict.fromkeys(user_input["systems"])
                ]
                old = {
                    s["entity_id"]: s
                    for s in self.settings.get("extra_heat_sources", [])
                }
                self.settings["extra_heat_sources"] = [
                    old.get(
                        key,
                        {
                            "entity_id": key,
                            "kind": "power" if key.startswith("sensor.") else "binary",
                            "threshold": 10,
                        },
                    )
                    for key in dict.fromkeys(user_input.get("extra_heat_sources", []))
                ]
                self.index = 0
                return await self.async_step_sensor()
        return self.async_show_form(
            step_id="user",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Required(
                        "sensors",
                        default=[s["entity_id"] for s in self.settings["sensors"]],
                    ): entities("sensor", True, "temperature"),
                    vol.Required(
                        "systems",
                        default=[s["entity_id"] for s in self.settings["systems"]],
                    ): entities("climate", True),
                    vol.Optional(
                        "extra_heat_sources",
                        default=[
                            s["entity_id"]
                            for s in self.settings.get("extra_heat_sources", [])
                        ],
                    ): selector.EntitySelector(
                        selector.EntitySelectorConfig(multiple=True)
                    ),
                    **(
                        {
                            vol.Optional(
                                "priority_action", default="configure"
                            ): selector.SelectSelector(
                                selector.SelectSelectorConfig(
                                    options=[
                                        "configure",
                                        "add",
                                        "edit",
                                        "rename",
                                        "delete",
                                    ]
                                )
                            )
                        }
                        if isinstance(self, config_entries.OptionsFlow)
                        else {}
                    ),
                }
            ),
        )

    @property
    def edit_mode(self):
        return self.settings.get("priority_edit_mode", next(iter(modes(self.settings))))

    async def async_step_priority(self, user_input=None):
        self.settings["priority_modes"] = modes(self.settings)
        configured = self.settings["priority_modes"]
        errors = {}
        action = self.mode_action
        if user_input is not None:
            selected = user_input.get("mode", next(iter(configured)))
            name = user_input.get("name", "").strip()
            if action in ("add", "rename") and (not name or name in configured):
                errors["base"] = "invalid_mode_name"
            elif action == "delete" and len(configured) == 1:
                errors["base"] = "last_mode"
            else:
                if action == "add":
                    configured[name] = {
                        m["entity_id"]: 1.0 for m in self.settings["sensors"]
                    }
                    self.settings["priority_edit_mode"] = name
                elif action == "rename":
                    configured[name] = configured.pop(selected)
                    renames = self.settings.setdefault("priority_renames", {})
                    for old, target in list(renames.items()):
                        if target == selected:
                            renames[old] = name
                    renames[selected] = name
                    self.settings["priority_edit_mode"] = name
                elif action == "delete":
                    del configured[selected]
                    self.settings["priority_edit_mode"] = next(iter(configured))
                else:
                    self.settings["priority_edit_mode"] = selected
                if action in ("add", "edit"):
                    self.priority_only = True
                    self.index = 0
                    return await self.async_step_sensor()
                self.settings.pop("priority_edit_mode", None)
                return self.async_create_entry(
                    title="House Climate", data=self.settings
                )
        fields = {}
        if action != "add":
            fields[vol.Required("mode")] = selector.SelectSelector(
                selector.SelectSelectorConfig(options=list(configured))
            )
        if action in ("add", "rename"):
            fields[vol.Required("name")] = selector.TextSelector()
        return self.async_show_form(
            step_id="priority", data_schema=vol.Schema(fields), errors=errors
        )

    async def async_step_sensor(self, user_input=None):
        member = self.settings["sensors"][self.index]
        if user_input is not None:
            member.update(user_input)
            self.settings["priority_modes"][self.edit_mode][member["entity_id"]] = (
                member["weight"]
            )
            self.index += 1
            if self.index == len(self.settings["sensors"]):
                if getattr(self, "priority_only", False):
                    self.settings.pop("priority_edit_mode", None)
                    return self.async_create_entry(
                        title="House Climate", data=self.settings
                    )
                self.index = 0
                return await self.async_step_system()
            return await self.async_step_sensor()
        return self.async_show_form(
            step_id="sensor",
            description_placeholders={"entity": member["entity_id"]},
            data_schema=vol.Schema(
                {
                    vol.Required(
                        "weight",
                        default=self.settings["priority_modes"][self.edit_mode][
                            member["entity_id"]
                        ],
                    ): number(0.01, 100, 0.01),
                    vol.Optional(
                        "zone", default=member.get("zone", "")
                    ): selector.TextSelector(),
                }
            ),
        )

    async def async_step_system(self, user_input=None):
        system = self.settings["systems"][self.index]
        if user_input is not None:
            for key in (
                "min_run_minutes",
                "min_off_minutes",
                "max_starts_per_hour",
                "modulating",
                "self_staging",
            ):
                if key in user_input:
                    system[key] = user_input[key]
            system["preset"] = user_input.get("preset", "").strip()
            # Empty keeps the device's reported hvac_action as the learning truth.
            if user_input.get("run_sensor"):
                system["run_sensor"] = user_input["run_sensor"]
                system["run_threshold"] = user_input.get(
                    "run_threshold",
                    system.get("run_threshold", DEFAULT_RUN_THRESHOLD),
                )
            else:
                system.pop("run_sensor", None)
                system.pop("run_threshold", None)
            # Duct probes: empty supply clears every ΔT field (today's behaviour).
            if user_input.get("supply_sensor"):
                system["supply_sensor"] = user_input["supply_sensor"]
                if user_input.get("return_sensor"):
                    system["return_sensor"] = user_input["return_sensor"]
                else:
                    system.pop("return_sensor", None)
                for key, default in DELTA_DEFAULTS.items():
                    system[key] = user_input.get(key, system.get(key, default))
            else:
                for key in ("supply_sensor", "return_sensor", *DELTA_DEFAULTS):
                    system.pop(key, None)
            if "quiet_max_fan" in user_input:
                system["quiet_max_fan"] = user_input["quiet_max_fan"]
            # Slow reporters (v0.5.23): absent keys keep their defaults.
            for key in (
                "report_trust",
                "report_fresh_minutes",
                "command_effort",
                "latent_effort",
            ):
                if key in user_input:
                    system[key] = user_input[key]
            if user_input.get("report_timestamp_sensor"):
                system["report_timestamp_sensor"] = user_input[
                    "report_timestamp_sensor"
                ]
            else:
                system.pop("report_timestamp_sensor", None)
            self.index += 1
            if self.index == len(self.settings["systems"]):
                self.source_index = 0
                if self.settings.get("extra_heat_sources"):
                    return await self.async_step_source()
                return await self.async_step_tunables()
            return await self.async_step_system()
        entity = self.hass.states.get(system["entity_id"])
        modes = entity.attributes.get("fan_modes") if entity else None
        fan_fields = {}
        if modes:
            fan_fields[
                vol.Optional(
                    "quiet_max_fan",
                    description={"suggested_value": system.get("quiet_max_fan")},
                )
            ] = selector.SelectSelector(
                selector.SelectSelectorConfig(options=list(modes))
            )
        return self.async_show_form(
            step_id="system",
            description_placeholders={"entity": system["entity_id"]},
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        "preset",
                        description={"suggested_value": system.get("preset", "")},
                    ): selector.TextSelector(),
                    **{
                        vol.Optional(
                            key,
                            description={
                                "suggested_value": system.get(key, self.settings[key])
                            },
                        ): number(1 if key == "max_starts_per_hour" else 0, high, 1)
                        for key, high in [
                            ("min_run_minutes", 120),
                            ("min_off_minutes", 120),
                            ("max_starts_per_hour", 60),
                        ]
                    },
                    vol.Optional(
                        "modulating",
                        description={"suggested_value": system.get("modulating")},
                    ): selector.BooleanSelector(),
                    vol.Optional(
                        "self_staging",
                        description={"suggested_value": system.get("self_staging")},
                    ): selector.BooleanSelector(),
                    **fan_fields,
                    vol.Optional(
                        "run_sensor",
                        description=(
                            {"suggested_value": system["run_sensor"]}
                            if system.get("run_sensor")
                            else {}
                        ),
                    ): entities(["binary_sensor", "sensor"]),
                    vol.Optional(
                        "run_threshold",
                        description={
                            "suggested_value": system.get(
                                "run_threshold", DEFAULT_RUN_THRESHOLD
                            )
                        },
                    ): number(0, 1000000, "any"),
                    **{
                        vol.Optional(
                            key,
                            description=(
                                {"suggested_value": system[key]}
                                if system.get(key)
                                else {}
                            ),
                        ): entities("sensor", device_class="temperature")
                        for key in ("supply_sensor", "return_sensor")
                    },
                    **{
                        vol.Optional(
                            key,
                            description={"suggested_value": system.get(key, default)},
                        ): number(0 if key == "delta_deadband" else 0.5, 50, 0.1)
                        for key, default in DELTA_DEFAULTS.items()
                    },
                    vol.Optional(
                        "report_trust",
                        description={
                            "suggested_value": system.get(
                                "report_trust", REPORT_DEFAULTS["report_trust"]
                            )
                        },
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(options=REPORT_TRUST)
                    ),
                    vol.Optional(
                        "report_timestamp_sensor",
                        description=(
                            {"suggested_value": system["report_timestamp_sensor"]}
                            if system.get("report_timestamp_sensor")
                            else {}
                        ),
                    ): entities("sensor"),
                    vol.Optional(
                        "report_fresh_minutes",
                        description={
                            "suggested_value": system.get(
                                "report_fresh_minutes",
                                REPORT_DEFAULTS["report_fresh_minutes"],
                            )
                        },
                    ): number(1, 120, 1),
                    vol.Optional(
                        "command_effort",
                        description={
                            "suggested_value": system.get(
                                "command_effort", REPORT_DEFAULTS["command_effort"]
                            )
                        },
                    ): selector.BooleanSelector(),
                    vol.Optional(
                        "latent_effort",
                        description={
                            "suggested_value": system.get(
                                "latent_effort", REPORT_DEFAULTS["latent_effort"]
                            )
                        },
                    ): selector.BooleanSelector(),
                }
            ),
        )

    async def async_step_source(self, user_input=None):
        source = self.settings["extra_heat_sources"][self.source_index]
        if user_input is not None:
            source.update({"response": source.get("response", "on_off"), **user_input})
            if source.get("kind", "binary") != "power":
                source["response"] = "on_off"
            self.source_index += 1
            if self.source_index == len(self.settings["extra_heat_sources"]):
                return await self.async_step_tunables()
            return await self.async_step_source()
        return self.async_show_form(
            step_id="source",
            description_placeholders={"entity": source["entity_id"]},
            data_schema=vol.Schema(
                {
                    vol.Required(
                        "kind", default=source.get("kind", "binary")
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(options=["binary", "power"])
                    ),
                    vol.Required(
                        "response", default=source.get("response", "on_off")
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=["on_off", "proportional"]
                        )
                    ),
                    vol.Required(
                        "threshold", default=source.get("threshold", 10)
                    ): number(0, 1000000, 1),
                }
            ),
        )

    async def async_step_tunables(self, user_input=None):
        if user_input is not None:
            self.settings.update(user_input)
            self.settings["fan_reward_lambda"] = user_input.get("fan_reward_lambda")
            for key in (
                "outdoor_sensor",
                "weather_entity",
                "solar_sensor",
                "occupancy_sensor",
            ):
                self.settings[key] = user_input.get(key) or ""
            self.settings.pop("priority_edit_mode", None)
            return self.async_create_entry(title="House Climate", data=self.settings)
        fields = {}
        for key, domain, device_class in [
            ("outdoor_sensor", "sensor", "temperature"),
            ("weather_entity", "weather", None),
            ("solar_sensor", "sensor", "power"),
            ("occupancy_sensor", "binary_sensor", "occupancy"),
        ]:
            fields[
                vol.Optional(
                    key,
                    description=(
                        {"suggested_value": self.settings[key]}
                        if self.settings.get(key)
                        else {}
                    ),
                )
            ] = entities(domain, device_class=device_class)
        fields[
            vol.Required("objective", default=self.settings.get("objective", "band"))
        ] = selector.SelectSelector(
            selector.SelectSelectorConfig(options=["band", "variance"])
        )
        for key, low, high, step in [
            ("disturbance_sigma", 0, 20, 0.1),
            ("disturbance_intervals", 1, 100, 1),
            ("disturbance_clear_intervals", 1, 100, 1),
            ("learning_pause_hours", 0, 168, 0.25),
            ("regime_margin", 0.01, 0.99, 0.01),
            ("regime_hours", 4, 168, 2),
            ("regime_return_hours", 2, 24, 2),
            ("temporary_hours", 0, 168, 0.25),
            ("interval", 1, 60, 1),
            ("fan_hold_minutes", 1, 1440, 1),
            ("average_weight", 0.01, 10, 0.01),
            ("filter_minutes", 1, 120, 1),
            ("max_rate", 0.01, 10, 0.01),
            ("minor_weight_share", 0, 1, 0.01),
            ("stale_after", 1, 10080, 1),
            ("frozen_after", 1, 168, 0.5),
            ("deadband", 0.1, 10, 0.1),
            ("coast_margin", 0, 10, 0.1),
            ("minimum_dwell", 0, 1440, 1),
            ("offset_clamp", 0, 10, 0.5),
            ("max_offset_change", 0.5, 5, 0.5),
            ("cool_outdoor_min", -40, 50, 0.5),
            ("heat_outdoor_max", -40, 50, 0.5),
            ("min_run_minutes", 0, 120, 1),
            ("min_off_minutes", 0, 120, 1),
            ("max_starts_per_hour", 1, 60, 1),
            ("switch_penalty", 0, 10, 0.01),
            ("effort_change_penalty", 0, 1, 0.001),
            ("comfort_band", 0, 5, 0.1),
            ("run_margin", 0.5, 5, 0.5),
            ("on_margin", 0.5, 10, 0.5),
            ("off_margin", 0.5, 10, 0.5),
            ("stage_trim_limit", 0, 5, 0.5),
            ("stage_trim_gain", 0, 5, 0.1),
            ("stage_offset_limit", 0, 8, 0.5),
            ("stage_offset_hours", 0.5, 48, 0.5),
            ("stage_test_step", 0, 3, 0.5),
            ("thermostat_hysteresis", 0, 3, 0.1),
            ("control_horizon_minutes", 5, 120, 5),
            ("effort_hysteresis", 0, 0.25, 0.01),
            ("effort_dwell_minutes", 0, 60, 1),
            ("kp", 0, 10, 0.1),
            ("ki", 0, 10, 0.01),
            ("mean_integral_gain", 0, 1, 0.001),
            ("learning_window_minutes", 15, 240, 1),
            ("learning_average_minutes", 1, 60, 1),
            ("learning_forgetting", 0.9, 1, 0.001),
            ("learning_n0", 1, 1000, 1),
            ("learning_drift", 0, 100, "any"),
            ("interaction_prior", 0.000001, 1, "any"),
            ("lag_minutes", 5, 1440, 1),
            ("lag_prior", 0.000001, 1, "any"),
            ("explore_threshold", 0, 1, 0.01),
            ("excite_after_minutes", 1, 10080, 1),
            ("excite_minutes", 1, 1440, 1),
            ("test_overshoot", 0, 5, 0.1),
        ]:
            fields[vol.Required(key, default=self.settings[key])] = number(
                low, high, step
            )
        fields[
            vol.Optional(
                "fan_reward_lambda",
                description={"suggested_value": self.settings["fan_reward_lambda"]}
                if self.settings.get("fan_reward_lambda") is not None
                else {},
            )
        ] = number(0, 100, 0.1)
        fields[
            vol.Required(
                "learn_exclude_modes", default=self.settings["learn_exclude_modes"]
            )
        ] = selector.TextSelector()
        fields[
            vol.Required(
                "quiet_hours_enabled", default=self.settings["quiet_hours_enabled"]
            )
        ] = selector.BooleanSelector()
        for key in ("quiet_start", "quiet_end"):
            fields[vol.Required(key, default=self.settings[key])] = (
                selector.TimeSelector()
            )
        return self.async_show_form(step_id="tunables", data_schema=vol.Schema(fields))


class HouseConfigFlow(HouseSteps, config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 4

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        return await super().async_step_user(user_input)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return HouseOptionsFlow()


class HouseOptionsFlow(HouseSteps, config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        self.settings = deepcopy(DEFAULTS)
        self.settings.update(
            deepcopy(dict(self.config_entry.options or self.config_entry.data))
        )
        runtime = getattr(self.config_entry, "runtime_data", None)
        configured = modes(self.settings)
        self.settings["priority_modes"] = configured
        self.settings["priority_edit_mode"] = (
            runtime.priority_mode
            if runtime and runtime.priority_mode in configured
            else next(iter(configured))
        )
        return await self.async_step_user(user_input)
