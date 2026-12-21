"""Tests du GTFS statique : calendriers et horaires théoriques."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from custom_components.palmbus.gtfs_static import GtfsStaticData, _parse_gtfs_time

PARIS = ZoneInfo("Europe/Paris")


async def _load(path: str) -> GtfsStaticData:
    return await GtfsStaticData.async_load(None, path)  # cache récent : pas de téléchargement


async def test_tables_and_calendar(gtfs_zip_path: str) -> None:
    data = await _load(gtfs_zip_path)
    assert set(data.stops) == {"S0", "S1", "S2"}
    assert data.route_info("R2").short_name == "2"
    assert data.trip_info("T1").service_id == "SEMAINE"

    assert data.is_service_active("SEMAINE", date(2026, 11, 25))  # mercredi
    assert not data.is_service_active("SEMAINE", date(2026, 11, 28))  # samedi
    assert not data.is_service_active("SEMAINE", date(2026, 11, 26))  # supprimé
    assert data.is_service_active("FERIE", date(2026, 11, 25))  # ajouté
    assert not data.is_service_active("FERIE", date(2026, 11, 24))
    assert not data.is_service_active("INCONNU", date(2026, 11, 25))


async def test_routes_for_stop(gtfs_zip_path: str) -> None:
    data = await _load(gtfs_zip_path)
    routes = await data.async_load_routes_for_stop("S1")
    assert [r.short_name for r in routes] == ["2", "21"]


async def test_scheduled_departures(gtfs_zip_path: str) -> None:
    data = await _load(gtfs_zip_path)
    await data.async_load_stop_times("S1")
    start = datetime(2026, 11, 25, 8, 0, tzinfo=PARIS)
    found = data.scheduled_departures("S1", start, start + timedelta(hours=20))
    labels = [(st.trip_id, when.astimezone(PARIS).strftime("%d %H:%M")) for st, when in found]
    assert labels == [
        ("T1", "25 08:05"),
        ("T2", "25 08:30"),
        ("T3", "25 09:00"),
        ("TFERIE", "25 10:00"),
        # Course de nuit « 25:10 » du mercredi : jeudi 01:10.
        ("TNUIT", "26 01:10"),
    ]


async def test_after_midnight_belongs_to_previous_service_day(gtfs_zip_path: str) -> None:
    """Jeudi 26 (SEMAINE supprimé) à 00:30 : la course de nuit de mercredi passe encore."""
    data = await _load(gtfs_zip_path)
    await data.async_load_stop_times("S1")
    start = datetime(2026, 11, 26, 0, 30, tzinfo=PARIS)
    found = data.scheduled_departures("S1", start, start + timedelta(hours=12))
    assert [st.trip_id for st, _ in found] == ["TNUIT"]


async def test_dst_change_uses_noon_minus_12h(gtfs_zip_path: str) -> None:
    """Le jour du passage à l'heure d'été, 08:05 reste 08:05 heure locale."""
    data = await _load(gtfs_zip_path)
    await data.async_load_stop_times("S1")
    start = datetime(2026, 3, 30, 0, 0, tzinfo=PARIS)  # lundi après le changement d'heure
    found = dict(
        (st.trip_id, when)
        for st, when in data.scheduled_departures("S1", start, start + timedelta(hours=10))
    )
    assert found["T1"].astimezone(PARIS).strftime("%H:%M") == "08:05"


def test_parse_gtfs_time() -> None:
    assert _parse_gtfs_time("25:10:30") == 25 * 3600 + 10 * 60 + 30
    assert _parse_gtfs_time("") is None
    assert _parse_gtfs_time("8:00") is None


async def test_network_geojson_from_stops(gtfs_zip_path: str) -> None:
    """Sans shapes.txt, le tracé relie les arrêts de la course la plus longue."""
    data = await _load(gtfs_zip_path)
    network = await data.async_network_geojson()
    lines = [f for f in network["features"] if f["properties"]["type"] == "ligne"]
    stops = {
        f["properties"]["nom"]: f for f in network["features"] if f["properties"]["type"] == "arret"
    }

    line2 = next(f for f in lines if f["properties"]["ligne"] == "2")
    assert line2["properties"]["couleur"] == "#3FB5E8"
    # Gare SNCF → Hôtel de Ville → La Bocca, en [lon, lat].
    assert line2["geometry"]["coordinates"] == [[7.02, 43.553], [7.01, 43.551], [6.98, 43.55]]
    assert [line["ligne"] for line in stops["Hôtel de Ville"]["properties"]["lignes"]] == [
        "2",
        "21",
    ]
    # Mis en cache : même objet au second appel.
    assert await data.async_network_geojson() is network


async def test_network_geojson_from_shapes(tmp_path) -> None:
    """Avec shapes.txt, les tracés réels sont utilisés (triés par shape_pt_sequence)."""
    import zipfile

    from .conftest import CALENDAR, ROUTES, STOP_TIMES, STOPS

    path = tmp_path / "gtfs.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("stops.txt", STOPS)
        archive.writestr("routes.txt", ROUTES)
        archive.writestr("calendar.txt", CALENDAR)
        archive.writestr("stop_times.txt", STOP_TIMES)
        archive.writestr(
            "trips.txt",
            "route_id,service_id,trip_id,trip_headsign,shape_id\n"
            "R2,SEMAINE,T1,La Bocca,SH2\nR2,SEMAINE,T2,La Bocca,SH2\n"
            "R2,SEMAINE,T3,La Bocca,SH2\nR21,SEMAINE,TNUIT,Gare SNCF,\n",
        )
        archive.writestr(
            "shapes.txt",
            "shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence\n"
            "SH2,43.55,6.98,3\nSH2,43.553,7.02,1\nSH2,43.552,7.015,2\n",
        )
    data = await _load(str(path))
    network = await data.async_network_geojson()
    coords = {
        f["properties"]["ligne"]: f["geometry"]["coordinates"]
        for f in network["features"]
        if f["properties"]["type"] == "ligne"
    }
    assert coords["2"] == [[7.02, 43.553], [7.015, 43.552], [6.98, 43.55]]
    # La ligne 21 n'a pas de shape : repli sur ses arrêts.
    assert coords["21"] == [[6.98, 43.55], [7.01, 43.551]]


async def test_stop_times_read_once_for_several_stops(gtfs_zip_path: str, monkeypatch) -> None:
    """Plusieurs arrêts demandés en même temps : une seule lecture de stop_times.txt."""
    import asyncio

    data = await _load(gtfs_zip_path)
    scans: list[frozenset[str]] = []
    real_scan = GtfsStaticData._stop_times_for_stops_sync

    def _counting_scan(zip_path: str, stop_ids: frozenset[str]):
        scans.append(stop_ids)
        return real_scan(zip_path, stop_ids)

    monkeypatch.setattr(GtfsStaticData, "_stop_times_for_stops_sync", staticmethod(_counting_scan))

    await data.async_load_stop_times_many(["S1", "S2"])
    assert scans == [frozenset({"S1", "S2"})]
    assert data.cached_stop_times("S1")

    # Demandes simultanées : la première lit, les suivantes sont regroupées.
    scans.clear()
    await asyncio.gather(
        data.async_load_stop_times("S0"),
        data.async_load_stop_times("S0"),
        data.async_load_stop_times("INCONNU"),
    )
    assert len(scans) <= 2
    assert set().union(*scans) == {"S0", "INCONNU"}
    assert data.cached_stop_times("INCONNU") == []

    # Déjà en cache : aucune lecture.
    scans.clear()
    await data.async_load_stop_times("S1")
    assert scans == []


async def test_dst_spring_forward_transition_day_2026_03_29(tmp_path) -> None:
    """Régression DST : le dimanche 29 mars 2026 (passage à l'heure d'été, journée de 23 h).

    La référence GTFS « midi heure locale converti en UTC moins 12 h » vaut
    2026-03-28 22:00 UTC :
    - 08:05:00 -> 2026-03-29 06:05 UTC = 08:05+02:00 ;
    - 00:30:00 -> 2026-03-28 22:30 UTC = 2026-03-28 23:30+01:00 (conforme GTFS) ;
    - 26:30:00 du samedi 28 mars -> 2026-03-27 23:00 UTC + 26h30 = 2026-03-29 01:30 UTC = 03:30+02:00.
    """
    from datetime import UTC
    import zipfile

    path = tmp_path / "dst.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("stops.txt", "stop_id,stop_name,stop_lat,stop_lon\nS1,Mairie,43.55,7.01\n")
        archive.writestr("routes.txt", "route_id,route_short_name,route_long_name\nR2,2,Test\n")
        archive.writestr(
            "calendar.txt",
            "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
            "SAM,0,0,0,0,0,1,0,20260101,20261231\n"
            "DIM,0,0,0,0,0,0,1,20260101,20261231\n",
        )
        archive.writestr(
            "trips.txt",
            "route_id,service_id,trip_id,trip_headsign\n"
            "R2,DIM,TDIM_MATIN,Centre\n"
            "R2,DIM,TDIM_MINUIT,Centre\n"
            "R2,SAM,TSAM_NUIT,Centre\n",
        )
        archive.writestr(
            "stop_times.txt",
            "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
            "TDIM_MATIN,08:05:00,08:05:00,S1,1\n"
            "TDIM_MINUIT,00:30:00,00:30:00,S1,1\n"
            "TSAM_NUIT,26:30:00,26:30:00,S1,1\n",
        )

    data = await _load(str(path))
    await data.async_load_stop_times("S1")
    start = datetime(2026, 3, 28, 22, 0, tzinfo=UTC)
    end = datetime(2026, 3, 29, 10, 0, tzinfo=UTC)
    found = {st.trip_id: when for st, when in data.scheduled_departures("S1", start, end)}

    assert found["TDIM_MATIN"] == datetime(2026, 3, 29, 6, 5, tzinfo=UTC)
    assert found["TDIM_MATIN"].astimezone(PARIS).strftime("%Y-%m-%d %H:%M") == "2026-03-29 08:05"
    assert found["TDIM_MINUIT"] == datetime(2026, 3, 28, 22, 30, tzinfo=UTC)
    assert found["TSAM_NUIT"] == datetime(2026, 3, 29, 1, 30, tzinfo=UTC)
    assert found["TSAM_NUIT"].astimezone(PARIS).strftime("%Y-%m-%d %H:%M") == "2026-03-29 03:30"


async def test_failed_refresh_returns_existing_instance_and_backs_off(
    gtfs_zip_path: str, monkeypatch
) -> None:
    """Quand data.gouv.fr échoue, on garde l'instance en mémoire et ses caches avec backoff."""
    import aiohttp
    import time

    from custom_components.palmbus.gtfs_static import _needs_refresh

    cached = await _load(gtfs_zip_path)
    await cached.async_load_stop_times("S1")
    network = await cached.async_network_geojson()
    # Simule un cache vieux de 48 h (expiré).
    cached.fetched_at = time.time() - 48 * 3600
    cached.last_attempt_at = 0.0
    assert _needs_refresh(cached, time.time(), time.monotonic()) is True

    async def _boom(session, cache_path):
        raise aiohttp.ClientError("data.gouv.fr down")

    monkeypatch.setattr(GtfsStaticData, "_async_download", staticmethod(_boom))

    # Simule un zip disque expiré pour forcer une tentative de téléchargement.
    import os

    old_ts = time.time() - 48 * 3600
    os.utime(gtfs_zip_path, (old_ts, old_ts))

    reloaded = await GtfsStaticData.async_load(None, gtfs_zip_path, existing=cached)
    assert reloaded is cached
    assert cached.cached_stop_times("S1")  # cache stop_times conservé !
    assert cached._network_cache is network  # cache réseau conservé !
    assert cached.last_attempt_at > 0
    # Pendant le backoff (15 min), aucune nouvelle tentative ne doit être déclenchée.
    assert _needs_refresh(cached, time.time(), time.monotonic()) is False
    # Après 16 minutes, une nouvelle tentative est autorisée.
    assert _needs_refresh(cached, time.time(), cached.last_attempt_at + 16 * 60) is True


def test_search_stops_deduplicates_with_lon_and_sorts_before_slice() -> None:
    """search_stops distingue les arrêts à même lat mais lon différente, et trie avant de tronquer."""
    from custom_components.palmbus.const import MAX_SEARCH_RESULTS
    from custom_components.palmbus.gtfs_static import StopInfo

    stops = {
        f"Z{i}": StopInfo(f"Z{i}", f"Rue Z{i:02d}", 43.5500, 7.0000 + i * 0.001)
        for i in range(MAX_SEARCH_RESULTS + 5)
    }
    # Deux quais avec même nom et même latitude mais longitude différente.
    stops["A_EST"] = StopInfo("A_EST", "Rue Alpha", 43.5500, 7.0100)
    stops["A_OUEST"] = StopInfo("A_OUEST", "Rue Alpha", 43.5500, 7.0200)
    # Doublon exact (même nom, lat, lon).
    stops["A_DUP"] = StopInfo("A_DUP", "Rue Alpha", 43.5500, 7.0100)

    data = GtfsStaticData(stops=stops)
    results = data.search_stops("rue")
    assert len(results) == MAX_SEARCH_RESULTS
    # « Rue Alpha » (ajouté en fin de dict) doit être en tête car trié AVANT découpage.
    assert [s.stop_id for s in results[:2]] == ["A_EST", "A_OUEST"]


async def test_stop_times_cache_is_bounded_lru(tmp_path, monkeypatch) -> None:
    """Le cache stop_times évince les entrées les moins récemment utilisées au-delà de la limite."""
    import zipfile

    import custom_components.palmbus.gtfs_static as mod

    monkeypatch.setattr(mod, "STOP_TIMES_CACHE_MAX_SIZE", 2)

    path = tmp_path / "lru.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "stops.txt",
            "stop_id,stop_name,stop_lat,stop_lon\nS1,A,43.5,7.0\nS2,B,43.5,7.0\nS3,C,43.5,7.0\n",
        )
        archive.writestr("routes.txt", "route_id,route_short_name,route_long_name\nR1,1,L1\n")
        archive.writestr("trips.txt", "route_id,service_id,trip_id,trip_headsign\nR1,S,T1,Dest\n")
        archive.writestr(
            "stop_times.txt",
            "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
            "T1,08:00:00,08:00:00,S1,1\nT1,08:05:00,08:05:00,S2,2\nT1,08:10:00,08:10:00,S3,3\n",
        )

    data = await _load(str(path))
    await data.async_load_stop_times("S1")
    await data.async_load_stop_times("S2")
    # Accès à S1 -> S2 devient la moins récemment utilisée.
    assert data.cached_stop_times("S1")
    await data.async_load_stop_times("S3")
    assert set(data._stop_times_cache) == {"S1", "S3"}
    assert set(data._trip_ids_cache) == {"S1", "S3"}


def test_stop_times_empty_or_malformed_header_does_not_crash(tmp_path) -> None:
    """Un stop_times.txt vide ou sans colonnes attendues renvoie {} proprement."""
    import zipfile

    for content in ("", "foo,bar\n1,2\n"):
        path = tmp_path / f"bad_{len(content)}.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("stop_times.txt", content)
        assert GtfsStaticData._stop_times_for_stops_sync(str(path), frozenset({"S1"})) == {}


async def test_stop_headsign_disambiguation_and_preserialized_geojson(gtfs_zip_path: str) -> None:
    """format_stop_label affiche les lignes et directions, et le GeoJSON est pré-sérialisé."""
    import json

    data = await _load(gtfs_zip_path)
    await data.async_load_stop_times("S1")
    label = data.format_stop_label(data.stops["S1"])
    assert "Hôtel de Ville" in label
    assert "2 → La Bocca" in label
    assert "21 → Gare SNCF" in label
    assert "(S1)" in label

    raw_net = await data.async_network_geojson_bytes()
    assert await data.async_network_geojson_bytes() is raw_net
    assert json.loads(raw_net)["type"] == "FeatureCollection"

    raw_pub = await data.async_public_lines_bytes()
    assert await data.async_public_lines_bytes() is raw_pub
    filtered = json.loads(await data.async_public_lines_bytes({"2"}))
    assert [f["properties"]["ligne"] for f in filtered["features"]] == ["2"]
