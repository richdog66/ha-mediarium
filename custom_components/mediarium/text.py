from __future__ import annotations

from homeassistant.components.text import TextEntity, TextMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import DOMAIN


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Mediarium search query text entity."""
    async_add_entities([MediariumSearchQueryText(hass, entry)])


class MediariumSearchQueryText(TextEntity):
    """Text entity that stores the Mediarium search query."""

    _attr_name = "Mediarium Search Query"
    _attr_icon = "mdi:application"
    _attr_mode = TextMode.TEXT
    _attr_native_min = 0
    _attr_native_max = 100

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_search_query"
        self._attr_native_value = ""

    async def async_set_value(self, value: str) -> None:
        """Store the updated search query."""
        self._attr_native_value = value
        self.hass.data[DOMAIN][self._entry.entry_id]["search_query"] = value
        self.async_write_ha_state()
