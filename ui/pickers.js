/**
 * Declarative Contextual Parameter Pickers for PUMA Canvas.
 *
 * Components register by `presentation.picker.type` (e.g. "location", and future
 * "contact", "media", "file", "date", "duration") rather than hardcoding app IDs.
 */
(function () {
  const REGISTRY = new Map();
  let leafletPromise = null;

  function versionedAsset(route) {
    try {
      const versions = JSON.parse(document.querySelector('meta[name="puma-asset-versions"]')?.getAttribute("content") || "{}");
      return versions[route] || route;
    } catch {
      return route;
    }
  }

  function ensureLeaflet() {
    if (window.L) return Promise.resolve(true);
    if (leafletPromise) return leafletPromise;
    leafletPromise = new Promise((resolve) => {
      const cssRoute = "/vendor/leaflet/leaflet.css";
      if (!document.querySelector(`link[data-puma-route="${cssRoute}"]`)) {
        const link = document.createElement("link");
        link.rel = "stylesheet";
        link.dataset.pumaRoute = cssRoute;
        link.href = versionedAsset(cssRoute);
        document.head.appendChild(link);
      }
      const script = document.createElement("script");
      script.dataset.pumaRoute = "/vendor/leaflet/leaflet.js";
      script.src = versionedAsset("/vendor/leaflet/leaflet.js");
      script.onload = () => resolve(Boolean(window.L));
      script.onerror = () => {
        leafletPromise = null;
        resolve(false);
      };
      document.head.appendChild(script);
    }).catch(() => {
      leafletPromise = null;
      return false;
    });
    return leafletPromise;
  }

  function parseCoordPair(raw) {
    const s = String(raw || "").trim();
    const m = s.match(/^(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)$/);
    if (!m) return null;
    const lat = Number(m[1]);
    const lon = Number(m[2]);
    if (!Number.isFinite(lat) || !Number.isFinite(lon) || lat < -90 || lat > 90 || lon < -180 || lon > 180) {
      return null;
    }
    return { lat, lon };
  }

  function isDarkThemeActive() {
    const docTheme = document.documentElement?.getAttribute("data-theme")
      || document.getElementById("app")?.getAttribute("data-theme");
    if (docTheme === "dark") return true;
    if (docTheme === "light") return false;
    return Boolean(window.matchMedia?.("(prefers-color-scheme: dark)").matches);
  }

  function readThemeToken(name, fallback) {
    try {
      const val = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
      return val || fallback;
    } catch {
      return fallback;
    }
  }

  function makeOfflineGridLayer() {
    if (!window.L) return null;
    const OfflineGrid = window.L.GridLayer.extend({
      createTile(coords) {
        const tile = document.createElement("canvas");
        const size = this.getTileSize();
        tile.width = size.x;
        tile.height = size.y;
        const ctx = tile.getContext("2d");
        if (ctx) {
          const isDark = isDarkThemeActive();
          ctx.fillStyle = readThemeToken("--puma-bg-canvas", isDark ? "#0E1522" : "#F5F8FC");
          ctx.fillRect(0, 0, size.x, size.y);
          ctx.strokeStyle = readThemeToken("--puma-border", isDark ? "#283A54" : "#D4DFEE");
          ctx.lineWidth = 1;
          ctx.strokeRect(0.5, 0.5, size.x - 1, size.y - 1);
          ctx.strokeStyle = readThemeToken("--puma-bg-subtle", isDark ? "#111A2B" : "#ECF2F9");
          for (let g = 64; g < size.x; g += 64) {
            ctx.beginPath(); ctx.moveTo(g, 0); ctx.lineTo(g, size.y); ctx.stroke();
            ctx.beginPath(); ctx.moveTo(0, g); ctx.lineTo(size.x, g); ctx.stroke();
          }
          ctx.fillStyle = readThemeToken("--puma-text-muted", isDark ? "#8DA2BF" : "#5E6F87");
          ctx.font = "10px system-ui, sans-serif";
          ctx.fillText(`z${coords.z} (${coords.x},${coords.y})`, 8, 16);
        }
        return tile;
      },
    });
    return new OfflineGrid();
  }

  function openLocationPicker(spec, ctx) {
    const dlg = document.getElementById("picker-dialog");
    const titleEl = document.getElementById("picker-dialog-title");
    const bodyEl = document.getElementById("picker-dialog-body");
    if (!dlg || !bodyEl || !titleEl) return;

    const esc = ctx.esc || ((s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"));
    const mode = spec.mode || "query";
    const accepted = Array.isArray(spec.accepted_formats) && spec.accepted_formats.length
      ? spec.accepted_formats
      : ["place_name", "address", "coordinates_text"];
    const pairFields = spec.pair_fields || null;
    const isCoordMode = mode === "coordinates" || (accepted.length === 1 && accepted[0] === "signed_decimal_degrees");
    const isAddressMode = mode === "address";

    titleEl.textContent = spec.label || ctx.title || "Choose location";

    const modeHint = isCoordMode
      ? "Sets signed decimal coordinates (latitude, longitude). Does not move the physical handset."
      : isAddressMode
        ? "Sets the street address text submitted to Google Maps. Does not move the physical handset."
        : "Sets a public place, address, or coordinate text parameter. Does not move the physical handset.";

    const fmtOptions = [];
    if (accepted.includes("place_name")) fmtOptions.push({ id: "place_name", label: "Place name" });
    if (accepted.includes("address")) fmtOptions.push({ id: "address", label: "Street address" });
    if (accepted.includes("coordinates_text")) fmtOptions.push({ id: "coordinates_text", label: "Coordinates (lat, lon)" });
    if (accepted.includes("signed_decimal_degrees")) fmtOptions.push({ id: "signed_decimal_degrees", label: "Decimal latitude & longitude" });

    // Initial state derived from existing node inputs
    let initLat = 52.0907;
    let initLon = 5.1214;
    let initZoom = 5;
    let hasInitialPin = false;
    let manualText = "";

    const rawInit = String(ctx.initialValue || "").trim();
    const isTemplateInit = /\{\{[a-zA-Z0-9_.-]+\}\}/.test(rawInit);

    if (pairFields) {
      const la = Number(ctx.pairedValues?.[pairFields.lat]);
      const lo = Number(ctx.pairedValues?.[pairFields.lng]);
      if (ctx.pairedValues?.[pairFields.lat] !== "" && ctx.pairedValues?.[pairFields.lng] !== "" &&
          Number.isFinite(la) && Number.isFinite(lo) && la >= -90 && la <= 90 && lo >= -180 && lo <= 180) {
        initLat = la;
        initLon = lo;
        initZoom = 14;
        hasInitialPin = true;
      }
    } else if (rawInit && !isTemplateInit) {
      const parsed = parseCoordPair(rawInit);
      if (parsed) {
        initLat = parsed.lat;
        initLon = parsed.lon;
        initZoom = 14;
        hasInitialPin = true;
      } else {
        manualText = rawInit;
      }
    }

    const st = {
      lat: initLat,
      lon: initLon,
      hasPin: hasInitialPin,
      title: manualText,
      address: isAddressMode ? manualText : "",
      display_name: manualText,
      format: isCoordMode ? "signed_decimal_degrees" : (isAddressMode ? "address" : (parseCoordPair(rawInit) ? "coordinates_text" : fmtOptions[0]?.id || "place_name")),
      cfg: null,
      fallback: false,
      reason: "",
    };

    bodyEl.innerHTML = `
      <p class="ic-lp-hint">${esc(modeHint)}</p>
      <div class="ic-lp-search-row">
        <input id="lp-search-input" type="search" value="${esc(manualText)}" placeholder="Search place, landmark, or address…" aria-label="Search location">
        <button id="lp-search-btn" type="button" class="ic-btn-xs">Search</button>
      </div>
      <div id="lp-fallback-banner" class="ic-lp-fallback" hidden></div>
      <div id="lp-results" class="ic-lp-results" hidden></div>
      <div class="ic-lp-map-wrap">
        <div id="lp-map" class="ic-lp-map" aria-label="Interactive location picker map"></div>
        <div class="ic-lp-map-badge" id="lp-map-hint">Click anywhere on the map or drag pin</div>
      </div>
      <div class="ic-lp-fields">
        ${isCoordMode ? "" : `
          <div class="ic-lp-field">
            <label for="lp-manual-text">${isAddressMode ? "Street address / location text" : "Location name or address"}</label>
            <input id="lp-manual-text" type="text" value="${esc(manualText)}" placeholder="${isAddressMode ? "Enter street address manually" : "Enter place name, address, or coordinates"}">
          </div>
        `}
        <div class="ic-lp-coords-row">
          <div class="ic-lp-field">
            <label for="lp-lat">Latitude</label>
            <input id="lp-lat" type="number" step="0.00001" min="-90" max="90" value="${hasInitialPin ? initLat.toFixed(5) : ""}" placeholder="e.g. 52.37310">
          </div>
          <div class="ic-lp-field">
            <label for="lp-lon">Longitude</label>
            <input id="lp-lon" type="number" step="0.00001" min="-180" max="180" value="${hasInitialPin ? initLon.toFixed(5) : ""}" placeholder="e.g. 4.89245">
          </div>
          <button id="lp-coord-pin-btn" type="button" class="ic-btn-xs" title="Move pin to entered coordinates">Set pin</button>
        </div>
        ${fmtOptions.length > 1 ? `
          <div class="ic-lp-field-inline">
            <label for="lp-format-select">Insert as</label>
            <select id="lp-format-select">
              ${fmtOptions.map((o) => `<option value="${esc(o.id)}"${o.id === st.format ? " selected" : ""}>${esc(o.label)}</option>`).join("")}
            </select>
          </div>
        ` : ""}
        <div class="ic-lp-preview" id="lp-preview"></div>
        <div class="ic-form-error" id="lp-error" hidden></div>
      </div>
      <div class="ic-lp-footer">
        <span class="ic-lp-attrib" id="lp-attrib">Map &amp; geocoding attribution loading…</span>
        <div class="ic-lp-actions">
          <button id="lp-cancel-btn" type="button" class="ic-pill">Cancel</button>
          <button id="lp-confirm-btn" type="button" class="ic-pill ic-pill-run">Confirm location</button>
        </div>
      </div>
    `;

    let map = null;
    let marker = null;
    let gridLayer = null;
    const onThemeChange = () => {
      if (gridLayer && typeof gridLayer.redraw === "function") {
        gridLayer.redraw();
      }
    };
    window.addEventListener("puma:appearance-changed", onThemeChange);

    const cleanup = () => {
      window.removeEventListener("puma:appearance-changed", onThemeChange);
      gridLayer = null;
      if (map) {
        try { map.remove(); } catch { /* ignore */ }
        map = null;
      }
      marker = null;
    };

    const showErr = (msg) => {
      const box = document.getElementById("lp-error");
      if (!box) return;
      box.textContent = msg || "";
      box.hidden = !msg;
    };

    const setFallback = (flag, reason = "") => {
      st.fallback = flag;
      st.reason = reason;
      const b = document.getElementById("lp-fallback-banner");
      if (!b) return;
      b.hidden = !flag;
      if (flag) {
        b.textContent = reason || "External geocoding/tiles unavailable — manual entry and coordinate selection are active.";
      }
    };

    const computeSelection = () => {
      const latNum = st.hasPin && Number.isFinite(st.lat) ? st.lat : null;
      const lonNum = st.hasPin && Number.isFinite(st.lon) ? st.lon : null;
      const coordStr = (latNum !== null && lonNum !== null) ? `${latNum.toFixed(5)}, ${lonNum.toFixed(5)}` : "";
      const txtEl = document.getElementById("lp-manual-text");
      const manual = txtEl ? txtEl.value.trim() : "";

      if (isCoordMode || st.format === "signed_decimal_degrees") {
        const laStr = latNum !== null ? latNum.toFixed(5) : "";
        const loStr = lonNum !== null ? lonNum.toFixed(5) : "";
        return {
          valid: latNum !== null && lonNum !== null,
          error: "Select a point on the map or enter finite latitude (-90..90) and longitude (-180..180).",
          value: laStr,
          fields: pairFields ? { [pairFields.lat]: laStr, [pairFields.lng]: loStr } : {},
          preview: coordStr ? `${pairFields?.lat || "latitude"} = ${laStr}, ${pairFields?.lng || "longitude"} = ${loStr}` : "No coordinates selected yet",
          title: st.title || coordStr,
        };
      }
      if (st.format === "coordinates_text") {
        return {
          valid: Boolean(coordStr),
          error: "Drop a pin or enter latitude and longitude coordinates.",
          value: coordStr,
          fields: {},
          preview: coordStr || "No coordinates selected yet",
          title: st.title || coordStr,
        };
      }
      if (st.format === "address") {
        const chosen = manual || st.address || st.display_name || "";
        const looksCoordOnly = Boolean(parseCoordPair(chosen));
        if (isAddressMode && (!chosen || looksCoordOnly)) {
          return {
            valid: false,
            error: "Search address requires an explicit street address (enter one manually above if lookup is offline).",
            value: chosen,
            fields: {},
            preview: chosen || "No street address selected",
            title: st.title || chosen,
          };
        }
        const out = chosen || coordStr;
        return {
          valid: Boolean(out),
          error: "Enter or select a street address.",
          value: out,
          fields: {},
          preview: out || "No address entered yet",
          title: st.title || out,
        };
      }
      // place_name
      const val = manual || st.title || st.address || coordStr;
      return {
        valid: Boolean(val),
        error: "Search for a location, drop a pin, or enter a value manually.",
        value: val,
        fields: {},
        preview: val || "No location selected yet",
        title: st.title || val,
      };
    };

    const renderPreview = () => {
      const sel = computeSelection();
      const pv = document.getElementById("lp-preview");
      if (pv) {
        pv.innerHTML = `<span class="ic-muted">Will insert:</span> <code>${esc(sel.preview)}</code>`;
      }
      showErr("");
    };

    const placePin = (lat, lon, pan = true) => {
      st.lat = Number(lat);
      st.lon = Number(lon);
      st.hasPin = true;
      const latIn = document.getElementById("lp-lat");
      const lonIn = document.getElementById("lp-lon");
      if (latIn) latIn.value = st.lat.toFixed(5);
      if (lonIn) lonIn.value = st.lon.toFixed(5);
      if (map && window.L) {
        if (!marker) {
          const icon = window.L.divIcon({
            className: "ic-lp-pin-icon",
            html: `<div class="ic-lp-pin-dot"></div>`,
            iconSize: [20, 20],
            iconAnchor: [10, 10],
          });
          marker = window.L.marker([st.lat, st.lon], { draggable: true, icon }).addTo(map);
          marker.on("dragend", () => {
            const p = marker.getLatLng();
            void onPinMoved(p.lat, p.lng);
          });
        } else {
          marker.setLatLng([st.lat, st.lon]);
        }
        if (pan) map.setView([st.lat, st.lon], Math.max(map.getZoom(), 14));
      }
      renderPreview();
    };

    const onPinMoved = async (lat, lon) => {
      placePin(lat, lon, false);
      try {
        const rev = await ctx.api(`pickers/location/reverse?lat=${encodeURIComponent(lat.toFixed(5))}&lon=${encodeURIComponent(lon.toFixed(5))}`);
        if (rev.available) {
          setFallback(false);
          st.title = rev.title || st.title;
          st.address = rev.address || rev.display_name || "";
          st.display_name = rev.display_name || rev.title || "";
          const txtEl = document.getElementById("lp-manual-text");
          if (txtEl && !isCoordMode) {
            txtEl.value = isAddressMode ? (st.address || st.title) : (st.title || st.address);
          }
        } else {
          setFallback(true, rev.reason || "");
          if (!isCoordMode && !isAddressMode) {
            const txtEl = document.getElementById("lp-manual-text");
            if (txtEl && !txtEl.value.trim()) txtEl.value = `${Number(lat).toFixed(5)}, ${Number(lon).toFixed(5)}`;
          }
        }
      } catch {
        setFallback(true, "Reverse geocoding unavailable — using pinned coordinates.");
      }
      renderPreview();
    };

    const runSearch = async () => {
      const q = (document.getElementById("lp-search-input")?.value || "").trim();
      const resEl = document.getElementById("lp-results");
      if (!q || !resEl) return;
      resEl.hidden = false;
      resEl.innerHTML = `<div class="ic-muted ic-lp-status">Searching locations…</div>`;
      try {
        const data = await ctx.api(`pickers/location/search?q=${encodeURIComponent(q)}&limit=6`);
        if (!data.available) {
          setFallback(true, data.reason || "");
          resEl.hidden = true;
          const txtEl = document.getElementById("lp-manual-text");
          if (txtEl && !txtEl.value.trim()) txtEl.value = q;
          renderPreview();
          return;
        }
        setFallback(false);
        const list = data.results || [];
        if (!list.length) {
          resEl.innerHTML = `<div class="ic-muted ic-lp-status">No matching places found — try broader terms or type manually below.</div>`;
          return;
        }
        resEl.innerHTML = list.map((item, idx) =>
          `<button type="button" class="ic-lp-res-item" data-lp-res="${idx}">` +
          `<strong>${esc(item.title)}</strong>` +
          `<span class="ic-muted">${esc(item.address || item.display_name)} (${esc(item.coordinates_text)})</span>` +
          `</button>`
        ).join("");
        resEl._items = list;
      } catch {
        setFallback(true, "Search unavailable — enter location text or pin coordinates manually.");
        resEl.hidden = true;
      }
    };

    if (!dlg.open) dlg.showModal();
    dlg.oncancel = () => cleanup();

    // Load provider config + mount Leaflet cleanly inside shown modal
    void (async () => {
      let cfg = {
        attribution: "© OpenStreetMap contributors",
        proxy_tile_url: "/api/pickers/location/tile/{z}/{x}/{y}.png",
        tiles_enabled: true,
        geocoding_enabled: true,
        max_zoom: 19,
        default_center: [52.0907, 5.1214],
        default_zoom: 5,
      };
      try {
        cfg = await ctx.api("pickers/location/config");
      } catch { /* fallback to safe defaults */ }
      st.cfg = cfg;
      const attrEl = document.getElementById("lp-attrib");
      if (attrEl) {
        attrEl.textContent = cfg.attribution || "© OpenStreetMap contributors";
        attrEl.title = cfg.policy_notice || "";
      }
      if (!cfg.geocoding_enabled) {
        setFallback(true, "Offline map mode active — drop a pin or type a location/address manually.");
      }

      await ensureLeaflet();
      const mapContainer = document.getElementById("lp-map");
      if (mapContainer && window.L) {
        const cLat = hasInitialPin ? initLat : (cfg.default_center?.[0] ?? 52.0907);
        const cLon = hasInitialPin ? initLon : (cfg.default_center?.[1] ?? 5.1214);
        const cZoom = hasInitialPin ? initZoom : (cfg.default_zoom ?? 5);
        map = window.L.map(mapContainer, { attributionControl: false, zoomControl: true }).setView([cLat, cLon], cZoom);
        const grid = makeOfflineGridLayer();
        gridLayer = grid;
        if (grid) grid.addTo(map);
        if (cfg.tiles_enabled && cfg.proxy_tile_url) {
          const tiles = window.L.tileLayer(cfg.proxy_tile_url, {
            maxZoom: cfg.max_zoom || 19,
            crossOrigin: false,
          });
          tiles.addTo(map);
        }
        map.on("click", (ev) => {
          void onPinMoved(ev.latlng.lat, ev.latlng.lng);
        });
        if (hasInitialPin) {
          placePin(initLat, initLon, true);
        }
        setTimeout(() => map && map.invalidateSize(), 40);
      } else {
        setFallback(true, "Interactive tile renderer unavailable — manual entry and coordinate inputs remain active.");
      }
      renderPreview();
    })();

    // Event bindings inside picker dialog
    document.getElementById("lp-search-btn")?.addEventListener("click", () => void runSearch());
    document.getElementById("lp-search-input")?.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        void runSearch();
      }
    });
    document.getElementById("lp-results")?.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-lp-res]");
      const resEl = document.getElementById("lp-results");
      if (!btn || !resEl?._items) return;
      const pick = resEl._items[Number(btn.dataset.lpRes)];
      if (!pick) return;
      st.title = pick.title || "";
      st.address = pick.address || pick.display_name || "";
      st.display_name = pick.display_name || "";
      const txtEl = document.getElementById("lp-manual-text");
      if (txtEl && !isCoordMode) {
        txtEl.value = isAddressMode ? (st.address || st.display_name || st.title) : (st.title || st.address);
      }
      resEl.hidden = true;
      placePin(pick.lat, pick.lon, true);
    });
    document.getElementById("lp-manual-text")?.addEventListener("input", renderPreview);
    document.getElementById("lp-format-select")?.addEventListener("change", (e) => {
      st.format = e.target.value;
      renderPreview();
    });
    const jumpCoords = () => {
      const la = Number(document.getElementById("lp-lat")?.value);
      const lo = Number(document.getElementById("lp-lon")?.value);
      if (!Number.isFinite(la) || !Number.isFinite(lo) || la < -90 || la > 90 || lo < -180 || lo > 180) {
        showErr("Enter valid latitude (-90 to 90) and longitude (-180 to 180).");
        return;
      }
      placePin(la, lo, true);
    };
    document.getElementById("lp-coord-pin-btn")?.addEventListener("click", jumpCoords);
    document.getElementById("lp-lat")?.addEventListener("change", jumpCoords);
    document.getElementById("lp-lon")?.addEventListener("change", jumpCoords);

    document.getElementById("lp-cancel-btn")?.addEventListener("click", () => {
      cleanup();
      dlg.close();
    });
    document.getElementById("picker-dialog-close")?.addEventListener("click", () => {
      cleanup();
      dlg.close();
    }, { once: true });
    document.getElementById("lp-confirm-btn")?.addEventListener("click", () => {
      const sel = computeSelection();
      if (!sel.valid) {
        showErr(sel.error);
        return;
      }
      const meta = {
        title: sel.title || sel.value,
        address: st.address || sel.value,
        display_name: st.display_name || sel.value,
        lat: st.hasPin ? st.lat : null,
        lon: st.hasPin ? st.lon : null,
        format: st.format,
      };
      cleanup();
      dlg.close();
      ctx.onConfirm({ value: sel.value, fields: sel.fields, meta });
    });
  }

  REGISTRY.set("location", openLocationPicker);

  window.PumaPickers = {
    register(type, handler) {
      if (type && typeof handler === "function") REGISTRY.set(type, handler);
    },
    has(type) {
      return REGISTRY.has(type);
    },
    open(pickerSpec, context) {
      const handler = pickerSpec && REGISTRY.get(pickerSpec.type);
      if (!handler) return false;
      handler(pickerSpec, context || {});
      return true;
    },
  };
})();
