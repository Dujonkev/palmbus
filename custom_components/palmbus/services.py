"""Action « palmbus.get_departures » : prochains passages renvoyés en réponse.

Pratique dans un script, une automatisation ou pour l'assistant vocal (Assist) :

    action: palmbus.get_departures
    data:
      config_entry_id: <arrêt>
      line: "2"
      limit: 3
      walk_minutes: 5
      only_reachable: true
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

from .const import (
    CONF_MODE,
    CONF_WALK_MINUTES,
    DEFAULT_WALK_MINUTES,
    DOMAIN,
    MODE_VEHICLES,
)
from .coordinator import PalmBusCoordinator, PalmBusData

SERVICE_GET_DEPARTURES = "get_departures"
ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_LINE = "line"
ATTR_LIMIT = "limit"
ATTR_WALK_MINUTES = "walk_minutes"
ATTR_ONLY_REACHABLE = "only_reachable"

SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Optional(ATTR_LINE): cv.string,
        vol.Optional(ATTR_LIMIT, default=5): vol.All(vol.Coerce(int), vol.Range(min=1, max=30)),
        vol.Optional(ATTR_WALK_MINUTES): vol.All(vol.Coerce(int), vol.Range(min=0, max=60)),
        vol.Optional(ATTR_ONLY_REACHABLE, default=False): cv.boolean,
    }
)


def _format_summary(
    stop_name: str,
    departures: list[dict[str, Any]],
    *,
    line: str | None = None,
    walk_minutes: int = 0,
    only_reachable: bool = False,
) -> str:
    """Produit un résumé naturel lisible à voix haute (Assist)."""
    line_label = f" de la ligne {line}" if line else ""
    if not departures:
        if only_reachable and walk_minutes > 0:
            return (
                f"Aucun bus{line_label} atteignable (avec {walk_minutes} min de marche) "
                f"n'est prévu prochainement à {stop_name}."
            )
        return f"Aucun bus{line_label} n'est prévu prochainement à {stop_name}."

    first = departures[0]
    mins = first["dans_minutes"]
    when_text = "à l'approche" if mins == 0 else f"dans {mins} min"
    dest = f" direction {first['direction']}" if first.get("direction") else ""
    rt_text = "" if first.get("temps_reel") else " (horaire théorique)"
    leave_text = ""
    if walk_minutes > 0 and first.get("partir_dans_minutes") is not None:
        leave = first["partir_dans_minutes"]
        leave_text = ", partir maintenant" if leave == 0 else f", partir dans {leave} min"
    parts = [
        f"À {stop_name}, prochain bus ligne {first['ligne']}{dest} {when_text}{leave_text}{rt_text}."
    ]
    if len(departures) > 1:
        nxt = departures[1]
        nxt_mins = nxt["dans_minutes"]
        nxt_when = "à l'approche" if nxt_mins == 0 else f"dans {nxt_mins} min"
        parts.append(f"Suivant : ligne {nxt['ligne']} {nxt_when}.")
    return " ".join(parts)


def build_departures_response(
    stop_name: str,
    data: PalmBusData | None,
    *,
    line: str | None = None,
    limit: int = 5,
    walk_minutes: int = 0,
    only_reachable: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Construit la réponse de l'action `palmbus.get_departures`."""
    if data is None:
        return {
            "arret": stop_name,
            "temps_reel_disponible": False,
            "passages": [],
            "summary": _format_summary(
                stop_name,
                [],
                line=line,
                walk_minutes=walk_minutes,
                only_reachable=only_reachable,
            ),
        }

    now = now or datetime.now(UTC)
    departures: list[dict[str, Any]] = []
    for dep in data.all_departures:
        if line and dep.line.lower() != line.lower():
            continue
        dans_minutes = max(0, math.floor((dep.estimated - now).total_seconds() / 60))
        if only_reachable and dans_minutes < walk_minutes:
            continue
        item: dict[str, Any] = {
            "ligne": dep.line,
            "direction": dep.headsign,
            "horaire_theorique": dep.scheduled.isoformat() if dep.scheduled else None,
            "horaire_estime": dep.estimated.isoformat(),
            "dans_minutes": dans_minutes,
            "temps_reel": dep.realtime,
            "retard_minutes": dep.delay_minutes,
            "bus": dep.vehicle,
        }
        if walk_minutes > 0:
            reachable = dans_minutes >= walk_minutes
            item["atteignable"] = reachable
            item["partir_dans_minutes"] = dans_minutes - walk_minutes if reachable else None
        if dep.stop_name is not None:
            item["arret"] = dep.stop_name
            item["distance_m"] = dep.stop_distance
        departures.append(item)
        if len(departures) >= limit:
            break

    return {
        "arret": stop_name,
        "temps_reel_disponible": data.realtime_available,
        "passages": departures,
        "summary": _format_summary(
            stop_name,
            departures,
            line=line,
            walk_minutes=walk_minutes,
            only_reachable=only_reachable,
        ),
    }


def async_setup_services(hass: HomeAssistant) -> None:
    """Enregistre les actions de l'intégration."""

    async def _get_departures(call: ServiceCall) -> ServiceResponse:
        entry = hass.config_entries.async_get_entry(call.data[ATTR_CONFIG_ENTRY_ID])
        if entry is None or entry.domain != DOMAIN:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="entry_not_found"
            )
        if entry.data.get(CONF_MODE) == MODE_VEHICLES:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_a_stop")
        if entry.state is not ConfigEntryState.LOADED:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="entry_not_loaded"
            )
        coordinator: PalmBusCoordinator = entry.runtime_data
        only_reachable = bool(call.data.get(ATTR_ONLY_REACHABLE, False))
        if ATTR_WALK_MINUTES in call.data:
            walk_minutes = int(call.data[ATTR_WALK_MINUTES])
        elif only_reachable:
            walk_minutes = int(entry.options.get(CONF_WALK_MINUTES, DEFAULT_WALK_MINUTES))
        else:
            walk_minutes = 0
        return build_departures_response(
            coordinator.stop_name,
            coordinator.data,
            line=call.data.get(ATTR_LINE),
            limit=int(call.data[ATTR_LIMIT]),
            walk_minutes=walk_minutes,
            only_reachable=only_reachable,
        )

    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_DEPARTURES,
        _get_departures,
        schema=SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
