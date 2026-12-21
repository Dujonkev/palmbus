"""Capteurs binaires Palm Bus : disponibilité temps réel et perturbations actives."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import PalmBusConfigEntry
from .const import ATTR_LINES
from .coordinator import PalmBusCoordinator
from .sensor import _device_info

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PalmBusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Crée les capteurs binaires pour cette entrée de configuration."""
    coordinator: PalmBusCoordinator = entry.runtime_data
    async_add_entities(
        [
            PalmBusRealtimeAvailableBinarySensor(coordinator, entry),
            PalmBusDisruptionActiveBinarySensor(coordinator, entry),
        ]
    )


class _PalmBusBinarySensor(CoordinatorEntity[PalmBusCoordinator], BinarySensorEntity):
    """Base commune des capteurs binaires Palm Bus."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: PalmBusCoordinator, entry: PalmBusConfigEntry, key: str
    ) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = _device_info(coordinator)

    @property
    def available(self) -> bool:
        return self.coordinator.last_update_success


class PalmBusRealtimeAvailableBinarySensor(_PalmBusBinarySensor):
    """Indique si les horaires temps réel GTFS-RT sont disponibles."""

    _attr_translation_key = "realtime_available"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: PalmBusCoordinator, entry: PalmBusConfigEntry) -> None:
        super().__init__(coordinator, entry, "realtime_available")

    @property
    def is_on(self) -> bool | None:
        data = self.coordinator.data
        return data.realtime_available if data is not None else None


class PalmBusDisruptionActiveBinarySensor(_PalmBusBinarySensor):
    """Indique si au moins une perturbation active touche l'arrêt ou les lignes suivies."""

    _attr_translation_key = "disruption_active"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator: PalmBusCoordinator, entry: PalmBusConfigEntry) -> None:
        super().__init__(coordinator, entry, "disruption_active")

    @property
    def is_on(self) -> bool | None:
        data = self.coordinator.data
        return bool(data.alerts) if data is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.coordinator.data
        if data is None:
            return {}
        affected_lines = sorted(
            {
                line
                for alert in data.alerts
                for line in (alert.lines or ((alert.line,) if alert.line else ()))
            }
        )
        return {
            ATTR_LINES: affected_lines,
            "nombre_perturbations": len(data.alerts),
        }
