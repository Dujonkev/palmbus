"""Carte Palm Bus : API du plan du réseau et carte Lovelace fournie avec l'intégration.

- `GET /api/palmbus/reseau` (authentifié) renvoie le tracé des lignes et les
  arrêts en GeoJSON, à partir du GTFS statique.
- La carte `custom:palmbus-carte` (www/palmbus-carte.js) est servie par
  l'intégration et chargée automatiquement dans l'interface : aucune
  ressource à déclarer à la main.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .gtfs_static import async_get_static_data

_LOGGER = logging.getLogger(__name__)

CARD_URL_BASE = f"/{DOMAIN}_static"
CARD_FILENAME = "palmbus-carte.js"
_REGISTERED_KEY = "frontend_registered"


class PalmBusNetworkView(HomeAssistantView):
    """Plan du réseau (lignes + arrêts) en GeoJSON."""

    url = f"/api/{DOMAIN}/reseau"
    name = f"api:{DOMAIN}:reseau"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    async def get(self, request: web.Request) -> web.Response:
        try:
            static_data = await async_get_static_data(self._hass)
            network = await static_data.async_network_geojson()
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.warning("Plan du réseau Palm Bus indisponible : %s", err)
            return self.json_message("Plan du réseau Palm Bus indisponible", status_code=503)
        return self.json(network)


class PalmBusLinesPublicView(HomeAssistantView):
    """Tracés des lignes seuls, en GeoJSON, sans authentification.

    Pour les cartes tierces (ex. Google Map Card, option `geojson_layers`) qui
    chargent une URL sans jeton. Ne contient que des données publiques
    (GTFS open data), calculées une fois et mises en cache.
    Filtre facultatif : `?lignes=A,1,2` (numéros de lignes).
    """

    url = f"/api/{DOMAIN}/lignes.geojson"
    name = f"api:{DOMAIN}:lignes"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    async def get(self, request: web.Request) -> web.Response:
        try:
            static_data = await async_get_static_data(self._hass)
            network = await static_data.async_network_geojson()
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.warning("Tracés Palm Bus indisponibles : %s", err)
            return self.json_message("Tracés Palm Bus indisponibles", status_code=503)
        wanted = {
            name.strip()
            for name in request.query.get("lignes", "").split(",")
            if name.strip()
        }
        features = []
        for feature in network["features"]:
            props = feature["properties"]
            if props.get("type") != "ligne":
                continue
            if wanted and props["ligne"] not in wanted:
                continue
            features.append(
                {
                    "type": "Feature",
                    "geometry": feature["geometry"],
                    "properties": {
                        **props,
                        # Style « simplestyle », compris par de nombreuses cartes.
                        "stroke": props["couleur"],
                        "stroke-width": 4,
                        "stroke-opacity": 0.85,
                    },
                }
            )
        response = self.json({"type": "FeatureCollection", "features": features})
        response.headers["Cache-Control"] = "public, max-age=3600"
        return response


async def async_register_frontend(hass: HomeAssistant) -> None:
    """Enregistre l'API et la carte (une seule fois, même avec plusieurs entrées)."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get(_REGISTERED_KEY):
        return
    domain_data[_REGISTERED_KEY] = True

    hass.http.register_view(PalmBusNetworkView(hass))
    hass.http.register_view(PalmBusLinesPublicView(hass))

    www = Path(__file__).parent / "www"
    try:
        from homeassistant.components.http import StaticPathConfig

        await hass.http.async_register_static_paths(
            [StaticPathConfig(CARD_URL_BASE, str(www), True)]
        )
    except ImportError:  # Home Assistant < 2024.7
        hass.http.register_static_path(CARD_URL_BASE, str(www), True)

    if "frontend" not in hass.config.components:
        _LOGGER.debug("Interface (frontend) non chargée : carte Palm Bus non ajoutée")
        return

    # Le numéro de version force le rechargement de la carte après une mise à jour.
    manifest = await hass.async_add_executor_job(
        (Path(__file__).parent / "manifest.json").read_text, "utf-8"
    )
    version = json.loads(manifest).get("version", "0")

    from homeassistant.components.frontend import add_extra_js_url

    add_extra_js_url(hass, f"{CARD_URL_BASE}/{CARD_FILENAME}?v={version}")
