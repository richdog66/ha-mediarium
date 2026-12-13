# coordinator.py
from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api_client import MediariumClient

_LOGGER = logging.getLogger(__name__)


class MediariumCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    def __init__(
        self,
        hass: HomeAssistant,
        client: MediariumClient,
        base_url: str = "http://localhost:8264",
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name="Mediarium",
            update_interval=timedelta(seconds=15),
        )
        self.client = client
        self.base_url = base_url.rstrip("/")

    @staticmethod
    def _extract_poster_from_media(media_obj: dict[str, Any], media_type: str, base_url: str) -> str:
        images = media_obj.get("images") or []
        for img in images:
            if isinstance(img, dict) and img.get("coverType") == "poster":
                remote_url = img.get("remoteUrl")
                if remote_url:
                    return remote_url
                rel_url = img.get("url")
                if rel_url:
                    prefix = "/radarr" if media_type == "movie" else "/sonarr"
                    if str(rel_url).startswith("http"):
                        return str(rel_url)
                    return f"{base_url}{prefix}{rel_url}"
        poster = media_obj.get("poster") or media_obj.get("posterPath") or ""
        if poster and not str(poster).startswith("http"):
            path = poster if str(poster).startswith("/") else f"/{poster}"
            return f"https://image.tmdb.org/t/p/w185{path}"
        return str(poster)

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            radarr_queue = await self.client.async_get_radarr_queue()
            sonarr_queue = await self.client.async_get_sonarr_queue()
        except Exception as err:
            raise UpdateFailed(f"Error communicating with Mediarium: {err}") from err

        movies_by_id: dict[int, dict[str, Any]] = {}
        series_by_id: dict[int, dict[str, Any]] = {}

        if radarr_queue:
            try:
                for m in await self.client.async_get_radarr_movies():
                    if isinstance(m, dict) and m.get("id") is not None:
                        movies_by_id[int(m["id"])] = m
            except Exception as err:
                _LOGGER.debug("Could not fetch Radarr movie metadata: %s", err)

        if sonarr_queue:
            try:
                for s in await self.client.async_get_sonarr_series():
                    if isinstance(s, dict) and s.get("id") is not None:
                        series_by_id[int(s["id"])] = s
            except Exception as err:
                _LOGGER.debug("Could not fetch Sonarr series metadata: %s", err)

        tracked: list[dict[str, Any]] = []

        for q in radarr_queue:
            movie_id = q.get("movieId")
            movie_meta = movies_by_id.get(int(movie_id), {}) if movie_id is not None else {}
            size = float(q.get("size") or 0)
            sizeleft = float(q.get("sizeleft") or 0)
            progress = round(max(0.0, min(100.0, ((size - sizeleft) / size) * 100)), 1) if size > 0 else 0.0
            is_done = size > 0 and sizeleft <= 0
            state_text = q.get("status") or q.get("trackedDownloadState") or "Downloading"
            title = (
                movie_meta.get("title")
                or (q.get("movie") or {}).get("title")
                or q.get("title")
                or "Unknown Movie"
            )
            tracked.append(
                {
                    "id": q.get("id") or movie_id,
                    "mediaType": "movie",
                    "tmdbId": movie_meta.get("tmdbId") or movie_id,
                    "title": title,
                    "statusText": f"{state_text} ({progress}%)",
                    "downloaded": is_done,
                    "poster": self._extract_poster_from_media(movie_meta, "movie", self.base_url),
                }
            )

        for q in sonarr_queue:
            series_id = q.get("seriesId")
            series_meta = series_by_id.get(int(series_id), {}) if series_id is not None else {}
            episode = q.get("episode") or {}
            size = float(q.get("size") or 0)
            sizeleft = float(q.get("sizeleft") or 0)
            progress = round(max(0.0, min(100.0, ((size - sizeleft) / size) * 100)), 1) if size > 0 else 0.0
            is_done = size > 0 and sizeleft <= 0
            state_text = q.get("status") or q.get("trackedDownloadState") or "Downloading"
            ep_label = ""
            if episode.get("seasonNumber") is not None and episode.get("episodeNumber") is not None:
                ep_label = f" S{int(episode['seasonNumber']):02d}E{int(episode['episodeNumber']):02d}"
            base_title = (
                series_meta.get("title")
                or (q.get("series") or {}).get("title")
                or q.get("title")
                or "Unknown Show"
            )
            tracked.append(
                {
                    "id": q.get("id") or series_id,
                    "mediaType": "tv",
                    "tmdbId": series_meta.get("tvdbId") or series_meta.get("tmdbId") or series_id,
                    "title": f"{base_title}{ep_label}",
                    "statusText": f"{state_text} ({progress}%)",
                    "downloaded": is_done,
                    "poster": self._extract_poster_from_media(series_meta, "tv", self.base_url),
                }
            )

        in_progress = sum(1 for item in tracked if not item.get("downloaded"))
        completed = sum(1 for item in tracked if item.get("downloaded"))

        return {
            "count": len(tracked),
            "in_progress": in_progress,
            "completed": completed,
            "items": tracked,
            "all_tracked": tracked,
        }
