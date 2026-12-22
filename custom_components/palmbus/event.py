"""Événement Palm Bus : une nouvelle perturbation apparaît sur une ligne suivie."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import PalmBusConfigEntry
from .coordinator import Alert, PalmBusCoordinator
from .sensor import _device_info

PARALLEL_UPDATES = 0

EVENT_NEW_ALERT = "nouvelle_perturbation"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: PalmBusConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Crée l'entité événement de l'arrêt."""
    async_add_entities([PalmBusAlertEvent(entry.runtime_data, entry)])


def _key(alert: Alert) -> tuple[tuple[str, ...], str]:
    routes = alert.route_ids or ((alert.route_id,) if alert.route_id else ())
    return routes, alert.header


class PalmBusAlertEvent(CoordinatorEntity[PalmBusCoordinator], EventEntity):
    """Se déclenche une fois par nouvelle perturbation (pas au démarrage)."""

    _attr_has_entity_name = True
    _attr_translation_key = "new_alert"
    _attr_event_types = [EVENT_NEW_ALERT]

    def __init__(self, coordinator: PalmBusCoordinator, entry: PalmBusConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_new_alert"
        self._attr_device_info = _device_info(coordinator)
        data = coordinator.data
        # Les perturbations déjà en cours au démarrage ne déclenchent rien.
        self._seen: set[tuple[tuple[str, ...], str]] = (
            {_key(a) for a in data.alerts} if data else set()
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        data = self.coordinator.data
        if data is None:
            return
        current = {_key(a): a for a in data.alerts}
        for key, alert in current.items():
            if key not in self._seen:
                self._trigger_event(
                    EVENT_NEW_ALERT,
                    {
                        "ligne": alert.line,
                        "lignes": list(alert.lines)
                        if alert.lines
                        else ([alert.line] if alert.line else []),
                        "titre": alert.header,
                        "description": alert.description,
                    },
                )
        # On oublie les perturbations terminées : si elles reviennent, on prévient.
        self._seen = set(current)
        self.async_write_ha_state()
