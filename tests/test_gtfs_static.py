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
        (st.trip_id, when) for st, when in data.scheduled_departures("S1", start, start + timedelta(hours=10))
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
    stops = {f["properties"]["nom"]: f for f in network["features"] if f["properties"]["type"] == "arret"}

    line2 = next(f for f in lines if f["properties"]["ligne"] == "2")
    assert line2["properties"]["couleur"] == "#3FB5E8"
    # Gare SNCF → Hôtel de Ville → La Bocca, en [lon, lat].
    assert line2["geometry"]["coordinates"] == [[7.02, 43.553], [7.01, 43.551], [6.98, 43.55]]
    assert [line["ligne"] for line in stops["Hôtel de Ville"]["properties"]["lignes"]] == ["2", "21"]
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
