/*
 * Carte Palm Bus pour Home Assistant — custom:palmbus-carte
 *
 * Affiche, comme My Bus Finder :
 *  - le tracé de chaque ligne à sa couleur officielle (API /api/palmbus/reseau) ;
 *  - les arrêts (à partir d'un certain zoom), avec les lignes qui les desservent ;
 *  - les bus en temps réel (entités device_tracker de l'intégration Palm Bus),
 *    avec la même icône que sur la carte de Home Assistant ;
 *  - une barre de lignes : un clic met une ligne en avant (les autres s'estompent).
 *
 * Options (toutes facultatives) :
 *   type: custom:palmbus-carte
 *   titre: Palm Bus
 *   hauteur: 450           # en pixels
 *   lignes: ["A", "1", "2"] # n'afficher que ces lignes
 *   arrets: true           # afficher les arrêts (zoom >= zoom_arrets)
 *   zoom_arrets: 15
 *   centre: [43.55, 6.97]  # sinon : zone.home
 *   zoom: 14
 *   barre_lignes: true
 */

const LEAFLET_VERSION = "1.9.4";
const LEAFLET_JS = `https://unpkg.com/leaflet@${LEAFLET_VERSION}/dist/leaflet.js`;
const LEAFLET_CSS = `https://unpkg.com/leaflet@${LEAFLET_VERSION}/dist/leaflet.css`;

// Leaflet est gardé dans une variable du module : d'autres cartes ou scripts
// de l'interface peuvent remplacer window.L par autre chose après coup.
let Leaflet;
let leafletPromise;
const isLeaflet = (lib) => Boolean(lib && typeof lib.map === "function" && typeof lib.icon === "function"
  && typeof lib.tileLayer === "function" && typeof lib.polyline === "function");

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
        Leaflet = previous !== undefined && typeof lib.noConflict === "function" ? lib.noConflict() : lib;
        resolve(Leaflet);
      };
      script.onerror = () => {
        leafletPromise = undefined;
        reject(new Error("Leaflet n'a pas pu être chargé"));
      };
      document.head.appendChild(script);
    });
  }
  return leafletPromise;
}

const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const chip = (ligne, couleur, texte) =>
  `<span class="chip" style="background:${esc(couleur)};color:${esc(texte)}">${esc(ligne)}</span>`;

class PalmBusCarte extends HTMLElement {
  setConfig(config) {
    this._config = {
      titre: "",
      hauteur: 450,
      arrets: true,
      zoom_arrets: 15,
      zoom: 14,
      barre_lignes: true,
      ...config,
    };
    this._filter = Array.isArray(this._config.lignes) && this._config.lignes.length
      ? new Set(this._config.lignes.map(String))
      : null;
    if (this._root) this._render();
  }

  static getStubConfig() {
    return { hauteur: 450 };
  }

  getCardSize() {
    return Math.ceil((Number(this._config?.hauteur) || 450) / 50);
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._root) {
      this._root = this.attachShadow({ mode: "open" });
      this._render();
    }
    // Une erreur de rafraîchissement ne doit jamais casser la carte entière.
    try {
      if (this._map) this._updateBuses();
      if (this._darkMode !== Boolean(hass.themes?.darkMode) && this._map) this._setTiles();
    } catch (err) {
      console.warn("palmbus-carte :", err);
    }
  }

  connectedCallback() {
    if (this._map) setTimeout(() => this._map.invalidateSize(), 0);
  }

  disconnectedCallback() {
    this._resizeObserver?.disconnect();
  }

  _render() {
    const cfg = this._config;
    this._root.innerHTML = `
      <link rel="stylesheet" href="${LEAFLET_CSS}">
      <style>
        ha-card { overflow: hidden; }
        .titre { padding: 12px 16px 0; font-size: 1.2em; font-weight: 500; }
        #map { height: ${Number(cfg.hauteur) || 450}px; width: 100%; background: var(--secondary-background-color); }
        .barre { display: flex; gap: 6px; overflow-x: auto; padding: 8px 10px; scrollbar-width: thin; }
        .chip { display: inline-flex; align-items: center; justify-content: center; min-width: 26px; height: 24px;
                padding: 0 7px; border-radius: 12px; font: bold 13px/1 Arial, Helvetica, sans-serif; box-sizing: border-box; }
        .barre .chip { cursor: pointer; flex: 0 0 auto; border: 2px solid transparent; transition: opacity .2s; }
        .barre.focus .chip { opacity: .35; }
        .barre.focus .chip.actif { opacity: 1; border-color: var(--primary-text-color); }
        #map .leaflet-tile-pane { filter: saturate(.75) brightness(1.03); }
        #map.sombre .leaflet-tile-pane { filter: invert(1) hue-rotate(180deg) brightness(.85) contrast(.9) saturate(.6); }
        .erreur { padding: 8px 16px; color: var(--error-color); }
        .leaflet-popup-content { margin: 10px 12px; font-family: var(--paper-font-body1_-_font-family, Roboto, sans-serif); }
        .popup-titre { display: flex; align-items: center; gap: 6px; font-weight: bold; margin-bottom: 4px; }
        .popup-ligne { color: #555; font-size: 12px; }
        .popup-lignes { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 4px; }
        .popup-lignes .chip { height: 20px; min-width: 22px; font-size: 11px; }
        /* Déplacement fluide des bus entre deux positions (désactivé pendant un zoom). */
        .bus-icon { transition: transform 1.5s linear; }
        .zooming .bus-icon { transition: none !important; }
      </style>
      <ha-card>
        ${cfg.titre ? `<div class="titre">${esc(cfg.titre)}</div>` : ""}
        <div id="map"></div>
        ${cfg.barre_lignes ? `<div class="barre" id="barre"></div>` : ""}
        <div class="erreur" id="erreur" hidden></div>
      </ha-card>`;
    this._map = undefined;
    this._buses = new Map();
    this._focus = null;
    loadLeaflet()
      .then(() => this._initMap())
      .catch((err) => this._showError(err.message));
  }

  _showError(message) {
    const el = this._root.getElementById("erreur");
    el.textContent = message;
    el.hidden = false;
  }

  _initMap() {
    const L = Leaflet;
    const cfg = this._config;
    const home = this._hass.states["zone.home"]?.attributes;
    const centre = Array.isArray(cfg.centre)
      ? cfg.centre
      : [home?.latitude ?? this._hass.config.latitude ?? 43.552, home?.longitude ?? this._hass.config.longitude ?? 7.017];

    this._map = L.map(this._root.getElementById("map"), { zoomControl: true, attributionControl: true })
      .setView(centre, Number(cfg.zoom) || 14);
    this._setTiles();

    this._linesLayer = L.layerGroup().addTo(this._map);
    this._stopsLayer = L.layerGroup();
    this._busLayer = L.layerGroup().addTo(this._map);

    if (home?.latitude) {
      L.circleMarker([home.latitude, home.longitude], {
        radius: 7, color: "#fff", weight: 2, fillColor: "#2f7ff3", fillOpacity: 1,
      }).bindTooltip("Maison").addTo(this._map);
    }

    const container = this._map.getContainer();
    this._map.on("zoomstart", () => container.classList.add("zooming"));
    this._map.on("zoomend", () => {
      this._toggleStops();
      setTimeout(() => container.classList.remove("zooming"), 50);
    });
    this._resizeObserver = new ResizeObserver(() => this._map.invalidateSize());
    this._resizeObserver.observe(this._root.getElementById("map"));

    this._loadNetwork();
    this._updateBuses();
  }

  _setTiles() {
    const L = Leaflet;
    this._darkMode = Boolean(this._hass.themes?.darkMode);
    if (!this._tiles) {
      this._tiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        // Home Assistant impose « Referrer-Policy: same-origin » : sans en-tête
        // Referer, les serveurs OpenStreetMap renvoient une tuile « Access blocked ».
        referrerPolicy: "strict-origin-when-cross-origin",
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> &middot; Palm Bus',
      }).addTo(this._map);
    }
    // Thème sombre : fond de carte inversé (les tracés et les bus gardent leurs couleurs).
    this._root.getElementById("map").classList.toggle("sombre", this._darkMode);
  }

  async _loadNetwork() {
    let network;
    try {
      network = await this._hass.callApi("GET", "palmbus/reseau");
    } catch (err) {
      this._showError("Plan du réseau Palm Bus indisponible (l'intégration est-elle installée et à jour ?)");
      return;
    }
    const L = Leaflet;
    const lines = new Map();
    this._lineLayers = new Map();

    for (const feature of network.features || []) {
      const p = feature.properties || {};
      if (p.type === "ligne") {
        if (this._filter && !this._filter.has(String(p.ligne))) continue;
        lines.set(p.ligne, p);
        const latlngs = feature.geometry.coordinates.map(([lon, lat]) => [lat, lon]);
        // Liseré blanc sous le tracé coloré, comme sur My Bus Finder.
        const casing = L.polyline(latlngs, { color: "#ffffff", weight: 7, opacity: 0.8, interactive: false });
        const line = L.polyline(latlngs, { color: p.couleur, weight: 4, opacity: 0.9 });
        line.bindPopup(`<div class="popup-titre">${chip(p.ligne, p.couleur, p.couleur_texte)} ${esc(p.nom)}</div>`);
        line.on("click", () => this._setFocus(p.ligne));
        const group = L.layerGroup([casing, line]).addTo(this._linesLayer);
        if (!this._lineLayers.has(p.ligne)) this._lineLayers.set(p.ligne, []);
        this._lineLayers.get(p.ligne).push({ group, casing, line });
      } else if (p.type === "arret") {
        const lignes = (p.lignes || []).filter((l) => !this._filter || this._filter.has(String(l.ligne)));
        if (!lignes.length) continue;
        const [lon, lat] = feature.geometry.coordinates;
        const marker = L.circleMarker([lat, lon], {
          radius: 4.5, color: "#333", weight: 1.5, fillColor: "#fff", fillOpacity: 1,
        });
        marker.bindPopup(
          `<div class="popup-titre">${esc(p.nom)}</div>` +
          `<div class="popup-lignes">${lignes.map((l) => chip(l.ligne, l.couleur, l.couleur_texte)).join("")}</div>`
        );
        marker._palmbusLignes = lignes.map((l) => String(l.ligne));
        marker.addTo(this._stopsLayer);
      }
    }
    this._toggleStops();
    this._renderBar(lines);
  }

  _renderBar(lines) {
    const bar = this._root.getElementById("barre");
    if (!bar) return;
    bar.innerHTML = [...lines.values()]
      .map((p) => `<span class="chip" data-ligne="${esc(p.ligne)}" title="${esc(p.nom)}" style="background:${esc(p.couleur)};color:${esc(p.couleur_texte)}">${esc(p.ligne)}</span>`)
      .join("");
    bar.querySelectorAll(".chip").forEach((el) =>
      el.addEventListener("click", () => this._setFocus(el.dataset.ligne, true))
    );
  }

  _setFocus(ligne, toggle = false) {
    this._focus = toggle && this._focus === ligne ? null : ligne;
    const bar = this._root.getElementById("barre");
    if (bar) {
      bar.classList.toggle("focus", Boolean(this._focus));
      bar.querySelectorAll(".chip").forEach((el) => el.classList.toggle("actif", el.dataset.ligne === this._focus));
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
    if (toggle && bounds.length) {
      const all = bounds.reduce((acc, b) => acc.extend(b), Leaflet.latLngBounds(bounds[0].getSouthWest(), bounds[0].getNorthEast()));
      this._map.fitBounds(all, { padding: [20, 20] });
    }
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
    if (!this._map || !L) return;
    const seen = new Set();
    for (const [entityId, state] of Object.entries(this._hass.states)) {
      if (!entityId.startsWith("device_tracker.")) continue;
      const a = state.attributes;
      if (a.vehicule === undefined || a.latitude == null || !String(a.entity_picture || "").startsWith("data:image/svg")) continue;
      if (state.state === "unavailable") continue;
      const ligne = String(a.ligne ?? "");
      if (this._filter && !this._filter.has(ligne)) continue;
      seen.add(entityId);

      let bus = this._buses.get(entityId);
      if (!bus) {
        const marker = L.marker([a.latitude, a.longitude], { zIndexOffset: 1000 });
        marker.on("click", () => this._hass && this._openMoreInfo(entityId));
        bus = { marker, picture: null };
        this._buses.set(entityId, bus);
        marker.addTo(this._busLayer);
      } else {
        bus.marker.setLatLng([a.latitude, a.longitude]);
      }
      if (bus.picture !== a.entity_picture) {
        bus.picture = a.entity_picture;
        // Le centre du bus est en (60, 68) dans l'icône 120 × 120.
        bus.marker.setIcon(L.icon({ iconUrl: a.entity_picture, iconSize: [54, 54], iconAnchor: [27, 31], className: "bus-icon" }));
      }
      const dimmed = this._focus && ligne !== this._focus;
      bus.marker.setOpacity(dimmed ? 0.25 : 1);
      bus.marker.bindTooltip(
        `<div class="popup-titre">${chip(ligne, a.couleur_ligne || "#0a5aa6", "#fff")} → ${esc(a.direction || "?")}</div>` +
        `<div class="popup-ligne">Bus ${esc(a.vehicule)}` +
        (a.statut && a.arret ? ` · ${esc(a.statut)} ${esc(a.arret)}` : "") +
        (a.vitesse_kmh != null ? ` · ${Math.round(a.vitesse_kmh)} km/h` : "") + `</div>`,
        { direction: "top", offset: [0, -22] }
      );
    }
    for (const [entityId, bus] of this._buses) {
      if (!seen.has(entityId)) {
        this._busLayer.removeLayer(bus.marker);
        this._buses.delete(entityId);
      }
    }
  }

  _openMoreInfo(entityId) {
    this.dispatchEvent(new CustomEvent("hass-more-info", { detail: { entityId }, bubbles: true, composed: true }));
  }
}

if (!customElements.get("palmbus-carte")) {
  customElements.define("palmbus-carte", PalmBusCarte);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "palmbus-carte",
    name: "Palm Bus – Carte du réseau",
    description: "Tracés des lignes Palm Bus, arrêts et bus en temps réel.",
    preview: false,
  });
}
