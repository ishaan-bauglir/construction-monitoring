/**
 * Geological, Topographical, Vegetation & Logistics Survey Engine (UI Controller).
 * Fully standalone and isolated from the core AI detection pipeline.
 */

(function () {
  "use strict";

  // State
  let activeGeoTab = "strata"; // "strata" | "contour" | "vegetation"
  let currentLat = 12.90134;
  let currentLon = 80.22873;
  let activeCaptureStem = "";
  let currentElevation = 7.23;
  let sitePinMarker = null;
  let contourLayerGroup = null;
  let warehouseLayerGroup = null;
  let cachedSoilData = null;
  let cachedContourData = null;
  let cachedVegData = null;
  let contourMapActive = false;
  let activeContourInterval = 2.0;
  let contourBaseMode = "sheet"; // "sheet" | "opentopo" | "esritopo" | "satellite"
  let activeContourTileLayer = null;

  // Global Geo Sync Hook: called whenever user selects a capture in timeline or map
  window.onActiveCaptureGeoChanged = function (lat, lon, cap) {
    if (typeof lat !== "number" || typeof lon !== "number" || isNaN(lat) || isNaN(lon)) return;

    const latDiff = Math.abs(currentLat - lat);
    const lonDiff = Math.abs(currentLon - lon);
    const isDifferent = latDiff > 0.00001 || lonDiff > 0.00001;

    currentLat = lat;
    currentLon = lon;
    if (cap) {
      activeCaptureStem = cap.label || cap.stem || "";
    }

    if (isDifferent) {
      cachedSoilData = null;
      cachedContourData = null;
      cachedVegData = null;
    }

    const isGeoActive = document.body.classList.contains("geo-survey-active") || !$("geoDataPanel")?.classList.contains("hidden");
    if (isGeoActive) {
      syncMapToCurrentCoords();
      loadActiveTabData(true);
    }
  };

  // DOM Helper
  const $ = (id) => document.getElementById(id);

  window.addEventListener("DOMContentLoaded", () => {
    initGeoSurvey();
  });

  function initGeoSurvey() {
    console.log("[GeoSurvey] Initializing standalone survey controller...");

    // Bind Land Surveying button on landing page
    const landSurveyBtn = $("homeLandSurveyBtn");
    if (landSurveyBtn) {
      landSurveyBtn.addEventListener("click", openLandSurveyView);
    }

    // Bind Back to Sites from Land Surveying
    const backToSitesBtn = $("btnBackToSites");
    if (backToSitesBtn) {
      backToSitesBtn.addEventListener("click", closeLandSurveyView);
    }

    // Bind New Land Survey Form
    const newSurveyBtn = $("btnOpenNewSurveyModal");
    const newSurveyModal = $("modalNewSurvey");
    const closeSurveyModal = $("btnCloseSurveyModal");
    const formNewSurvey = $("formNewSurvey");

    if (newSurveyBtn && newSurveyModal) {
      newSurveyBtn.addEventListener("click", () => newSurveyModal.classList.remove("hidden"));
    }
    if (closeSurveyModal && newSurveyModal) {
      closeSurveyModal.addEventListener("click", () => newSurveyModal.classList.add("hidden"));
    }
    if (formNewSurvey) {
      formNewSurvey.addEventListener("submit", handleCreateNewSurvey);
    }

    // Bind Toggle Geo-Survey button in Inspector header
    const toggleGeoBtn = $("btnToggleGeoSurvey");
    if (toggleGeoBtn) {
      toggleGeoBtn.addEventListener("click", toggleGeoSurveyMode);
    }

    // Bind Restore Site View on the top-left mini thumbnail overlay
    const restoreBtn = $("btnRestoreSiteView");
    const restoreOverlay = $("geoMiniRestoreOverlay");
    if (restoreBtn) {
      restoreBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        disableGeoSurveyMode();
      });
    }
    if (restoreOverlay) {
      restoreOverlay.addEventListener("click", (e) => {
        e.stopPropagation();
        disableGeoSurveyMode();
      });
    }

    // Clicking anywhere on the mini viewer also restores normal view
    const viewer = $("viewer");
    if (viewer) {
      viewer.addEventListener("click", () => {
        if (document.body.classList.contains("geo-survey-active")) {
          disableGeoSurveyMode();
        }
      });
    }

    // Bind Feature Selector Tabs (Bottom of Geo Panel)
    const tabBtns = document.querySelectorAll(".geo-tab-btn");
    tabBtns.forEach((btn) => {
      btn.addEventListener("click", (e) => {
        const tab = btn.getAttribute("data-tab");
        switchGeoTab(tab);
      });
    });

    // Bind Warehouse Search Button & Input Enter
    // Bind Quick Contours Toggle Button on Map Bar
    const toggleContoursBtn = $("btnToggleContoursQuick");
    if (toggleContoursBtn) {
      toggleContoursBtn.addEventListener("click", () => {
        setContourMapLayerActive(!contourMapActive);
      });
    }

    const findWhBtn = $("btnFindWarehouses");
    const whInput = $("warehouseMaterialInput");
    if (findWhBtn) {
      findWhBtn.addEventListener("click", handleWarehouseSearch);
    }
    if (whInput) {
      whInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          handleWarehouseSearch();
        }
      });
    }

    // Hook into photo timeline selection to update coordinates
    hookPhotoTimelineCoords();
  }

  // =========================================================================
  // 1. LEAFLET MAP INITIALIZATION & SYNC
  // =========================================================================

  function getOrInitLeafletMap() {
    // 1. Check if window.GEO_MAP is already initialized
    if (window.GEO_MAP && typeof window.GEO_MAP.setView === "function") {
      return window.GEO_MAP;
    }

    const container = $("geoMapContainer");
    if (!container || typeof L === "undefined") return null;

    // 2. Check if container already has a Leaflet ID
    if (container._leaflet_id && window.GEO_MAP) {
      return window.GEO_MAP;
    }

    // 3. Fallback: Initialize directly
    try {
      console.log("[GeoSurvey] Initializing Leaflet map instance on #geoMapContainer...");
      
      const BLANK_TILE = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";
      const sheetCanvas = L.tileLayer(BLANK_TILE, {
        maxZoom: 20,
        attribution: "Topographic Survey Sheet &mdash; Pure Elevation Contours"
      });

      const openTopoMap = L.tileLayer("https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png", {
        maxZoom: 17,
        subdomains: ["a", "b", "c"],
        attribution: "Map data: &copy; OpenStreetMap contributors, SRTM | Map style: &copy; OpenTopoMap (CC-BY-SA)"
      });

      const esriTopoMap = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}", {
        maxZoom: 19,
        attribution: "Tiles &copy; Esri &mdash; Topographic"
      });

      const esriSatellite = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", {
        maxZoom: 19,
        attribution: "Tiles &copy; Esri &mdash; Maxar, Earthstar Geographics"
      });

      const osmMap = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: "&copy; OpenStreetMap contributors"
      });

      window.GEO_MAP_BASE_LAYERS = window.GEO_MAP_BASE_LAYERS || {};
      window.GEO_MAP_BASE_LAYERS.esri = esriSatellite;
      window.GEO_MAP_BASE_LAYERS.sheet = sheetCanvas;
      window.GEO_MAP_BASE_LAYERS.opentopo = openTopoMap;
      window.GEO_MAP_BASE_LAYERS.esritopo = esriTopoMap;
      window.GEO_MAP_BASE_LAYERS.osm = osmMap;

      const map = L.map("geoMapContainer", {
        zoomControl: true,
        attributionControl: false,
        layers: [esriSatellite]
      }).setView([currentLat, currentLon], 16);

      const mc = $("geoMapContainer");
      if (mc) {
        mc.style.backgroundColor = "#ffffff";
        mc.style.backgroundImage = "radial-gradient(#e2e8f0 1.2px, transparent 1.2px)";
        mc.style.backgroundSize = "24px 24px";
      }

      L.control.layers({
        "Topographic Survey Sheet": sheetCanvas,
        "Verified Topo (OpenTopoMap)": openTopoMap,
        "Verified Topo (Esri Topo)": esriTopoMap,
        "Satellite (Esri)": esriSatellite,
        "Street Map": osmMap
      }, null, { position: "topright" }).addTo(map);

      window.GEO_MAP = map;
      return map;
    } catch (e) {
      console.error("[GeoSurvey] Failed to init map:", e);
      return window.GEO_MAP || null;
    }
  }

  function hookPhotoTimelineCoords() {
    document.addEventListener("click", (e) => {
      const card = e.target.closest(".timeline-card, .picture-card, .capture-thumb, .tdot");
      if (card) {
        const lat = parseFloat(card.getAttribute("data-lat"));
        const lon = parseFloat(card.getAttribute("data-lon"));
        if (!isNaN(lat) && !isNaN(lon)) {
          window.onActiveCaptureGeoChanged(lat, lon, { stem: card.getAttribute("data-stem") || "" });
        }
      }
    });
  }

  function syncMapToCurrentCoords() {
    const map = getOrInitLeafletMap();
    if (!map) return;

    map.invalidateSize(true);
    map.setView([currentLat, currentLon], 16, { animate: true });

    // Place or update site pin marker
    if (sitePinMarker) {
      sitePinMarker.setLatLng([currentLat, currentLon]);
    } else {
      sitePinMarker = L.marker([currentLat, currentLon], {
        title: "Active Construction Photo Location"
      }).addTo(map);
      sitePinMarker.bindPopup(`
        <div style="font-size:11.5px;font-weight:700;color:#0f172a;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
          Active Survey Coordinate<br>
          <span style="font-size:10.5px;color:#475569;font-family:ui-monospace,SFMono-Regular,monospace;">${currentLat.toFixed(5)}°N, ${currentLon.toFixed(5)}°E</span>
        </div>
      `);
    }
  }

  // =========================================================================
  // 2. 3-PANEL MODE SWITCHING
  // =========================================================================

  function toggleGeoSurveyMode() {
    if (document.body.classList.contains("geo-survey-active")) {
      disableGeoSurveyMode();
    } else {
      enableGeoSurveyMode();
    }
  }

  function enableGeoSurveyMode() {
    document.body.classList.add("geo-survey-active");

    // Sync from active capture if present
    try {
      if (typeof window.DATA !== "undefined" && window.DATA?.captures?.length) {
        const selIdx = typeof window.sel === "number" ? window.sel : 0;
        const curCap = window.DATA.captures[selIdx];
        if (curCap) {
          activeCaptureStem = curCap.label || curCap.stem || "";
          let coords = null;
          if (typeof window.extractGpsCoords === "function") {
            coords = window.extractGpsCoords(curCap);
          } else if (curCap.gps && Array.isArray(curCap.gps)) {
            coords = curCap.gps;
          }
          if (coords && coords.length >= 2 && !isNaN(coords[0]) && !isNaN(coords[1])) {
            currentLat = coords[0];
            currentLon = coords[1];
            cachedSoilData = null; // force fresh survey fetch for active capture
          }
        }
      }
    } catch (e) {
      console.warn("[GeoSurvey] Sync on enable:", e);
    }

    // 1. Explicitly hide left rail
    const rails = document.querySelectorAll(".rail, aside.rail");
    rails.forEach(r => r.style.setProperty("display", "none", "important"));

    // 2. Shrink site image into top-left thumbnail
    const viewer = $("viewer");
    if (viewer) viewer.classList.add("geo-mode-mini");

    const overlay = $("geoMiniRestoreOverlay");
    if (overlay) overlay.classList.remove("hidden");

    // 3. Make Map and Geo panels visible
    const geoMapPanel = $("geoMapPanel");
    const geoDataPanel = $("geoDataPanel");
    const sidebar = $("inspectorSidebar");

    if (sidebar) sidebar.classList.add("geo-mode-sidebar");
    if (geoMapPanel) {
      geoMapPanel.classList.remove("hidden");
      geoMapPanel.removeAttribute("hidden");
      geoMapPanel.classList.add("geo-mode-map");
    }
    if (geoDataPanel) {
      geoDataPanel.classList.remove("hidden");
      geoDataPanel.removeAttribute("hidden");
    }

    // Hide elemPanel if open
    const elemPanel = $("elemPanel");
    if (elemPanel) elemPanel.classList.add("hidden");

    // Update toggle button text
    const toggleText = $("geoSurveyToggleText");
    if (toggleText) toggleText.textContent = "Exit Geo-View";

    // 4. Initialize and render map after layout transition
    setTimeout(() => {
      const map = getOrInitLeafletMap();
      if (map) {
        map.invalidateSize(true);
        syncMapToCurrentCoords();
      }
      loadActiveTabData(false);
    }, 120);

    setTimeout(() => {
      const map = getOrInitLeafletMap();
      if (map) map.invalidateSize(true);
    }, 350);
  }

  function disableGeoSurveyMode() {
    document.body.classList.remove("geo-survey-active");

    // 1. Restore left rail
    const rails = document.querySelectorAll(".rail, aside.rail");
    rails.forEach(r => r.style.removeProperty("display"));

    // 2. Restore site image to full size
    const viewer = $("viewer");
    if (viewer) viewer.classList.remove("geo-mode-mini");

    const overlay = $("geoMiniRestoreOverlay");
    if (overlay) overlay.classList.add("hidden");

    // 3. Restore sidebar
    const sidebar = $("inspectorSidebar");
    const geoMapPanel = $("geoMapPanel");
    const geoDataPanel = $("geoDataPanel");

    if (sidebar) sidebar.classList.remove("geo-mode-sidebar");
    if (geoMapPanel) geoMapPanel.classList.remove("geo-mode-map");
    if (geoDataPanel) geoDataPanel.classList.add("hidden");

    // 4. Clean up contour and warehouse layers
    clearContourLayers();
    clearWarehouseLayers();

    const toggleText = $("geoSurveyToggleText");
    if (toggleText) toggleText.textContent = "Geological Survey";

    // Invalidate map size for normal layout
    setTimeout(() => {
      const map = getOrInitLeafletMap();
      if (map) map.invalidateSize(true);
    }, 150);
  }

  // =========================================================================
  // 3. TAB SWITCHING & MASTER PANEL RENDERING
  // =========================================================================

  function switchGeoTab(tab) {
    activeGeoTab = tab;

    document.querySelectorAll(".geo-tab-btn").forEach((btn) => {
      if (btn.getAttribute("data-tab") === tab) {
        btn.classList.add("active");
      } else {
        btn.classList.remove("active");
      }
    });

    if (tab === "contour") {
      setContourMapLayerActive(true);
    } else {
      setContourMapLayerActive(false);
    }

    loadActiveTabData(false);
  }

  function loadActiveTabData(forceRefresh) {
    const master = $("geoMasterDisplay");
    if (!master) return;

    if (activeGeoTab === "strata") {
      renderSoilStrataTab(master, forceRefresh);
    } else if (activeGeoTab === "contour") {
      renderContourTab(master, forceRefresh);
    } else if (activeGeoTab === "vegetation") {
      renderVegetationTab(master, forceRefresh);
    }
  }

  // --- TAB 1: SOIL STRATIGRAPHY & 10 GEOTECHNICAL PARAMETERS ---
  function buildGeologicalDiagramSVG(data) {
    const layers = (data && data.layers) || [];
    if (!layers.length) {
      return '<div style="padding:16px;color:#64748b;font-size:11px;">No geological strata observed for these coordinates.</div>';
    }

    const refusalM = data.bedrock_refusal_depth_m || 2.4;
    const p = data.parameters || {};
    const waterTableM = data.water_table_m || (p["6_moisture_groundwater"] && p["6_moisture_groundwater"].groundwater_table_depth_m) || 2.1;

    // Separate soil horizons from solid bedrock block
    const soilLayers = layers.filter(l => l.code !== 'R');
    const bedrockLayer = layers.find(l => l.code === 'R') || {
      code: 'R',
      name: 'SOLID BEDROCK (Crystalline Charnockite Basement)',
      thickness_m: 1.5,
      color: '#1e293b'
    };

    const totalSoilThickness = soilLayers.reduce((sum, l) => sum + (parseFloat(l.thickness_m) || 0.4), 0);
    const totalSoilH = 250; // Available pixel height for soil horizons
    const bedrockH = 65;    // Solid bedrock block height
    const minH = 28;

    const leftX = 140;
    const blockW = 175;
    const rightX = leftX + blockW; // 315
    let currY = 22;

    const svgDefs = `
      <defs>
        <!-- Sand Pattern (Fine golden stippling) -->
        <pattern id="pat_sand" width="16" height="16" patternUnits="userSpaceOnUse">
          <rect width="16" height="16" fill="#d97706"/>
          <circle cx="3" cy="3" r="0.9" fill="#92400e"/>
          <circle cx="11" cy="4" r="0.8" fill="#fde68a"/>
          <circle cx="6" cy="11" r="0.9" fill="#92400e"/>
          <circle cx="14" cy="12" r="0.8" fill="#fde68a"/>
        </pattern>
        <!-- Loam Pattern (Fine earthy grain) -->
        <pattern id="pat_loam" width="16" height="16" patternUnits="userSpaceOnUse">
          <rect width="16" height="16" fill="#854d0e"/>
          <circle cx="4" cy="4" r="0.9" fill="#a16207"/>
          <circle cx="12" cy="6" r="0.8" fill="#fef08a"/>
          <circle cx="6" cy="13" r="0.9" fill="#451a03"/>
          <circle cx="14" cy="14" r="0.8" fill="#a16207"/>
        </pattern>
        <!-- Silt Pattern (Smooth leached grain) -->
        <pattern id="pat_silt" width="20" height="20" patternUnits="userSpaceOnUse">
          <rect width="20" height="20" fill="#ca8a04"/>
          <circle cx="3" cy="4" r="0.8" fill="#78350f"/>
          <circle cx="13" cy="7" r="0.8" fill="#fef08a"/>
          <circle cx="7" cy="15" r="0.8" fill="#78350f"/>
          <circle cx="17" cy="16" r="0.8" fill="#fef08a"/>
        </pattern>
        <!-- Clay Pattern (Horizontal laminar bedding lines) -->
        <pattern id="pat_clay" width="24" height="12" patternUnits="userSpaceOnUse">
          <rect width="24" height="12" fill="#991b1b"/>
          <line x1="0" y1="3" x2="14" y2="3" stroke="#7f1d1d" stroke-width="0.9"/>
          <line x1="16" y1="3" x2="24" y2="3" stroke="#7f1d1d" stroke-width="0.9"/>
          <line x1="6" y1="9" x2="20" y2="9" stroke="#7f1d1d" stroke-width="0.9"/>
        </pattern>
        <!-- Saprolite / Weathered Rock (Pebble and stone fragment outlines) -->
        <pattern id="pat_rock" width="28" height="20" patternUnits="userSpaceOnUse">
          <rect width="28" height="20" fill="#57534e"/>
          <path d="M 3 5 C 3 2, 10 2, 10 5 C 10 8, 3 8, 3 5 Z" fill="#44403c" stroke="#292524" stroke-width="0.7"/>
          <path d="M 15 7 C 15 4, 25 4, 25 7 C 25 10, 15 10, 15 7 Z" fill="#44403c" stroke="#292524" stroke-width="0.7"/>
          <circle cx="8" cy="15" r="2.2" fill="#44403c" stroke="#292524" stroke-width="0.7"/>
        </pattern>
        <!-- Solid Bedrock Refusal (Dense crystalline cross-hatch) -->
        <pattern id="pat_bedrock" width="24" height="20" patternUnits="userSpaceOnUse">
          <rect width="24" height="20" fill="#1e293b"/>
          <line x1="0" y1="6" x2="24" y2="6" stroke="#0f172a" stroke-width="1.2"/>
          <line x1="8" y1="6" x2="8" y2="20" stroke="#0f172a" stroke-width="1.2"/>
          <line x1="18" y1="0" x2="18" y2="6" stroke="#0f172a" stroke-width="1.2"/>
          <line x1="0" y1="16" x2="24" y2="16" stroke="#0f172a" stroke-width="1.2"/>
        </pattern>
        <!-- Organic Duff -->
        <pattern id="pat_organic" width="32" height="8" patternUnits="userSpaceOnUse">
          <rect width="32" height="8" fill="#365314"/>
          <line x1="2" y1="2" x2="16" y2="2" stroke="#1a2e05" stroke-width="1.2" stroke-linecap="round"/>
          <line x1="20" y1="3" x2="30" y2="3" stroke="#1a2e05" stroke-width="1.2" stroke-linecap="round"/>
          <line x1="6" y1="6" x2="22" y2="6" stroke="#1a2e05" stroke-width="1.2" stroke-linecap="round"/>
        </pattern>
      </defs>
    `;

    let strataSvg = '';
    let bracketsSvg = '';
    let datumsSvg = '';

    // Ground datum top mark
    datumsSvg += `
      <line x1="${rightX}" y1="${currY}" x2="${rightX + 8}" y2="${currY}" stroke="#16a34a" stroke-width="1.5"/>
      <text x="${rightX + 12}" y="${currY + 4}" font-size="9.5" font-weight="700" fill="#16a34a">0.00 m (Ground Datum)</text>
    `;

    let cumDepth = 0.0;
    const allLayers = [...soilLayers, bedrockLayer];

    allLayers.forEach((l) => {
      const isBedrock = (l.code === 'R');
      const th = parseFloat(l.thickness_m) || 0.4;
      const h = isBedrock ? bedrockH : Math.max(minH, Math.round((th / totalSoilThickness) * totalSoilH));
      const y = currY;
      const midY = y + Math.round(h / 2);
      currY += h;
      cumDepth = isBedrock ? refusalM : Math.min(refusalM, cumDepth + th);

      // Determine SVG pattern fill
      let patUrl = l.color || '#475569';
      if (l.soil_texture_category === 'sand') patUrl = 'url(#pat_sand)';
      else if (l.soil_texture_category === 'loam') patUrl = 'url(#pat_loam)';
      else if (l.soil_texture_category === 'silt') patUrl = 'url(#pat_silt)';
      else if (l.soil_texture_category === 'clay') patUrl = 'url(#pat_clay)';
      else if (l.soil_texture_category === 'rock') patUrl = 'url(#pat_rock)';
      else if (l.soil_texture_category === 'bedrock') patUrl = 'url(#pat_bedrock)';
      else if (l.soil_texture_category === 'organic') patUrl = 'url(#pat_organic)';
      else if (l.code === 'O') patUrl = 'url(#pat_organic)';
      else if (l.code === 'A') patUrl = (l.sand_pct > 60) ? 'url(#pat_sand)' : 'url(#pat_loam)';
      else if (l.code === 'E') patUrl = 'url(#pat_silt)';
      else if (l.code === 'B') patUrl = 'url(#pat_clay)';
      else if (l.code === 'C') patUrl = 'url(#pat_rock)';
      else if (l.code === 'R') patUrl = 'url(#pat_bedrock)';

      // 1. Left Dimensional Bracket (Labels ONLY on the left)
      let shortName = "Layer";
      if (l.code === "O") shortName = "Organic Layer";
      else if (l.code === "A") shortName = l.name.includes("Dune Sand") ? "Topsoil (Sand)" : (l.name.includes("Clay") ? "Topsoil (Clay)" : "Topsoil");
      else if (l.code === "E") shortName = "Leached Layer";
      else if (l.code === "B") shortName = l.name.includes("Marine") ? "Subsoil (Marine Clay)" : "Subsoil (Clay Loam)";
      else if (l.code === "C") shortName = "Weathered Rock";
      else if (l.code === "R") shortName = "Solid Bedrock";
      else shortName = l.name;

      const bracketD = `M ${leftX - 4} ${y} L ${leftX - 14} ${y} L ${leftX - 14} ${y + h} L ${leftX - 4} ${y + h}`;

      bracketsSvg += `
        <path d="${bracketD}" fill="none" stroke="#475569" stroke-width="1.3"/>
        <line x1="${leftX - 18}" y1="${midY}" x2="${leftX - 14}" y2="${midY}" stroke="#475569" stroke-width="1.3"/>
        <text x="${leftX - 22}" y="${midY + 4}" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif" font-size="10" font-weight="700" fill="#1e293b" text-anchor="end">${shortName}</text>
      `;

      // 2. Strata Block Rectangle (Zero gap, sharp corners rx=0 ry=0, NO text/labels inside)
      strataSvg += `
        <rect x="${leftX}" y="${y}" width="${blockW}" height="${h}" fill="${patUrl}" stroke="#0f172a" stroke-width="1.3"/>
      `;

      // 3. Right Depth Datum Tick (measures down to bedrock refusal)
      const isRefusalLine = isBedrock || (Math.abs(cumDepth - refusalM) < 0.05);
      const datumCol = isRefusalLine ? '#dc2626' : '#475569';
      const datumTag = isRefusalLine ? ' (Refusal Datum)' : '';
      datumsSvg += `
        <line x1="${rightX}" y1="${y + h}" x2="${rightX + 8}" y2="${y + h}" stroke="${isRefusalLine ? '#dc2626' : '#475569'}" stroke-width="${isRefusalLine ? 2 : 1.2}"/>
        <text x="${rightX + 12}" y="${y + h + 4}" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="9" font-weight="${isRefusalLine ? '800' : '600'}" fill="${datumCol}">${cumDepth.toFixed(2)} m${datumTag}</text>
      `;
    });

    // 4. Geotechnical Groundwater Table (GWT) Marker
    let gwtSvg = '';
    if (waterTableM > 0.05 && waterTableM < refusalM) {
      const gwtRatio = Math.max(0.05, Math.min(0.95, waterTableM / totalSoilThickness));
      const gwtY = 22 + Math.round(gwtRatio * totalSoilH);
      gwtSvg = `
        <g>
          <line x1="${leftX}" y1="${gwtY}" x2="${rightX}" y2="${gwtY}" stroke="#0284c7" stroke-width="1.8" stroke-dasharray="4, 3"/>
          <polygon points="${leftX - 8},${gwtY - 5} ${leftX - 1},${gwtY} ${leftX - 8},${gwtY + 5}" fill="#0284c7"/>
          <text x="${rightX + 12}" y="${gwtY + 4}" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="9" font-weight="800" fill="#0284c7">▼ GWT ${waterTableM.toFixed(2)} m</text>
        </g>
      `;
    }

    const totalSvgH = currY + 16;

    return `
      <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 435 ${totalSvgH}" width="100%" style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; display: block; margin: 0 auto; max-width: 440px; background: #fdfbf7;">
        ${svgDefs}
        <!-- Left Brackets -->
        <g>${bracketsSvg}</g>
        <!-- Dynamic Touching Strata Blocks -->
        <g>${strataSvg}</g>
        <!-- Groundwater Table -->
        ${gwtSvg}
        <!-- Right Depth Datums -->
        <g font-family="monospace">${datumsSvg}</g>
      </svg>
    `;
  }

  async function renderSoilStrataTab(container, forceRefresh) {

    if (!cachedSoilData || forceRefresh) {
      container.innerHTML = `<div style="text-align:center;padding:24px;color:#cbd59e;font-size:12px;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;">
        <div style="font-weight:700;margin-bottom:4px;color:#f4f7ea;">FETCHING SUB-SOIL HORIZONS...</div>
        <div style="font-size:11px;">Querying ISRIC SoilGrids & Lithology for (${currentLat.toFixed(4)}, ${currentLon.toFixed(4)})</div>
      </div>`;

      try {
        const resp = await fetch(`/api/geo/soil?lat=${currentLat}&lon=${currentLon}`);
        cachedSoilData = await resp.json();
      } catch (err) {
        console.error("Soil query failed:", err);
        container.innerHTML = `<div style="color:#fca5a5;padding:12px;font-size:12px;font-family:monospace;">Failed to load geological strata.</div>`;
        return;
      }
    }

    const data = cachedSoilData;
    const p = data.parameters || {};
    const p1 = p["1_soil_profile"] || {};
    const p2 = p["2_bearing_capacity"] || {};
    const p3 = p["3_shear_strength"] || {};
    const p4 = p["4_settlement_compressibility"] || {};
    const p5 = p["5_compaction"] || {};
    const p6 = p["6_moisture_groundwater"] || {};
    const p9 = p["9_chemical_composition"] || {};

    const topsoilLayer = (data.layers || []).find(l => l.code === "A");
    let soilTypeClean = topsoilLayer
      ? topsoilLayer.name.replace("Topsoil (", "").replace(")", "").trim()
      : (p1.uscs_classification || "Sandy Clay Loam");
    if (soilTypeClean.includes("&")) {
      soilTypeClean = soilTypeClean.split("&")[0].trim();
    }

    const sbcKpa = data.safe_bearing_capacity_kpa || p2.safe_bearing_capacity_sbc_kpa || 190;
    const refusalM = (data.bedrock_refusal_depth_m || p1.bedrock_refusal_depth_m || 2.4).toFixed(2);
    const gwtM = (data.water_table_m || p6.groundwater_table_depth_m || 2.1).toFixed(2);
    const moistPct = (p6.natural_moisture_content_pct || 11.2).toFixed(1);
    const frictionDeg = (p3.internal_friction_angle_deg || 24).toFixed(1);
    const cohesionKpa = (p3.cohesion_c_kpa || 18).toFixed(1);
    const settleMm = (p4.total_estimated_settlement_mm || 20).toFixed(1);
    const densityVal = (p5.standard_proctor_mdd_g_cm3 || 1.78).toFixed(2);
    const phVal = (p9.soil_ph || 7.2).toFixed(1);

    const blocksHtml = buildGeologicalDiagramSVG(data);

    const paramsHtml = `
      <div class="geo-param-ledger">
        <div class="geo-ledger-head">
          <span>GEOTECHNICAL PARAMETER</span>
          <span>IN-SITU SPECIFICATION</span>
        </div>
        <div class="geo-ledger-row">
          <span class="geo-param-label">Load-Bearing Capacity</span>
          <span class="geo-param-val val-blue">${sbcKpa} <span class="geo-unit">kPa</span></span>
        </div>
        <div class="geo-ledger-row">
          <span class="geo-param-label">Bedrock Refusal Depth</span>
          <span class="geo-param-val val-red">${refusalM} <span class="geo-unit">m</span></span>
        </div>
        <div class="geo-ledger-row">
          <span class="geo-param-label">Water Table Depth</span>
          <span class="geo-param-val val-blue">${gwtM} <span class="geo-unit">m</span></span>
        </div>
        <div class="geo-ledger-row">
          <span class="geo-param-label">Observed Soil Type</span>
          <span class="geo-param-val">${soilTypeClean}</span>
        </div>
        <div class="geo-ledger-row">
          <span class="geo-param-label">Soil Moisture</span>
          <span class="geo-param-val">${moistPct} <span class="geo-unit">%</span></span>
        </div>
        <div class="geo-ledger-row">
          <span class="geo-param-label">Internal Friction Angle</span>
          <span class="geo-param-val">${frictionDeg} <span class="geo-unit">°</span></span>
        </div>
        <div class="geo-ledger-row">
          <span class="geo-param-label">Soil Cohesion</span>
          <span class="geo-param-val">${cohesionKpa} <span class="geo-unit">kPa</span></span>
        </div>
        <div class="geo-ledger-row">
          <span class="geo-param-label">Estimated Settlement</span>
          <span class="geo-param-val">${settleMm} <span class="geo-unit">mm</span></span>
        </div>
        <div class="geo-ledger-row">
          <span class="geo-param-label">Max Soil Density</span>
          <span class="geo-param-val">${densityVal} <span class="geo-unit">g/cm³</span></span>
        </div>
        <div class="geo-ledger-row">
          <span class="geo-param-label">Soil pH Level</span>
          <span class="geo-param-val">${phVal} <span class="geo-unit">pH</span></span>
        </div>
      </div>
    `;

    container.innerHTML = `
      <div class="soil-stratigraphy-card">
        <div style="display:flex;align-items:center;justify-content:space-between;border-bottom:1.5px solid #d8d4c9;padding-bottom:10px;">
          <div>
            <div style="font-size:11.5px;font-weight:800;color:#0f172a;letter-spacing:0.04em;text-transform:uppercase;">STRATIGRAPHIC PROFILE &amp; HORIZONS</div>
            <div style="font-size:11px;color:#57534e;font-weight:700;margin-top:2px;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;">
              LOC: ${data.sector_name || "OMR Corridor Sector"} ${activeCaptureStem ? `· REF: ${activeCaptureStem}` : ''}
            </div>
          </div>
          <div style="text-align:right;">
            <span style="display:inline-block;background:#fee2e2;color:#991b1b;font-size:10px;font-weight:800;padding:2px 7px;border-radius:3px;border:1px solid #fca5a5;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;">
              REFUSAL: ${data.bedrock_refusal_depth_m}m
            </span>
            <div style="font-size:10.5px;color:#0369a1;margin-top:2px;font-weight:800;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;">SBC: ${data.safe_bearing_capacity_kpa} kPa</div>
          </div>
        </div>

        <div class="geological-vector-frame">
          ${blocksHtml}
        </div>

        <div style="display:flex;justify-content:space-between;font-size:10.5px;color:#334155;background:#f5f2e9;padding:7px 10px;border-radius:4px;border:1px solid #dcd7cc;margin-top:6px;font-weight:600;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;">
          <span>DATUM: <strong>0.00 m</strong></span>
          <span>GWT: <strong style="color:#0284c7;">~${(data.water_table_m || 2.1).toFixed(2)} m</strong></span>
          <span>REFUSAL: <strong style="color:#b91c1c;">${data.bedrock_refusal_depth_m} m</strong></span>
        </div>
      </div>

      <!-- Clean Non-Verbose Source Callout Before Parameters -->
      <div class="geo-source-card">
        <span class="geo-source-tag">SOURCE:</span>
        <span class="geo-source-name">ISRIC SOILGRIDS &amp; GEOLOGICAL SURVEY OF INDIA (GSI)</span>
      </div>

      <div style="margin-top:12px;">
        <div style="font-size:11.5px;font-weight:800;color:#f4f7ea;text-transform:uppercase;letter-spacing:0.07em;margin-bottom:6px;">
          Key Geotechnical Parameters
        </div>
        ${paramsHtml}
      </div>
    `;
  }

  // --- TAB 2: PURE CONTOURS & EXCAVATION COST CALCULATOR ---
  async function renderContourTab(container, forceRefresh) {
    if (!cachedContourData || forceRefresh) {
      container.innerHTML = `<div style="text-align:center;padding:24px;color:#64748b;font-size:12px;">
        <div style="font-weight:600;margin-bottom:4px;">Extracting pure elevation contours...</div>
        <div style="font-size:11px;">Querying global SRTM digital elevation grid for (${currentLat.toFixed(4)}, ${currentLon.toFixed(4)})</div>
      </div>`;

      try {
        const resp = await fetch(`/api/geo/contours?lat=${currentLat}&lon=${currentLon}&interval=${activeContourInterval}&radius=1200`);
        cachedContourData = await resp.json();
      } catch (err) {
        console.error("Contour query failed:", err);
        container.innerHTML = `<div style="color:#ef4444;padding:12px;font-size:12px;">Failed to load elevation contours.</div>`;
        return;
      }
    }

    const data = cachedContourData;
    currentElevation = data.surface_elevation_m || 7.23;

    await setContourMapLayerActive(true);

    const defaultCutDepth = 1.5;
    const defaultCost = Math.round(defaultCutDepth * 2500 * 260);

    container.innerHTML = `
      <div class="excavation-calc-card">
        <div style="display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid #e2e8f0;padding-bottom:8px;">
          <strong style="font-size:12px;color:#0f172a;">TOPOGRAPHY & EXCAVATION COST</strong>
          <span style="font-size:11px;color:#0284c7;font-weight:700;">Surface: ${currentElevation.toFixed(2)} m MSL</span>
        </div>

        <div style="font-size:11px;color:#15803d;font-weight:800;margin:8px 0 2px 0;display:flex;align-items:center;gap:6px;letter-spacing:0.04em;">
          <span>SRTM DIGITAL ELEVATION ISOLINES (VERIFIED)</span>
        </div>
        <div style="font-size:10.5px;color:#57534e;margin:0 0 10px 0;">
          Derived from global SRTM digital elevation data. High-contrast cartographic contours without street or clutter interference.
        </div>

        <!-- Backdrop Mode & Interval Controls -->
        <div style="background:#f5f2e9;border:1px solid #dcd7cc;border-radius:4px;padding:8px 10px;margin-bottom:12px;">
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;flex-wrap:wrap;gap:6px;">
            <span style="font-size:10px;font-weight:800;color:#44403c;text-transform:uppercase;letter-spacing:0.05em;">Map Backdrop:</span>
            <div style="display:inline-flex;gap:4px;flex-wrap:wrap;">
              <button type="button" class="btn-mode-sel" data-mode="sheet" style="cursor:pointer;padding:2px 8px;font-size:10px;border-radius:3px;font-weight:700;border:1px solid ${contourBaseMode==='sheet'?'#9a3412':'#cbd5e1'};background:${contourBaseMode==='sheet'?'#9a3412':'#ffffff'};color:${contourBaseMode==='sheet'?'#ffffff':'#334155'};">Survey Sheet</button>
              <button type="button" class="btn-mode-sel" data-mode="opentopo" style="cursor:pointer;padding:2px 8px;font-size:10px;border-radius:3px;font-weight:700;border:1px solid ${contourBaseMode==='opentopo'?'#0284c7':'#cbd5e1'};background:${contourBaseMode==='opentopo'?'#0284c7':'#ffffff'};color:${contourBaseMode==='opentopo'?'#ffffff':'#334155'};">OpenTopoMap</button>
              <button type="button" class="btn-mode-sel" data-mode="esritopo" style="cursor:pointer;padding:2px 8px;font-size:10px;border-radius:3px;font-weight:700;border:1px solid ${contourBaseMode==='esritopo'?'#0284c7':'#cbd5e1'};background:${contourBaseMode==='esritopo'?'#0284c7':'#ffffff'};color:${contourBaseMode==='esritopo'?'#ffffff':'#334155'};">Esri Topo</button>
              <button type="button" class="btn-mode-sel" data-mode="satellite" style="cursor:pointer;padding:2px 8px;font-size:10px;border-radius:3px;font-weight:700;border:1px solid ${contourBaseMode==='satellite'?'#0284c7':'#cbd5e1'};background:${contourBaseMode==='satellite'?'#0284c7':'#ffffff'};color:${contourBaseMode==='satellite'?'#ffffff':'#334155'};">Satellite</button>
            </div>
          </div>
          <div style="display:flex;align-items:center;justify-content:space-between;">
            <span style="font-size:10px;font-weight:800;color:#44403c;text-transform:uppercase;letter-spacing:0.05em;">Contour Step:</span>
            <div style="display:inline-flex;gap:4px;">
              <button type="button" class="btn-step-sel" data-step="1.0" style="cursor:pointer;padding:2px 8px;font-size:10px;border-radius:3px;border:1px solid #cbd5e1;background:${activeContourInterval===1.0?'#059669':'#ffffff'};color:${activeContourInterval===1.0?'#ffffff':'#334155'};font-weight:700;">1m (Fine)</button>
              <button type="button" class="btn-step-sel" data-step="2.0" style="cursor:pointer;padding:2px 8px;font-size:10px;border-radius:3px;border:1px solid #cbd5e1;background:${activeContourInterval===2.0?'#059669':'#ffffff'};color:${activeContourInterval===2.0?'#ffffff':'#334155'};font-weight:700;">2m (Standard)</button>
              <button type="button" class="btn-step-sel" data-step="5.0" style="cursor:pointer;padding:2px 8px;font-size:10px;border-radius:3px;border:1px solid #cbd5e1;background:${activeContourInterval===5.0?'#059669':'#ffffff'};color:${activeContourInterval===5.0?'#ffffff':'#334155'};font-weight:700;">5m (Macro)</button>
            </div>
          </div>
        </div>

        <div class="calc-input-group">
          <label class="calc-input-label" for="inputCutDepth">Target Cut Depth (meters):</label>
          <div class="calc-input-row">
            <input type="number" id="inputCutDepth" class="calc-number-input" value="${defaultCutDepth}" step="0.25" min="0" max="25">
            <span style="font-size:11.5px;color:#475569;">m below ground level</span>
          </div>
        </div>

        <div class="calc-input-group">
          <label class="calc-input-label" for="inputPlotArea">Excavation Footprint Area (m²):</label>
          <div class="calc-input-row">
            <input type="number" id="inputPlotArea" class="calc-number-input" value="2500" step="100" min="100">
            <span style="font-size:11.5px;color:#475569;">m² (Standard Sector Lot)</span>
          </div>
        </div>

        <div class="calc-input-group">
          <label class="calc-input-label" for="inputUnitRate">Excavation Unit Rate (₹ / m³):</label>
          <div class="calc-input-row">
            <input type="number" id="inputUnitRate" class="calc-number-input" value="260" step="10">
            <span style="font-size:11.5px;color:#475569;">CPWD DSR Standard</span>
          </div>
        </div>

        <div class="calc-cost-display">
          <div class="calc-cost-label">ESTIMATED EXCAVATION EXPENDITURE</div>
          <div id="displayExcavationCost" class="calc-cost-value">₹ ${(defaultCost / 100000).toFixed(2)} Lakhs</div>
          <div id="displayVolumeTally" style="font-size:11px;color:#166534;margin-top:4px;">Cut Volume: <strong>3,750 m³</strong></div>
        </div>

        <div style="margin-top:12px;font-size:10.5px;color:#64748b;line-height:1.4;">
          *Includes mechanized earth excavation, loading into commercial tippers, and site grading per CPWD schedule.
        </div>
      </div>
    `;

    // Bind backdrop toggle buttons
    container.querySelectorAll(".btn-mode-sel").forEach(btn => {
      btn.onclick = () => {
        const mode = btn.getAttribute("data-mode");
        if (mode) {
          contourBaseMode = mode;
          applySurveySheetCanvasBase(mode);
          renderContourTab(container, false);
        }
      };
    });

    // Bind step buttons
    container.querySelectorAll(".btn-step-sel").forEach(btn => {
      btn.onclick = () => {
        const stepVal = parseFloat(btn.getAttribute("data-step"));
        if (!isNaN(stepVal) && stepVal > 0) {
          activeContourInterval = stepVal;
          cachedContourData = null; // Invalidate cache to refetch at new step
          renderContourTab(container, true);
        }
      };
    });

    const cutInput = $("inputCutDepth");
    const areaInput = $("inputPlotArea");
    const rateInput = $("inputUnitRate");

    const updateCalc = () => {
      const cutM = parseFloat(cutInput.value) || 0;
      const areaM2 = parseFloat(areaInput.value) || 2500;
      const rateINR = parseFloat(rateInput.value) || 260;
      const volM3 = cutM * areaM2;
      const costINR = volM3 * rateINR;

      const costEl = $("displayExcavationCost");
      const volEl = $("displayVolumeTally");
      if (costEl) {
        costEl.textContent = costINR >= 100000
          ? `₹ ${(costINR / 100000).toFixed(2)} Lakhs`
          : `₹ ${costINR.toLocaleString()}`;
      }
      if (volEl) {
        volEl.innerHTML = `Cut Volume: <strong>${volM3.toLocaleString()} m³</strong>`;
      }
    };

    if (cutInput) cutInput.addEventListener("input", updateCalc);
    if (areaInput) areaInput.addEventListener("input", updateCalc);
    if (rateInput) rateInput.addEventListener("input", updateCalc);
  }

  function drawContoursOnMap(isolines) {
    const map = getOrInitLeafletMap();
    if (!map) return;

    if (contourLayerGroup) {
      map.removeLayer(contourLayerGroup);
      contourLayerGroup = null;
    }

    contourLayerGroup = L.layerGroup().addTo(map);

    if (!isolines || !isolines.length) return;

    isolines.forEach((iso) => {
      if (iso.coordinates && iso.coordinates.length > 1) {
        const isIndex = !!iso.is_index;

        // Authentic Cartographic Topography matching professional survey sheets
        // Index Contours: Deep Burnt Sienna (#9a3412), weight 2.6, solid
        // Intermediate Contours: Warm Ochre Brown (#c88242), weight 1.2, solid
        const lineColor = isIndex ? "#9a3412" : "#c88242";
        const lineWeight = isIndex ? 2.6 : 1.2;
        const lineOpacity = isIndex ? 0.95 : 0.85;

        const poly = L.polyline(iso.coordinates, {
          color: lineColor,
          weight: lineWeight,
          opacity: lineOpacity,
          lineCap: "round",
          lineJoin: "round",
          interactive: true
        }).bindTooltip(`Contour Elevation: <strong>${iso.label}</strong>`, { sticky: true });
        contourLayerGroup.addLayer(poly);

        // Stamped elevation labels on index contours (clean typography, no emojis)
        if (isIndex && iso.coordinates.length >= 6) {
          const sampleIdx = Math.floor(iso.coordinates.length / 2);
          const tagPt = iso.coordinates[sampleIdx];
          const tagIcon = L.divIcon({
            className: "contour-div-tag",
            html: `<span class="contour-label-tag index-contour">${iso.label}</span>`,
            iconSize: [60, 16],
            iconAnchor: [30, 8]
          });
          const tagMarker = L.marker(tagPt, { icon: tagIcon, interactive: false });
          contourLayerGroup.addLayer(tagMarker);
        }
      }
    });
  }

  async function ensureContoursDrawn(forceRefresh) {
    if (!cachedContourData || forceRefresh) {
      try {
        const resp = await fetch(`/api/geo/contours?lat=${currentLat}&lon=${currentLon}&interval=${activeContourInterval}&radius=1200`);
        cachedContourData = await resp.json();
      } catch (e) {
        console.error("Failed to fetch pure contours:", e);
        return;
      }
    }
    if (cachedContourData && cachedContourData.isolines) {
      drawContoursOnMap(cachedContourData.isolines);
    }
  }

  function applySurveySheetCanvasBase(mode) {
    const map = getOrInitLeafletMap();
    if (!map) return;
    const container = $("geoMapContainer");
    const sel = $("geoTileLayerSelect");

    // Remove any active base tile layers
    if (window.GEO_MAP_BASE_LAYERS) {
      Object.values(window.GEO_MAP_BASE_LAYERS).forEach(l => {
        if (map.hasLayer(l)) map.removeLayer(l);
      });
    }

    if (mode === "sheet") {
      if (container) {
        container.style.backgroundColor = "#ffffff";
        container.style.backgroundImage = "radial-gradient(#e2e8f0 1.2px, transparent 1.2px)";
        container.style.backgroundSize = "24px 24px";
      }
      if (window.GEO_MAP_BASE_LAYERS && window.GEO_MAP_BASE_LAYERS.sheet) {
        window.GEO_MAP_BASE_LAYERS.sheet.addTo(map);
      }
      if (sel) sel.value = "sheet";
    } else if (mode === "opentopo") {
      if (container) {
        container.style.backgroundColor = "";
        container.style.backgroundImage = "";
        container.style.backgroundSize = "";
      }
      if (window.GEO_MAP_BASE_LAYERS && window.GEO_MAP_BASE_LAYERS.opentopo) {
        window.GEO_MAP_BASE_LAYERS.opentopo.addTo(map);
      }
      if (sel) sel.value = "opentopo";
    } else if (mode === "esritopo") {
      if (container) {
        container.style.backgroundColor = "";
        container.style.backgroundImage = "";
        container.style.backgroundSize = "";
      }
      if (window.GEO_MAP_BASE_LAYERS && window.GEO_MAP_BASE_LAYERS.esritopo) {
        window.GEO_MAP_BASE_LAYERS.esritopo.addTo(map);
      }
      if (sel) sel.value = "esritopo";
    } else {
      // Satellite
      if (container) {
        container.style.backgroundColor = "";
        container.style.backgroundImage = "";
        container.style.backgroundSize = "";
      }
      if (window.GEO_MAP_BASE_LAYERS && window.GEO_MAP_BASE_LAYERS.esri) {
        window.GEO_MAP_BASE_LAYERS.esri.addTo(map);
      }
      if (sel) sel.value = "esri";
    }
  }

  async function setContourMapLayerActive(active) {
    const map = getOrInitLeafletMap();
    if (!map) return;
    contourMapActive = !!active;

    const toggleBtn = $("btnToggleContoursQuick");

    if (active) {
      if (toggleBtn) {
        toggleBtn.style.background = "#9a3412";
        toggleBtn.textContent = "Contours: Active";
      }

      applySurveySheetCanvasBase(contourBaseMode);
      await ensureContoursDrawn();
    } else {
      if (toggleBtn) {
        toggleBtn.style.background = "#64748b";
        toggleBtn.textContent = "Contours";
      }
      clearContourLayers();
      applySurveySheetCanvasBase("esri");
    }
  }

  function clearContourLayers() {
    const map = getOrInitLeafletMap();
    if (map && contourLayerGroup) {
      map.removeLayer(contourLayerGroup);
      contourLayerGroup = null;
    }
  }

  // --- TAB 3: VEGETATION & CANOPY DENSITY ---
  async function renderVegetationTab(container, forceRefresh) {

    if (!cachedVegData || forceRefresh) {
      container.innerHTML = `<div style="text-align:center;padding:24px;color:#64748b;font-size:12px;">
        <div style="font-weight:600;margin-bottom:4px;">Retrieving satellite vegetation survey...</div>
        <div style="font-size:11px;">Querying ESA WorldCover & Sentinel-2 for (${currentLat.toFixed(4)}, ${currentLon.toFixed(4)})</div>
      </div>`;

      try {
        const resp = await fetch(`/api/geo/vegetation?lat=${currentLat}&lon=${currentLon}`);
        cachedVegData = await resp.json();
      } catch (err) {
        console.error("Vegetation query failed:", err);
        container.innerHTML = `<div style="color:#ef4444;padding:12px;font-size:12px;">Failed to load satellite vegetation data.</div>`;
        return;
      }
    }

    const v = cachedVegData;

    container.innerHTML = `
      <div style="background:#fdfbf7;border:1.5px solid #e2ded5;border-radius:8px;padding:14px;box-shadow:0 4px 12px rgba(0,0,0,0.25);">
        <div style="display:flex;align-items:center;justify-content:space-between;border-bottom:1.5px solid #e2ded5;padding-bottom:10px;">
          <strong style="font-size:12px;color:#0f172a;">PUBLIC SATELLITE VEGETATION SURVEY</strong>
          <span style="font-size:10.5px;background:#ecfdf5;color:#065f46;padding:2px 6px;border-radius:4px;font-weight:700;">10m ESA Resolution</span>
        </div>

        <div style="margin:12px 0;display:flex;flex-direction:column;gap:10px;">
          <div style="background:#f8fafc;padding:10px;border-radius:6px;border:1px solid #e2e8f0;">
            <div style="font-size:10.5px;font-weight:700;color:#64748b;text-transform:uppercase;">Dominant Flora Classification</div>
            <div style="font-size:13px;font-weight:700;color:#166534;margin-top:2px;">
              ${v.dominant_vegetation_type || "Urban Tree Canopy & Buffer Scrub"}
            </div>
          </div>

          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <div style="background:#f0fdf4;padding:10px;border-radius:6px;border:1px solid #bbf7d0;text-align:center;">
              <div style="font-size:10px;font-weight:700;color:#166534;text-transform:uppercase;">Canopy Density</div>
              <div style="font-size:22px;font-weight:800;color:#15803d;margin-top:2px;">
                ${v.canopy_density_pct || 28.4}%
              </div>
            </div>

            <div style="background:#f0f9ff;padding:10px;border-radius:6px;border:1px solid #bae6fd;text-align:center;">
              <div style="font-size:10px;font-weight:700;color:#0369a1;text-transform:uppercase;">Est. Mature Trees</div>
              <div style="font-size:22px;font-weight:800;color:#0284c7;margin-top:2px;">
                ~${v.estimated_tree_count_in_50m || 14}
              </div>
            </div>
          </div>

          <div style="background:#f8fafc;padding:10px;border-radius:6px;border:1px solid #e2e8f0;font-size:11px;color:#334155;line-height:1.5;">
            <div><strong>Clearing Difficulty:</strong> ${v.clearing_difficulty || "Moderate"}</div>
            <div><strong>NDVI Vegetation Index:</strong> ${v.normalized_difference_vegetation_index_ndvi || 0.38}</div>
            <div style="margin-top:4px;color:#0f172a;"><strong>Compliance Note:</strong> ${v.environmental_compliance_note || "Standard civic permit"}</div>
          </div>
        </div>

        <div style="font-size:10px;color:#64748b;line-height:1.4;">
          *Derived from public Copernicus & Sentinel-2 Earth observation imagery. Does not rely on drone photography.
        </div>
      </div>
    `;
  }

  // =========================================================================
  // 4. STANDALONE TOP WAREHOUSE FINDER
  // =========================================================================

  async function handleWarehouseSearch() {
    const input = $("warehouseMaterialInput");
    const mat = (input ? input.value : "cement").trim() || "cement";
    const map = getOrInitLeafletMap();
    if (!map) return;

    clearWarehouseLayers();
    warehouseLayerGroup = L.layerGroup().addTo(map);

    const badge = $("warehouseResultsBadge");
    if (badge) {
      badge.textContent = `Searching ${mat}...`;
      badge.classList.remove("hidden");
    }

    try {
      const resp = await fetch(`/api/geo/warehouses?lat=${currentLat}&lon=${currentLon}&material=${encodeURIComponent(mat)}&count=3`);
      const data = await resp.json();
      const warehouses = data.warehouses || [];

      if (!warehouses.length) {
        if (badge) badge.textContent = `No ${mat} warehouses found within 25km`;
        return;
      }

      if (badge) {
        badge.textContent = `3 closest ${mat} facilities plotted`;
      }

      const bounds = L.latLngBounds([[currentLat, currentLon]]);

      warehouses.forEach((w, idx) => {
        const wLatLng = [w.lat, w.lon];
        bounds.extend(wLatLng);

        // 1. Prominent custom HTML warehouse map pin
        const whPinHtml = `
          <div class="warehouse-pin-card">
            <div class="wh-pin-header">
              <span class="wh-pin-badge">WH #${idx + 1}</span>
              <span class="wh-pin-name">${w.name.split(' - ')[0]}</span>
            </div>
            <div class="wh-pin-stats">
              <strong>${w.road_distance_km} km road</strong> • ~${w.transit_duration_mins} min transit
            </div>
          </div>
        `;

        const whIcon = L.divIcon({
          className: "wh-custom-icon",
          html: whPinHtml,
          iconSize: [195, 48],
          iconAnchor: [97, 48]
        });

        const marker = L.marker(wLatLng, { icon: whIcon }).bindPopup(`
          <div style="font-family:inherit;padding:4px;min-width:200px;">
            <div style="font-weight:800;font-size:12.5px;color:#0f172a;">${idx + 1}. ${w.name}</div>
            <div style="font-size:11px;color:#475569;margin-top:3px;">Address: ${w.address}</div>
            <div style="font-size:11px;color:#0284c7;margin-top:2px;">Inventory: ${w.capacity}</div>
            <div style="margin-top:6px;padding:4px 8px;background:#e0f2fe;color:#0369a1;font-size:11px;font-weight:700;border-radius:4px;">
              Distance: ${w.road_distance_km} km (Transit: ~${w.transit_duration_mins} mins)
            </div>
            <div style="font-size:11px;color:#166534;margin-top:4px;">
              Freight Rate: <strong>₹ ${w.freight_rate_per_ton_inr} / ton</strong>
            </div>
          </div>
        `);
        warehouseLayerGroup.addLayer(marker);

        // 2. High-visibility road network route following actual streets (via OSRM)
        if (w.route_coordinates && w.route_coordinates.length > 1) {
          // Outer navy border for road contrast
          const outerRoute = L.polyline(w.route_coordinates, {
            color: "#1e3a8a",
            weight: 7,
            opacity: 0.95,
            lineCap: "round",
            lineJoin: "round"
          });
          warehouseLayerGroup.addLayer(outerRoute);

          // Inner vibrant electric blue highway route
          const innerRoute = L.polyline(w.route_coordinates, {
            color: "#38bdf8",
            weight: 4,
            opacity: 1.0,
            dashArray: "12, 6",
            lineCap: "round",
            lineJoin: "round"
          });
          warehouseLayerGroup.addLayer(innerRoute);
        }
      });

      // Fit map view to encompass all 3 warehouses and site
      map.fitBounds(bounds, { padding: [60, 60], maxZoom: 14 });

    } catch (err) {
      console.error("Warehouse search error:", err);
      if (badge) badge.textContent = "Error finding warehouses";
    }
  }

  function clearWarehouseLayers() {
    const map = getOrInitLeafletMap();
    if (map && warehouseLayerGroup) {
      map.removeLayer(warehouseLayerGroup);
      warehouseLayerGroup = null;
    }
    const badge = $("warehouseResultsBadge");
    if (badge) badge.classList.add("hidden");
  }

  // =========================================================================
  // 5. STANDALONE 'MY SURVEYS' PRE-CONSTRUCTION FEASIBILITY VIEW
  // =========================================================================

  function openLandSurveyView() {
    const hubView = $("hubView");
    const surveyView = $("landSurveyView");
    if (hubView) hubView.classList.add("hidden");
    if (surveyView) {
      surveyView.classList.remove("hidden");
      loadLandSurveysList();
    }
  }

  function closeLandSurveyView() {
    const hubView = $("hubView");
    const surveyView = $("landSurveyView");
    if (surveyView) surveyView.classList.add("hidden");
    if (hubView) hubView.classList.remove("hidden");
  }

  async function loadLandSurveysList() {
    const container = $("surveyCardsList");
    if (!container) return;

    container.innerHTML = `<div style="grid-column:1/-1;text-align:center;padding:30px;color:#64748b;">Loading saved surveys...</div>`;

    try {
      const resp = await fetch("/api/geo/surveys");
      const data = await resp.json();
      const list = data.surveys || [];

      if (!list.length) {
        container.innerHTML = `<div style="grid-column:1/-1;text-align:center;padding:40px;color:#64748b;">No saved land surveys yet. Click "+ New Land Survey" to create one.</div>`;
        return;
      }

      let html = "";
      list.forEach((s) => {
        html += `
          <div class="survey-card">
            <div style="display:flex;align-items:flex-start;justify-content:space-between;">
              <h3 style="font-size:14px;font-weight:700;color:#0f172a;margin:0;">${s.name}</h3>
              <span style="font-size:10px;background:#ecfdf5;color:#065f46;padding:2px 6px;border-radius:4px;font-weight:700;">Active</span>
            </div>
            <div style="font-size:11px;color:#64748b;">
              Coordinates: <strong>${parseFloat(s.lat).toFixed(4)}°N, ${parseFloat(s.lon).toFixed(4)}°E</strong> | Area: <strong>${(s.area_m2 || 5000).toLocaleString()} m²</strong>
            </div>

            <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;background:#f8fafc;padding:8px;border-radius:6px;border:1px solid #e2e8f0;font-size:11px;">
              <div>Bedrock Refusal: <strong>${s.bedrock_depth_m} m</strong></div>
              <div>Safe Bearing (SBC): <strong>${s.sbc_kpa} kPa</strong></div>
              <div>Soil Type: <strong>${s.dominant_soil ? s.dominant_soil.split(' ')[0] : 'Alluvial'}</strong></div>
              <div>Tree Canopy: <strong>${s.vegetation_density_pct}%</strong></div>
            </div>

            <div style="font-size:11px;color:#0369a1;background:#f0f9ff;padding:5px 8px;border-radius:4px;">
              Nearest Supplier: <strong>${s.nearest_rmc || "Local Yard"}</strong>
            </div>

            <div style="margin-top:auto;display:flex;justify-content:flex-end;">
              <button type="button" class="btn-sm" style="background:#059669;color:#fff;border:none;padding:5px 10px;border-radius:4px;font-size:11px;font-weight:600;cursor:pointer;" onclick="window.inspectSurveyCoordinates(${s.lat}, ${s.lon})">
                Inspect on Map & Geo-View →
              </button>
            </div>
          </div>
        `;
      });

      container.innerHTML = html;

    } catch (err) {
      console.error("Failed to load land surveys:", err);
      container.innerHTML = `<div style="grid-column:1/-1;color:#ef4444;text-align:center;padding:20px;">Error loading surveys.</div>`;
    }
  }

  window.inspectSurveyCoordinates = function (lat, lon) {
    currentLat = lat;
    currentLon = lon;
    closeLandSurveyView();

    const hubView = $("hubView");
    const inspView = $("inspectorView");
    if (hubView) hubView.classList.add("hidden");
    if (inspView) inspView.classList.remove("hidden");

    enableGeoSurveyMode();
  };

  async function handleCreateNewSurvey(e) {
    e.preventDefault();
    const name = ($("surveyNameInput") ? $("surveyNameInput").value : "").trim();
    const lat = parseFloat($("surveyLatInput") ? $("surveyLatInput").value : 12.90134);
    const lon = parseFloat($("surveyLonInput") ? $("surveyLonInput").value : 80.22873);
    const area = parseFloat($("surveyAreaInput") ? $("surveyAreaInput").value : 10000);
    const notes = ($("surveyNotesInput") ? $("surveyNotesInput").value : "").trim();

    if (!name) return;

    try {
      const resp = await fetch("/api/geo/surveys", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, lat, lon, area_m2: area, notes })
      });
      await resp.json();

      const modal = $("modalNewSurvey");
      if (modal) modal.classList.add("hidden");

      loadLandSurveysList();
    } catch (err) {
      console.error("Failed to create survey:", err);
      alert("Error creating survey. Please check values.");
    }
  }

})();
