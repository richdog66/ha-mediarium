# config_flow.py
from __future__ import annotations

from typing import Any
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_API_KEY, CONF_URL
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api_client import MediariumClient

DOMAIN = "mediarium"


class MediariumConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            session = async_get_clientsession(self.hass)
            client = MediariumClient(
                session=session,
                base_url=user_input[CONF_URL],
                api_key=user_input.get(CONF_API_KEY, ""),
            )
            try:
                await client.async_check_status()
                return self.async_create_entry(
                    title="Mediarium",
                    data=user_input,
                )
            except Exception:
                errors["base"] = "cannot_connect"

        schema = vol.Schema(
            {
                vol.Required(CONF_URL, default="http://mediarium:8264"): str,
                vol.Optional(CONF_API_KEY, default=""): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> MediariumOptionsFlow:
        return MediariumOptionsFlow()


class MediariumOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={
                    "days_back": int(user_input["days_back"]),
                    "days_ahead": int(user_input["days_ahead"]),
                    "max_recent_movies": int(user_input["max_recent_movies"]),
                    "tmdb_api_key": str(user_input.get("tmdb_api_key", "")).strip(),
                },
            )

        schema = vol.Schema(
            {
                vol.Optional(
                    "days_back",
                    default=self.config_entry.options.get("days_back", 1),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=0,
                        max=30,
                        step=1,
                        unit_of_measurement="days",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    "days_ahead",
                    default=self.config_entry.options.get("days_ahead", 0),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=0,
                        max=30,
                        step=1,
                        unit_of_measurement="days",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    "max_recent_movies",
                    default=self.config_entry.options.get("max_recent_movies", 3),
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=1,
                        max=20,
                        step=1,
                        unit_of_measurement="movies",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    "tmdb_api_key",
                    default=self.config_entry.options.get("tmdb_api_key", ""),
                ): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
