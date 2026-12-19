# Mediarium for Home Assistant

Home Assistant integration and custom Lovelace card for [Mediarium](https://github.com/richdog66/ha-mediarium) — search and request movies and TV shows directly from your dashboard.

## Features
- Track active media downloads (`sensor.mediarium_active_requests`)
- Search movies and TV shows directly from Home Assistant (`mediarium.search_media`)
- Request movies or specific TV seasons (`mediarium.request_media`)
- Choose between different root folders when requesting media
- Includes a built-in Lovelace card (`custom:mediarium-card`) that auto-registers on install
- max_results (default 8): Number of search results to display (1–25)
- clear_on_request (default true): Clear search results after submitting a request
- Creates an upcoming shows sensor that can be used with the Upcoming Media Card available in HACS
- Creates a recent download movies sensor that can be used with the Upcoming Media Card available in HACS

## Installation
1. Open **HACS** (or **Settings > Marketplace**) in Home Assistant.
2. Click the three dots in the top right and select **Custom repositories**.
3. Add `https://github.com/richdog66/ha-mediarium` with category **Integration**.
4. Install **Mediarium** and restart Home Assistant.
5. Go to **Settings > Devices & services > Add Integration**, search for **Mediarium**, and enter your Mediarium URL and API key.
6. Edit any dashboard, click **+ Add Card**, and select **Mediarium**.
7. Install the 'Upcoming Media Card' available in HACS.
8. Use the 'upcoming shows' and 'recent downloads' sensors in the 'Upcoming Media Card'.
