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

def _extract_available_seasons(series_obj: dict[str, Any] | None) -> list[int]:
    if not isinstance(series_obj, dict):
        return []
    seasons_raw = series_obj.get("seasons")
    available: list[int] = []
    if isinstance(seasons_raw, list):
        for s in seasons_raw:
            if not isinstance(s, dict) or s.get("seasonNumber") is None:
                continue
            num = int(s["seasonNumber"])
            if num <= 0:
                continue
            stats = s.get("statistics") or {}
            pct = float(stats.get("percentOfEpisodes") or 0.0)
            files = int(stats.get("episodeFileCount") or 0)
            total = int(stats.get("totalEpisodeCount") or 0)
            if pct >= 100.0 or (total > 0 and files >= total):
                if num not in available:
                    available.append(num)
    return sorted(available)

async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    session = async_get_clientsession(hass)
    client = MediariumClient(
        session=session,
        base_url=entry.data[CONF_URL],
        api_key=entry.data.get(CONF_API_KEY, ""),
    )
    coordinator = MediariumCoordinator(
        hass,
        client,
        entry.data[CONF_URL],
        days_back=int(entry.options.get("days_back", 1)),
        days_ahead=int(entry.options.get("days_ahead", 0)),
        tmdb_api_key=str(entry.options.get("tmdb_api_key", "")),
        max_recent_movies=int(entry.options.get("max_recent_movies", 3)),
    )
    await coordinator.async_config_entry_first_refresh()

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = {
        "client": client,
        "coordinator": coordinator,
        "search_query": "",
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def handle_search_media(call: ServiceCall) -> ServiceResponse:
        query: str = call.data["query"]
        media_type: str = call.data.get("media_type", "multi")
        results: list[dict[str, Any]] = list()

        if media_type in ("movie", "multi"):
            existing_movies: dict[int, dict[str, Any]] = {}
            try:
                for em in await client.async_get_radarr_movies():
                    if isinstance(em, dict) and em.get("tmdbId") is not None:
                        existing_movies[int(em["tmdbId"])] = em
            except Exception:
                pass

            movie_root_folders = await client.async_get_root_folders("radarr")

            for m in await client.async_search_movies(query):
                tmdb_id = m.get("tmdbId") or m.get("id")
                existing = existing_movies.get(int(tmdb_id)) if tmdb_id is not None else None
                is_available = bool(
                    (existing and existing.get("hasFile"))
                    or m.get("hasFile")
                )
                results.append(
                    {
                        "mediaType": "movie",
                        "tmdbId": tmdb_id,
                        "title": m.get("title"),
                        "year": m.get("year") or (m.get("releaseDate") or "")[:4],
                        "poster": _extract_poster(m, entry.data[CONF_URL], "movie"),
                        "overview": m.get("overview", ""),
                        "available": is_available,
                        "rootFolders": movie_root_folders,
                    }
                )

        if media_type in ("tv", "multi"):
            existing_series_tmdb: dict[int, dict[str, Any]] = {}
            existing_series_tvdb: dict[int, dict[str, Any]] = {}
            try:
                for es in await client.async_get_sonarr_series():
                    if isinstance(es, dict):
                        if es.get("tmdbId") is not None:
                            existing_series_tmdb[int(es["tmdbId"])] = es
                        if es.get("tvdbId") is not None:
                            existing_series_tvdb[int(es["tvdbId"])] = es
            except Exception:
                pass

            tv_root_folders = await client.async_get_root_folders("sonarr")

            for s in await client.async_search_tv(query):
                tmdb_id = s.get("tmdbId") or s.get("id")
                tvdb_id = s.get("tvdbId")
                existing = (
                    (existing_series_tmdb.get(int(tmdb_id)) if tmdb_id is not None else None)
                    or (existing_series_tvdb.get(int(tvdb_id)) if tvdb_id is not None else None)
                )
                stats = (existing or s).get("statistics") or {}
                episode_file_count = int(stats.get("episodeFileCount") or 0)
                total_episode_count = int(stats.get("totalEpisodeCount") or 0)
                percent_of_episodes = float(stats.get("percentOfEpisodes") or 0.0)

                if percent_of_episodes >= 100.0:
                    is_available = True
                elif total_episode_count > 0 and episode_file_count >= total_episode_count:
                    is_available = True
                else:
                    is_available = False

                results.append(
                    {
                        "mediaType": "tv",
                        "tmdbId": tmdb_id,
                        "title": s.get("title") or s.get("name"),
                        "year": s.get("year") or (s.get("firstAirDate") or "")[:4],
                        "poster": _extract_poster(s, entry.data[CONF_URL], "tv"),
                        "overview": s.get("overview", ""),
                        "seasons": _extract_seasons(s),
                        "availableSeasons": _extract_available_seasons(existing or s),
                        "available": is_available,
                        "rootFolders": tv_root_folders,
                    }
                )

        return {"results": results}

    async def handle_request_media(call: ServiceCall) -> None:
        media_type: str = call.data["media_type"]
        tmdb_id: int = call.data["tmdb_id"]
        seasons: Any = call.data.get("seasons")
        root_folder: str | None = call.data.get("root_folder")
        created = await client.async_create_request(
            media_type=media_type,
            tmdb_id=tmdb_id,
            seasons=seasons,
            root_folder=root_folder,
        )
        await coordinator.async_request_refresh()
        hass.bus.async_fire(
            "mediarium_request_created",
            {
                "request": created,
                "media_type": media_type,
                "tmdb_id": tmdb_id,
                "seasons": seasons,
                "root_folder": root_folder,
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
                vol.Optional("root_folder"): cv.string,
            }
        ),
    )

    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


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
