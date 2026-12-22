"""Téléchargement et analyse du GTFS statique de Palm Bus.

Le fichier GTFS statique sert à :
- rechercher un arrêt par son nom (config flow) ;
- lister les lignes et directions qui desservent un arrêt donné (config flow) ;
- retrouver le nom court d'une ligne, sa couleur et la destination
  (trip_headsign) d'une course pour l'affichage ;
- calculer les horaires théoriques d'un arrêt suivi, utilisés en secours
  quand une course n'est pas (ou plus) présente dans le flux temps réel.

stop_times.txt compte plus d'un million de lignes sur ce réseau : il n'est
jamais chargé en entier. Pour chaque arrêt suivi, on n'en extrait qu'une
fois (par version du GTFS) les quelques milliers de lignes qui le
concernent, dans un executor.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Iterable
import csv
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
import io
import json
import logging
import os
import time
import unicodedata
import zipfile
from zoneinfo import ZoneInfo

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    DEFAULT_ROUTE_COLOR,
    DEFAULT_ROUTE_TEXT_COLOR,
    DOMAIN,
    MAX_SEARCH_RESULTS,
    STATIC_DATA_MAX_AGE,
    STATIC_GTFS_URL,
    STATIC_REFRESH_RETRY_INTERVAL,
    STOP_TIMES_CACHE_MAX_SIZE,
    TIMEZONE,
    sanitize_hex_color,
)

_LOGGER = logging.getLogger(__name__)

# Le zip GTFS (~15 Mo) est mis en cache dans <config>/palmbus/ et non dans
# .storage/, qui est réservé aux stores JSON de Home Assistant et inclus dans
# chaque sauvegarde.
_CACHE_DIRNAME = DOMAIN
_CACHE_FILENAME = "gtfs_static.zip"
_LEGACY_CACHE_FILENAME = "palmbus_gtfs_static.zip"
_HASS_DATA_KEY = "static_gtfs"
_LOCK_KEY = "static_gtfs_lock"

_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=90)


@dataclass
class StopInfo:
    """Un arrêt du réseau."""

    stop_id: str
    name: str
    lat: float | None = None
    lon: float | None = None


@dataclass
class RouteInfo:
    """Une ligne du réseau."""

    route_id: str
    short_name: str
    long_name: str
    color: str | None = None
    text_color: str | None = None


@dataclass
class TripInfo:
    """Une course (trip) du réseau."""

    route_id: str
    headsign: str
    service_id: str = ""
    shape_id: str = ""
    direction_id: str = ""


@dataclass(frozen=True)
class StopTime:
    """Un passage théorique d'une course à l'arrêt suivi."""

    trip_id: str
    seconds: int  # secondes depuis « midi moins 12 h » du jour de service (peut dépasser 24 h)
    stop_sequence: int | None


@dataclass
class ServiceCalendar:
    """Une ligne de calendar.txt."""

    weekdays: tuple[bool, bool, bool, bool, bool, bool, bool]  # lundi → dimanche
    start: date
    end: date


@dataclass
class GtfsStaticData:
    """Contenu utile du GTFS statique, une fois analysé."""

    stops: dict[str, StopInfo] = field(default_factory=dict)
    routes: dict[str, RouteInfo] = field(default_factory=dict)
    trips: dict[str, TripInfo] = field(default_factory=dict)
    calendar: dict[str, ServiceCalendar] = field(default_factory=dict)
    # service_id -> {date: True (ajouté) / False (supprimé)}
    calendar_dates: dict[str, dict[date, bool]] = field(default_factory=dict)
    fetched_at: float = 0.0
    last_attempt_at: float = 0.0
    _zip_path: str | None = field(default=None, repr=False)
    _trip_ids_cache: OrderedDict[str, set[str]] = field(default_factory=OrderedDict, repr=False)
    _stop_times_cache: OrderedDict[str, list[StopTime]] = field(
        default_factory=OrderedDict, repr=False
    )
    _network_cache: dict | None = field(default=None, repr=False)
    _network_json_bytes: bytes | None = field(default=None, repr=False)
    _public_lines_features: list[dict] | None = field(default=None, repr=False)
    _public_lines_json_bytes: bytes | None = field(default=None, repr=False)
    _network_lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    # Regroupement des lectures de stop_times.txt (voir async_load_stop_times_many).
    _st_pending: set[str] = field(default_factory=set, repr=False)
    _st_lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)

    # -- Chargement -----------------------------------------------------

    @classmethod
    async def async_load(
        cls,
        session: aiohttp.ClientSession,
        cache_path: str,
        *,
        force_refresh: bool = False,
        existing: GtfsStaticData | None = None,
        raise_on_error: bool = False,
    ) -> GtfsStaticData:
        """Charge le GTFS statique, en réutilisant le cache disque si récent."""
        loop = asyncio.get_running_loop()
        cache_exists = await loop.run_in_executor(None, os.path.exists, cache_path)
        need_download = force_refresh or not cache_exists
        if not need_download:
            mtime = await loop.run_in_executor(None, os.path.getmtime, cache_path)
            age = time.time() - mtime
            need_download = age > STATIC_DATA_MAX_AGE.total_seconds()

        attempt_at = time.monotonic()
        if need_download:
            try:
                await cls._async_download(session, cache_path)
            except Exception:  # pylint: disable=broad-except
                if existing is not None:
                    existing.last_attempt_at = time.monotonic()
                    if raise_on_error:
                        raise
                    _LOGGER.warning(
                        "Téléchargement du GTFS statique Palm Bus impossible, "
                        "conservation des données en mémoire (nouvel essai dans %d min)",
                        int(STATIC_REFRESH_RETRY_INTERVAL.total_seconds() // 60),
                    )
                    return existing
                cache_exists = await loop.run_in_executor(None, os.path.exists, cache_path)
                if cache_exists and not raise_on_error:
                    _LOGGER.warning(
                        "Téléchargement du GTFS statique Palm Bus impossible, "
                        "utilisation du cache local existant"
                    )
                else:
                    raise

        fetched_at = await loop.run_in_executor(None, os.path.getmtime, cache_path)
        data = cls(_zip_path=cache_path, fetched_at=fetched_at, last_attempt_at=attempt_at)
        await data._async_parse_light_tables()
        return data

    @staticmethod
    async def _async_download(session: aiohttp.ClientSession, cache_path: str) -> None:
        _LOGGER.debug("Téléchargement du GTFS statique Palm Bus")
        async with session.get(STATIC_GTFS_URL, timeout=_REQUEST_TIMEOUT) as resp:
            resp.raise_for_status()
            content = await resp.read()
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, GtfsStaticData._write_cache_sync, cache_path, content)

    @staticmethod
    def _write_cache_sync(cache_path: str, content: bytes) -> None:
        """Écrit le zip GTFS sur disque (appelé dans un executor, hors boucle asyncio)."""
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        tmp_path = f"{cache_path}.tmp"
        with open(tmp_path, "wb") as file:
            file.write(content)
        os.replace(tmp_path, cache_path)

    async def _async_parse_light_tables(self) -> None:
        """Analyse stops, routes, trips et calendriers (tables raisonnables)."""
        assert self._zip_path is not None
        loop = asyncio.get_running_loop()
        stops, routes, trips, calendar, calendar_dates = await loop.run_in_executor(
            None, self._parse_light_tables_sync, self._zip_path
        )
        self.stops = stops
        self.routes = routes
        self.trips = trips
        self.calendar = calendar
        self.calendar_dates = calendar_dates

    @staticmethod
    def _parse_light_tables_sync(
        zip_path: str,
    ) -> tuple[
        dict[str, StopInfo],
        dict[str, RouteInfo],
        dict[str, TripInfo],
        dict[str, ServiceCalendar],
        dict[str, dict[date, bool]],
    ]:
        stops: dict[str, StopInfo] = {}
        routes: dict[str, RouteInfo] = {}
        trips: dict[str, TripInfo] = {}
        calendar: dict[str, ServiceCalendar] = {}
        calendar_dates: dict[str, dict[date, bool]] = {}

        with zipfile.ZipFile(zip_path) as archive:
            names = set(archive.namelist())

            # calendar.txt et calendar_dates.txt sont tous deux facultatifs
            # dans la norme GTFS (au moins l'un des deux est présent).
            if "calendar.txt" in names:
                with archive.open("calendar.txt") as raw:
                    for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig")):
                        service_id = row.get("service_id")
                        start = _parse_gtfs_date(row.get("start_date"))
                        end = _parse_gtfs_date(row.get("end_date"))
                        if not service_id or start is None or end is None:
                            continue
                        calendar[service_id] = ServiceCalendar(
                            weekdays=tuple(
                                (row.get(day) or "0").strip() == "1" for day in _WEEKDAYS
                            ),
                            start=start,
                            end=end,
                        )

            if "calendar_dates.txt" in names:
                with archive.open("calendar_dates.txt") as raw:
                    for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig")):
                        service_id = row.get("service_id")
                        day = _parse_gtfs_date(row.get("date"))
                        exception = (row.get("exception_type") or "").strip()
                        if not service_id or day is None or exception not in ("1", "2"):
                            continue
                        calendar_dates.setdefault(service_id, {})[day] = exception == "1"

            with archive.open("stops.txt") as raw:
                for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig")):
                    stop_id = row.get("stop_id")
                    if not stop_id:
                        continue
                    try:
                        lat = float(row["stop_lat"]) if row.get("stop_lat") else None
                        lon = float(row["stop_lon"]) if row.get("stop_lon") else None
                    except ValueError:
                        lat = lon = None
                    stops[stop_id] = StopInfo(
                        stop_id=stop_id,
                        name=row.get("stop_name", stop_id),
                        lat=lat,
                        lon=lon,
                    )

            with archive.open("routes.txt") as raw:
                for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig")):
                    route_id = row.get("route_id")
                    if not route_id:
                        continue
                    routes[route_id] = RouteInfo(
                        route_id=route_id,
                        short_name=row.get("route_short_name") or route_id,
                        long_name=row.get("route_long_name") or "",
                        color=row.get("route_color") or None,
                        text_color=row.get("route_text_color") or None,
                    )

            with archive.open("trips.txt") as raw:
                for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig")):
                    trip_id = row.get("trip_id")
                    if not trip_id:
                        continue
                    trips[trip_id] = TripInfo(
                        route_id=row.get("route_id", ""),
                        headsign=row.get("trip_headsign") or "",
                        service_id=row.get("service_id") or "",
                        shape_id=row.get("shape_id") or "",
                        direction_id=row.get("direction_id") or "",
                    )

        return stops, routes, trips, calendar, calendar_dates

    # -- Recherche --------------------------------------------------------

    def search_stops(self, query: str) -> list[StopInfo]:
        """Recherche des arrêts dont le nom contient `query`."""
        query_norm = _normalize(query)
        if not query_norm:
            return []

        matches: list[StopInfo] = []
        seen_keys: set[tuple[str, str, str]] = set()
        for stop in self.stops.values():
            if query_norm in _normalize(stop.name):
                key = (
                    stop.name,
                    f"{stop.lat:.4f}" if stop.lat is not None else "",
                    f"{stop.lon:.4f}" if stop.lon is not None else "",
                )
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                matches.append(stop)
        matches.sort(key=lambda s: (s.name, s.stop_id))
        return matches[:MAX_SEARCH_RESULTS]

    def routes_for_stop_id(self, stop_id: str) -> list[RouteInfo]:
        """Retourne les lignes desservant un arrêt donné.

        Nécessite d'avoir parcouru stop_times.txt au préalable via
        `async_load_routes_for_stop`. Combine le résultat avec les tables
        trips/routes déjà chargées.
        """
        if stop_id in self._trip_ids_cache:
            self._trip_ids_cache.move_to_end(stop_id)
        route_ids: set[str] = set()
        for trip_id in self._trip_ids_cache.get(stop_id, ()):
            trip = self.trips.get(trip_id)
            if trip and trip.route_id:
                route_ids.add(trip.route_id)
        return sorted(
            (self.routes.get(rid) or RouteInfo(rid, rid, "") for rid in route_ids),
            key=lambda r: _line_sort_key(r.short_name),
        )

    def stop_routes_with_headsigns(self, stop_id: str) -> list[tuple[RouteInfo, list[str]]]:
        """Retourne les lignes et destinations (headsigns) desservant un arrêt."""
        if stop_id in self._trip_ids_cache:
            self._trip_ids_cache.move_to_end(stop_id)
        by_route: dict[str, set[str]] = {}
        for trip_id in self._trip_ids_cache.get(stop_id, ()):
            trip = self.trips.get(trip_id)
            if not trip or not trip.route_id:
                continue
            headsigns = by_route.setdefault(trip.route_id, set())
            if trip.headsign:
                headsigns.add(trip.headsign)
        result: list[tuple[RouteInfo, list[str]]] = []
        for rid, headsigns in by_route.items():
            route = self.routes.get(rid) or RouteInfo(rid, rid, "")
            result.append((route, sorted(headsigns)))
        result.sort(key=lambda item: _line_sort_key(item[0].short_name))
        return result

    def format_stop_label(self, stop: StopInfo) -> str:
        """Libellé lisible d'un arrêt avec aperçu des lignes et directions."""
        routes_info = self.stop_routes_with_headsigns(stop.stop_id)
        if not routes_info:
            return f"{stop.name} ({stop.stop_id})"
        parts: list[str] = []
        for route, headsigns in routes_info[:4]:
            if headsigns:
                dests = " / ".join(headsigns[:2])
                if len(headsigns) > 2:
                    dests += "…"
                parts.append(f"{route.short_name} → {dests}")
            else:
                parts.append(route.short_name)
        if len(routes_info) > 4:
            parts.append(f"+{len(routes_info) - 4}")
        return f"{stop.name} — {', '.join(parts)} ({stop.stop_id})"

    async def async_load_routes_for_stop(self, stop_id: str) -> list[RouteInfo]:
        """Parcourt stop_times.txt (une seule fois) pour trouver les lignes d'un arrêt."""
        await self.async_load_stop_times(stop_id)
        return self.routes_for_stop_id(stop_id)

    async def async_load_stop_times(self, stop_id: str) -> list[StopTime]:
        """Horaires théoriques d'un arrêt, extraits une seule fois de stop_times.txt."""
        await self.async_load_stop_times_many([stop_id])
        self._stop_times_cache.move_to_end(stop_id)
        return self._stop_times_cache[stop_id]

    async def async_load_stop_times_many(self, stop_ids: Iterable[str]) -> None:
        """Extrait les horaires de plusieurs arrêts en une seule lecture du fichier.

        stop_times.txt est de loin le plus gros fichier du GTFS : le parcourir
        une fois par arrêt prenait plus d'une minute au démarrage de Home
        Assistant sur une petite machine, avec plusieurs arrêts configurés et le
        mode « autour de moi ». Une seule lecture tourne à la fois ; les arrêts
        demandés pendant ce temps sont regroupés dans la lecture suivante.
        """
        wanted = set(stop_ids)
        for stop_id in wanted:
            if stop_id in self._stop_times_cache:
                self._stop_times_cache.move_to_end(stop_id)
                if stop_id in self._trip_ids_cache:
                    self._trip_ids_cache.move_to_end(stop_id)
        while missing := wanted - self._stop_times_cache.keys():
            self._st_pending |= missing
            async with self._st_lock:
                missing = wanted - self._stop_times_cache.keys()
                if not missing:
                    break
                batch = frozenset(self._st_pending | missing)
                self._st_pending = set()
                assert self._zip_path is not None
                loop = asyncio.get_running_loop()
                found = await loop.run_in_executor(
                    None, self._stop_times_for_stops_sync, self._zip_path, batch
                )
                for stop_id in batch:
                    stop_times = found.get(stop_id, [])
                    self._stop_times_cache[stop_id] = stop_times
                    self._stop_times_cache.move_to_end(stop_id)
                    self._trip_ids_cache[stop_id] = {st.trip_id for st in stop_times}
                    self._trip_ids_cache.move_to_end(stop_id)
                self._evict_stop_times_cache(protected=wanted)

    def _evict_stop_times_cache(self, protected: set[str] | None = None) -> None:
        """Borne le cache stop_times (LRU) pour éviter une croissance mémoire infinie."""
        limit = max(STOP_TIMES_CACHE_MAX_SIZE, len(protected) if protected else 0)
        while len(self._stop_times_cache) > limit:
            evicted, _ = self._stop_times_cache.popitem(last=False)
            self._trip_ids_cache.pop(evicted, None)

    @staticmethod
    def _stop_times_for_stop_sync(zip_path: str, stop_id: str) -> list[StopTime]:
        return GtfsStaticData._stop_times_for_stops_sync(zip_path, frozenset({stop_id})).get(
            stop_id, []
        )

    @staticmethod
    def _stop_times_for_stops_sync(
        zip_path: str, stop_ids: frozenset[str]
    ) -> dict[str, list[StopTime]]:
        result: dict[str, list[StopTime]] = {}
        with zipfile.ZipFile(zip_path) as archive:
            if "stop_times.txt" not in archive.namelist():
                return result
            with archive.open("stop_times.txt") as raw:
                reader = csv.reader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
                header = next(reader, None)
                if not header:
                    return result
                try:
                    stop_idx = header.index("stop_id")
                    trip_idx = header.index("trip_id")
                except ValueError:
                    return result
                dep_idx = header.index("departure_time") if "departure_time" in header else -1
                arr_idx = header.index("arrival_time") if "arrival_time" in header else -1
                seq_idx = header.index("stop_sequence") if "stop_sequence" in header else -1
                min_cols = max(stop_idx, trip_idx)
                for row in reader:
                    if len(row) <= min_cols or row[stop_idx] not in stop_ids:
                        continue
                    seconds = None
                    for idx in (dep_idx, arr_idx):
                        if 0 <= idx < len(row):
                            seconds = _parse_gtfs_time(row[idx])
                            if seconds is not None:
                                break
                    sequence = None
                    if 0 <= seq_idx < len(row):
                        try:
                            sequence = int(row[seq_idx])
                        except ValueError:
                            sequence = None
                    if seconds is None:
                        # Passage sans horaire (arrêt « interpolé ») : on le
                        # garde pour la liste des lignes, avec un horaire nul
                        # qui sera ignoré par scheduled_departures().
                        seconds = -1
                    result.setdefault(row[stop_idx], []).append(
                        StopTime(row[trip_idx], seconds, sequence)
                    )
        return result

    def cached_stop_times(self, stop_id: str) -> list[StopTime]:
        """Horaires déjà extraits pour cet arrêt (liste vide sinon)."""
        if stop_id in self._stop_times_cache:
            self._stop_times_cache.move_to_end(stop_id)
            return self._stop_times_cache[stop_id]
        return []

    # -- Horaires théoriques ------------------------------------------------

    def is_service_active(self, service_id: str, day: date) -> bool:
        """Indique si un service (calendar / calendar_dates) circule ce jour-là."""
        exceptions = self.calendar_dates.get(service_id)
        if exceptions is not None and day in exceptions:
            return exceptions[day]
        cal = self.calendar.get(service_id)
        if cal is None:
            return False
        return cal.start <= day <= cal.end and cal.weekdays[day.weekday()]

    def scheduled_departures(
        self, stop_id: str, start: datetime, end: datetime
    ) -> list[tuple[StopTime, datetime]]:
        """Passages théoriques (en UTC) à l'arrêt entre `start` et `end` (datetimes avec fuseau).

        Nécessite `async_load_stop_times(stop_id)` au préalable. Les horaires
        GTFS peuvent dépasser 24:00:00 (courses après minuit rattachées au
        jour de service de la veille), d'où la prise en compte de la veille.
        """
        stop_times = self._stop_times_cache.get(stop_id)
        if not stop_times:
            return []

        tz = ZoneInfo(TIMEZONE)
        first_day = start.astimezone(tz).date() - timedelta(days=1)
        last_day = end.astimezone(tz).date()
        results: list[tuple[StopTime, datetime]] = []

        day = first_day
        while day <= last_day:
            active: dict[str, bool] = {}
            # Référence GTFS officielle : « midi heure locale, converti en UTC,
            # moins 12 h écoulées » (exact même les jours de changement d'heure).
            reference = datetime(day.year, day.month, day.day, 12, tzinfo=tz).astimezone(
                UTC
            ) - timedelta(hours=12)
            for stop_time in stop_times:
                if stop_time.seconds < 0:
                    continue
                trip = self.trips.get(stop_time.trip_id)
                if trip is None:
                    continue
                if trip.service_id not in active:
                    active[trip.service_id] = self.is_service_active(trip.service_id, day)
                if not active[trip.service_id]:
                    continue
                when = reference + timedelta(seconds=stop_time.seconds)
                if start <= when <= end:
                    results.append((stop_time, when))
            day += timedelta(days=1)

        results.sort(key=lambda item: item[1])
        return results

    # -- Plan du réseau (tracés des lignes + arrêts) ----------------------

    async def async_network_geojson(self) -> dict:
        """Tracés des lignes et arrêts desservis, en GeoJSON (calculé une fois).

        Les tracés viennent de shapes.txt quand le GTFS en fournit ; sinon,
        on relie les arrêts de la course la plus longue de chaque sens.
        """
        async with self._network_lock:
            if self._network_cache is None:
                loop = asyncio.get_running_loop()
                self._network_cache = await loop.run_in_executor(None, self._build_network_sync)
        return self._network_cache

    async def async_network_geojson_bytes(self) -> bytes:
        """Version pré-sérialisée en JSON UTF-8 du plan complet du réseau."""
        network = await self.async_network_geojson()
        async with self._network_lock:
            if self._network_json_bytes is None:
                loop = asyncio.get_running_loop()
                self._network_json_bytes = await loop.run_in_executor(None, _encode_json, network)
        return self._network_json_bytes

    async def async_public_lines_bytes(self, wanted: set[str] | None = None) -> bytes:
        """Version pré-sérialisée en JSON UTF-8 des tracés de lignes seuls."""
        network = await self.async_network_geojson()
        async with self._network_lock:
            if self._public_lines_features is None:
                self._public_lines_features = _build_public_line_features(network)
            if not wanted:
                if self._public_lines_json_bytes is None:
                    payload = {
                        "type": "FeatureCollection",
                        "features": self._public_lines_features,
                    }
                    loop = asyncio.get_running_loop()
                    self._public_lines_json_bytes = await loop.run_in_executor(
                        None, _encode_json, payload
                    )
                return self._public_lines_json_bytes
            filtered = [
                f for f in self._public_lines_features if f["properties"]["ligne"] in wanted
            ]
        return _encode_json({"type": "FeatureCollection", "features": filtered})

    def _build_network_sync(self) -> dict:
        assert self._zip_path is not None
        with zipfile.ZipFile(self._zip_path) as archive:
            names = set(archive.namelist())

            # 1) Arrêts de chaque ligne, et nombre d'arrêts de chaque course.
            route_stops: dict[str, set[str]] = {}
            trip_lengths: dict[str, int] = {}
            if "stop_times.txt" in names:
                with archive.open("stop_times.txt") as raw:
                    reader = csv.reader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
                    header = next(reader, None)
                    if header:
                        try:
                            trip_idx = header.index("trip_id")
                            stop_idx = header.index("stop_id")
                        except ValueError:
                            trip_idx = stop_idx = -1
                        if trip_idx >= 0 and stop_idx >= 0:
                            min_cols = max(trip_idx, stop_idx)
                            for row in reader:
                                if len(row) <= min_cols:
                                    continue
                                trip = self.trips.get(row[trip_idx])
                                if trip is None:
                                    continue
                                route_stops.setdefault(trip.route_id, set()).add(row[stop_idx])
                                trip_lengths[row[trip_idx]] = trip_lengths.get(row[trip_idx], 0) + 1

            # 2) Tracés : shapes.txt si présent et utilisé par les courses.
            route_shapes: dict[str, set[str]] = {}
            for trip in self.trips.values():
                if trip.shape_id:
                    route_shapes.setdefault(trip.route_id, set()).add(trip.shape_id)
            shapes: dict[str, list[tuple[int, float, float]]] = {}
            if route_shapes and "shapes.txt" in names:
                wanted = set().union(*route_shapes.values())
                with archive.open("shapes.txt") as raw:
                    for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig")):
                        shape_id = row.get("shape_id")
                        if shape_id not in wanted:
                            continue
                        try:
                            point = (
                                int(row.get("shape_pt_sequence") or 0),
                                float(row["shape_pt_lat"]),
                                float(row["shape_pt_lon"]),
                            )
                        except (KeyError, ValueError):
                            continue
                        shapes.setdefault(shape_id, []).append(point)

            route_lines: dict[str, list[list[list[float]]]] = {}
            for route_id, shape_ids in route_shapes.items():
                for shape_id in sorted(shape_ids):
                    points = sorted(shapes.get(shape_id, []))
                    if len(points) >= 2:
                        route_lines.setdefault(route_id, []).append(
                            [[round(lon, 5), round(lat, 5)] for _, lat, lon in points]
                        )

            # 3) Repli : la course la plus longue de chaque sens, arrêt par arrêt.
            missing = {rid for rid in route_stops if rid not in route_lines}
            if missing and "stop_times.txt" in names:
                longest: dict[tuple[str, str], tuple[int, str]] = {}
                for trip_id, length in trip_lengths.items():
                    trip = self.trips[trip_id]
                    if trip.route_id not in missing:
                        continue
                    key = (trip.route_id, trip.direction_id)
                    if length > longest.get(key, (0, ""))[0]:
                        longest[key] = (length, trip_id)
                chosen = {trip_id: key[0] for key, (_, trip_id) in longest.items()}
                sequences: dict[str, list[tuple[int, str]]] = {}
                with archive.open("stop_times.txt") as raw:
                    reader = csv.reader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
                    header = next(reader, None)
                    if header:
                        try:
                            trip_idx = header.index("trip_id")
                            stop_idx = header.index("stop_id")
                        except ValueError:
                            trip_idx = stop_idx = -1
                        if trip_idx >= 0 and stop_idx >= 0:
                            seq_idx = (
                                header.index("stop_sequence") if "stop_sequence" in header else -1
                            )
                            min_cols = max(trip_idx, stop_idx)
                            for row in reader:
                                if len(row) <= min_cols or row[trip_idx] not in chosen:
                                    continue
                                try:
                                    seq = int(row[seq_idx]) if 0 <= seq_idx < len(row) else 0
                                except ValueError:
                                    seq = 0
                                sequences.setdefault(row[trip_idx], []).append((seq, row[stop_idx]))
                for trip_id, seq in sequences.items():
                    coords = []
                    for _, stop_id in sorted(seq):
                        stop = self.stops.get(stop_id)
                        if stop and stop.lat is not None and stop.lon is not None:
                            coords.append([round(stop.lon, 5), round(stop.lat, 5)])
                    if len(coords) >= 2:
                        route_lines.setdefault(chosen[trip_id], []).append(coords)

        features: list[dict] = []
        for route_id in sorted(
            route_lines, key=lambda rid: _line_sort_key(self.route_info(rid).short_name)
        ):
            route = self.route_info(route_id)
            color = sanitize_hex_color(route.color, DEFAULT_ROUTE_COLOR)
            text_color = sanitize_hex_color(route.text_color, DEFAULT_ROUTE_TEXT_COLOR)
            for coords in route_lines[route_id]:
                features.append(
                    {
                        "type": "Feature",
                        "geometry": {"type": "LineString", "coordinates": coords},
                        "properties": {
                            "type": "ligne",
                            "route_id": route_id,
                            "ligne": route.short_name,
                            "nom": route.long_name,
                            "couleur": color,
                            "couleur_texte": text_color,
                        },
                    }
                )

        stop_lines: dict[str, set[str]] = {}
        for route_id, stop_ids in route_stops.items():
            for stop_id in stop_ids:
                stop_lines.setdefault(stop_id, set()).add(route_id)
        for stop_id, route_ids in sorted(stop_lines.items()):
            stop = self.stops.get(stop_id)
            if stop is None or stop.lat is None or stop.lon is None:
                continue
            routes = sorted(
                (self.route_info(rid) for rid in route_ids),
                key=lambda r: _line_sort_key(r.short_name),
            )
            features.append(
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [stop.lon, stop.lat]},
                    "properties": {
                        "type": "arret",
                        "stop_id": stop_id,
                        "nom": stop.name,
                        "lignes": [
                            {
                                "ligne": r.short_name,
                                "couleur": sanitize_hex_color(r.color, DEFAULT_ROUTE_COLOR),
                                "couleur_texte": sanitize_hex_color(
                                    r.text_color, DEFAULT_ROUTE_TEXT_COLOR
                                ),
                            }
                            for r in routes
                        ],
                    },
                }
            )
        return {"type": "FeatureCollection", "features": features}

    def route_info(self, route_id: str) -> RouteInfo:
        return self.routes.get(route_id) or RouteInfo(route_id, route_id, "")

    def trip_info(self, trip_id: str) -> TripInfo | None:
        return self.trips.get(trip_id)

    def all_routes(self) -> list[RouteInfo]:
        """Toutes les lignes du réseau, triées."""
        return sorted(self.routes.values(), key=lambda r: _line_sort_key(r.short_name))

    def stop_name(self, stop_id: str) -> str:
        stop = self.stops.get(stop_id)
        return stop.name if stop else stop_id


_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _encode_json(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _build_public_line_features(network: dict) -> list[dict]:
    features: list[dict] = []
    for feature in network.get("features", []):
        props = feature.get("properties", {})
        if props.get("type") != "ligne":
            continue
        features.append(
            {
                "type": "Feature",
                "geometry": feature["geometry"],
                "properties": {
                    **props,
                    # Style « simplestyle », compris par de nombreuses cartes.
                    "stroke": props["couleur"],
                    "stroke-width": 4,
                    "stroke-opacity": 0.85,
                },
            }
        )
    return features


def _parse_gtfs_date(value: str | None) -> date | None:
    """« 20261126 » → date(2026, 11, 26)."""
    value = (value or "").strip()
    if len(value) != 8 or not value.isdigit():
        return None
    try:
        return date(int(value[:4]), int(value[4:6]), int(value[6:]))
    except ValueError:
        return None


def _parse_gtfs_time(value: str | None) -> int | None:
    """« 25:10:30 » → secondes depuis le début du jour de service."""
    parts = (value or "").strip().split(":")
    if len(parts) != 3:
        return None
    try:
        hours, minutes, seconds = (int(p) for p in parts)
    except ValueError:
        return None
    return hours * 3600 + minutes * 60 + seconds


def _normalize(text: str) -> str:
    """Minuscule et sans accents, pour une recherche tolérante."""
    text = text.strip().lower()
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c))


def _line_sort_key(short_name: str) -> tuple[int, str]:
    """Trie les lignes numériquement quand c'est possible (1, 2, ..., 10, 21, A, N20)."""
    digits = "".join(c for c in short_name if c.isdigit())
    if digits and digits == short_name:
        return (0, f"{int(digits):04d}")
    if digits:
        return (1, f"{int(digits):04d}{short_name}")
    return (2, short_name)


def _needs_refresh(cached: GtfsStaticData, now_wall: float, now_mono: float) -> bool:
    """Indique s'il faut tenter un rafraîchissement du GTFS statique."""
    if now_wall - cached.fetched_at < STATIC_DATA_MAX_AGE.total_seconds():
        return False
    return not (
        cached.last_attempt_at > 0
        and now_mono - cached.last_attempt_at < STATIC_REFRESH_RETRY_INTERVAL.total_seconds()
    )


def get_cached_static_data(hass: HomeAssistant) -> GtfsStaticData | None:
    """Retourne les données GTFS statiques déjà en mémoire (sans déclencher de téléchargement)."""
    domain_data = hass.data.get(DOMAIN)
    if not domain_data:
        return None
    return domain_data.get(_HASS_DATA_KEY)


async def async_get_static_data(
    hass: HomeAssistant,
    *,
    force_refresh: bool = False,
    raise_on_error: bool = False,
) -> GtfsStaticData:
    """Retourne les données GTFS statiques, partagées entre le config flow

    et les entrées déjà configurées, pour éviter les téléchargements
    répétés (le fichier fait ~15 Mo).
    """
    domain_data = hass.data.setdefault(DOMAIN, {})
    cached: GtfsStaticData | None = domain_data.get(_HASS_DATA_KEY)

    if (
        cached is not None
        and not force_refresh
        and not _needs_refresh(cached, time.time(), time.monotonic())
    ):
        return cached

    # Un verrou partagé évite que plusieurs arrêts configurés ne déclenchent
    # chacun leur propre téléchargement/analyse du zip (~15 Mo) en parallèle
    # au démarrage de Home Assistant ou quand le cache expire.
    lock: asyncio.Lock = domain_data.setdefault(_LOCK_KEY, asyncio.Lock())
    async with lock:
        # Une autre entrée a peut-être déjà rafraîchi les données pendant
        # qu'on attendait le verrou : on revérifie avant de télécharger.
        cached = domain_data.get(_HASS_DATA_KEY)
        if (
            cached is not None
            and not force_refresh
            and not _needs_refresh(cached, time.time(), time.monotonic())
        ):
            return cached

        session = async_get_clientsession(hass)
        cache_path = hass.config.path(_CACHE_DIRNAME, _CACHE_FILENAME)
        legacy_path = hass.config.path(".storage", _LEGACY_CACHE_FILENAME)
        await hass.async_add_executor_job(_remove_legacy_cache, legacy_path)
        data = await GtfsStaticData.async_load(
            session,
            cache_path,
            force_refresh=force_refresh,
            existing=cached,
            raise_on_error=raise_on_error,
        )
        domain_data[_HASS_DATA_KEY] = data
        return data


def _remove_legacy_cache(legacy_path: str) -> None:
    """Supprime l'ancien cache placé dans .storage/ (versions <= 1.2.0)."""
    for path in (legacy_path, f"{legacy_path}.tmp"):
        try:
            os.remove(path)
        except FileNotFoundError:
            continue
        except OSError as err:
            _LOGGER.debug("Suppression de l'ancien cache %s impossible : %s", path, err)
        else:
            _LOGGER.debug("Ancien cache GTFS supprimé : %s", path)
