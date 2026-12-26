"""Setup form for Vesitili."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.core import callback
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .client import InvalidLogin, NoRemoteMeter, VesitiliError
from .const import CONF_CUSTOMER_NUMBER, CONF_IMPORT_HISTORY, CONF_PLACE_NUMBER, DOMAIN
from .coordinator import VesitiliConfigEntry, create_client

_LOGGER = logging.getLogger(__name__)

HISTORY_SCHEMA = vol.Schema({vol.Required(CONF_IMPORT_HISTORY, default=False): bool})
USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_CUSTOMER_NUMBER): str,
        vol.Required(CONF_PLACE_NUMBER): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
    }
).extend(HISTORY_SCHEMA.schema)
REAUTH_SCHEMA = vol.Schema({vol.Required(CONF_CUSTOMER_NUMBER): str})


class VesitiliConfigFlow(ConfigFlow, domain=DOMAIN):
    """Asks for the two numbers on the water bill."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: VesitiliConfigEntry) -> VesitiliOptionsFlow:
        """Return the options form."""
        return VesitiliOptionsFlow()

    async def _async_check(self, numbers: Mapping[str, Any]) -> dict[str, str]:
        client = create_client(self.hass, numbers)
        try:
            await client.async_login()
            await client.async_get_meter()
        except InvalidLogin:
            return {"base": "invalid_auth"}
        except NoRemoteMeter:
            return {"base": "no_remote_meter"}
        except VesitiliError as err:
            _LOGGER.warning("%s", err)
            return {"base": "cannot_connect"}
        return {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Set up a consumption place."""
        errors: dict[str, str] = {}
        if user_input is not None:
            numbers = {key: user_input[key].strip() for key in (CONF_CUSTOMER_NUMBER, CONF_PLACE_NUMBER)}
            await self.async_set_unique_id(numbers[CONF_PLACE_NUMBER])
            self._abort_if_unique_id_configured()
            if not (errors := await self._async_check(numbers)):
                return self.async_create_entry(
                    title="Vaasan Vesi",
                    data=numbers,
                    options={CONF_IMPORT_HISTORY: user_input[CONF_IMPORT_HISTORY]},
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Start again after the portal stopped accepting the numbers."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for a new customer number. The consumption place stays the same."""
        errors: dict[str, str] = {}
        if user_input is not None:
            entry = self._get_reauth_entry()
            update = {CONF_CUSTOMER_NUMBER: user_input[CONF_CUSTOMER_NUMBER].strip()}
            if not (errors := await self._async_check({**entry.data, **update})):
                return self.async_update_reload_and_abort(entry, data_updates=update)
        return self.async_show_form(step_id="reauth_confirm", data_schema=REAUTH_SCHEMA, errors=errors)


class VesitiliOptionsFlow(OptionsFlowWithReload):
    """Lets old history be imported after setup."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(HISTORY_SCHEMA, self.config_entry.options),
        )
