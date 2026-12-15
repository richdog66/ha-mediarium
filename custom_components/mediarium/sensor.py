from __future__ import annotations

import json
from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import DOMAIN
from .coordinator import MediariumCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: MediariumCoordinator = hass.data[DOMAIN][entry.entry_id]["coordinator"]
    async_add_entities(
        [
            MediariumActiveRequestsSensor(coordinator, entry.entry_id),
            MediariumSearchResultsSensor(entry.entry_id),
            MediariumUpcomingShowsSensor(coordinator, entry.entry_id),
            MediariumRecentDownloadsSensor(coordinator, entry.entry_id),
        ]
    )


class MediariumActiveRequestsSensor(CoordinatorEntity[MediariumCoordinator], SensorEntity):
    _attr_name = "Mediarium Active Requests"
    _attr_icon = "mdi:download-network"

    def __init__(self, coordinator: MediariumCoordinator, entry_id: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_active_requests"

    @property
    def native_value(self) -> int:
        return int(self.coordinator.data.get("in_progress", 0))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        items = self.coordinator.data.get("items", [])
        active = [it for it in items if not it.get("downloaded")]
        return {
            "active_items": active,
            "all_tracked": items,
        }


class MediariumSearchResultsSensor(SensorEntity):
    _attr_name = "Mediarium Search Results"
    _attr_icon = "mdi:movie-search"

    def __init__(self, entry_id: str) -> None:
        self._attr_unique_id = f"{entry_id}_search_results"
        self._attr_native_value: int = 0
        self._query: str = ""
        self._results_json: str = "[]"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "query": self._query,
            "results": self._results_json,
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()

        @callback
        def _handle_search_updated(event: Event) -> None:
            results = event.data.get("results") or []
            self._query = event.data.get("query", "")
            self._results_json = json.dumps(results)
            self._attr_native_value = len(results)
            self.async_write_ha_state()

        self.async_on_remove(
            self.hass.bus.async_listen("mediarium_search_updated", _handle_search_updated)
        )


class MediariumUpcomingShowsSensor(CoordinatorEntity[MediariumCoordinator], SensorEntity):
    _attr_name = "Mediarium Upcoming Shows"
    _attr_icon = "mdi:television-classic"

    def __init__(self, coordinator: MediariumCoordinator, entry_id: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_upcoming_shows"

    @property
    def native_value(self) -> int:
        data = self.coordinator.data.get("upcoming_shows") or []
        return max(0, len(data) - 1)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "data": self.coordinator.data.get("upcoming_shows") or [],
        }

class MediariumRecentDownloadsSensor(CoordinatorEntity[MediariumCoordinator], SensorEntity):
    _attr_name = "Mediarium Recent Downloads"
    _attr_icon = "mdi:arrow-down-bold"

    def __init__(self, coordinator: MediariumCoordinator, entry_id: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_recent_downloads"

    @property
    def native_value(self) -> str:
        return "Online"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "data": self.coordinator.data.get("recent_downloads") or list(),
        }
