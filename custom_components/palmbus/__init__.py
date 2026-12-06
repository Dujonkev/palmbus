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
    DEFAULT_MAX_DEPARTURES,
    DOMAIN,
    MODE_VEHICLES,
)
from .coordinator import PalmBusCoordinator
from .frontend import async_register_frontend
from .gtfs_static import async_get_static_data
from .services import async_setup_services
from .vehicles import PalmBusVehiclesCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR]
VEHICLE_PLATFORMS: list[Platform] = [Platform.DEVICE_TRACKER]

PalmBusConfigEntry = ConfigEntry[PalmBusCoordinator | PalmBusVehiclesCoordinator]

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


async def _async_update_listener(hass: HomeAssistant, entry: PalmBusConfigEntry) -> None:
    """Recharge l'entrée quand les options (lignes suivies, nb de passages) changent."""
    await hass.config_entries.async_reload(entry.entry_id)
