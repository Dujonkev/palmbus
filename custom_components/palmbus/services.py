"""Action « palmbus.get_departures » : prochains passages renvoyés en réponse.

Pratique dans un script, une automatisation ou pour l'assistant vocal :

    action: palmbus.get_departures
    data:
      config_entry_id: <arrêt>
      line: "2"
      limit: 3
    response_variable: passages
"""

from __future__ import annotations

from datetime import UTC, datetime
import math
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .const import CONF_MODE, DOMAIN, MODE_VEHICLES
from .coordinator import PalmBusCoordinator

SERVICE_GET_DEPARTURES = "get_departures"
ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_LINE = "line"
ATTR_LIMIT = "limit"

SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Optional(ATTR_LINE): cv.string,
        vol.Optional(ATTR_LIMIT, default=5): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=30)
        ),
    }
)


def async_setup_services(hass: HomeAssistant) -> None:
    """Enregistre les actions de l'intégration."""

    async def _get_departures(call: ServiceCall) -> ServiceResponse:
        entry = hass.config_entries.async_get_entry(call.data[ATTR_CONFIG_ENTRY_ID])
        if entry is None or entry.domain != DOMAIN:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="entry_not_found"
            )
        if entry.data.get(CONF_MODE) == MODE_VEHICLES:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="not_a_stop"
            )
        if entry.state is not ConfigEntryState.LOADED:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="entry_not_loaded"
            )
        coordinator: PalmBusCoordinator = entry.runtime_data
        line = call.data.get(ATTR_LINE)
        now = datetime.now(UTC)
        departures: list[dict[str, Any]] = []
        for dep in coordinator.data.all_departures:
            if line and dep.line.lower() != line.lower():
                continue
            departures.append(
                {
                    "ligne": dep.line,
                    "direction": dep.headsign,
                    "horaire_theorique": dep.scheduled.isoformat() if dep.scheduled else None,
                    "horaire_estime": dep.estimated.isoformat(),
                    "dans_minutes": max(
                        0, math.floor((dep.estimated - now).total_seconds() / 60)
                    ),
                    "temps_reel": dep.realtime,
                    "retard_minutes": dep.delay_minutes,
                    "bus": dep.vehicle,
                    **(
                        {"arret": dep.stop_name, "distance_m": dep.stop_distance}
                        if dep.stop_name is not None
                        else {}
                    ),
                }
            )
            if len(departures) >= call.data[ATTR_LIMIT]:
                break
        return {
            "arret": coordinator.stop_name,
            "temps_reel_disponible": coordinator.data.realtime_available,
            "passages": departures,
        }

    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_DEPARTURES,
        _get_departures,
        schema=SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
