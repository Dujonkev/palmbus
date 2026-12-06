"""Mode « arrêts autour de moi »."""
from __future__ import annotations

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.palmbus.const import DOMAIN
from custom_components.palmbus.nearby import distance_m, find_nearby_stops
from custom_components.palmbus.gtfs_static import GtfsStaticData, StopInfo

from .conftest import NOW
from .test_init import mock_feeds  # noqa: F401  (fixture)

# À ~110 m de « Hôtel de Ville » (S1), à ~800 m de la gare (S0).
NEAR_S1 = {"latitude": 43.5520, "longitude": 7.0100}


def test_distance() -> None:
    assert round(distance_m(43.55, 7.0, 43.56, 7.0)) == 1112


def test_find_nearby_groups_platforms() -> None:
    data = GtfsStaticData(
        stops={
            "A1": StopInfo("A1", "Moulin", 43.5500, 7.0000),
            "A2": StopInfo("A2", "Moulin", 43.5501, 7.0001),
            "B": StopInfo("B", "Saint Jean", 43.5520, 7.0000),
            "C": StopInfo("C", "Loin", 43.6000, 7.0000),
            "D": StopInfo("D", "Sans position"),
        }
    )
    stops = find_nearby_stops(data, 43.5500, 7.0000, 400, 5)
    assert [s.name for s in stops] == ["Moulin", "Saint Jean"]
    assert sorted(stops[0].stop_ids) == ["A1", "A2"]
    assert stops[0].distance == 0
    assert len(find_nearby_stops(data, 43.5500, 7.0000, 400, 1)) == 1


def _entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Palm Bus autour de Kévin",
        unique_id="nearby_person.kevin",
        data={"mode": "nearby", "tracked_entity": "person.kevin"},
        options={"radius": 400, "max_stops": 2, "max_departures": 5},
    )


def _sensor(hass: HomeAssistant, entry: MockConfigEntry, key: str):
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_{key}"
    )
    assert entity_id, key
    return hass.states.get(entity_id)


async def test_nearby_departures_follow_position(
    hass: HomeAssistant, mock_feeds, freezer  # noqa: F811
) -> None:
    freezer.move_to(NOW)
    hass.states.async_set("person.kevin", "not_home", NEAR_S1)
    entry = _entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    nearest = _sensor(hass, entry, "nearest_stop")
    assert nearest.state == "Hôtel de Ville"
    assert nearest.attributes["distance_arret_m"] == 111

    nxt = _sensor(hass, entry, "next_departure")
    # Passage temps réel de T1 à Hôtel de Ville (08:08 au lieu de 08:05).
    assert nxt.state == "2026-11-25T07:08:00+00:00"
    assert nxt.attributes["nom_arret"] == "Hôtel de Ville"
    assert nxt.attributes["distance_arret_m"] == 111

    response = await hass.services.async_call(
        DOMAIN,
        "get_departures",
        {"config_entry_id": entry.entry_id, "limit": 1},
        blocking=True,
        return_response=True,
    )
    assert response["passages"][0]["arret"] == "Hôtel de Ville"

    # Kévin part loin de tout arrêt : plus aucun arrêt dans le rayon.
    hass.states.async_set("person.kevin", "not_home", {"latitude": 44.0, "longitude": 7.5})
    await hass.async_block_till_done()
    freezer.tick(15)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert _sensor(hass, entry, "nearest_stop").state == "unknown"
    assert _sensor(hass, entry, "next_departure").state == "unknown"


async def test_nearby_without_position(hass: HomeAssistant, mock_feeds, freezer) -> None:  # noqa: F811
    """Position inconnue : l'entrée se charge quand même, sans passage."""
    freezer.move_to(NOW)
    hass.states.async_set("person.kevin", "unknown", {})
    entry = _entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    nearest = _sensor(hass, entry, "nearest_stop")
    assert nearest.state == "unknown"
    assert nearest.attributes["position_connue"] is False


async def test_config_flow_nearby(hass: HomeAssistant, mock_feeds) -> None:  # noqa: F811
    from unittest.mock import patch

    from homeassistant import config_entries
    from homeassistant.data_entry_flow import FlowResultType

    hass.states.async_set("person.kevin", "home", {"friendly_name": "Kévin", **NEAR_S1})
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "nearby"}
    )
    assert result["step_id"] == "nearby"
    with patch("custom_components.palmbus.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"tracked_entity": "person.kevin", "radius": 500, "max_stops": 3},
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Palm Bus autour de Kévin"
    assert result["data"] == {"mode": "nearby", "tracked_entity": "person.kevin"}
    assert result["options"]["radius"] == 500
