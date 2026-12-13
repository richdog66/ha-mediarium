from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import DOMAIN, SERVICE_SEARCH

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Mediarium search button entity."""
    async_add_entities([MediariumSearchButton(hass, entry)])


class MediariumSearchButton(ButtonEntity):
    """Button entity that triggers the Mediarium search."""

    _attr_name = "Mediarium Search"
    _attr_icon = "mdi:magnify"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_search_button"
        self._search_task: asyncio.Task[Any] | None = None

    async def async_press(self) -> None:
        """Run the search when pressed (cancels any prior running search)."""
        query = self.hass.data[DOMAIN][self._entry.entry_id].get("search_query", "")

        if self._search_task and not self._search_task.done():
            self._search_task.cancel()

        self._search_task = self.hass.async_create_task(self._run_search(query))

    async def _run_search(self, query: str) -> None:
        """Call mediarium.search_media and fire mediarium_search_updated."""
        try:
            search_out = await self.hass.services.async_call(
                DOMAIN,
                SERVICE_SEARCH,
                {"query": query, "media_type": "multi"},
                blocking=True,
                return_response=True,
            )
            results = (search_out or {}).get("results", [])[:25]

            self.hass.bus.async_fire(
                "mediarium_search_updated",
                {
                    "query": query,
                    "results": results,
                },
            )
        except asyncio.CancelledError:
            _LOGGER.debug("Cancelled previous Mediarium search for new query: %s", query)
        except Exception as err:
            _LOGGER.error("Mediarium search failed for '%s': %s", query, err)
