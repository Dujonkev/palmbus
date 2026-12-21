"""Tests unitaires purs : alertes, multi-jours, sécurité SVG/couleurs, services Assist, capteurs."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import aiohttp
from google.transit import gtfs_realtime_pb2

from custom_components.palmbus.const import DEFAULT_ROUTE_COLOR, sanitize_hex_color
from custom_components.palmbus.coordinator import (
    Departure,
    PalmBusData,
    build_stop_departures,
    extract_active_alerts,
)
from custom_components.palmbus.device_tracker import _marker
from custom_components.palmbus.feeds import FETCH_TIMEOUT, _parse_feed
from custom_components.palmbus.gtfs_static import GtfsStaticData
from custom_components.palmbus.sensor import PalmBusLeaveInSensor, PalmBusNextBusDelaySensor
from custom_components.palmbus.services import build_departures_response


def _make_alert_feed(entries: list[dict]) -> gtfs_realtime_pb2.FeedMessage:
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    for idx, spec in enumerate(entries):
        entity = feed.entity.add()
        entity.id = f"a{idx}"
        alert = entity.alert
        for route_id in spec.get("routes", []):
            alert.informed_entity.add().route_id = route_id
        for stop_id in spec.get("stops", []):
            alert.informed_entity.add().stop_id = stop_id
        for period in spec.get("periods", []):
            tr = alert.active_period.add()
            if period.get("start") is not None:
                tr.start = period["start"]
            if period.get("end") is not None:
                tr.end = period["end"]
        alert.header_text.translation.add(text=spec["header"], language="fr")
        if spec.get("description"):
            alert.description_text.translation.add(text=spec["description"], language="fr")
    return feed


async def test_alerts_filter_network_wide_and_active_period_and_collect_all_routes(
    gtfs_zip_path: str,
) -> None:
    """Les alertes hors lignes desservies et hors active_period sont ignorées ; toutes les lignes sont gardées."""
    static = await GtfsStaticData.async_load(None, gtfs_zip_path)
    now = datetime(2026, 11, 25, 8, 0, tzinfo=UTC)
    now_ts = int(now.timestamp())

    feed = _make_alert_feed(
        [
            # Alerte sur une ligne non desservie par S1 -> doit être ignorée.
            {"routes": ["R_AUTRE"], "header": "Travaux autre ligne"},
            # Alerte expirée -> doit être ignorée.
            {
                "routes": ["R2"],
                "periods": [{"start": now_ts - 7200, "end": now_ts - 60}],
                "header": "Ancienne déviation",
            },
            # Alerte future -> doit être ignorée.
            {
                "routes": ["R2"],
                "periods": [{"start": now_ts + 3600, "end": now_ts + 7200}],
                "header": "Travaux demain",
            },
            # Alerte active multi-lignes -> doit conserver R2 ET R21.
            {
                "routes": ["R21", "R2", "R_AUTRE"],
                "periods": [{"start": now_ts - 600, "end": now_ts + 3600}],
                "header": "Déviation centre-ville",
                "description": "Arrêts reportés",
            },
            # Alerte ciblant uniquement l'arrêt S1 sans route -> conservée.
            {"stops": ["S1"], "header": "Quai déplacé"},
        ]
    )

    alerts = extract_active_alerts(static, feed, stop_ids={"S1"}, route_ids={"R2", "R21"}, now=now)
    assert [a.header for a in alerts] == ["Déviation centre-ville", "Quai déplacé"]
    multi = alerts[0]
    assert multi.route_ids == ("R2", "R21")
    assert multi.lines == ("2", "21")
    assert multi.line == "2, 21"
    assert alerts[1].route_id is None
    assert alerts[1].lines == ()


async def test_multiday_trip_id_collision_does_not_drop_tomorrow(
    gtfs_zip_path: str, trip_feed
) -> None:
    """Une course T1 présente aujourd'hui ET demain dans les 24 h n'est pas perdue demain."""
    static = await GtfsStaticData.async_load(None, gtfs_zip_path)
    await static.async_load_stop_times("S1")

    # Mardi 24 nov 2026 à 08:10 Paris (07:10 UTC) : T1 d'aujourd'hui est à 08:05
    # (dans LATE_BUS_WINDOW) et T1 de mercredi 25 nov à 08:05 est dans SCHEDULE_HORIZON (24 h).
    now = datetime(2026, 11, 24, 7, 10, tzinfo=UTC)
    rt_bytes = trip_feed(
        {
            "trip_id": "T1",
            "updates": [
                {"stop_id": "S1", "seq": 2, "time": "2026-11-24T07:15:00+00:00", "delay": 600}
            ],
        }
    )
    feed = _parse_feed(rt_bytes)

    deps = build_stop_departures(static, "S1", feed, now=now)
    t1_deps = [d for d in deps if d.trip_id == "T1"]
    assert len(t1_deps) == 2
    # Aujourd'hui : temps réel (+10 min).
    assert t1_deps[0].realtime is True
    assert t1_deps[0].estimated == datetime(2026, 11, 24, 7, 15, tzinfo=UTC)
    # Demain : horaire théorique (non écrasé ni supprimé par le temps réel d'aujourd'hui).
    assert t1_deps[1].realtime is False
    assert t1_deps[1].estimated == datetime(2026, 11, 25, 7, 5, tzinfo=UTC)


async def test_wanted_rejects_empty_route_id_when_line_filter_active(
    gtfs_zip_path: str, trip_feed
) -> None:
    """Quand line_filter est actif, une course GTFS-RT sans route_id ne doit pas passer le filtre."""
    static = await GtfsStaticData.async_load(None, gtfs_zip_path)
    await static.async_load_stop_times("S1")
    now = datetime(2026, 11, 25, 7, 0, tzinfo=UTC)

    rt_bytes = trip_feed(
        {
            "trip_id": "UNKNOWN_TRIP",
            "updates": [{"stop_id": "S1", "time": "2026-11-25T07:03:00+00:00"}],
        }
    )
    deps = build_stop_departures(static, "S1", _parse_feed(rt_bytes), line_filter={"R21"}, now=now)
    assert all(d.route_id == "R21" for d in deps)
    assert "UNKNOWN_TRIP" not in {d.trip_id for d in deps}


def test_hex_color_sanitization_and_svg_marker() -> None:
    """Les couleurs invalides ou injections CSS/SVG sont rejetées proprement."""
    assert sanitize_hex_color("3FB5E8") == "#3FB5E8"
    assert sanitize_hex_color("#3fb5e8") == "#3fb5e8"
    assert sanitize_hex_color("3FB5E8;background:url(x)") == DEFAULT_ROUTE_COLOR
    assert sanitize_hex_color('red" onclick="alert(1)') == DEFAULT_ROUTE_COLOR
    assert sanitize_hex_color("12345", default=None) is None
    assert sanitize_hex_color(None, default=None) is None

    uri = _marker(
        "A<",
        'ff0000" onload="alert(1)',
        "invalid",
        45.0,
        "427",
    )
    assert uri.startswith("data:image/svg+xml;base64,")
    svg = base64.b64decode(uri.split(",", 1)[1]).decode("utf-8")
    assert "onload" not in svg
    assert DEFAULT_ROUTE_COLOR in svg
    assert "#ffffff" in svg


def test_services_build_departures_response_none_guard_and_assist() -> None:
    """services.py gère coordinator.data=None, filtre walk_minutes/only_reachable et génère summary."""
    empty_resp = build_departures_response("Hôtel de Ville", None)
    assert empty_resp["passages"] == []
    assert empty_resp["temps_reel_disponible"] is False
    assert "Hôtel de Ville" in empty_resp["summary"]

    now = datetime(2026, 11, 25, 7, 0, tzinfo=UTC)
    data = PalmBusData(
        stop_name="Hôtel de Ville",
        realtime_available=True,
        all_departures=[
            Departure(
                trip_id="T1",
                route_id="R2",
                line="2",
                headsign="La Bocca",
                color="3FB5E8",
                scheduled=now + timedelta(minutes=3),
                estimated=now + timedelta(minutes=3),
                realtime=True,
                delay_minutes=0,
            ),
            Departure(
                trip_id="T2",
                route_id="R2",
                line="2",
                headsign="La Bocca",
                color="3FB5E8",
                scheduled=now + timedelta(minutes=12),
                estimated=now + timedelta(minutes=14),
                realtime=True,
                delay_minutes=2,
            ),
        ],
    )
    resp = build_departures_response(
        "Hôtel de Ville",
        data,
        walk_minutes=5,
        only_reachable=True,
        now=now,
    )
    assert len(resp["passages"]) == 1
    assert resp["passages"][0]["dans_minutes"] == 14
    assert resp["passages"][0]["atteignable"] is True
    assert resp["passages"][0]["partir_dans_minutes"] == 9
    assert "partir dans 9 min" in resp["summary"]


def test_leave_in_sensor_searches_all_departures_and_delay_sensor() -> None:
    """PalmBusLeaveInSensor cherche dans all_departures au-delà de max_departures."""
    now = datetime.now(UTC)
    soon = Departure(
        trip_id="T1",
        route_id="R2",
        line="2",
        headsign="La Bocca",
        color=None,
        scheduled=now + timedelta(minutes=2),
        estimated=now + timedelta(minutes=2, seconds=30),
        realtime=True,
        delay_minutes=4,
    )
    later = Departure(
        trip_id="T2",
        route_id="R2",
        line="2",
        headsign="La Bocca",
        color=None,
        scheduled=now + timedelta(minutes=20),
        estimated=now + timedelta(minutes=20, seconds=30),
        realtime=False,
        delay_minutes=None,
    )
    # `departures` (tranché par max_departures=1) ne contient que `soon`,
    # mais `all_departures` contient aussi `later`.
    data = PalmBusData(
        stop_name="Hôtel de Ville",
        departures=[soon],
        all_departures=[soon, later],
    )
    coord = SimpleNamespace(
        stop_id="S1", stop_name="Hôtel de Ville", data=data, last_update_success=True
    )
    entry = SimpleNamespace(entry_id="e1", options={"walk_minutes": 10})

    leave_sensor = PalmBusLeaveInSensor(coord, entry)
    leave_sensor.coordinator = coord
    assert leave_sensor.native_value == 10
    assert leave_sensor.extra_state_attributes["ligne"] == "2"

    delay_sensor = PalmBusNextBusDelaySensor(coord, entry)
    delay_sensor.coordinator = coord
    assert delay_sensor.native_value == 4

    # Lorsque le prochain bus est théorique (retard inconnu), delay_sensor renvoie None.
    coord.data = PalmBusData(stop_name="Hôtel de Ville", departures=[later], all_departures=[later])
    assert delay_sensor.native_value is None


def test_feeds_uses_client_timeout_and_parses_protobuf() -> None:
    """feeds.py utilise aiohttp.ClientTimeout et parse correctement un FeedMessage."""
    assert isinstance(FETCH_TIMEOUT, aiohttp.ClientTimeout)
    assert FETCH_TIMEOUT.total == 20
    msg = gtfs_realtime_pb2.FeedMessage()
    msg.header.gtfs_realtime_version = "2.0"
    parsed = _parse_feed(msg.SerializeToString())
    assert parsed.header.gtfs_realtime_version == "2.0"
