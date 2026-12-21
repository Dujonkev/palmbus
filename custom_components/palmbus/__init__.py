"""Intégration Palm Bus (réseau de bus de la CA Cannes Pays de Lérins).

Prochains passages en temps réel à un arrêt, à partir des données GTFS /
GTFS-RT ouvertes publiées sur transport.data.gouv.fr. Aucune clé d'API
n'est nécessaire.
"""

from __future__ import annotations

import logging

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.const import Platform
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_LINE_FILTER,
    CONF_MAX_DEPARTURES,
    CONF_MODE,
    CONF_STOP_ID,
    CONF_STOP_NAME,
    CONF_MAX_STOPS,
    CONF_RADIUS,
    CONF_TRACKED_ENTITY,
    DEFAULT_MAX_DEPARTURES,
    DEFAULT_MAX_STOPS,
    DEFAULT_RADIUS,
    DOMAIN,
    MODE_NEARBY,
    MODE_VEHICLES,
)
from .coordinator import PalmBusCoordinator
from .frontend import async_register_frontend
from .gtfs_static import async_get_static_data
from .nearby import PalmBusNearbyCoordinator
from .repairs import async_clear_entry_issues
from .services import async_setup_services
from .vehicles import PalmBusVehiclesCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.EVENT,
    Platform.BUTTON,
]
VEHICLE_PLATFORMS: list[Platform] = [Platform.DEVICE_TRACKER, Platform.BUTTON]

PalmBusConfigEntry = ConfigEntry[
    PalmBusCoordinator | PalmBusNearbyCoordinator | PalmBusVehiclesCoordinator
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Enregistre la carte Palm Bus, l'API du plan du réseau et les actions."""
    async_setup_services(hass)
    try:
        await async_register_frontend(hass)
    except Exception:  # pylint: disable=broad-except
        # La carte est un plus : son absence ne doit pas empêcher les capteurs de fonctionner.
        _LOGGER.warning("Carte Palm Bus non enregistrée", exc_info=True)
    return True


def _platforms(entry: ConfigEntry) -> list[Platform]:
    return VEHICLE_PLATFORMS if entry.data.get(CONF_MODE) == MODE_VEHICLES else PLATFORMS


async def async_setup_entry(hass: HomeAssistant, entry: PalmBusConfigEntry) -> bool:
    """Initialise une entrée de configuration Palm Bus."""
    try:
        static_data = await async_get_static_data(hass)
    except (aiohttp.ClientError, TimeoutError, OSError) as err:
        raise ConfigEntryNotReady(
            "Impossible de télécharger les données GTFS statiques de Palm Bus"
        ) from err

    if entry.data.get(CONF_MODE) == MODE_VEHICLES:
        vehicles = PalmBusVehiclesCoordinator(
            hass,
            static_data,
            config_entry=entry,
            line_filter=entry.options.get(CONF_LINE_FILTER),
        )
        await vehicles.async_config_entry_first_refresh()
        entry.runtime_data = vehicles
        entry.async_on_unload(entry.add_update_listener(_async_update_listener))
        await hass.config_entries.async_forward_entry_setups(entry, VEHICLE_PLATFORMS)
        return True

    if entry.data.get(CONF_MODE) == MODE_NEARBY:
        nearby = PalmBusNearbyCoordinator(
            hass,
            static_data,
            config_entry=entry,
            tracked_entity=entry.data[CONF_TRACKED_ENTITY],
            radius=entry.options.get(CONF_RADIUS, DEFAULT_RADIUS),
            max_stops=entry.options.get(CONF_MAX_STOPS, DEFAULT_MAX_STOPS),
            max_departures=entry.options.get(CONF_MAX_DEPARTURES, DEFAULT_MAX_DEPARTURES),
        )
        await nearby.async_config_entry_first_refresh()
        nearby.async_start_tracking()
        entry.runtime_data = nearby
        entry.async_on_unload(entry.add_update_listener(_async_update_listener))
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        return True

    coordinator = PalmBusCoordinator(
        hass,
        static_data,
        config_entry=entry,
        stop_id=entry.data[CONF_STOP_ID],
        stop_name=entry.data[CONF_STOP_NAME],
        line_filter=entry.options.get(CONF_LINE_FILTER),
        max_departures=entry.options.get(CONF_MAX_DEPARTURES, DEFAULT_MAX_DEPARTURES),
    )
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: PalmBusConfigEntry) -> bool:
    """Décharge une entrée de configuration Palm Bus."""
    return await hass.config_entries.async_unload_platforms(entry, _platforms(entry))


async def async_remove_entry(hass: HomeAssistant, entry: PalmBusConfigEntry) -> None:
    """Nettoie les réparations liées à une entrée supprimée."""
    async_clear_entry_issues(hass, entry.entry_id)


async def _async_update_listener(hass: HomeAssistant, entry: PalmBusConfigEntry) -> None:
    """Recharge l'entrée quand les options (lignes suivies, nb de passages) changent."""
    await hass.config_entries.async_reload(entry.entry_id)
