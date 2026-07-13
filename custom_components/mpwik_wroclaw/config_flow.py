"""Config and options flow for MPWiK Wrocław."""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .api import MpwikAuthError, MpwikClient, MpwikError, create_session
from .const import (
    CONF_EMAIL,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONF_SUBMETER_POINTS,
    CONF_SEWAGE_RATE,
    CONF_WATER_RATE,
    DEFAULT_SCAN_INTERVAL_HOURS,
    DEFAULT_SEWAGE_RATE,
    DEFAULT_WATER_RATE,
    DOMAIN,
    MAX_SCAN_INTERVAL_HOURS,
    MIN_SCAN_INTERVAL_HOURS,
)

_LOGGER = logging.getLogger(__name__)

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_EMAIL): str,
        vol.Required(CONF_PASSWORD): str,
    }
)


async def _validate(hass, email: str, password: str) -> None:
    client = MpwikClient(create_session(hass), email, password)
    try:
        await client.async_login()
    finally:
        await client.close()


class MpwikConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the config flow."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            email = user_input[CONF_EMAIL].strip()
            await self.async_set_unique_id(email.lower())
            self._abort_if_unique_id_configured()
            try:
                await _validate(self.hass, email, user_input[CONF_PASSWORD])
            except MpwikAuthError as err:
                _LOGGER.warning("MPWiK login failed: %s", err)
                errors["base"] = "invalid_auth"
            except MpwikError as err:
                _LOGGER.warning("MPWiK connection failed: %s", err)
                errors["base"] = "cannot_connect"
            else:
                return self.async_create_entry(
                    title=email,
                    data={CONF_EMAIL: email, CONF_PASSWORD: user_input[CONF_PASSWORD]},
                )

        return self.async_show_form(
            step_id="user", data_schema=USER_SCHEMA, errors=errors
        )

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            email = entry.data[CONF_EMAIL]
            try:
                await _validate(self.hass, email, user_input[CONF_PASSWORD])
            except MpwikAuthError:
                errors["base"] = "invalid_auth"
            except MpwikError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    data={**entry.data, CONF_PASSWORD: user_input[CONF_PASSWORD]},
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): str}),
            errors=errors,
            description_placeholders={"email": entry.data[CONF_EMAIL]},
        )

    @staticmethod
    @callback
    def async_get_options_flow(entry: ConfigEntry) -> OptionsFlow:
        return MpwikOptionsFlow()


class MpwikOptionsFlow(OptionsFlow):
    """Options: tariff rates, submeter points, scan interval."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        options = self.config_entry.options
        point_choices = self._point_choices()

        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_WATER_RATE,
                    default=options.get(CONF_WATER_RATE, DEFAULT_WATER_RATE),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=100, step=0.01, mode="box",
                        unit_of_measurement="PLN/m³",
                    )
                ),
                vol.Optional(
                    CONF_SEWAGE_RATE,
                    default=options.get(CONF_SEWAGE_RATE, DEFAULT_SEWAGE_RATE),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=100, step=0.01, mode="box",
                        unit_of_measurement="PLN/m³",
                    )
                ),
                vol.Optional(
                    CONF_SUBMETER_POINTS,
                    default=options.get(CONF_SUBMETER_POINTS, []),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=point_choices,
                        multiple=True,
                        mode="list",
                    )
                ),
                vol.Optional(
                    CONF_SCAN_INTERVAL,
                    default=options.get(
                        CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_HOURS
                    ),
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL_HOURS,
                        max=MAX_SCAN_INTERVAL_HOURS,
                        step=1,
                        mode="slider",
                        unit_of_measurement="h",
                    )
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)

    def _point_choices(self) -> list[selector.SelectOptionDict]:
        """Build the submeter selection list from the coordinator data."""
        runtime = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
        choices: list[selector.SelectOptionDict] = []
        if runtime and runtime.coordinator.data:
            for payer in runtime.coordinator.data.get("payers", {}).values():
                for numer, point in payer.get("points", {}).items():
                    label = f"{point.get('adres') or numer} ({numer})"
                    choices.append(
                        selector.SelectOptionDict(value=numer, label=label)
                    )
        return choices
