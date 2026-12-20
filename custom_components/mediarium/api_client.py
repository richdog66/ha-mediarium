# api_client.py
from __future__ import annotations

import logging
from typing import Any
from aiohttp import ClientSession, ClientResponseError

_LOGGER = logging.getLogger(__name__)


class MediariumClient:
    def __init__(self, session: ClientSession, base_url: str, api_key: str = "") -> None:
        cleaned_url = base_url.rstrip("/")
        for suffix in ("/radarr", "/sonarr", "/lidarr"):
            if cleaned_url.lower().endswith(suffix):
                cleaned_url = cleaned_url[: -len(suffix)]
                break
        self._session = session
        self._base_url = cleaned_url
        self._api_key = api_key

    def _headers(self) -> dict[str, str]:
        headers: dict[str, str] = {"Accept": "application/json"}
        if self._api_key:
            headers["X-Api-Key"] = self._api_key
        return headers

    async def _get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        url = f"{self._base_url}{path}"
        async with self._session.get(url, headers=self._headers(), params=params) as resp:
            resp.raise_for_status()
            return await resp.json()

    async def _post_json(self, path: str, payload: dict[str, Any]) -> Any:
        url = f"{self._base_url}{path}"
        async with self._session.post(url, headers=self._headers(), json=payload) as resp:
            if resp.status >= 400:
                body_text = await resp.text()
                raise ClientResponseError(
                    resp.request_info,
                    resp.history,
                    status=resp.status,
                    message=body_text or resp.reason,
                    headers=resp.headers,
                )
            if resp.content_type == "application/json":
                return await resp.json()
            return {}

    async def _put_json(self, path: str, payload: dict[str, Any]) -> Any:
        url = f"{self._base_url}{path}"
        async with self._session.put(url, headers=self._headers(), json=payload) as resp:
            if resp.status >= 400:
                body_text = await resp.text()
                raise ClientResponseError(
                    resp.request_info,
                    resp.history,
                    status=resp.status,
                    message=body_text or resp.reason,
                    headers=resp.headers,
                )
            if resp.content_type == "application/json":
                return await resp.json()
            return {}

    async def async_check_status(self) -> Any:
        try:
            return await self._get_json("/radarr/api/v3/system/status")
        except Exception:
            return await self._get_json("/api/v1/status")

    async def async_get_radarr_queue(self) -> list[dict[str, Any]]:
        data = await self._get_json("/radarr/api/v3/queue", params={"page": 1, "pageSize": 100})
        if isinstance(data, dict):
            return data.get("records") or data.get("items") or []
        return data if isinstance(data, list) else []

    async def async_get_sonarr_queue(self) -> list[dict[str, Any]]:
        data = await self._get_json("/sonarr/api/v3/queue", params={"page": 1, "pageSize": 100})
        if isinstance(data, dict):
            return data.get("records") or data.get("items") or []
        return data if isinstance(data, list) else []

    async def async_get_movies(self) -> list[dict[str, Any]]:
        try:
            payload = await self._get_json("/api/movies")
            if isinstance(payload, dict):
                items = payload.get("items") or payload.get("results") or list()
                return items if isinstance(items, list) else list()
            return payload if isinstance(payload, list) else list()
        except Exception as err:
            _LOGGER.debug("Could not fetch Mediarium movies: %s", err)
            return list()

    async def async_get_tmdb_details(
        self, tmdb_id: int | None, tmdb_api_key: str, media_type: str = "movie"
    ) -> tuple[str, str]:
        """Return (trailer_url, formatted_rating) from TMDB."""
        if not tmdb_id or not tmdb_api_key:
            return "", ""
        endpoint = "tv" if media_type == "tv" else "movie"
        tmdb_host = "api.themoviedb.org"
        yt_host = "youtube.com"
        url = f"https://{tmdb_host}/3/{endpoint}/{tmdb_id}"
        try:
            async with self._session.get(
                url, params={"api_key": tmdb_api_key, "append_to_response": "videos"}
            ) as resp:
                if resp.status != 200:
                    return "", ""
                data = await resp.json()

                vote_avg = data.get("vote_average")
                rating_str = f"⭐ {float(vote_avg):.1f}" if vote_avg and float(vote_avg) > 0 else ""

                trailer_url = ""
                results = (data.get("videos") or {}).get("results") or list()
                for video in results:
                    if video.get("site") == "YouTube" and video.get("type") == "Trailer" and video.get("key"):
                        trailer_url = f"https://{yt_host}/watch?v={video['key']}"
                        break
                if not trailer_url:
                    for video in results:
                        if video.get("site") == "YouTube" and video.get("key"):
                            trailer_url = f"https://{yt_host}/watch?v={video['key']}"
                            break

                return trailer_url, rating_str
        except Exception as err:
            _LOGGER.debug("Could not fetch TMDB %s details for %s: %s", endpoint, tmdb_id, err)
        return "", ""

    async def async_get_movie_imdb_id(self, tmdb_id: int | None) -> str:
        """Fetch the IMDb ID for a movie from Mediarium's TMDB proxy endpoint."""
        if not tmdb_id:
            return ""
        try:
            data = await self._get_json(f"/api/tmdb/movies/{tmdb_id}")
            if isinstance(data, dict):
                ext = data.get("externalIds") or data.get("external_ids") or {}
                imdb_id = (
                    data.get("imdbId")
                    or data.get("imdb_id")
                    or (ext.get("imdbId") if isinstance(ext, dict) else None)
                    or (ext.get("imdb_id") if isinstance(ext, dict) else None)
                )
                return str(imdb_id) if imdb_id else ""
        except Exception as err:
            _LOGGER.debug("Could not fetch movie IMDb ID for tmdbId=%s: %s", tmdb_id, err)
        return ""

    async def async_get_scores(
        self,
        tmdb_id: int | None,
        media_type: str = "movie",
        imdb_id: str | None = None,
    ) -> str:
        """Return a formatted IMDb / Rotten Tomatoes score string from Mediarium."""
        if not tmdb_id or not imdb_id:
            return ""
        endpoint = "tv" if media_type == "tv" else "movie"
        try:
            data = await self._get_json(
                f"/api/scores/{endpoint}/{tmdb_id}",
                params={"imdb": imdb_id},
            )
            if isinstance(data, dict) and data.get("set"):
                scores = data.get("scores") or {}
                if isinstance(scores, dict):
                    parts: list[str] = list()
                    if scores.get("imdb"):
                        parts.append(f"🎬 {scores['imdb']}")
                    if scores.get("rottenTomatoes"):
                        parts.append(f"🍅 {scores['rottenTomatoes']}%")
                    return " · ".join(parts)
        except Exception as err:
            _LOGGER.debug("Could not fetch Mediarium scores for %s %s: %s", endpoint, tmdb_id, err)
        return ""

    async def async_get_radarr_movies(self) -> list[dict[str, Any]]:
        data = await self._get_json("/radarr/api/v3/movie")
        return data if isinstance(data, list) else []

    async def async_get_sonarr_series(self) -> list[dict[str, Any]]:
        data = await self._get_json("/sonarr/api/v3/series")
        return data if isinstance(data, list) else []

    async def async_get_calendar(self) -> list[dict[str, Any]]:
        try:
            data = await self._get_json("/api/calendar")
            return data if isinstance(data, list) else list()
        except Exception as err:
            _LOGGER.debug("Could not fetch Mediarium calendar: %s", err)
            return list()

    async def async_search_movies(self, query: str) -> list[dict[str, Any]]:
        try:
            data = await self._get_json("/radarr/api/v3/movie/lookup", params={"term": query})
            if isinstance(data, list):
                return data
        except Exception as err:
            _LOGGER.debug("Radarr lookup failed, trying /api/v1/search: %s", err)

        data = await self._get_json("/api/v1/search", params={"query": query, "type": "movie"})
        if isinstance(data, dict):
            return data.get("results") or data.get("items") or []
        return data if isinstance(data, list) else []

    async def async_search_tv(self, query: str) -> list[dict[str, Any]]:
        try:
            data = await self._get_json("/sonarr/api/v3/series/lookup", params={"term": query})
            if isinstance(data, list):
                return data
        except Exception as err:
            _LOGGER.debug("Sonarr lookup failed, trying /api/v1/search: %s", err)

        data = await self._get_json("/api/v1/search", params={"query": query, "type": "tv"})
        if isinstance(data, dict):
            return data.get("results") or data.get("items") or []
        return data if isinstance(data, list) else []

    async def async_search_series(self, query: str) -> list[dict[str, Any]]:
        return await self.async_search_tv(query)

    async def _find_movie_lookup(self, tmdb_id: int) -> dict[str, Any]:
        candidates = await self.async_search_movies(f"tmdb:{tmdb_id}")
        for m in candidates:
            if isinstance(m, dict) and int(m.get("tmdbId") or 0) == int(tmdb_id):
                return m
        for m in candidates:
            if isinstance(m, dict):
                return m
        return {}

    async def _find_series_lookup(self, tmdb_id: int) -> dict[str, Any]:
        for term in (f"tmdb:{tmdb_id}", f"tvdb:{tmdb_id}", str(tmdb_id)):
            candidates = await self.async_search_tv(term)
            for s in candidates:
                if isinstance(s, dict) and (
                    int(s.get("tmdbId") or 0) == int(tmdb_id)
                    or int(s.get("tvdbId") or 0) == int(tmdb_id)
                ):
                    return s
            for s in candidates:
                if isinstance(s, dict):
                    return s
        return {}

    async def async_get_root_folders(self, prefix: str) -> list[str]:
        """Return all configured root folder paths for radarr or sonarr."""
        try:
            folders = await self._get_json(f"/{prefix}/api/v3/rootfolder")
            if isinstance(folders, list):
                return [str(f["path"]) for f in folders if isinstance(f, dict) and f.get("path")]
        except Exception as err:
            _LOGGER.debug("Could not fetch %s root folders: %s", prefix, err)
        return list()

    async def _get_root_folder(self, prefix: str, fallback: str) -> str:
        """Fetch the first configured root folder path from Radarr or Sonarr."""
        paths = await self.async_get_root_folders(prefix)
        return paths[0] if paths else fallback

    async def _get_quality_profile_id(self, prefix: str, fallback: int = 1) -> int:
        try:
            profiles = await self._get_json(f"/{prefix}/api/v3/qualityprofile")
            if isinstance(profiles, list) and profiles:
                first_id = profiles[0].get("id")
                if first_id is not None:
                    return int(first_id)
        except Exception as err:
            _LOGGER.debug("Could not fetch %s quality profiles, using fallback %s: %s", prefix, fallback, err)
        return fallback

    async def _trigger_movie_search(self, movie_id: int | None, tmdb_id: int) -> None:
        target_id = movie_id
        if target_id is None:
            movies = await self.async_get_radarr_movies()
            match = next(
                (
                    m for m in movies
                    if isinstance(m, dict) and int(m.get("tmdbId") or 0) == int(tmdb_id) and m.get("id") is not None
                ),
                None,
            )
            if match is not None:
                target_id = int(match["id"])

        if target_id is None:
            _LOGGER.warning("Could not resolve Radarr movie ID for tmdbId=%s to trigger MoviesSearch", tmdb_id)
            return

        try:
            await self._post_json(
                "/radarr/api/v3/command",
                {"name": "MoviesSearch", "movieIds": [int(target_id)]},
            )
        except Exception as err:
            _LOGGER.warning("Failed to trigger MoviesSearch for movieId=%s: %s", target_id, err)

    async def _trigger_series_search(
        self,
        series_id: int | None,
        tvdb_id: int | None,
        tmdb_id: int,
        selected_seasons: list[int] | None,
    ) -> None:
        target_id = series_id
        if target_id is None:
            series_list = await self.async_get_sonarr_series()
            match = next(
                (
                    s for s in series_list
                    if isinstance(s, dict)
                    and s.get("id") is not None
                    and (
                        (tvdb_id and int(s.get("tvdbId") or 0) == int(tvdb_id))
                        or (tmdb_id and int(s.get("tmdbId") or 0) == int(tmdb_id))
                    )
                ),
                None,
            )
            if match is not None:
                target_id = int(match["id"])

        if target_id is None:
            _LOGGER.warning("Could not resolve Sonarr series ID for tmdbId=%s to trigger search", tmdb_id)
            return

        try:
            if selected_seasons:
                for season_num in selected_seasons:
                    await self._post_json(
                        "/sonarr/api/v3/command",
                        {
                            "name": "SeasonSearch",
                            "seriesId": int(target_id),
                            "seasonNumber": int(season_num),
                        },
                    )
            else:
                await self._post_json(
                    "/sonarr/api/v3/command",
                    {"name": "SeriesSearch", "seriesId": int(target_id)},
                )
        except Exception as err:
            _LOGGER.warning("Failed to trigger Sonarr search for seriesId=%s: %s", target_id, err)

    @staticmethod
    def _apply_seasons(raw_seasons: list[Any], selected_seasons: list[int] | None) -> list[dict[str, Any]]:
        if selected_seasons is not None:
            selected_set = set(selected_seasons)
            if raw_seasons:
                return [
                    {
                        **(s if isinstance(s, dict) else {}),
                        "seasonNumber": int(s["seasonNumber"]),
                        "monitored": int(s["seasonNumber"]) in selected_set,
                    }
                    for s in raw_seasons
                    if isinstance(s, dict) and s.get("seasonNumber") is not None
                ]
            return [{"seasonNumber": num, "monitored": True} for num in sorted(selected_set)]

        if raw_seasons:
            return [
                {
                    **(s if isinstance(s, dict) else {}),
                    "seasonNumber": int(s["seasonNumber"]),
                    "monitored": int(s["seasonNumber"]) > 0,
                }
                for s in raw_seasons
                if isinstance(s, dict) and s.get("seasonNumber") is not None
            ]
        return list()

    async def async_create_request(
        self,
        media_type: str,
        tmdb_id: int,
        seasons: list[int] | int | None = None,
        root_folder: str | None = None,
    ) -> Any:
        selected_seasons: list[int] | None = None
        if isinstance(seasons, int):
            selected_seasons = [int(seasons)]
        elif isinstance(seasons, list) and len(seasons) > 0:
            selected_seasons = [int(s) for s in seasons]

        if media_type == "tv":
            lookup = await self._find_series_lookup(tmdb_id)
            raw_seasons = lookup.get("seasons") if isinstance(lookup.get("seasons"), list) else list()
            built_seasons = self._apply_seasons(raw_seasons, selected_seasons)
            selected_root = root_folder or await self._get_root_folder("sonarr", "/data/shows")
            quality_profile_id = int(
                lookup.get("qualityProfileId") or await self._get_quality_profile_id("sonarr", 1)
            )
            target_tvdb = lookup.get("tvdbId")
            target_tmdb = lookup.get("tmdbId") or tmdb_id

            payload: dict[str, Any] = {
                **(lookup if isinstance(lookup, dict) else {}),
                "title": lookup.get("title") or f"Series {tmdb_id}",
                "tvdbId": target_tvdb or tmdb_id,
                "tmdbId": target_tmdb,
                "qualityProfileId": quality_profile_id,
                "rootFolderPath": root_folder,
                "monitored": True,
                "seasonFolder": True,
                "seasons": built_seasons,
                "addOptions": {
                    "searchForMissingEpisodes": True,
                },
            }

            try:
                created = await self._post_json("/sonarr/api/v3/series", payload)
                series_id = created.get("id") if isinstance(created, dict) else None
                await self._trigger_series_search(series_id, target_tvdb, int(target_tmdb), selected_seasons)
                return created
            except ClientResponseError as err:
                if "SeriesExistsValidator" not in str(err.message):
                    raise
                existing_list = await self.async_get_sonarr_series()
                existing = next(
                    (
                        s for s in existing_list
                        if isinstance(s, dict)
                        and (
                            (target_tvdb and int(s.get("tvdbId") or 0) == int(target_tvdb))
                            or (target_tmdb and int(s.get("tmdbId") or 0) == int(target_tmdb))
                        )
                    ),
                    None,
                )
                if existing and existing.get("id") is not None:
                    series_id = int(existing["id"])
                    if selected_seasons is not None:
                        updated = {
                            **existing,
                            "monitored": True,
                            "seasons": self._apply_seasons(existing.get("seasons") or list(), selected_seasons),
                        }
                        res = await self._put_json(f"/sonarr/api/v3/series/{series_id}", updated)
                    else:
                        res = existing
                    await self._trigger_series_search(series_id, target_tvdb, int(target_tmdb), selected_seasons)
                    return res
                await self._trigger_series_search(None, target_tvdb, int(target_tmdb), selected_seasons)
                return {"status": "already_exists", "tmdbId": tmdb_id}

        lookup = await self._find_movie_lookup(tmdb_id)
        selected_root = root_folder or await self._get_root_folder("radarr", "/data/movies")
        quality_profile_id = int(
            lookup.get("qualityProfileId") or await self._get_quality_profile_id("radarr", 1)
        )
        payload = {
            **(lookup if isinstance(lookup, dict) else {}),
            "title": lookup.get("title") or f"Movie {tmdb_id}",
            "tmdbId": int(lookup.get("tmdbId") or tmdb_id),
            "qualityProfileId": quality_profile_id,
            "rootFolderPath": root_folder,
            "monitored": True,
            "minimumAvailability": lookup.get("minimumAvailability") or "released",
            "addOptions": {
                "searchForMovie": True,
            },
        }
        try:
            created = await self._post_json("/radarr/api/v3/movie", payload)
            movie_id = created.get("id") if isinstance(created, dict) else None
            await self._trigger_movie_search(movie_id, int(payload["tmdbId"]))
            return created
        except ClientResponseError as err:
            if "MovieExistsValidator" in str(err.message) or "already been added" in str(err.message):
                await self._trigger_movie_search(None, int(payload["tmdbId"]))
                return {"status": "already_exists", "tmdbId": tmdb_id}
            raise

    async def async_request_media(
        self,
        media_type: str,
        tmdb_id: int,
        seasons: list[int] | int | None = None,
        root_folder: str | None = None,
    ) -> Any:
        return await self.async_create_request(
            media_type=media_type,
            tmdb_id=tmdb_id,
            seasons=seasons,
            root_folder=root_folder,
        )
