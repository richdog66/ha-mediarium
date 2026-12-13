# __init__.py
from __future__ import annotations
from pathlib import Path

from typing import Any
import voluptuous as vol

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.helpers.typing import ConfigType
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY, CONF_URL, Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.frontend import add_extra_js_url

from .api_client import MediariumClient
from .coordinator import MediariumCoordinator

URL_BASE = "/mediarium_static"
CARD_JS_URL = f"{URL_BASE}/mediarium-card.js"

DOMAIN = "mediarium"
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.TEXT, Platform.BUTTON]

SERVICE_SEARCH = "search_media"
SERVICE_REQUEST = "request_media"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the bundled Lovelace card frontend resource."""
    frontend_path = Path(__file__).parent / "frontend"
    if frontend_path.is_dir():
        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(
                    URL_BASE,
                    str(frontend_path),
                    cache_headers=False,
                )
            ]
        )
        add_extra_js_url(hass, CARD_JS_URL)
    return True

def _extract_seasons(series_obj: dict[str, Any]) -> list[int]:
    seasons_raw = series_obj.get("seasons")
    numbers: list[int] = []
    if isinstance(seasons_raw, list):
        for s in seasons_raw:
            if isinstance(s, dict) and s.get("seasonNumber") is not None:
                num = int(s["seasonNumber"])
                if num > 0 and num not in numbers:
                    numbers.append(num)
    if not numbers and series_obj.get("seasonCount"):
        count = int(series_obj["seasonCount"])
        numbers = list(range(1, count + 1))
    return sorted(numbers)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    session = async_get_clientsession(hass)
    client = MediariumClient(
        session=session,
        base_url=entry.data[CONF_URL],
        api_key=entry.data.get(CONF_API_KEY, ""),
    )
    coordinator = MediariumCoordinator(hass, client, entry.data[CONF_URL])
    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "client": client,
        "coordinator": coordinator,
        "search_query": "",
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def handle_search_media(call: ServiceCall) -> ServiceResponse:
        query: str = call.data["query"]
        media_type: str = call.data.get("media_type", "multi")
        results: list[dict[str, Any]] = []
        if media_type in ("movie", "multi"):
            for m in await client.async_search_movies(query):
                results.append(
                    {
                        "mediaType": "movie",
                        "tmdbId": m.get("tmdbId") or m.get("id"),
                        "title": m.get("title"),
                        "year": m.get("year") or (m.get("releaseDate") or "")[:4],
                        "poster": _extract_poster(m, entry.data[CONF_URL], "movie"),
                        "overview": m.get("overview", ""),
                    }
                )
        if media_type in ("tv", "multi"):
            for s in await client.async_search_tv(query):
                results.append(
                    {
                        "mediaType": "tv",
                        "tmdbId": s.get("tmdbId") or s.get("id"),
                        "title": s.get("title") or s.get("name"),
                        "year": s.get("year") or (s.get("firstAirDate") or "")[:4],
                        "poster": _extract_poster(s, entry.data[CONF_URL], "tv"),
                        "overview": s.get("overview", ""),
                        "seasons": _extract_seasons(s),
                    }
                )
        return {"results": results}

    async def handle_request_media(call: ServiceCall) -> None:
        media_type: str = call.data["media_type"]
        tmdb_id: int = call.data["tmdb_id"]
        seasons: Any = call.data.get("seasons")
        created = await client.async_create_request(
            media_type=media_type,
            tmdb_id=tmdb_id,
            seasons=seasons,
        )
        await coordinator.async_request_refresh()
        hass.bus.async_fire(
            "mediarium_request_created",
            {
                "request": created,
                "media_type": media_type,
                "tmdb_id": tmdb_id,
                "seasons": seasons,
            },
        )

    hass.services.async_register(
        DOMAIN,
        SERVICE_SEARCH,
        handle_search_media,
        schema=vol.Schema(
            {
                vol.Required("query"): cv.string,
                vol.Optional("media_type", default="multi"): vol.In(["movie", "tv", "multi"]),
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )

    hass.services.async_register(
        DOMAIN,
        SERVICE_REQUEST,
        handle_request_media,
        schema=vol.Schema(
            {
                vol.Required("media_type"): vol.In(["movie", "tv"]),
                vol.Required("tmdb_id"): vol.All(vol.Coerce(int), vol.Range(min=1)),
                vol.Optional("seasons"): vol.Any(
                    None,
                    vol.Coerce(int),
                    [vol.Coerce(int)],
                ),
            }
        ),
    )

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        hass.data[DOMAIN].pop(entry.entry_id, None)
        if not hass.data[DOMAIN]:
            hass.services.async_remove(DOMAIN, SERVICE_SEARCH)
            hass.services.async_remove(DOMAIN, SERVICE_REQUEST)
    return unloaded


def _extract_poster(item: dict[str, Any], base_url: str, media_type: str) -> str:
    raw_poster: str | None = item.get("posterPath") or item.get("poster") or item.get("poster_path")
    if not raw_poster and isinstance(item.get("images"), list):
        for img in item["images"]:
            if isinstance(img, dict) and img.get("coverType") == "poster":
                raw_poster = img.get("remoteUrl") or img.get("url")
                if raw_poster:
                    break
    if not raw_poster:
        return ""
    if raw_poster.startswith("http://") or raw_poster.startswith("https://"):
        return raw_poster
    if raw_poster.startswith("/api/"):
        return f"{base_url.rstrip('/')}{raw_poster}"
    if raw_poster.startswith("/MediaCover/"):
        prefix = "/radarr" if media_type == "movie" else "/sonarr"
        return f"{base_url.rstrip('/')}{prefix}{raw_poster}"
    return f"https://image.tmdb.org/t/p/w185{raw_poster if raw_poster.startswith('/') else '/' + raw_poster}"
