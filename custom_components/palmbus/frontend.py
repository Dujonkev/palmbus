"""Carte Palm Bus : API du plan du réseau, départs en direct et carte Lovelace.

- `GET /api/palmbus/reseau` (authentifié) renvoie le tracé des lignes et les
  arrêts en GeoJSON (octets pré-sérialisés en cache).
- `GET /api/palmbus/lignes.geojson` (public, cache pré-sérialisé) renvoie les
  tracés seuls pour les cartes tierces, sans déclencher de téléchargement GTFS à froid.
- `GET /api/palmbus/arret/{stop_id}` (authentifié) renvoie les prochains passages
  en direct d'un arrêt cliqué sur la carte.
- `GET /api/palmbus/perturbations` (authentifié) renvoie les perturbations actives
  du réseau (filtrées par période active) pour la bannière de la carte.
- La carte `custom:palmbus-carte` (www/palmbus-carte.js) et Leaflet 1.9.4 local
  (www/vendor/) sont servis par l'intégration et chargés automatiquement.
"""

from __future__ import annotations

from datetime import UTC, datetime
import json
import logging
import math
from pathlib import Path

from aiohttp import web

from homeassistant.components.http import HomeAssistantView, StaticPathConfig
from homeassistant.core import HomeAssistant

from .const import (
    DEFAULT_ROUTE_COLOR,
    DEFAULT_ROUTE_TEXT_COLOR,
    DOMAIN,
    GTFS_RT_ALERTS_URL,
    GTFS_RT_TRIP_UPDATES_URL,
    GTFS_RT_VEHICLE_POSITIONS_URL,
    sanitize_hex_color,
)
from .coordinator import (
    _vehicles_from_positions,
    _vehicles_from_trip_updates,
    build_stop_departures,
    extract_active_alerts,
)
from .feeds import async_get_feed
from .gtfs_static import async_get_static_data, get_cached_static_data

_LOGGER = logging.getLogger(__name__)

CARD_URL_BASE = f"/{DOMAIN}_static"
CARD_FILENAME = "palmbus-carte.js"
BOARD_FILENAME = "palmbus-horaires-card.js"
_REGISTERED_KEY = "frontend_registered"
_MAX_STOP_POPUP_DEPARTURES = 6


class PalmBusNetworkView(HomeAssistantView):
    """Plan du réseau (lignes + arrêts) en GeoJSON pré-sérialisé."""

    url = f"/api/{DOMAIN}/reseau"
    name = f"api:{DOMAIN}:reseau"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    async def get(self, request: web.Request) -> web.Response:
        try:
            static_data = await async_get_static_data(self._hass)
            payload = await static_data.async_network_geojson_bytes()
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.warning("Plan du réseau Palm Bus indisponible : %s", err)
            return self.json_message("Plan du réseau Palm Bus indisponible", status_code=503)
        return web.Response(
            body=payload,
            content_type="application/json",
            headers={"Cache-Control": "private, max-age=3600"},
        )


class PalmBusLinesPublicView(HomeAssistantView):
    """Tracés des lignes seuls, en GeoJSON, sans authentification.

    Pour les cartes tierces (ex. Google Map Card, option `geojson_layers`) qui
    chargent une URL sans jeton. Ne contient que des données publiques
    (GTFS open data), pré-sérialisées en cache. Ne déclenche jamais de
    téléchargement GTFS à froid : renvoie 503 tant que le cache statique n'est
    pas encore initialisé par une entrée Palm Bus.
    Filtre facultatif : `?lignes=A,1,2` (numéros de lignes).
    """

    url = f"/api/{DOMAIN}/lignes.geojson"
    name = f"api:{DOMAIN}:lignes"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    async def get(self, request: web.Request) -> web.Response:
        static_data = get_cached_static_data(self._hass)
        if static_data is None:
            return self.json_message("Données Palm Bus non initialisées", status_code=503)
        wanted = {
            name.strip() for name in request.query.get("lignes", "").split(",") if name.strip()
        }
        try:
            payload = await static_data.async_public_lines_bytes(wanted or None)
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.warning("Tracés Palm Bus indisponibles : %s", err)
            return self.json_message("Tracés Palm Bus indisponibles", status_code=503)
        return web.Response(
            body=payload,
            content_type="application/json",
            headers={"Cache-Control": "public, max-age=3600"},
        )


class PalmBusStopDeparturesView(HomeAssistantView):
    """Prochains passages en direct pour un arrêt cliqué sur la carte."""

    url = f"/api/{DOMAIN}/arret/{{stop_id}}"
    name = f"api:{DOMAIN}:arret"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    async def get(self, request: web.Request, stop_id: str) -> web.Response:
        try:
            static_data = await async_get_static_data(self._hass)
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.warning("Données Palm Bus indisponibles : %s", err)
            return self.json_message("Données Palm Bus indisponibles", status_code=503)

        stop = static_data.stops.get(stop_id)
        if stop is None:
            return self.json_message("Arrêt inconnu", status_code=404)

        try:
            await static_data.async_load_stop_times(stop_id)
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.warning("Horaires de l'arrêt %s indisponibles : %s", stop_id, err)
            return self.json_message("Horaires indisponibles", status_code=503)

        trip_feed = None
        try:
            trip_feed = await async_get_feed(self._hass, GTFS_RT_TRIP_UPDATES_URL)
        except Exception:  # pylint: disable=broad-except
            _LOGGER.debug("Flux temps réel indisponible pour /arret/%s", stop_id, exc_info=True)

        vehicles = {}
        if trip_feed is not None:
            vehicles.update(_vehicles_from_trip_updates(trip_feed))
        try:
            positions = await async_get_feed(self._hass, GTFS_RT_VEHICLE_POSITIONS_URL)
            vehicles.update(_vehicles_from_positions(positions, vehicles))
        except Exception:  # pylint: disable=broad-except
            _LOGGER.debug("Flux positions indisponible pour /arret/%s", stop_id, exc_info=True)

        now = datetime.now(UTC)
        departures = build_stop_departures(
            static_data, stop_id, trip_feed, vehicles=vehicles, now=now
        )[:_MAX_STOP_POPUP_DEPARTURES]

        passages = []
        for dep in departures:
            route = static_data.route_info(dep.route_id) if dep.route_id else None
            passages.append(
                {
                    "ligne": dep.line,
                    "direction": dep.headsign,
                    "couleur": sanitize_hex_color(
                        route.color if route else dep.color, DEFAULT_ROUTE_COLOR
                    ),
                    "couleur_texte": sanitize_hex_color(
                        route.text_color if route else None, DEFAULT_ROUTE_TEXT_COLOR
                    ),
                    "horaire_estime": dep.estimated.isoformat(),
                    "dans_minutes": max(0, math.floor((dep.estimated - now).total_seconds() / 60)),
                    "temps_reel": dep.realtime,
                    "retard_minutes": dep.delay_minutes,
                    "bus": dep.vehicle,
                }
            )

        return self.json(
            {
                "stop_id": stop_id,
                "nom": stop.name,
                "temps_reel_disponible": trip_feed is not None,
                "passages": passages,
            }
        )


class PalmBusAlertsView(HomeAssistantView):
    """Perturbations actives du réseau (pour la bannière de la carte)."""

    url = f"/api/{DOMAIN}/perturbations"
    name = f"api:{DOMAIN}:perturbations"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    async def get(self, request: web.Request) -> web.Response:
        try:
            static_data = await async_get_static_data(self._hass)
            alert_feed = await async_get_feed(self._hass, GTFS_RT_ALERTS_URL)
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.debug("Perturbations Palm Bus indisponibles : %s", err)
            return self.json({"perturbations": []})

        alerts = extract_active_alerts(static_data, alert_feed)
        return self.json(
            {
                "perturbations": [
                    {
                        "ligne": alert.line,
                        "lignes": list(alert.lines),
                        "titre": alert.header,
                        "description": alert.description,
                    }
                    for alert in alerts
                ]
            }
        )


async def async_register_frontend(hass: HomeAssistant) -> None:
    """Enregistre l'API et la carte (une seule fois, même avec plusieurs entrées)."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get(_REGISTERED_KEY):
        return
    domain_data[_REGISTERED_KEY] = True

    hass.http.register_view(PalmBusNetworkView(hass))
    hass.http.register_view(PalmBusLinesPublicView(hass))
    hass.http.register_view(PalmBusStopDeparturesView(hass))
    hass.http.register_view(PalmBusAlertsView(hass))

    www = Path(__file__).parent / "www"
    await hass.http.async_register_static_paths([StaticPathConfig(CARD_URL_BASE, str(www), True)])

    if "frontend" not in hass.config.components:
        _LOGGER.debug("Interface (frontend) non chargée : carte Palm Bus non ajoutée")
        return

    # Le numéro de version force le rechargement de la carte après une mise à jour.
    manifest = await hass.async_add_executor_job(
        (Path(__file__).parent / "manifest.json").read_text, "utf-8"
    )
    version = json.loads(manifest).get("version", "0")

    from homeassistant.components.frontend import add_extra_js_url

    for filename in (CARD_FILENAME, BOARD_FILENAME):
        add_extra_js_url(hass, f"{CARD_URL_BASE}/{filename}?v={version}")
