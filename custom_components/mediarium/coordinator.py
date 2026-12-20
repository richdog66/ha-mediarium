# coordinator.py
from __future__ import annotations

from datetime import datetime, timedelta
from homeassistant.util import dt as dt_util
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
        days_back: int = 1,
        days_ahead: int = 0,
        tmdb_api_key: str = "",
        max_recent_movies: int = 3,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name="Mediarium",
            update_interval=timedelta(seconds=15),
        )
        self.client = client
        self.base_url = base_url.rstrip("/")
        self.days_back = days_back
        self.days_ahead = days_ahead
        self.tmdb_api_key = tmdb_api_key
        self.max_recent_movies = max_recent_movies
        self._last_calendar_fetch: datetime | None = None
        self._last_recent_fetch: datetime | None = None
        self._trailer_cache: dict[tuple[str, int], tuple[str, str]] = {}
        self._score_cache: dict[tuple[str, int], str] = {}
        self._cached_upcoming: list[dict[str, Any]] = [
            {
                "title_default": "$title",
                "line1_default": "$episode",
                "line2_default": "$rating - $number",
                "line3_default": "$genres",
                "line4_default": "$release",
                "icon": "mdi:television-classic",
            }
        ]
        self._cached_recent: list[dict[str, Any]] = [
            {
                "title_default": "$title",
                "line1_default": "$release",
                "line2_default": "$rating",
                "line3_default": "$genres",
                "line4_default": "$studio",
                "icon": "mdi:arrow-down-bold",
            }
        ]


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

    async def _async_get_upcoming_shows(self) -> list[dict[str, Any]]:
        now = dt_util.utcnow()
        if (
            self._last_calendar_fetch is not None
            and (now - self._last_calendar_fetch) < timedelta(minutes=5)
        ):
            return self._cached_upcoming

        today = dt_util.now().date()
        min_date = today - timedelta(days=self.days_back)
        max_date = today + timedelta(days=self.days_ahead)

        card_items: list[dict[str, Any]] = [
            {
                "title_default": "$title",
                "line1_default": "$episode",
                "line2_default": "$rating - $number",
                "line3_default": "$genres",
                "line4_default": "$release",
                "icon": "mdi:television-classic",
            }
        ]

        series_tmdb_by_title: dict[str, int] = {}
        series_genres_by_title: dict[str, str] = {}
        series_imdb_by_title: dict[str, str] = {}
        try:
            for s in await self.client.async_get_sonarr_series():
                if isinstance(s, dict) and s.get("title"):
                    title_key = str(s["title"]).lower()
                    if s.get("tmdbId"):
                        series_tmdb_by_title[title_key] = int(s["tmdbId"])
                    if s.get("imdbId"):
                        series_imdb_by_title[title_key] = str(s["imdbId"])
                    genres_list = s.get("genres") or list()
                    if genres_list:
                        series_genres_by_title[title_key] = ", ".join(genres_list[:2])
        except Exception as err:
            _LOGGER.debug("Could not fetch Sonarr series metadata for calendar: %s", err)

        entries: list[tuple[str, str, str, dict[str, Any]]] = list()
        raw_calendar = await self.client.async_get_calendar()
        for entry in raw_calendar:
            if not isinstance(entry, dict) or entry.get("kind") != "episode":
                continue

            raw_dt_str = entry.get("airAt") or entry.get("releaseDate") or ""
            parsed_dt = dt_util.parse_datetime(str(raw_dt_str))
            if parsed_dt is not None:
                local_dt = dt_util.as_local(parsed_dt)
                rel_date = local_dt.date()
                rel_str = rel_date.isoformat()
                day_str = local_dt.strftime("%A")
                date_str = f"{local_dt.strftime('%b')} {local_dt.day}"
                air_time_str = local_dt.strftime("%I:%M %p").lstrip("0")
                release_display = f"{day_str} · {date_str} · {air_time_str}"
                airdate_iso = local_dt.isoformat()
            else:
                rel_str = str(raw_dt_str)[:10]
                try:
                    rel_date = datetime.strptime(rel_str, "%Y-%m-%d").date()
                except ValueError:
                    continue
                air_time_str = ""
                release_display = rel_str
                airdate_iso = f"{rel_str}T00:00:00Z"

            if min_date <= rel_date <= max_date:
                season = int(entry.get("season") or 0)
                episode = int(entry.get("episode") or 0)
                ep_code = f"S{season:02d}E{episode:02d}"

                subtitle = entry.get("subtitle") or ep_code
                ep_title = subtitle.split("·", 1)[1].strip() if "·" in subtitle else subtitle

                status_raw = (entry.get("status") or "").lower()
                is_downloaded = status_raw in ("downloaded", "available", "file_present", "ready")

                show_title = entry.get("title") or "Unknown Show"
                title_key = show_title.lower()
                tmdb_id = entry.get("tmdbId") or series_tmdb_by_title.get(title_key)
                trailer, rating = "", ""
                if tmdb_id and self.tmdb_api_key:
                    cache_key = ("tv", int(tmdb_id))
                    if cache_key not in self._trailer_cache:
                        self._trailer_cache[cache_key] = await self.client.async_get_tmdb_details(
                            int(tmdb_id), self.tmdb_api_key, media_type="tv"
                        )
                    trailer, rating = self._trailer_cache[cache_key]

                imdb_id = entry.get("imdbId") or series_imdb_by_title.get(title_key, "")
                score_str = ""
                if tmdb_id and imdb_id:
                    score_key = ("tv", int(tmdb_id))
                    if score_key not in self._score_cache:
                        self._score_cache[score_key] = await self.client.async_get_scores(
                            int(tmdb_id), media_type="tv", imdb_id=imdb_id
                        )
                    score_str = self._score_cache[score_key]

                combined_rating = " · ".join(p for p in (rating, score_str) if p)

                poster = entry.get("posterUrl") or ""
                if poster and poster.startswith("/"):
                    poster = f"{self.base_url}{poster}"
                genres_raw = entry.get("genres") or list()
                genres = ", ".join(genres_raw[:2]) if genres_raw else series_genres_by_title.get(title_key, "")
                fanart = entry.get("backdropUrl") or poster
                if fanart and fanart.startswith("/"):
                    fanart = f"{self.base_url}{fanart}"

                entries.append(
                    (
                        rel_str,
                        show_title,
                        ep_code,
                        {
                            "title": show_title,
                            "episode": ep_title,
                            "number": ep_code,
                            "release": release_display,
                            "poster": poster,
                            "fanart": fanart,
                            "trailer": trailer,
                            "genres": genres,
                            "rating": combined_rating,
                            "airdate": airdate_iso,
                            "airtime": air_time_str,
                            "flag": is_downloaded,
                            "studio": "Downloaded" if is_downloaded else "Missing",
                        },
                    )
                )

        entries.sort(key=lambda item: (item[0], item[1], item[2]))
        for _, _, _, item in entries:
            card_items.append(item)

        self._cached_upcoming = card_items
        self._last_calendar_fetch = now
        return card_items

    async def _async_get_recent_downloads(self) -> list[dict[str, Any]]:
        now = dt_util.utcnow()
        if (
            self._last_recent_fetch is not None
            and (now - self._last_recent_fetch) < timedelta(minutes=5)
        ):
            return self._cached_recent

        card_items: list[dict[str, Any]] = [
            {
                "title_default": "$title",
                "line1_default": "$release",
                "line2_default": "$rating",
                "line3_default": "$genres",
                "line4_default": "$studio",
                "icon": "mdi:arrow-down-bold",
            }
        ]

        movies = await self.client.async_get_movies()
        count = 0
        for m in movies:
            if not isinstance(m, dict) or m.get("status") != "downloaded":
                continue

            tmdb_id = m.get("tmdbId")
            trailer, rating = "", ""
            if tmdb_id and self.tmdb_api_key:
                cache_key = ("movie", int(tmdb_id))
                if cache_key not in self._trailer_cache:
                    self._trailer_cache[cache_key] = await self.client.async_get_tmdb_details(
                        int(tmdb_id), self.tmdb_api_key, media_type="movie"
                    )
                trailer, rating = self._trailer_cache[cache_key]

            if tmdb_id:
                score_key = ("movie", int(tmdb_id))
                if score_key not in self._score_cache:
                    imdb_id = await self.client.async_get_movie_imdb_id(int(tmdb_id))
                    self._score_cache[score_key] = await self.client.async_get_scores(
                        int(tmdb_id), media_type="movie", imdb_id=imdb_id
                    )
                score_str = self._score_cache[score_key]

            combined_rating = " · ".join(p for p in (rating, score_str) if p)

            poster = m.get("posterUrl") or ""
            if poster and poster.startswith("/"):
                poster = f"{self.base_url}{poster}"
            genres = ", ".join((m.get("genres") or list())[:2])
            quality = m.get("quality") or ""
            year = m.get("year") or ""
            release_line = f"{str(m.get('status', 'downloaded')).title()} · {quality}".strip(" ·")

            card_items.append(
                {
                    "title": m.get("title") or "Unknown Movie",
                    "release": "",
                    "airdate": m.get("releaseDate") or "",
                    "poster": poster,
                    "fanart": poster,
                    "trailer": trailer,
                    "flag": True,
                    "runtime": f"{year}" if year else "",
                    "studio": "",
                    "genres": genres,
                    "rating": combined_rating,
                    "summary": m.get("overview") or "",
                }
            )

            count += 1
            if count >= self.max_recent_movies:
                break

        self._cached_recent = card_items
        self._last_recent_fetch = now
        return card_items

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
        upcoming_shows = await self._async_get_upcoming_shows()
        recent_downloads = await self._async_get_recent_downloads()

        return {
            "count": len(tracked),
            "in_progress": in_progress,
            "items": tracked,
            "all_tracked": tracked,
            "upcoming_shows": upcoming_shows,
            "recent_downloads": recent_downloads,
        }
