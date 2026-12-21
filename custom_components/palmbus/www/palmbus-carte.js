/*
 * Carte Palm Bus pour Home Assistant — custom:palmbus-carte (v2)
 *
 * Affiche, comme My Bus Finder :
 *  - le tracé de chaque ligne à sa couleur officielle (API /api/palmbus/reseau) ;
 *  - les arrêts (à partir d'un certain zoom), avec prochains passages en direct au clic ;
 *  - les bus en temps réel (entités device_tracker de l'intégration Palm Bus),
 *    avec mode « suivre un bus » et bouton « recentrer » ;
 *  - une barre de lignes + bannière de perturbations actives sur les lignes filtrées ;
 *  - Leaflet 1.9.4 embarqué localement (zéro dépendance CDN externe) et éditeur visuel.
 *
 * Options (toutes facultatives) :
 *   type: custom:palmbus-carte
 *   titre: Palm Bus
 *   hauteur: 450                 # en pixels
 *   lignes: ["A", "1", "2"]      # n'afficher que ces lignes
 *   arrets: true                 # afficher les arrêts (zoom >= zoom_arrets)
 *   zoom_arrets: 15
 *   centre: [43.55, 6.97]        # sinon : zone.home
 *   zoom: 14
 *   barre_lignes: true
 *   afficher_perturbations: true
 */

const LEAFLET_JS = "/palmbus_static/vendor/leaflet.js";
const LEAFLET_CSS = "/palmbus_static/vendor/leaflet.css";
const DEFAULT_COLOR = "#0a5aa6";
const DEFAULT_TEXT_COLOR = "#ffffff";
const HEX6_RE = /^[0-9a-fA-F]{6}$/;

// Leaflet est gardé dans une variable du module : d'autres cartes ou scripts
// de l'interface peuvent remplacer window.L par autre chose après coup.
let Leaflet;
let leafletPromise;
const isLeaflet = (lib) =>
  Boolean(
    lib &&
      typeof lib.map === "function" &&
      typeof lib.icon === "function" &&
      typeof lib.tileLayer === "function" &&
      typeof lib.polyline === "function"
  );

function loadLeaflet() {
  if (Leaflet) return Promise.resolve(Leaflet);
  if (!leafletPromise) {
    leafletPromise = new Promise((resolve, reject) => {
      const previous = window.L;
      const script = document.createElement("script");
      script.src = LEAFLET_JS;
      script.onload = () => {
        const lib = window.L;
        if (!isLeaflet(lib)) {
          leafletPromise = undefined;
          reject(new Error("Leaflet n'a pas pu être chargé"));
          return;
        }
        // Rend window.L à son propriétaire précédent, le cas échéant.
        Leaflet =
          previous !== undefined && typeof lib.noConflict === "function"
            ? lib.noConflict()
            : lib;
        resolve(Leaflet);
      };
      script.onerror = () => {
        leafletPromise = undefined;
        reject(new Error("Leaflet local introuvable (/palmbus_static/vendor/leaflet.js)"));
      };
      document.head.appendChild(script);
    });
  }
  return leafletPromise;
}

const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]
  );

const safeColor = (value, fallback = DEFAULT_COLOR) => {
  const cleaned = String(value ?? "").trim().replace(/^#/, "");
  return HEX6_RE.test(cleaned) ? `#${cleaned}` : fallback;
};

const chip = (ligne, couleur, texte = DEFAULT_TEXT_COLOR) =>
  `<span class="chip" style="background:${safeColor(couleur, DEFAULT_COLOR)};color:${safeColor(texte, DEFAULT_TEXT_COLOR)}">${esc(ligne)}</span>`;

class PalmBusCarte extends HTMLElement {
  constructor() {
    super();
    this._buses = new Map();
    this._alerts = [];
    this._focus = null;
    this._followMode = false;
    this._followedEntity = null;
    this._busFingerprint = "";
    this._renderToken = 0;
  }

  setConfig(config) {
    this._config = {
      titre: "",
      hauteur: 450,
      arrets: true,
      zoom_arrets: 15,
      zoom: 14,
      barre_lignes: true,
      afficher_perturbations: true,
      ...config,
    };
    this._filter =
      Array.isArray(this._config.lignes) && this._config.lignes.length
        ? new Set(this._config.lignes.map((l) => String(l).trim()).filter(Boolean))
        : null;
    if (this._root) this._render();
  }

  static getStubConfig() {
    return {
      titre: "Palm Bus",
      hauteur: 450,
      arrets: true,
      barre_lignes: true,
      afficher_perturbations: true,
    };
  }

  static getConfigElement() {
    return document.createElement("palmbus-carte-editor");
  }

  getCardSize() {
    return Math.ceil((Number(this._config?.hauteur) || 450) / 50);
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._root) {
      this._root = this.attachShadow({ mode: "open" });
      if (this._config) this._render();
    }
    // Une erreur de rafraîchissement ne doit jamais casser la carte entière.
    try {
      if (this._map) {
        const fp = this._computeBusFingerprint(hass);
        if (fp !== this._busFingerprint) {
          this._busFingerprint = fp;
          this._updateBuses();
        }
        if (this._darkMode !== Boolean(hass.themes?.darkMode)) {
          this._setTiles();
        }
      }
    } catch (err) {
      console.warn("palmbus-carte :", err);
    }
  }

  connectedCallback() {
    if (this._root && !this._map && this._config && this._hass) {
      this._render();
      return;
    }
    if (this._map) {
      this._invalidateTimer = setTimeout(() => {
        this._map?.invalidateSize();
      }, 0);
    }
  }

  disconnectedCallback() {
    this._destroyMap();
  }

  _destroyMap() {
    this._renderToken += 1;
    if (this._invalidateTimer) {
      clearTimeout(this._invalidateTimer);
      this._invalidateTimer = undefined;
    }
    if (this._zoomTimer) {
      clearTimeout(this._zoomTimer);
      this._zoomTimer = undefined;
    }
    if (this._alertsInterval) {
      clearInterval(this._alertsInterval);
      this._alertsInterval = undefined;
    }
    if (this._resizeObserver) {
      this._resizeObserver.disconnect();
      this._resizeObserver = undefined;
    }
    if (this._map) {
      this._map.off();
      this._map.remove();
      this._map = undefined;
    }
    this._tiles = undefined;
    this._linesLayer = undefined;
    this._stopsLayer = undefined;
    this._busLayer = undefined;
    this._lineLayers = undefined;
    this._buses = new Map();
    this._busFingerprint = "";
  }

  _computeBusFingerprint(hass) {
    if (!hass?.states) return "";
    const parts = [this._focus || "", this._followedEntity || ""];
    for (const [entityId, state] of Object.entries(hass.states)) {
      if (!entityId.startsWith("device_tracker.")) continue;
      const a = state.attributes;
      if (!a || a.vehicule === undefined) continue;
      parts.push(`${entityId}:${state.last_updated || state.state}:${a.latitude}:${a.longitude}`);
    }
    return parts.join("|");
  }

  _render() {
    this._destroyMap();
    const cfg = this._config;
    const token = this._renderToken;
    this._root.innerHTML = `
      <link rel="stylesheet" href="${LEAFLET_CSS}">
      <style>
        ha-card { overflow: hidden; }
        .titre { padding: 12px 16px 6px; font-size: 1.2em; font-weight: 500; }
        .map-wrap { position: relative; }
        #map { height: ${Math.max(200, Number(cfg.hauteur) || 450)}px; width: 100%; background: var(--secondary-background-color); }
        .controls { position: absolute; top: 10px; right: 10px; z-index: 500; display: flex; flex-direction: column; gap: 6px; }
        .ctrl-btn {
          display: inline-flex; align-items: center; justify-content: center; gap: 4px;
          height: 32px; min-width: 32px; padding: 0 8px;
          border: 1px solid rgba(0, 0, 0, .2); border-radius: 6px;
          background: var(--card-background-color, #fff); color: var(--primary-text-color, #111);
          font: 600 13px/1 var(--paper-font-body1_-_font-family, Roboto, sans-serif);
          cursor: pointer; box-shadow: 0 1px 4px rgba(0, 0, 0, .25);
        }
        .ctrl-btn:hover { filter: brightness(0.95); }
        .ctrl-btn.actif { background: var(--primary-color, #03a9f4); color: #fff; border-color: transparent; }
        .follow-pill {
          position: absolute; bottom: 10px; left: 10px; z-index: 500;
          display: inline-flex; align-items: center; gap: 6px;
          padding: 6px 10px; border-radius: 16px;
          background: var(--card-background-color, #fff); color: var(--primary-text-color, #111);
          font: 500 12px/1.2 var(--paper-font-body1_-_font-family, Roboto, sans-serif);
          box-shadow: 0 2px 6px rgba(0, 0, 0, .3);
        }
        .follow-pill[hidden] { display: none; }
        .follow-pill button {
          border: none; background: transparent; color: inherit; cursor: pointer; font-weight: bold; padding: 0 2px;
        }
        .banniere-alertes {
          padding: 8px 12px; font-size: 12.5px; line-height: 1.35;
          background: rgba(255, 152, 0, 0.16); color: var(--primary-text-color);
          border-top: 1px solid rgba(255, 152, 0, 0.45);
        }
        .banniere-alertes[hidden] { display: none; }
        .banniere-alertes summary { cursor: pointer; font-weight: 600; }
        .banniere-alertes ul { margin: 6px 0 0; padding-left: 18px; }
        .banniere-alertes li { margin-bottom: 4px; }
        .barre { display: flex; gap: 6px; overflow-x: auto; padding: 8px 10px; scrollbar-width: thin; }
        .chip { display: inline-flex; align-items: center; justify-content: center; min-width: 26px; height: 24px;
                padding: 0 7px; border-radius: 12px; font: bold 13px/1 Arial, Helvetica, sans-serif; box-sizing: border-box; }
        .barre .chip { cursor: pointer; flex: 0 0 auto; border: 2px solid transparent; transition: opacity .2s; }
        .barre.focus .chip { opacity: .35; }
        .barre.focus .chip.actif { opacity: 1; border-color: var(--primary-text-color); }
        #map .leaflet-tile-pane { filter: saturate(.75) brightness(1.03); }
        #map.sombre .leaflet-tile-pane { filter: invert(1) hue-rotate(180deg) brightness(.85) contrast(.9) saturate(.6); }
        .erreur { padding: 8px 16px; color: var(--error-color); }
        .leaflet-popup-content { margin: 10px 12px; min-width: 190px; font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif); }
        .popup-titre { display: flex; align-items: center; gap: 6px; font-weight: bold; margin-bottom: 4px; }
        .popup-ligne { color: #555; font-size: 12px; }
        .popup-lignes { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 4px; }
        .popup-lignes .chip { height: 20px; min-width: 22px; font-size: 11px; }
        .popup-passages { margin-top: 8px; border-top: 1px solid rgba(0, 0, 0, .12); padding-top: 6px; font-size: 12px; }
        .popup-passage { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 2px 0; }
        .popup-passage-left { display: flex; align-items: center; gap: 5px; min-width: 0; }
        .popup-passage-dir { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 135px; }
        .popup-passage-time { font-weight: 600; white-space: nowrap; }
        .popup-vide { color: #666; font-style: italic; font-size: 12px; margin-top: 6px; }
        /* Déplacement fluide des bus entre deux positions (désactivé pendant un zoom). */
        .bus-icon { transition: transform 1.5s linear; }
        .zooming .bus-icon { transition: none !important; }
      </style>
      <ha-card>
        ${cfg.titre ? `<div class="titre">${esc(cfg.titre)}</div>` : ""}
        <div class="banniere-alertes" id="alertes" hidden></div>
        <div class="map-wrap">
          <div id="map"></div>
          <div class="controls">
            <button type="button" class="ctrl-btn" id="btn-recenter" title="Recentrer la carte">⌖</button>
            <button type="button" class="ctrl-btn" id="btn-follow" title="Suivre un bus">🚌</button>
          </div>
          <div class="follow-pill" id="follow-pill" hidden>
            <span id="follow-text"></span>
            <button type="button" id="follow-stop" title="Arrêter le suivi">✕</button>
          </div>
        </div>
        ${cfg.barre_lignes ? `<div class="barre" id="barre"></div>` : ""}
        <div class="erreur" id="erreur" hidden></div>
      </ha-card>`;

    this._focus = null;
    this._followMode = false;
    this._followedEntity = null;

    this._root.getElementById("btn-recenter")?.addEventListener("click", () => this._recenter());
    this._root.getElementById("btn-follow")?.addEventListener("click", () => this._toggleFollowMode());
    this._root.getElementById("follow-stop")?.addEventListener("click", () => this._stopFollowing());

    loadLeaflet()
      .then(() => {
        if (token !== this._renderToken || !this.isConnected) return;
        this._initMap(token);
      })
      .catch((err) => {
        if (token === this._renderToken) this._showError(err.message);
      });
  }

  _showError(message) {
    const el = this._root?.getElementById("erreur");
    if (!el) return;
    el.textContent = message;
    el.hidden = false;
  }

  _defaultCenter() {
    const cfg = this._config;
    const home = this._hass?.states?.["zone.home"]?.attributes;
    if (Array.isArray(cfg.centre) && cfg.centre.length === 2) {
      return [Number(cfg.centre[0]), Number(cfg.centre[1])];
    }
    return [
      home?.latitude ?? this._hass?.config?.latitude ?? 43.552,
      home?.longitude ?? this._hass?.config?.longitude ?? 7.017,
    ];
  }

  _recenter() {
    this._stopFollowing();
    if (!this._map) return;
    this._map.setView(this._defaultCenter(), Number(this._config.zoom) || 14, { animate: true });
  }

  _toggleFollowMode() {
    if (this._followedEntity || this._followMode) {
      this._stopFollowing();
      return;
    }
    this._followMode = true;
    // Si un seul bus est actuellement visible, on le suit immédiatement.
    const visible = [...this._buses.entries()].filter(
      ([, bus]) => !this._focus || bus.ligne === this._focus
    );
    if (visible.length === 1) {
      this._startFollowing(visible[0][0]);
      return;
    }
    this._updateFollowUI();
  }

  _startFollowing(entityId) {
    this._followedEntity = entityId;
    this._followMode = false;
    const bus = this._buses.get(entityId);
    if (bus && this._map) {
      this._map.panTo(bus.marker.getLatLng(), { animate: true });
    }
    this._updateFollowUI();
  }

  _stopFollowing() {
    this._followedEntity = null;
    this._followMode = false;
    this._updateFollowUI();
  }

  _updateFollowUI() {
    const btn = this._root?.getElementById("btn-follow");
    const pill = this._root?.getElementById("follow-pill");
    const text = this._root?.getElementById("follow-text");
    if (!btn || !pill || !text) return;
    btn.classList.toggle("actif", Boolean(this._followedEntity || this._followMode));
    if (this._followedEntity) {
      const state = this._hass?.states?.[this._followedEntity];
      const a = state?.attributes;
      if (a) {
        text.textContent = `Suivi : Bus ${a.vehicule} (Ligne ${a.ligne ?? "?"})`;
      } else {
        text.textContent = "Suivi du bus actif";
      }
      pill.hidden = false;
    } else if (this._followMode) {
      text.textContent = "Cliquez sur un bus à suivre";
      pill.hidden = false;
    } else {
      pill.hidden = true;
    }
  }

  _initMap(token) {
    const L = Leaflet;
    const cfg = this._config;
    const mapEl = this._root.getElementById("map");
    if (!mapEl) return;

    const home = this._hass?.states?.["zone.home"]?.attributes;
    const centre = this._defaultCenter();

    this._map = L.map(mapEl, { zoomControl: true, attributionControl: true }).setView(
      centre,
      Number(cfg.zoom) || 14
    );
    this._setTiles();

    this._linesLayer = L.layerGroup().addTo(this._map);
    this._stopsLayer = L.layerGroup();
    this._busLayer = L.layerGroup().addTo(this._map);

    if (home?.latitude != null && home?.longitude != null) {
      L.circleMarker([home.latitude, home.longitude], {
        radius: 7,
        color: "#fff",
        weight: 2,
        fillColor: "#2f7ff3",
        fillOpacity: 1,
      })
        .bindTooltip("Maison")
        .addTo(this._map);
    }

    const container = this._map.getContainer();
    this._map.on("zoomstart", () => container.classList.add("zooming"));
    this._map.on("zoomend", () => {
      this._toggleStops();
      if (this._zoomTimer) clearTimeout(this._zoomTimer);
      this._zoomTimer = setTimeout(() => container.classList.remove("zooming"), 50);
    });
    this._map.on("dragstart", () => {
      if (this._followedEntity) this._stopFollowing();
    });

    this._resizeObserver = new ResizeObserver(() => this._map?.invalidateSize());
    this._resizeObserver.observe(mapEl);

    this._loadNetwork(token);
    if (cfg.afficher_perturbations) {
      this._loadAlerts(token);
      this._alertsInterval = setInterval(() => this._loadAlerts(token), 60000);
    }
    this._busFingerprint = this._computeBusFingerprint(this._hass);
    this._updateBuses();
  }

  _setTiles() {
    const L = Leaflet;
    this._darkMode = Boolean(this._hass?.themes?.darkMode);
    if (!this._tiles && this._map) {
      this._tiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        // Home Assistant impose « Referrer-Policy: same-origin » : sans en-tête
        // Referer, les serveurs OpenStreetMap renvoient une tuile « Access blocked ».
        referrerPolicy: "strict-origin-when-cross-origin",
        attribution:
          '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> &middot; Palm Bus',
      }).addTo(this._map);
    }
    // Thème sombre : fond de carte inversé (les tracés et les bus gardent leurs couleurs).
    this._root?.getElementById("map")?.classList.toggle("sombre", this._darkMode);
  }

  async _loadNetwork(token) {
    let network;
    try {
      network = await this._hass.callApi("GET", "palmbus/reseau");
    } catch (_err) {
      if (token === this._renderToken) {
        this._showError(
          "Plan du réseau Palm Bus indisponible (l'intégration est-elle installée et à jour ?)"
        );
      }
      return;
    }
    if (token !== this._renderToken || !this._map) return;

    const L = Leaflet;
    const lines = new Map();
    this._lineLayers = new Map();

    for (const feature of network.features || []) {
      const p = feature.properties || {};
      if (p.type === "ligne") {
        if (this._filter && !this._filter.has(String(p.ligne))) continue;
        const couleur = safeColor(p.couleur, DEFAULT_COLOR);
        const couleurTexte = safeColor(p.couleur_texte, DEFAULT_TEXT_COLOR);
        lines.set(p.ligne, { ...p, couleur, couleur_texte: couleurTexte });
        const latlngs = feature.geometry.coordinates.map(([lon, lat]) => [lat, lon]);
        // Liseré blanc sous le tracé coloré, comme sur My Bus Finder.
        const casing = L.polyline(latlngs, {
          color: "#ffffff",
          weight: 7,
          opacity: 0.8,
          interactive: false,
        });
        const line = L.polyline(latlngs, { color: couleur, weight: 4, opacity: 0.9 });
        line.bindPopup(
          `<div class="popup-titre">${chip(p.ligne, couleur, couleurTexte)} ${esc(p.nom)}</div>`
        );
        line.on("click", () => this._setFocus(p.ligne));
        const group = L.layerGroup([casing, line]).addTo(this._linesLayer);
        if (!this._lineLayers.has(p.ligne)) this._lineLayers.set(p.ligne, []);
        this._lineLayers.get(p.ligne).push({ group, casing, line });
      } else if (p.type === "arret") {
        const lignes = (p.lignes || []).filter(
          (l) => !this._filter || this._filter.has(String(l.ligne))
        );
        if (!lignes.length) continue;
        const [lon, lat] = feature.geometry.coordinates;
        const marker = L.circleMarker([lat, lon], {
          radius: 4.5,
          color: "#333",
          weight: 1.5,
          fillColor: "#fff",
          fillOpacity: 1,
        });
        const baseHeader =
          `<div class="popup-titre">${esc(p.nom)}</div>` +
          `<div class="popup-lignes">${lignes.map((l) => chip(l.ligne, l.couleur, l.couleur_texte)).join("")}</div>`;
        marker.bindPopup(`${baseHeader}<div class="popup-vide">Chargement des passages…</div>`);
        marker.on("popupopen", () => this._loadStopDepartures(marker, p.stop_id, baseHeader));
        marker._palmbusLignes = lignes.map((l) => String(l.ligne));
        marker.addTo(this._stopsLayer);
      }
    }
    this._toggleStops();
    this._renderBar(lines);
    this._renderAlertsBanner();
  }

  async _loadStopDepartures(marker, stopId, baseHeader) {
    if (!this._hass || !stopId) return;
    try {
      const data = await this._hass.callApi(
        "GET",
        `palmbus/arret/${encodeURIComponent(stopId)}`
      );
      const passages = (data.passages || []).filter(
        (dep) => !this._filter || this._filter.has(String(dep.ligne))
      );
      if (!passages.length) {
        marker.setPopupContent(
          `${baseHeader}<div class="popup-vide">Aucun passage prévu prochainement.</div>`
        );
        return;
      }
      const rows = passages
        .map((dep) => {
          const mins = dep.dans_minutes === 0 ? "À l'approche" : `${dep.dans_minutes} min`;
          const icon = dep.temps_reel ? "🛰️" : "🕒";
          const delay =
            dep.retard_minutes && dep.retard_minutes > 0 ? ` (+${dep.retard_minutes})` : "";
          return (
            `<div class="popup-passage">` +
            `<span class="popup-passage-left">${chip(dep.ligne, dep.couleur, dep.couleur_texte)}` +
            `<span class="popup-passage-dir" title="${esc(dep.direction)}">${esc(dep.direction || "?")}</span></span>` +
            `<span class="popup-passage-time">${icon} ${esc(mins)}${esc(delay)}</span>` +
            `</div>`
          );
        })
        .join("");
      marker.setPopupContent(`${baseHeader}<div class="popup-passages">${rows}</div>`);
    } catch (_err) {
      marker.setPopupContent(
        `${baseHeader}<div class="popup-vide">Passages en direct indisponibles.</div>`
      );
    }
  }

  async _loadAlerts(token) {
    if (!this._hass) return;
    try {
      const data = await this._hass.callApi("GET", "palmbus/perturbations");
      if (token !== this._renderToken) return;
      this._alerts = Array.isArray(data?.perturbations) ? data.perturbations : [];
      this._renderAlertsBanner();
    } catch (_err) {
      // Silencieux : les perturbations sont un complément.
    }
  }

  _renderAlertsBanner() {
    const el = this._root?.getElementById("alertes");
    if (!el) return;
    if (!this._config?.afficher_perturbations) {
      el.hidden = true;
      return;
    }
    const activeFilter = this._focus ? new Set([String(this._focus)]) : this._filter;
    if (!activeFilter || !activeFilter.size) {
      el.hidden = true;
      return;
    }
    const matching = this._alerts.filter((alert) => {
      const lines = Array.isArray(alert.lignes) && alert.lignes.length
        ? alert.lignes.map(String)
        : alert.ligne
          ? [String(alert.ligne)]
          : [];
      return lines.some((l) => activeFilter.has(l));
    });
    if (!matching.length) {
      el.hidden = true;
      return;
    }
    const label =
      matching.length === 1
        ? `⚠️ 1 perturbation en cours (${esc([...activeFilter].join(", "))})`
        : `⚠️ ${matching.length} perturbations en cours (${esc([...activeFilter].join(", "))})`;
    const items = matching
      .map(
        (a) =>
          `<li><strong>${esc(a.ligne || "Réseau")}</strong> — ${esc(a.titre || a.description)}</li>`
      )
      .join("");
    el.innerHTML = `<details><summary>${label}</summary><ul>${items}</ul></details>`;
    el.hidden = false;
  }

  _renderBar(lines) {
    const bar = this._root?.getElementById("barre");
    if (!bar) return;
    bar.innerHTML = [...lines.values()]
      .map(
        (p) =>
          `<span class="chip" data-ligne="${esc(p.ligne)}" title="${esc(p.nom)}" style="background:${safeColor(p.couleur, DEFAULT_COLOR)};color:${safeColor(p.couleur_texte, DEFAULT_TEXT_COLOR)}">${esc(p.ligne)}</span>`
      )
      .join("");
    bar.querySelectorAll(".chip").forEach((el) =>
      el.addEventListener("click", () => this._setFocus(el.dataset.ligne, true))
    );
  }

  _setFocus(ligne, toggle = false) {
    this._focus = toggle && this._focus === ligne ? null : ligne;
    const bar = this._root?.getElementById("barre");
    if (bar) {
      bar.classList.toggle("focus", Boolean(this._focus));
      bar
        .querySelectorAll(".chip")
        .forEach((el) => el.classList.toggle("actif", el.dataset.ligne === this._focus));
    }
    const bounds = [];
    for (const [name, parts] of this._lineLayers || []) {
      const on = !this._focus || name === this._focus;
      for (const { casing, line } of parts) {
        line.setStyle({ opacity: on ? 0.9 : 0.15, weight: on && this._focus ? 6 : 4 });
        casing.setStyle({ opacity: on ? 0.8 : 0 });
        if (on) line.bringToFront();
        if (this._focus && on) bounds.push(line.getBounds());
      }
    }
    if (toggle && bounds.length && this._map) {
      const all = bounds.reduce(
        (acc, b) => acc.extend(b),
        Leaflet.latLngBounds(bounds[0].getSouthWest(), bounds[0].getNorthEast())
      );
      this._map.fitBounds(all, { padding: [20, 20] });
    }
    this._renderAlertsBanner();
    this._busFingerprint = this._computeBusFingerprint(this._hass);
    this._updateBuses();
  }

  _toggleStops() {
    if (!this._map || !this._config.arrets) return;
    const show = this._map.getZoom() >= (Number(this._config.zoom_arrets) || 15);
    if (show && !this._map.hasLayer(this._stopsLayer)) this._stopsLayer.addTo(this._map);
    if (!show && this._map.hasLayer(this._stopsLayer)) this._map.removeLayer(this._stopsLayer);
  }

  _updateBuses() {
    const L = Leaflet;
    if (!this._map || !L || !this._hass?.states) return;
    const seen = new Set();
    for (const [entityId, state] of Object.entries(this._hass.states)) {
      if (!entityId.startsWith("device_tracker.")) continue;
      const a = state.attributes;
      if (
        !a ||
        a.vehicule === undefined ||
        a.latitude == null ||
        a.longitude == null ||
        !String(a.entity_picture || "").startsWith("data:image/svg")
      ) {
        continue;
      }
      if (state.state === "unavailable") continue;
      const ligne = String(a.ligne ?? "");
      if (this._filter && !this._filter.has(ligne)) continue;
      seen.add(entityId);

      const tooltipHtml =
        `<div class="popup-titre">${chip(ligne, a.couleur_ligne, DEFAULT_TEXT_COLOR)} → ${esc(a.direction || "?")}</div>` +
        `<div class="popup-ligne">Bus ${esc(a.vehicule)}` +
        (a.statut && a.arret ? ` · ${esc(a.statut)} ${esc(a.arret)}` : "") +
        (a.vitesse_kmh != null ? ` · ${Math.round(a.vitesse_kmh)} km/h` : "") +
        `</div>`;

      let bus = this._buses.get(entityId);
      if (!bus) {
        const marker = L.marker([a.latitude, a.longitude], { zIndexOffset: 1000 });
        marker.on("click", () => {
          if (this._followMode) {
            this._startFollowing(entityId);
          } else if (this._hass) {
            this._openMoreInfo(entityId);
          }
        });
        marker.bindTooltip(tooltipHtml, { direction: "top", offset: [0, -22] });
        bus = {
          marker,
          picture: null,
          lat: a.latitude,
          lon: a.longitude,
          tooltip: tooltipHtml,
          opacity: 1,
          ligne,
        };
        this._buses.set(entityId, bus);
        marker.addTo(this._busLayer);
      } else {
        bus.ligne = ligne;
        if (bus.lat !== a.latitude || bus.lon !== a.longitude) {
          bus.lat = a.latitude;
          bus.lon = a.longitude;
          bus.marker.setLatLng([a.latitude, a.longitude]);
        }
        if (bus.tooltip !== tooltipHtml) {
          bus.tooltip = tooltipHtml;
          bus.marker.setTooltipContent(tooltipHtml);
        }
      }

      if (bus.picture !== a.entity_picture) {
        bus.picture = a.entity_picture;
        // Le centre du bus est en (60, 68) dans l'icône 120 × 120.
        bus.marker.setIcon(
          L.icon({
            iconUrl: a.entity_picture,
            iconSize: [54, 54],
            iconAnchor: [27, 31],
            className: "bus-icon",
          })
        );
      }
      const opacity = this._focus && ligne !== this._focus ? 0.25 : 1;
      if (bus.opacity !== opacity) {
        bus.opacity = opacity;
        bus.marker.setOpacity(opacity);
      }
      if (this._followedEntity === entityId) {
        this._map.panTo([a.latitude, a.longitude], { animate: true });
        this._updateFollowUI();
      }
    }
    for (const [entityId, bus] of this._buses) {
      if (!seen.has(entityId)) {
        this._busLayer.removeLayer(bus.marker);
        this._buses.delete(entityId);
        if (this._followedEntity === entityId) {
          this._stopFollowing();
        }
      }
    }
  }

  _openMoreInfo(entityId) {
    this.dispatchEvent(
      new CustomEvent("hass-more-info", {
        detail: { entityId },
        bubbles: true,
        composed: true,
      })
    );
  }
}

class PalmBusCarteEditor extends HTMLElement {
  setConfig(config) {
    this._config = { ...config };
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
  }

  _render() {
    if (!this._root) {
      this._root = this.attachShadow({ mode: "open" });
    }
    const cfg = this._config || {};
    const lignesText = Array.isArray(cfg.lignes) ? cfg.lignes.join(", ") : "";
    this._root.innerHTML = `
      <style>
        .form { display: flex; flex-direction: column; gap: 12px; padding: 8px 0; }
        .row { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
        label { display: flex; flex-direction: column; gap: 4px; font-size: 13px; color: var(--primary-text-color); }
        label.check { flex-direction: row; align-items: center; gap: 8px; cursor: pointer; }
        input[type="text"], input[type="number"] {
          padding: 8px; border-radius: 6px; border: 1px solid var(--divider-color, #ccc);
          background: var(--card-background-color, #fff); color: var(--primary-text-color, #111);
          font-size: 14px;
        }
      </style>
      <div class="form">
        <label>
          Titre
          <input type="text" id="titre" value="${esc(cfg.titre ?? "")}" placeholder="Palm Bus">
        </label>
        <label>
          Lignes à afficher (séparées par des virgules, vide = toutes)
          <input type="text" id="lignes" value="${esc(lignesText)}" placeholder="A, 1, 2">
        </label>
        <div class="row">
          <label>
            Hauteur (px)
            <input type="number" id="hauteur" min="200" max="1000" step="10" value="${Number(cfg.hauteur) || 450}">
          </label>
          <label>
            Zoom initial
            <input type="number" id="zoom" min="10" max="18" value="${Number(cfg.zoom) || 14}">
          </label>
        </div>
        <div class="row">
          <label>
            Zoom d'affichage des arrêts
            <input type="number" id="zoom_arrets" min="12" max="18" value="${Number(cfg.zoom_arrets) || 15}">
          </label>
          <div></div>
        </div>
        <label class="check">
          <input type="checkbox" id="arrets" ${cfg.arrets !== false ? "checked" : ""}>
          Afficher les arrêts sur la carte
        </label>
        <label class="check">
          <input type="checkbox" id="barre_lignes" ${cfg.barre_lignes !== false ? "checked" : ""}>
          Afficher la barre de sélection des lignes
        </label>
        <label class="check">
          <input type="checkbox" id="afficher_perturbations" ${cfg.afficher_perturbations !== false ? "checked" : ""}>
          Afficher la bannière des perturbations actives
        </label>
      </div>`;

    const onChange = () => this._emitConfig();
    this._root.querySelectorAll("input").forEach((el) => {
      el.addEventListener("change", onChange);
    });
  }

  _emitConfig() {
    const getVal = (id) => this._root.getElementById(id)?.value ?? "";
    const getChecked = (id) => Boolean(this._root.getElementById(id)?.checked);
    const next = { ...this._config };
    const titre = getVal("titre").trim();
    if (titre) next.titre = titre;
    else delete next.titre;

    const lignes = getVal("lignes")
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    if (lignes.length) next.lignes = lignes;
    else delete next.lignes;

    next.hauteur = Math.max(200, Math.min(1000, Number(getVal("hauteur")) || 450));
    next.zoom = Math.max(10, Math.min(18, Number(getVal("zoom")) || 14));
    next.zoom_arrets = Math.max(12, Math.min(18, Number(getVal("zoom_arrets")) || 15));
    next.arrets = getChecked("arrets");
    next.barre_lignes = getChecked("barre_lignes");
    next.afficher_perturbations = getChecked("afficher_perturbations");

    this._config = next;
    this.dispatchEvent(
      new CustomEvent("config-changed", {
        detail: { config: next },
        bubbles: true,
        composed: true,
      })
    );
  }
}

if (!customElements.get("palmbus-carte-editor")) {
  customElements.define("palmbus-carte-editor", PalmBusCarteEditor);
}

if (!customElements.get("palmbus-carte")) {
  customElements.define("palmbus-carte", PalmBusCarte);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "palmbus-carte",
    name: "Palm Bus – Carte du réseau",
    description:
      "Tracés des lignes Palm Bus, arrêts interactifs (prochains passages), perturbations et bus en temps réel.",
    preview: false,
  });
}
