"""Config flow for the Allen & Heath AHM integration."""

from __future__ import annotations

import asyncio
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback

from . import AhmConfigEntry
from .const import (
    CONF_CONTROL_GROUPS,
    CONF_INPUTS,
    CONF_PRESETS,
    CONF_ZONES,
    DEFAULT_CONTROL_GROUPS,
    DEFAULT_INPUTS,
    DEFAULT_PORT,
    DEFAULT_PRESETS,
    DEFAULT_ZONES,
    DOMAIN,
)
from .protocol import (
    GROUP_CONTROL_GROUP,
    GROUP_INPUT,
    GROUP_ZONE,
    MAX_PRESET,
    parse_channel_spec,
)


async def _can_connect(host: str, port: int) -> bool:
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 5)
    except (OSError, asyncio.TimeoutError):
        return False
    writer.close()
    try:
        await writer.wait_closed()
    except OSError:
        pass
    return True


class AhmConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for the AHM."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = user_input[CONF_PORT]
            await self.async_set_unique_id(f"{host}:{port}")
            self._abort_if_unique_id_configured()
            if await _can_connect(host, port):
                return self.async_create_entry(
                    title=f"AHM-32 ({host})", data={CONF_HOST: host, CONF_PORT: port}
                )
            errors["base"] = "cannot_connect"

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=(user_input or {}).get(CONF_HOST, "")): str,
                vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=65535)
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: AhmConfigEntry) -> AhmOptionsFlow:
        return AhmOptionsFlow()


class AhmOptionsFlow(OptionsFlow):
    """Choose which channels get entities."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                parse_channel_spec(user_input.get(CONF_INPUTS), GROUP_INPUT)
                parse_channel_spec(user_input.get(CONF_ZONES), GROUP_ZONE)
                parse_channel_spec(user_input.get(CONF_CONTROL_GROUPS), GROUP_CONTROL_GROUP)
            except ValueError:
                errors["base"] = "invalid_range"
            else:
                return self.async_create_entry(data=user_input)

        current = {**self.config_entry.options, **(user_input or {})}
        schema = vol.Schema(
            {
                vol.Optional(CONF_INPUTS, default=""): str,
                vol.Optional(CONF_ZONES, default=""): str,
                vol.Optional(CONF_CONTROL_GROUPS, default=""): str,
                vol.Optional(CONF_PRESETS, default=DEFAULT_PRESETS): vol.All(
                    vol.Coerce(int), vol.Range(min=0, max=MAX_PRESET)
                ),
            }
        )
        suggested = {
            CONF_INPUTS: current.get(CONF_INPUTS, DEFAULT_INPUTS),
            CONF_ZONES: current.get(CONF_ZONES, DEFAULT_ZONES),
            CONF_CONTROL_GROUPS: current.get(CONF_CONTROL_GROUPS, DEFAULT_CONTROL_GROUPS),
            CONF_PRESETS: current.get(CONF_PRESETS, DEFAULT_PRESETS),
        }
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )
