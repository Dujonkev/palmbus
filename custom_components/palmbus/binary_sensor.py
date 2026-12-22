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
from .const import (
    ATTR_ESTIMATED_TIME,
    ATTR_HEADSIGN,
    ATTR_LINE,
    ATTR_LINES,
    CONF_MODE,
    CONF_WALK_MINUTES,
    DEFAULT_WALK_MINUTES,
    MODE_NEARBY,
)
from .coordinator import PalmBusCoordinator
from .sensor import _device_info, _minutes_until, reachable_departure

PARALLEL_UPDATES = 0

# « C'est le moment de partir » s'allume quand il reste au plus ce nombre de minutes.
LEAVE_NOW_MINUTES = 2


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PalmBusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Crée les capteurs binaires pour cette entrée de configuration."""
    coordinator: PalmBusCoordinator = entry.runtime_data
    entities: list[BinarySensorEntity] = [
        PalmBusRealtimeAvailableBinarySensor(coordinator, entry),
        PalmBusDisruptionActiveBinarySensor(coordinator, entry),
    ]
    if entry.data.get(CONF_MODE) != MODE_NEARBY:
        entities.append(PalmBusTimeToLeaveBinarySensor(coordinator, entry))
    async_add_entities(entities)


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


class PalmBusTimeToLeaveBinarySensor(_PalmBusBinarySensor):
    """Allumé quand il faut partir maintenant pour attraper le prochain bus."""

    _attr_translation_key = "time_to_leave"

    def __init__(self, coordinator: PalmBusCoordinator, entry: PalmBusConfigEntry) -> None:
        super().__init__(coordinator, entry, "time_to_leave")
        self._walk = int(entry.options.get(CONF_WALK_MINUTES, DEFAULT_WALK_MINUTES))

    @property
    def is_on(self) -> bool:
        dep = reachable_departure(self.coordinator, self._walk)
        return dep is not None and _minutes_until(dep.estimated) - self._walk <= LEAVE_NOW_MINUTES

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        dep = reachable_departure(self.coordinator, self._walk)
        if dep is None:
            return {}
        return {
            ATTR_LINE: dep.line,
            ATTR_HEADSIGN: dep.headsign,
            ATTR_ESTIMATED_TIME: dep.estimated.isoformat(),
        }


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
