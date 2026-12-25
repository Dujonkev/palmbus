"""Tests d'installation complète : capteurs, carte des bus, diagnostics."""

from __future__ import annotations

from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.palmbus.diagnostics import async_get_config_entry_diagnostics
from custom_components.palmbus.const import (
    DOMAIN,
    GTFS_RT_ALERTS_URL,
    GTFS_RT_TRIP_UPDATES_URL,
    GTFS_RT_VEHICLE_POSITIONS_URL,
    STATIC_GTFS_URL,
)

from .conftest import NOW, build_gtfs_zip, empty_feed, vehicle_feed

LINES = [{"route_id": "R2", "short_name": "2"}, {"route_id": "R21", "short_name": "21"}]


@pytest.fixture
def mock_feeds(aioclient_mock, trip_feed):
    aioclient_mock.get(STATIC_GTFS_URL, content=build_gtfs_zip())
    aioclient_mock.get(
        GTFS_RT_TRIP_UPDATES_URL,
        content=trip_feed(
            {
                "trip_id": "T1",
                "updates": [
                    {"stop_id": "S1", "seq": 2, "time": "2026-11-25T07:08:00+00:00", "delay": 180}
                ],
            }
        ),
    )
    aioclient_mock.get(GTFS_RT_ALERTS_URL, content=empty_feed())
    aioclient_mock.get(
        GTFS_RT_VEHICLE_POSITIONS_URL,
        content=vehicle_feed({"id": "427", "trip_id": "T1", "lat": 43.553, "lon": 7.02}),
    )
    return aioclient_mock


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _stop_entry(options: dict | None = None) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Hôtel de Ville",
        unique_id="S1",
        data={"stop_id": "S1", "stop_name": "Hôtel de Ville", "available_lines": LINES},
        options=options or {"line_filter": None, "max_departures": 5},
    )


def _entity_id(hass: HomeAssistant, unique_id: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, unique_id)
    assert entity_id, unique_id
    return entity_id


async def test_stop_sensors(hass: HomeAssistant, mock_feeds, freezer) -> None:
    freezer.move_to(NOW)
    entry = _stop_entry()
    await _setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED

    nxt = hass.states.get(_entity_id(hass, f"{entry.entry_id}_next_departure"))
    assert nxt.state == "2026-11-25T07:08:00+00:00"
    assert nxt.attributes["ligne"] == "2"
    assert nxt.attributes["retard_minutes"] == 3
    assert nxt.attributes["horaire_theorique"] == "2026-11-25T07:05:00+00:00"
    assert nxt.attributes["dans_minutes"] == 8
    assert nxt.attributes["bus"] == "427"
    assert nxt.attributes["latitude_bus"] == pytest.approx(43.553)
    passages = nxt.attributes["prochains_passages"]
    assert [p["temps_reel"] for p in passages[:2]] == [True, False]

    minutes = hass.states.get(_entity_id(hass, f"{entry.entry_id}_minutes_until"))
    assert minutes.state == "8"
    assert minutes.attributes["unit_of_measurement"] == "min"

    line_21 = hass.states.get(_entity_id(hass, f"{entry.entry_id}_line_R21"))
    # Course de nuit « 25:10 » du mercredi → jeudi 01:10 heure de Paris.
    assert line_21.state == "2026-11-26T00:10:00+00:00"
    assert "Line 21" in line_21.attributes["friendly_name"]

    alerts = hass.states.get(_entity_id(hass, f"{entry.entry_id}_alerts"))
    assert alerts.state == "0"


async def test_realtime_down_falls_back_to_schedule(
    hass: HomeAssistant, aioclient_mock, freezer
) -> None:
    freezer.move_to(NOW)
    aioclient_mock.get(STATIC_GTFS_URL, content=build_gtfs_zip())
    aioclient_mock.get(GTFS_RT_TRIP_UPDATES_URL, status=503)
    aioclient_mock.get(GTFS_RT_ALERTS_URL, status=503)
    entry = _stop_entry()
    await _setup(hass, entry)

    nxt = hass.states.get(_entity_id(hass, f"{entry.entry_id}_next_departure"))
    assert nxt.state == "2026-11-25T07:05:00+00:00"
    assert nxt.attributes["temps_reel"] is False


async def test_line_sensors_follow_options(hass: HomeAssistant, mock_feeds, freezer) -> None:
    freezer.move_to(NOW)
    entry = _stop_entry()
    await _setup(hass, entry)
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_line_R21")

    hass.config_entries.async_update_entry(
        entry, options={"line_filter": ["R2"], "max_departures": 5}
    )
    await hass.async_block_till_done()

    assert registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_line_R2")
    assert registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_line_R21") is None


async def test_diagnostics(hass: HomeAssistant, mock_feeds, freezer) -> None:
    freezer.move_to(NOW)
    entry = _stop_entry()
    await _setup(hass, entry)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["gtfs_static"]["routes"] == 2
    assert diag["stop"]["stop_id"] == "S1"
    assert diag["stop"]["next_departures"][0]["realtime"] is True


async def test_vehicles_are_purged(hass: HomeAssistant, aioclient_mock, freezer) -> None:
    freezer.move_to(NOW)
    aioclient_mock.get(STATIC_GTFS_URL, content=build_gtfs_zip())
    aioclient_mock.get(
        GTFS_RT_VEHICLE_POSITIONS_URL, content=vehicle_feed({"id": "457"}, {"id": "512"})
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Bus en temps réel",
        unique_id="palmbus_vehicles",
        data={"mode": "vehicles", "available_lines": LINES},
        options={"line_filter": None},
    )
    await _setup(hass, entry)
    registry = er.async_get(hass)
    uid_512 = f"{entry.entry_id}_vehicle_512"
    entity_512 = registry.async_get_entity_id("device_tracker", DOMAIN, uid_512)
    assert entity_512
    assert hass.states.get(entity_512).attributes["ligne"] == "2"

    # Le bus 512 quitte le flux : indisponible après 5 min, supprimé après 1 h.
    aioclient_mock.clear_requests()
    aioclient_mock.get(STATIC_GTFS_URL, content=build_gtfs_zip())
    aioclient_mock.get(GTFS_RT_VEHICLE_POSITIONS_URL, content=vehicle_feed({"id": "457"}))
    freezer.tick(timedelta(minutes=6))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(entity_512).state == "unavailable"

    freezer.tick(timedelta(hours=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert registry.async_get_entity_id("device_tracker", DOMAIN, uid_512) is None
    assert registry.async_get_entity_id("device_tracker", DOMAIN, f"{entry.entry_id}_vehicle_457")


async def test_vehicles_survive_a_short_outage(
    hass: HomeAssistant, aioclient_mock, freezer
) -> None:
    """Un flux qui coupe un instant ne vide pas la carte ; une vraie panne, si."""
    freezer.move_to(NOW)
    aioclient_mock.get(STATIC_GTFS_URL, content=build_gtfs_zip())
    aioclient_mock.get(GTFS_RT_VEHICLE_POSITIONS_URL, content=vehicle_feed({"id": "457"}))
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Bus en temps réel",
        unique_id="palmbus_vehicles",
        data={"mode": "vehicles", "available_lines": LINES},
        options={"line_filter": None},
    )
    await _setup(hass, entry)
    bus = er.async_get(hass).async_get_entity_id(
        "device_tracker", DOMAIN, f"{entry.entry_id}_vehicle_457"
    )
    aioclient_mock.clear_requests()
    aioclient_mock.get(STATIC_GTFS_URL, content=build_gtfs_zip())
    aioclient_mock.get(GTFS_RT_VEHICLE_POSITIONS_URL, exc=TimeoutError())

    freezer.tick(timedelta(seconds=30))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(bus).state != "unavailable"
    assert hass.states.get(bus).attributes["vehicule"] == "457"

    freezer.tick(timedelta(minutes=6))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(bus).state == "unavailable"
    assert "TimeoutError" in str(entry.runtime_data.last_exception)


async def test_network_api_and_card(hass: HomeAssistant, mock_feeds, hass_client) -> None:
    """L'API du plan du réseau répond et la carte est servie par l'intégration."""
    # Pas d'horloge figée ici : le jeton d'accès du client de test serait « du futur ».
    await _setup(hass, _stop_entry())
    client = await hass_client()

    resp = await client.get("/api/palmbus/reseau")
    assert resp.status == 200
    network = await resp.json()
    kinds = {f["properties"]["type"] for f in network["features"]}
    assert kinds == {"ligne", "arret"}

    resp = await client.get("/palmbus_static/palmbus-carte.js")
    assert resp.status == 200
    assert "palmbus-carte" in await resp.text()


async def test_public_lines_geojson(hass: HomeAssistant, mock_feeds, hass_client_no_auth) -> None:
    """Les tracés seuls sont servis sans jeton, filtrables par ligne, avec leur couleur."""
    await _setup(hass, _stop_entry())
    client = await hass_client_no_auth()

    resp = await client.get("/api/palmbus/lignes.geojson")
    assert resp.status == 200
    data = await resp.json()
    assert {f["properties"]["type"] for f in data["features"]} == {"ligne"}
    assert {f["properties"]["ligne"] for f in data["features"]} == {"2", "21"}

    resp = await client.get("/api/palmbus/lignes.geojson?lignes=2")
    data = await resp.json()
    assert [f["properties"]["ligne"] for f in data["features"]] == ["2"]
    assert data["features"][0]["properties"]["stroke"] == "#3FB5E8"

    # Le plan complet (avec les arrêts) reste réservé aux utilisateurs connectés.
    resp = await client.get("/api/palmbus/reseau")
    assert resp.status == 401


async def test_feeds_are_shared(hass: HomeAssistant, aioclient_mock) -> None:
    """Deux lectures rapprochées du même flux ne font qu'un seul téléchargement."""
    from custom_components.palmbus.feeds import async_get_feed

    aioclient_mock.get(GTFS_RT_ALERTS_URL, content=empty_feed())
    first = await async_get_feed(hass, GTFS_RT_ALERTS_URL)
    second = await async_get_feed(hass, GTFS_RT_ALERTS_URL)
    assert first is second
    assert aioclient_mock.call_count == 1


async def test_get_departures_action(hass: HomeAssistant, mock_feeds, freezer) -> None:
    """L'action renvoie les prochains passages de l'arrêt."""
    from homeassistant.exceptions import ServiceValidationError

    freezer.move_to(NOW)
    entry = _stop_entry()
    await _setup(hass, entry)
    response = await hass.services.async_call(
        DOMAIN,
        "get_departures",
        {"config_entry_id": entry.entry_id, "limit": 2},
        blocking=True,
        return_response=True,
    )
    assert response["arret"]
    assert 1 <= len(response["passages"]) <= 2
    assert {"ligne", "direction", "horaire_estime", "dans_minutes"} <= set(response["passages"][0])

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "get_departures",
            {"config_entry_id": "inconnu"},
            blocking=True,
            return_response=True,
        )


def _alert_feed(route_id: str, header: str) -> bytes:
    from google.transit import gtfs_realtime_pb2

    feed = gtfs_realtime_pb2.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    entity = feed.entity.add()
    entity.id = "a1"
    entity.alert.informed_entity.add().route_id = route_id
    entity.alert.header_text.translation.add(text=header, language="fr")
    return feed.SerializeToString()


async def test_leave_in_uses_walking_time(hass: HomeAssistant, mock_feeds, freezer) -> None:
    freezer.move_to(NOW)
    entry = _stop_entry({"line_filter": None, "max_departures": 5, "walk_minutes": 5})
    await _setup(hass, entry)
    leave = hass.states.get(_entity_id(hass, f"{entry.entry_id}_leave_in"))
    # Bus dans 8 min, 5 min de marche → partir dans 3 min.
    assert leave.state == "3"
    assert leave.attributes["ligne"] == "2"
    assert leave.attributes["temps_de_marche_minutes"] == 5


async def test_leave_in_skips_unreachable_bus(hass: HomeAssistant, mock_feeds, freezer) -> None:
    freezer.move_to(NOW)
    entry = _stop_entry({"line_filter": None, "max_departures": 5, "walk_minutes": 10})
    await _setup(hass, entry)
    leave = hass.states.get(_entity_id(hass, f"{entry.entry_id}_leave_in"))
    # Le bus de 8 min est impossible à attraper : on vise le suivant.
    assert leave.state != "unknown"
    assert int(leave.state) >= 0
    assert leave.attributes["horaire_estime"] != "2026-11-25T07:08:00+00:00"


async def test_new_alert_event(hass: HomeAssistant, mock_feeds, freezer) -> None:
    freezer.move_to(NOW)
    entry = _stop_entry()
    await _setup(hass, entry)
    event_id = er.async_get(hass).async_get_entity_id(
        "event", DOMAIN, f"{entry.entry_id}_new_alert"
    )
    assert event_id
    assert hass.states.get(event_id).state == "unknown"

    mock_feeds.clear_requests()
    mock_feeds.get(GTFS_RT_ALERTS_URL, content=_alert_feed("R2", "Travaux rue d'Antibes"))
    mock_feeds.get(
        GTFS_RT_TRIP_UPDATES_URL,
        content=empty_feed(),
    )
    mock_feeds.get(GTFS_RT_VEHICLE_POSITIONS_URL, content=empty_feed())
    mock_feeds.get(STATIC_GTFS_URL, content=build_gtfs_zip())
    freezer.tick(timedelta(seconds=40))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    state = hass.states.get(event_id)
    assert state.state != "unknown"
    assert state.attributes["event_type"] == "nouvelle_perturbation"
    assert state.attributes["titre"] == "Travaux rue d'Antibes"
    assert state.attributes["ligne"] == "2"


async def test_last_bus_of_the_night(hass: HomeAssistant, mock_feeds, freezer) -> None:
    freezer.move_to(NOW)
    entry = _stop_entry()
    await _setup(hass, entry)
    last = hass.states.get(_entity_id(hass, f"{entry.entry_id}_last_departure"))
    # Course de nuit « 25:10 » de la ligne 21 → jeudi 01:10 heure de Paris.
    assert last.state == "2026-11-26T00:10:00+00:00"
    assert last.attributes["ligne"] == "21"


async def test_last_bus_respects_line_filter(hass: HomeAssistant, mock_feeds, freezer) -> None:
    freezer.move_to(NOW)
    entry = _stop_entry({"line_filter": ["R2"], "max_departures": 5})
    await _setup(hass, entry)
    last = hass.states.get(_entity_id(hass, f"{entry.entry_id}_last_departure"))
    assert last.attributes.get("ligne") in (None, "2")


async def test_new_entities_binary_sensors_delay_and_button(
    hass: HomeAssistant, mock_feeds, freezer
) -> None:
    """Vérifie next_bus_delay, realtime_available, disruption_active et le bouton refresh_gtfs."""
    freezer.move_to(NOW)
    entry = _stop_entry()
    await _setup(hass, entry)
    registry = er.async_get(hass)

    delay = hass.states.get(_entity_id(hass, f"{entry.entry_id}_next_bus_delay"))
    assert delay.state == "3"
    assert delay.attributes["unit_of_measurement"] == "min"
    assert delay.attributes["state_class"] == "measurement"

    alerts = hass.states.get(_entity_id(hass, f"{entry.entry_id}_alerts"))
    assert alerts.attributes.get("unit_of_measurement") is None
    assert alerts.attributes["state_class"] == "measurement"

    rt_id = registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entry.entry_id}_realtime_available"
    )
    assert rt_id
    assert hass.states.get(rt_id).state == "on"

    disruption_id = registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entry.entry_id}_disruption_active"
    )
    assert disruption_id
    assert hass.states.get(disruption_id).state == "off"

    btn_id = registry.async_get_entity_id("button", DOMAIN, f"{entry.entry_id}_refresh_gtfs")
    assert btn_id


async def test_stop_departures_and_alerts_api_and_cold_public_lines(
    hass: HomeAssistant, mock_feeds, hass_client, hass_client_no_auth
) -> None:
    """L'API /arret/{stop_id} et /perturbations répondent ; /lignes.geojson renvoie 503 à froid."""
    await _setup(hass, _stop_entry())
    client = await hass_client()

    resp = await client.get("/api/palmbus/arret/S1")
    assert resp.status == 200
    payload = await resp.json()
    assert payload["stop_id"] == "S1"
    assert payload["nom"] == "Hôtel de Ville"

    resp_404 = await client.get("/api/palmbus/arret/INCONNU")
    assert resp_404.status == 404

    resp_alerts = await client.get("/api/palmbus/perturbations")
    assert resp_alerts.status == 200
    assert "perturbations" in await resp_alerts.json()

    # Si le cache statique n'est pas en mémoire, /lignes.geojson ne déclenche pas de téléchargement à froid.
    hass.data.get(DOMAIN, {}).pop("static_gtfs", None)
    anon = await hass_client_no_auth()
    resp_cold = await anon.get("/api/palmbus/lignes.geojson")
    assert resp_cold.status == 503


async def test_get_departures_assist_summary_and_walk_filter(
    hass: HomeAssistant, mock_feeds, freezer
) -> None:
    """L'action renvoie summary et filtre les bus atteignables selon walk_minutes."""
    freezer.move_to(NOW)
    entry = _stop_entry()
    await _setup(hass, entry)

    response = await hass.services.async_call(
        DOMAIN,
        "get_departures",
        {
            "config_entry_id": entry.entry_id,
            "walk_minutes": 10,
            "only_reachable": True,
            "limit": 2,
        },
        blocking=True,
        return_response=True,
    )
    assert response["summary"]
    assert all(p["dans_minutes"] >= 10 for p in response["passages"])
    assert all(p["atteignable"] is True for p in response["passages"])


async def test_repair_issue_for_missing_stop(hass: HomeAssistant, mock_feeds, freezer) -> None:
    """Une réparation est créée si l'arrêt configuré n'existe plus dans le GTFS."""
    from homeassistant.helpers import issue_registry as ir

    freezer.move_to(NOW)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Arrêt supprimé",
        unique_id="STOP_DISPARU",
        data={"stop_id": "STOP_DISPARU", "stop_name": "Arrêt supprimé", "available_lines": []},
        options={"line_filter": None, "max_departures": 5},
    )
    await _setup(hass, entry)
    issue_reg = ir.async_get(hass)
    assert issue_reg.async_get_issue(DOMAIN, f"stop_removed_{entry.entry_id}") is not None


async def test_time_to_leave_matches_leave_in(hass: HomeAssistant, mock_feeds, freezer) -> None:
    """Bus dans 8 min : 7 min de marche → c'est l'heure ; 5 min → pas encore."""
    freezer.move_to(NOW)
    entry = _stop_entry({"line_filter": None, "max_departures": 5, "walk_minutes": 7})
    await _setup(hass, entry)
    entity_id = er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entry.entry_id}_time_to_leave"
    )
    assert hass.states.get(entity_id).state == "on"

    hass.config_entries.async_update_entry(entry, options={**entry.options, "walk_minutes": 5})
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "off"
