(() => {
  if (window.__mediariumCardDefined) return;
  window.__mediariumCardDefined = true;

  class MediariumCard extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: "open" });
    }

    setConfig(config) {
      this.config = {
        ...config,
        title: config.title || "Mediarium",
        active_sensor: config.active_sensor || "sensor.mediarium_active_requests",
        results_sensor: config.results_sensor || "sensor.mediarium_search_results",
        query_entity: config.query_entity || "text.mediarium_search_query",
        search_script: config.search_script || "button.mediarium_search",
        max_results: Number(config.max_results) > 0 ? Number(config.max_results) : 8,
        clear_on_request: config.clear_on_request !== false,
      };
      this._busy = false;
      if (!this.content) {
        this._renderShell();
      }
    }

    set hass(hass) {
      this._hass = hass;
      if (!this.content) {
        this._renderShell();
      }
      this._updateLists();
    }

    _renderShell() {
      this.shadowRoot.innerHTML = `
        <ha-card style="background: rgba(var(--rgb-card-background-color, 30, 30, 30), 0.04); backdrop-filter: blur(8px);">
          <div style="padding: 20px 16px 16px;">
            <div style="display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 12px; align-items: center;">
              <input
                id="med-q"
                type="text"
                placeholder="Search movies or TV shows..."
                style="flex: 1; padding: 8px 12px; border-radius: 8px; border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); font-size: 14px;"
              />
              <button
                id="med-search-btn"
                style="padding: 8px 14px; border-radius: 8px; border: none; background: var(--primary-color); color: var(--text-primary-color); font-weight: 600; cursor: pointer;"
              >
                Search
              </button>
              <button
                id="med-clear-btn"
                style="padding: 8px 12px; border-radius: 8px; border: 1px solid var(--divider-color); background: transparent; color: var(--primary-text-color); font-weight: 600; cursor: pointer;"
              >
                Clear
              </button>
            </div>

            <div id="med-results-section" style="margin-bottom: 16px;"></div>
            <div id="med-active-section"></div>
          </div>
        </ha-card>
      `;
      this.content = this.shadowRoot.querySelector("div");

      const input = this.shadowRoot.querySelector("#med-q");
      const btn = this.shadowRoot.querySelector("#med-search-btn");
      const clearBtn = this.shadowRoot.querySelector("#med-clear-btn");

      const runSearch = async () => {
        const q = input.value.trim();
        if (!q || this._busy) return;
        this._busy = true;
        btn.textContent = "...";
        try {
          const queryDomain = this.config.query_entity.split(".")[0];
          await this._hass.callService(queryDomain, "set_value", {
            entity_id: this.config.query_entity,
            value: q,
          });

          const searchDomain = this.config.search_script.split(".")[0];
          const searchService = searchDomain === "button" ? "press" : "turn_on";
          await this._hass.callService(searchDomain, searchService, {
            entity_id: this.config.search_script,
          });
        } finally {
          this._busy = false;
          btn.textContent = "Search";
        }
      };

      btn.addEventListener("click", runSearch);
      clearBtn.addEventListener("click", () => this._clearResults());
      input.addEventListener("keydown", (e) => {
        if (e.key === "Enter") runSearch();
      });
    }

    async _clearResults() {
      const input = this.shadowRoot.querySelector("#med-q");
      if (input) input.value = "";
      const resultsContainer = this.shadowRoot.querySelector("#med-results-section");
      if (resultsContainer) {
        resultsContainer.innerHTML = "";
        this._lastResultsSig = "";
      }

      if (this._hass) {
        try {
          const queryDomain = this.config.query_entity.split(".")[0];
          await this._hass.callService(queryDomain, "set_value", {
            entity_id: this.config.query_entity,
            value: "",
          });
        } catch (_) {}

        await this._hass.callApi("POST", "events/mediarium_search_updated", {
          query: "",
          results: [],
        });
      }
    }

    _rootFolderSelectorHtml(result, idx) {
      const folders = Array.isArray(result.rootFolders) ? result.rootFolders : [];
      if (folders.length <= 1) return "";
      return `
        <select
          class="med-folder-select"
          data-idx="${idx}"
          style="padding: 6px 8px; border-radius: 6px; border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); font-size: 12px; max-width: 140px;"
        >
          ${folders
            .map((path) => {
              const label = path.split("/").filter(Boolean).pop() || path;
              return `<option value="${path}" title="${path}">${label}</option>`;
            })
            .join("")}
        </select>
      `;
    }

    _seasonSelectorHtml(result, idx) {
      if (result.mediaType !== "tv") return "";
      const seasons = Array.isArray(result.seasons) && result.seasons.length > 0
        ? result.seasons
        : Array.from({ length: 5 }, (_, i) => i + 1);
      const owned = new Set(
        Array.isArray(result.availableSeasons) ? result.availableSeasons.map(Number) : []
      );
      const allOwned = seasons.length > 0 && seasons.every((s) => owned.has(Number(s)));

      return `
        <select
          class="med-season-select"
          data-idx="${idx}"
          style="padding: 6px 8px; border-radius: 6px; border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); font-size: 12px;"
        >
          <option value="all" ${allOwned ? "disabled" : ""}>All Seasons</option>
          ${seasons
            .map((s) => {
              const isOwned = owned.has(Number(s));
              return `<option value="${s}" ${isOwned ? "disabled" : ""}>Season ${s}${isOwned ? " (Available)" : ""}</option>`;
            })
            .join("")}
        </select>
      `;
    }

    async _requestItem(mediaType, tmdbId, btnEl, seasonVal, rootFolderVal) {
      btnEl.disabled = true;
      btnEl.textContent = "Requesting...";
      const payload = {
        media_type: mediaType,
        tmdb_id: Number(tmdbId),
      };
      if (mediaType === "tv" && seasonVal && seasonVal !== "all") {
        payload.seasons = [Number(seasonVal)];
      }
      if (rootFolderVal) {
        payload.root_folder = rootFolderVal;
      }
      try {
        await this._hass.callService("mediarium", "request_media", payload);
        btnEl.textContent = "Requested";
        if (this.config.clear_on_request) {
          setTimeout(() => {
            this._clearResults();
          }, 500);
        }
      } catch (err) {
        btnEl.disabled = false;
        btnEl.textContent = "Retry";
      }
    }

    _updateLists() {
      if (!this._hass) return;

      const resultsState = this._hass.states[this.config.results_sensor];
      const rawAttr = resultsState?.attributes?.results;
      const resultsSig = `${resultsState?.last_updated || ""}|${this.config.max_results}|${
        typeof rawAttr === "string" ? rawAttr : JSON.stringify(rawAttr || [])
      }`;

      if (resultsSig !== this._lastResultsSig) {
        this._lastResultsSig = resultsSig;

        let rawResults = rawAttr || [];
        if (typeof rawResults === "string") {
          try {
            rawResults = JSON.parse(rawResults);
          } catch {
            rawResults = [];
          }
        }
        const results = (Array.isArray(rawResults) ? rawResults : []).slice(
          0,
          this.config.max_results
        );
        const resultsContainer = this.shadowRoot.querySelector("#med-results-section");

        if (results.length > 0) {
          resultsContainer.innerHTML = `
            <div style="font-size: 12px; font-weight: 600; opacity: 0.7; margin-bottom: 6px; text-transform: uppercase;">
              Search Results
            </div>
            ${results
              .map(
                (r, idx) => `
                <div style="display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; padding: 10px 0; border-bottom: 1px solid var(--divider-color); gap: 8px;">
                  <div style="display: flex; align-items: center; gap: 10px; flex: 1 1 180px; min-width: 0;">
                    ${this._posterHtml(r.poster || r.posterPath, r.title)}
                    <div style="min-width: 0; flex: 1;">
                      <div style="font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">
                        ${r.title || "Untitled"} ${r.year ? `(${r.year})` : ""}
                      </div>
                      <div style="font-size: 12px; opacity: 0.7; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">
                        ${r.mediaType === "tv" ? "TV Show" : "Movie"} · TMDB ${r.tmdbId}
                      </div>
                    </div>
                  </div>
                  <div style="display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 6px; margin-left: auto;">
                    ${
                      r.available
                        ? `<span style="padding: 6px 12px; border-radius: 6px; border: 1px solid var(--success-color, #4caf50); color: var(--success-color, #4caf50); font-weight: 600; font-size: 13px; white-space: nowrap;">
                            Available
                          </span>`
                        : `${this._seasonSelectorHtml(r, idx)}
                          ${this._rootFolderSelectorHtml(r, idx)}
                          <button
                            class="med-req-btn"
                            data-idx="${idx}"
                            data-type="${r.mediaType}"
                            data-id="${r.tmdbId}"
                            style="padding: 6px 12px; border-radius: 6px; border: 1px solid var(--primary-color); background: transparent; color: var(--primary-color); font-weight: 600; cursor: pointer; white-space: nowrap;"
                          >
                            Request
                          </button>`
                    }
                  </div>
                </div>
              `
              )
              .join("")}
          `;

          resultsContainer.querySelectorAll(".med-req-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
              const idx = btn.dataset.idx;
              const selectEl = resultsContainer.querySelector(`.med-season-select[data-idx="${idx}"]`);
              const seasonVal = selectEl ? selectEl.value : "all";
              const folderEl = resultsContainer.querySelector(`.med-folder-select[data-idx="${idx}"]`);
              const rootFolderVal = folderEl ? folderEl.value : null;
              this._requestItem(btn.dataset.type, btn.dataset.id, btn, seasonVal, rootFolderVal);
            });
          });
        } else if (resultsContainer) {
          resultsContainer.innerHTML = "";
        }
      }

      const activeState = this._hass.states[this.config.active_sensor];
      const tracked = activeState?.attributes?.all_tracked || [];
      const activeContainer = this.shadowRoot.querySelector("#med-active-section");

      if (tracked.length === 0) {
        activeContainer.innerHTML = `
          <div style="font-size: 13px; opacity: 0.65;">No active downloads.</div>
        `;
        return;
      }

      activeContainer.innerHTML = `
        <div style="font-size: 12px; font-weight: 600; opacity: 0.7; margin-bottom: 6px; text-transform: uppercase;">
          Active Downloads (${tracked.length})
        </div>
        ${tracked
          .map((item) => {
            const badge = item.statusText || (item.downloaded ? "Downloaded" : "Downloading");
            const color = item.downloaded ? "var(--success-color, #4caf50)" : "var(--warning-color, #ff9800)";
            return `
              <div style="display: flex; align-items: center; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid var(--divider-color); gap: 8px;">
                <div style="display: flex; align-items: center; gap: 10px; min-width: 0;">
                  ${this._posterHtml(item.poster || item.posterPath, item.title)}
                  <div style="min-width: 0;">
                    <div style="font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">${item.title}</div>
                    <div style="font-size: 12px; opacity: 0.7;">${item.mediaType === "tv" ? "TV Show" : "Movie"}</div>
                  </div>
                </div>
                <span style="font-size: 12px; font-weight: 600; color: ${color}; white-space: nowrap;">
                  ${badge}
                </span>
              </div>
            `;
          })
          .join("")}
      `;
    }

    _posterHtml(url, alt) {
      if (url) {
        return `<img src="${url}" alt="${alt || ""}" loading="lazy" style="width: 36px; height: 54px; object-fit: cover; border-radius: 4px; flex-shrink: 0; background: var(--secondary-background-color);" />`;
      }
      return `<div style="width: 36px; height: 54px; border-radius: 4px; flex-shrink: 0; background: var(--secondary-background-color); display: flex; align-items: center; justify-content: center; font-size: 11px; opacity: 0.6;">N/A</div>`;
    }

    getCardSize() {
      return 4;
    }

    static getStubConfig() {
      return {
        title: "Mediarium",
        active_sensor: "sensor.mediarium_active_requests",
        results_sensor: "sensor.mediarium_search_results",
        query_entity: "text.mediarium_search_query",
        search_script: "button.mediarium_search",
        max_results: 8,
        clear_on_request: true,
      };
    }

    static getConfigForm() {
      return {
        schema: [
          {
            name: "max_results",
            selector: {
              number: {
                min: 1,
                max: 25,
                mode: "box",
              },
            },
          },
          {
            name: "clear_on_request",
            selector: {
              boolean: {},
            },
          },
          {
            name: "active_sensor",
            selector: {
              entity: {
                domain: "sensor",
              },
            },
          },
          {
            name: "results_sensor",
            selector: {
              entity: {
                domain: "sensor",
              },
            },
          },
          {
            name: "query_entity",
            selector: {
              entity: {
                domain: ["text", "input_text"],
              },
            },
          },
          {
            name: "search_script",
            selector: {
              entity: {
                domain: ["button", "script"],
              },
            },
          },
        ],
        computeLabel: (schema) => {
          const labels = {
            max_results: "Max Search Results (1–25)",
            clear_on_request: "Clear Results After Requesting",
            active_sensor: "Active Requests Sensor",
            results_sensor: "Search Results Sensor",
            query_entity: "Search Query Entity",
            search_script: "Search Button / Script",
          };
          return labels[schema.name] || schema.name;
        },
      };
    }
  }

  if (!customElements.get("mediarium-card")) {
    customElements.define("mediarium-card", MediariumCard);
  }

  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "mediarium-card",
    name: "Mediarium",
    description: "Search and request movies and TV shows via Mediarium.",
    preview: true,
  });
})();
