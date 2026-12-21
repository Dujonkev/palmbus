"""Bouton de diagnostic Palm Bus : forcer le rechargement du GTFS statique."""

from __future__ import annotations

import aiohttp

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import PalmBusConfigEntry
from .const import DOMAIN, MANUFACTURER
from .coordinator import PalmBusCoordinator
from .gtfs_static import async_get_static_data
from .sensor import _device_info
from .vehicles import PalmBusVehiclesCoordinator

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PalmBusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Crée le bouton de rechargement GTFS statique."""
    async_add_entities([PalmBusRefreshGtfsButton(entry.runtime_data, entry)])


class PalmBusRefreshGtfsButton(ButtonEntity):
    """Force le téléchargement immédiat du fichier GTFS statique Palm Bus."""

    _attr_has_entity_name = True
    _attr_translation_key = "refresh_gtfs"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: PalmBusCoordinator | PalmBusVehiclesCoordinator,
        entry: PalmBusConfigEntry,
    ) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{entry.entry_id}_refresh_gtfs"
        if isinstance(coordinator, PalmBusCoordinator):
            self._attr_device_info = _device_info(coordinator)
        else:
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, "vehicles")},
                name="Palm Bus – Bus en temps réel",
                manufacturer=MANUFACTURER,
                entry_type=DeviceEntryType.SERVICE,
                configuration_url="https://palmdeplacements.fr/",
            )

    async def async_press(self) -> None:
        """Recharge le GTFS statique puis rafraîchit le coordinateur."""
        try:
            await async_get_static_data(self.hass, force_refresh=True, raise_on_error=True)
        except (aiohttp.ClientError, TimeoutError, OSError) as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="gtfs_refresh_failed",
            ) from err
        await self._coordinator.async_request_refresh()
