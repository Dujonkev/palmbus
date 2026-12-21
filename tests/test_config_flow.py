"""Tests du config flow (ajout d'un arrêt)."""

from __future__ import annotations

from unittest.mock import patch

import aiohttp

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.palmbus.const import DOMAIN, STATIC_GTFS_URL

from .conftest import build_gtfs_zip


async def test_add_stop(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(STATIC_GTFS_URL, content=build_gtfs_zip())

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.MENU

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "search"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"query": "hotel de"}
    )
    assert result["step_id"] == "stop"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"stop_id": "S1"})
    assert result["step_id"] == "lines"

    with patch("custom_components.palmbus.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"line_filter": ["R2"], "max_departures": 3}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["stop_id"] == "S1"
    assert result["data"]["available_lines"] == [
        {"route_id": "R2", "short_name": "2"},
        {"route_id": "R21", "short_name": "21"},
    ]
    assert result["options"] == {"line_filter": ["R2"], "max_departures": 3}


async def test_no_stop_found(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(STATIC_GTFS_URL, content=build_gtfs_zip())
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "search"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"query": "zzz"})
    assert result["errors"] == {"base": "no_stops_found"}


async def test_search_cannot_connect(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(STATIC_GTFS_URL, exc=aiohttp.ClientError())
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "search"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"query": "hotel"})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_search_unexpected_error(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "search"}
    )
    with patch(
        "custom_components.palmbus.config_flow.async_get_static_data",
        side_effect=RuntimeError("boom"),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"query": "hotel"}
        )
    assert result["errors"] == {"base": "unknown"}


async def test_stop_already_configured(hass: HomeAssistant, aioclient_mock) -> None:
    MockConfigEntry(domain=DOMAIN, unique_id="S1", data={"stop_id": "S1"}).add_to_hass(hass)
    aioclient_mock.get(STATIC_GTFS_URL, content=build_gtfs_zip())
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "search"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"query": "hotel de"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"stop_id": "S1"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_add_all_lines_means_no_filter(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(STATIC_GTFS_URL, content=build_gtfs_zip())
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "search"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"query": "hotel de"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"stop_id": "S1"})
    with patch("custom_components.palmbus.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"line_filter": ["R2", "R21"]}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"]["line_filter"] is None


async def test_add_vehicles_map(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(STATIC_GTFS_URL, content=build_gtfs_zip())
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "vehicles"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "vehicles"

    with patch("custom_components.palmbus.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"line_filter": ["R21"]}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["mode"] == "vehicles"
    assert result["options"] == {"line_filter": ["R21"]}

    # Une seule carte des bus possible.
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "vehicles"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_vehicles_cannot_connect(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(STATIC_GTFS_URL, exc=aiohttp.ClientError())
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "vehicles"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"


_LINES = [{"route_id": "R2", "short_name": "2"}, {"route_id": "R21", "short_name": "21"}]


async def test_options_flow_stop(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="S1",
        data={"stop_id": "S1", "stop_name": "Hôtel de Ville", "available_lines": _LINES},
        options={"line_filter": None, "max_departures": 5},
    )
    entry.add_to_hass(hass)
    with patch("custom_components.palmbus.async_setup_entry", return_value=True):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"line_filter": ["R2"], "max_departures": 2}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {"line_filter": ["R2"], "max_departures": 2, "walk_minutes": 0}


async def test_options_flow_vehicles(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="palmbus_vehicles",
        data={"mode": "vehicles", "available_lines": _LINES},
        options={"line_filter": ["R2"]},
    )
    entry.add_to_hass(hass)
    with patch("custom_components.palmbus.async_setup_entry", return_value=True):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"line_filter": ["R2", "R21"]}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {"line_filter": None}


async def _reconfigure(hass: HomeAssistant, entry: MockConfigEntry):
    return await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id},
    )


async def test_reconfigure_stop_keeps_entry_and_device(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(STATIC_GTFS_URL, content=build_gtfs_zip())
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="ANCIEN",
        title="Ancien arrêt",
        data={"stop_id": "ANCIEN", "stop_name": "Ancien arrêt", "available_lines": []},
        options={"walk_minutes": 7},
    )
    entry.add_to_hass(hass)
    registry = dr.async_get(hass)
    device = registry.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, "ANCIEN")}
    )

    with patch("custom_components.palmbus.async_setup_entry", return_value=True) as setup:
        result = await _reconfigure(hass, entry)
        assert result["step_id"] == "search"
        flow_id = result["flow_id"]
        await hass.config_entries.flow.async_configure(flow_id, {"query": "hotel de"})
        await hass.config_entries.flow.async_configure(flow_id, {"stop_id": "S1"})
        result = await hass.config_entries.flow.async_configure(
            flow_id, {"line_filter": ["R2"], "max_departures": 3}
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert hass.config_entries.async_entries(DOMAIN) == [entry]
    assert entry.unique_id == entry.data["stop_id"] == "S1"
    assert entry.title == entry.data["stop_name"]
    assert entry.options == {"line_filter": ["R2"], "max_departures": 3}
    assert registry.async_get(device.id).identifiers == {(DOMAIN, "S1")}
    assert setup.call_count == 1


async def test_reconfigure_nearby(hass: HomeAssistant) -> None:
    hass.states.async_set("person.b", "home", {"friendly_name": "B"})
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="nearby_person.a",
        data={"mode": "nearby", "tracked_entity": "person.a"},
        options={"radius": 600},
    )
    entry.add_to_hass(hass)
    with patch("custom_components.palmbus.async_setup_entry", return_value=True):
        result = await _reconfigure(hass, entry)
        assert result["step_id"] == "reconfigure_nearby"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"tracked_entity": "person.b"}
        )
        await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {"mode": "nearby", "tracked_entity": "person.b"}
    assert entry.options == {"radius": 600}
    assert entry.title == "Palm Bus autour de B"


async def test_reconfigure_vehicles_points_to_options(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id="vehicles", data={"mode": "vehicles"})
    entry.add_to_hass(hass)
    result = await _reconfigure(hass, entry)
    assert result["reason"] == "use_options"
