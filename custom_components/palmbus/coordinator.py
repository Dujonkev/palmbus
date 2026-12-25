"""Coordinateur de mise à jour pour Palm Bus (GTFS + GTFS-RT)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
import logging
from zoneinfo import ZoneInfo

from google.transit import gtfs_realtime_pb2

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_AVAILABLE_LINES,
    DEFAULT_SCAN_INTERVAL,
    DEPARTURE_PAST_TOLERANCE,
    DOMAIN,
    GTFS_RT_ALERTS_URL,
    GTFS_RT_TRIP_UPDATES_URL,
    GTFS_RT_VEHICLE_POSITIONS_URL,
    LATE_BUS_WINDOW,
    MAX_PLAUSIBLE_EARLINESS,
    MAX_KEPT_DEPARTURES,
    SCHEDULE_HORIZON,
    TIMEZONE,
)
from .feeds import async_get_feed, error_text
from .gtfs_static import (
    GtfsStaticData,
    StopTime,
    _line_sort_key,
    _parse_gtfs_date,
    async_get_static_data,
)
from .repairs import async_clear_missing_stop, async_report_missing_stop

_LOGGER = logging.getLogger(__name__)

# Fin du « jour de service » : les bus de nuit après minuit comptent pour la veille.
SERVICE_DAY_END_HOUR = 4
# Écart maximal (en secondes) pour rattacher un TripUpdate sans start_date à un passage théorique.
_RT_MATCH_WINDOW_SECONDS = 6 * 3600


@dataclass
class Departure:
    """Un prochain passage à l'arrêt suivi."""

    trip_id: str
    route_id: str
    line: str
    headsign: str
    color: str | None
    scheduled: datetime | None
    estimated: datetime
    realtime: bool
    delay_minutes: int | None
    # Bus affecté à la course (numéro de parc) et sa dernière position connue.
    vehicle: str | None = None
    vehicle_lat: float | None = None
    vehicle_lon: float | None = None
    # Mode « arrêts autour de moi » : arrêt de passage et sa distance (m).
    stop_name: str | None = None
    stop_distance: int | None = None


@dataclass
class VehicleRef:
    """Bus affecté à une course, d'après les flux temps réel."""

    label: str
    lat: float | None = None
    lon: float | None = None


@dataclass
class Alert:
    """Une perturbation en cours sur une ligne ou un arrêt suivi."""

    route_id: str | None
    line: str | None
    header: str
    description: str
    route_ids: tuple[str, ...] = ()
    lines: tuple[str, ...] = ()


@dataclass
class PalmBusData:
    """Résultat d'une mise à jour du coordinateur."""

    stop_name: str
    # Les `max_departures` prochains passages (toutes lignes suivies confondues).
    departures: list[Departure] = field(default_factory=list)
    # Liste plus longue, utilisée par les capteurs « par ligne ».
    all_departures: list[Departure] = field(default_factory=list)
    alerts: list[Alert] = field(default_factory=list)
    realtime_available: bool = True
    # Mode « arrêts autour de moi » : arrêts retenus (nom, distance, ids).
    nearby_stops: list[dict] = field(default_factory=list)
    # Dernier passage théorique de la soirée (service jusqu'à 4 h du matin).
    last_departure: Departure | None = None
    position_known: bool = True


@dataclass
class _RealtimeTrip:
    """Ce que le flux temps réel dit d'une course, vu depuis l'arrêt suivi."""

    canceled: bool = False
    # Horaire estimé à l'arrêt suivi, s'il figure dans le flux.
    estimated: datetime | None = None
    delay_seconds: int | None = None
    skipped: bool = False
    start_date: date | None = None
    # Mises à jour pour d'autres arrêts : (stop_sequence, retard en s).
    other_updates: list[tuple[int | None, int | None]] = field(default_factory=list)


class PalmBusCoordinator(DataUpdateCoordinator[PalmBusData]):
    """Combine horaires théoriques (GTFS) et temps réel (GTFS-RT) pour un arrêt."""

    def __init__(
        self,
        hass: HomeAssistant,
        static_data: GtfsStaticData,
        *,
        config_entry: ConfigEntry | None = None,
        stop_id: str,
        stop_name: str,
        line_filter: list[str] | None,
        max_departures: int,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{stop_id}",
            update_interval=DEFAULT_SCAN_INTERVAL,
            config_entry=config_entry,
        )
        self.static_data = static_data
        self._last_static_fetched_at = static_data.fetched_at
        self.stop_id = stop_id
        self.stop_name = stop_name
        self.line_filter = set(line_filter) if line_filter else None
        self.max_departures = max_departures

    async def _async_update_data(self) -> PalmBusData:
        # Les données statiques (noms de lignes, couleurs, destinations,
        # horaires) sont partagées entre toutes les entrées configurées et ne
        # sont re-téléchargées que lorsque le cache dépasse STATIC_DATA_MAX_AGE.
        try:
            self.static_data = await async_get_static_data(self.hass)
        except Exception:  # pylint: disable=broad-except
            _LOGGER.debug(
                "Rafraîchissement du GTFS statique Palm Bus impossible, "
                "utilisation des données déjà en mémoire",
                exc_info=True,
            )

        if self.static_data.stops and self.stop_id not in self.static_data.stops:
            async_report_missing_stop(self.hass, self.config_entry, self.stop_id, self.stop_name)
        else:
            async_clear_missing_stop(self.hass, self.config_entry)

        stop_times: list[StopTime] = []
        try:
            stop_times = await self.static_data.async_load_stop_times(self.stop_id)
        except Exception:  # pylint: disable=broad-except
            _LOGGER.warning(
                "Horaires théoriques indisponibles pour l'arrêt %s", self.stop_id, exc_info=True
            )

        self._refresh_available_lines_if_needed()

        trip_feed: gtfs_realtime_pb2.FeedMessage | None = None
        try:
            trip_feed = await self._async_fetch_feed(GTFS_RT_TRIP_UPDATES_URL)
        except Exception as err:  # pylint: disable=broad-except
            if not stop_times:
                raise UpdateFailed(
                    f"Impossible de récupérer le flux temps réel Palm Bus : {error_text(err)}"
                ) from err
            _LOGGER.debug(
                "Flux temps réel Palm Bus indisponible, horaires théoriques seuls : %s",
                error_text(err),
            )

        # Numéro et position du bus affecté à chaque course (facultatif).
        vehicles: dict[str, VehicleRef] = {}
        if trip_feed is not None:
            vehicles.update(_vehicles_from_trip_updates(trip_feed))
        try:
            positions = await self._async_fetch_feed(GTFS_RT_VEHICLE_POSITIONS_URL)
            vehicles.update(_vehicles_from_positions(positions, vehicles))
        except Exception:  # pylint: disable=broad-except
            _LOGGER.debug("Flux des positions Palm Bus indisponible, ignoré", exc_info=True)

        try:
            all_departures = self._build_departures(trip_feed, stop_times, vehicles)
        except Exception as err:  # pylint: disable=broad-except
            raise UpdateFailed(
                f"Réponse GTFS-RT Palm Bus invalide ou inattendue : {error_text(err)}"
            ) from err

        served_routes = {r.route_id for r in self.static_data.routes_for_stop_id(self.stop_id)}
        served_routes.update(d.route_id for d in all_departures if d.route_id)

        alerts: list[Alert] = []
        try:
            alert_feed = await self._async_fetch_feed(GTFS_RT_ALERTS_URL)
            alerts = self._extract_alerts(alert_feed, route_ids=served_routes)
        except Exception:  # pylint: disable=broad-except
            _LOGGER.debug("Flux d'alertes Palm Bus indisponible, ignoré", exc_info=True)

        return PalmBusData(
            stop_name=self.stop_name,
            departures=all_departures[: self.max_departures],
            all_departures=all_departures,
            alerts=alerts,
            realtime_available=trip_feed is not None,
            last_departure=self._last_departure_tonight(),
        )

    def _refresh_available_lines_if_needed(self) -> None:
        """Met à jour la liste des lignes de l'entrée lorsque le GTFS statique est rechargé."""
        if self.static_data.fetched_at == self._last_static_fetched_at:
            return
        self._last_static_fetched_at = self.static_data.fetched_at
        entry = self.config_entry
        if entry is None or entry.state is not ConfigEntryState.LOADED:
            return
        routes = self.static_data.routes_for_stop_id(self.stop_id)
        if not routes:
            return
        new_lines = [{"route_id": r.route_id, "short_name": r.short_name} for r in routes]
        if new_lines != entry.data.get(CONF_AVAILABLE_LINES):
            self.hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_AVAILABLE_LINES: new_lines}
            )

    def _last_departure_tonight(self) -> Departure | None:
        """Dernier passage théorique d'ici la fin du service (4 h du matin)."""
        tz = ZoneInfo(TIMEZONE)
        now = datetime.now(UTC)
        local = now.astimezone(tz)
        end_day = (
            local.date() if local.hour < SERVICE_DAY_END_HOUR else local.date() + timedelta(days=1)
        )
        end = datetime(end_day.year, end_day.month, end_day.day, SERVICE_DAY_END_HOUR, tzinfo=tz)
        last: Departure | None = None
        for stop_time, scheduled in self.static_data.scheduled_departures(
            self.stop_id, now, end.astimezone(UTC)
        ):
            route_id = self._route_for_trip(stop_time.trip_id)
            if self.line_filter and route_id not in self.line_filter:
                continue
            last = self._make_departure(
                stop_time.trip_id,
                route_id,
                scheduled=scheduled,
                estimated=scheduled,
                realtime=False,
                delay_minutes=None,
            )
        return last

    async def _async_fetch_feed(self, url: str) -> gtfs_realtime_pb2.FeedMessage:
        return await async_get_feed(self.hass, url)

    # -- Construction de la liste des passages --------------------------------

    def _route_for_trip(self, trip_id: str, rt_route_id: str = "") -> str:
        return _route_for_trip(self.static_data, trip_id, rt_route_id)

    def _make_departure(
        self,
        trip_id: str,
        route_id: str,
        *,
        scheduled: datetime | None,
        estimated: datetime,
        realtime: bool,
        delay_minutes: int | None,
    ) -> Departure:
        return _make_departure(
            self.static_data,
            trip_id,
            route_id,
            scheduled=scheduled,
            estimated=estimated,
            realtime=realtime,
            delay_minutes=delay_minutes,
        )

    def _parse_realtime(
        self, feed: gtfs_realtime_pb2.FeedMessage, stop_id: str | None = None
    ) -> dict[str, tuple[str, _RealtimeTrip]]:
        """trip_id -> (route_id, infos temps réel pour l'arrêt suivi)."""
        return _parse_realtime(self.static_data, feed, stop_id or self.stop_id)

    def _build_departures(
        self,
        feed: gtfs_realtime_pb2.FeedMessage | None,
        stop_times: list[StopTime],
        vehicles: dict[str, VehicleRef] | None = None,
        stop_id: str | None = None,
    ) -> list[Departure]:
        return build_stop_departures(
            self.static_data,
            stop_id or self.stop_id,
            feed,
            vehicles=vehicles,
            line_filter=self.line_filter,
        )

    def _extract_alerts(
        self,
        feed: gtfs_realtime_pb2.FeedMessage,
        stop_ids: set[str] | None = None,
        route_ids: set[str] | None = None,
    ) -> list[Alert]:
        """Perturbations actives de l'arrêt (ou des arrêts) et des lignes suivies.

        `route_ids` restreint aux lignes qui desservent les arrêts concernés.
        """
        return extract_active_alerts(
            self.static_data,
            feed,
            stop_ids=stop_ids or {self.stop_id},
            route_ids=route_ids,
            line_filter=self.line_filter,
        )


_BUS_PASSED = object()


def _route_for_trip(static_data: GtfsStaticData, trip_id: str, rt_route_id: str = "") -> str:
    # `route_id` est optionnel dans GTFS-RT : certains producteurs le
    # laissent vide et s'attendent à ce qu'on le retrouve via `trip_id`
    # dans le GTFS statique (trips.txt).
    trip_info = static_data.trip_info(trip_id)
    return rt_route_id or (trip_info.route_id if trip_info else "")


def _make_departure(
    static_data: GtfsStaticData,
    trip_id: str,
    route_id: str,
    *,
    scheduled: datetime | None,
    estimated: datetime,
    realtime: bool,
    delay_minutes: int | None,
) -> Departure:
    trip_info = static_data.trip_info(trip_id)
    route_info = static_data.route_info(route_id) if route_id else None
    return Departure(
        trip_id=trip_id,
        route_id=route_id,
        line=(route_info.short_name if route_info else route_id) or "?",
        headsign=(trip_info.headsign if trip_info else "") or "",
        color=(route_info.color if route_info else None),
        scheduled=scheduled,
        estimated=estimated,
        realtime=realtime,
        delay_minutes=delay_minutes,
    )


def _parse_realtime(
    static_data: GtfsStaticData, feed: gtfs_realtime_pb2.FeedMessage, stop_id: str
) -> dict[str, tuple[str, _RealtimeTrip]]:
    """trip_id -> (route_id, infos temps réel pour un arrêt donné)."""
    trips: dict[str, tuple[str, _RealtimeTrip]] = {}
    for entity in feed.entity:
        if not entity.HasField("trip_update"):
            continue
        trip_update = entity.trip_update
        trip_desc = trip_update.trip
        trip_id = trip_desc.trip_id
        if not trip_id:
            continue
        start_date = _parse_gtfs_date(trip_desc.start_date) if trip_desc.start_date else None
        info = _RealtimeTrip(
            canceled=trip_desc.schedule_relationship == trip_desc.CANCELED,
            start_date=start_date,
        )
        for stu in trip_update.stop_time_update:
            sequence = stu.stop_sequence if stu.HasField("stop_sequence") else None
            delay = _stu_delay(stu)
            if stu.stop_id == stop_id and info.estimated is None and not info.skipped:
                if stu.schedule_relationship == stu.SKIPPED:
                    info.skipped = True
                    continue
                info.estimated = _effective_time(stu)
                info.delay_seconds = delay
            else:
                info.other_updates.append((sequence, delay))
        trips[trip_id] = (_route_for_trip(static_data, trip_id, trip_desc.route_id), info)
    return trips


def _rt_matches_scheduled(
    info: _RealtimeTrip, scheduled: datetime, service_day: date, now: datetime
) -> bool:
    """Vérifie qu'un TripUpdate correspond bien à cette occurrence (et non au lendemain)."""
    if info.start_date is not None:
        return info.start_date == service_day
    if info.estimated is not None:
        return abs((info.estimated - scheduled).total_seconds()) <= _RT_MATCH_WINDOW_SECONDS
    return abs((scheduled - now).total_seconds()) <= _RT_MATCH_WINDOW_SECONDS


def build_stop_departures(
    static_data: GtfsStaticData,
    stop_id: str,
    feed: gtfs_realtime_pb2.FeedMessage | None,
    *,
    vehicles: dict[str, VehicleRef] | None = None,
    line_filter: set[str] | None = None,
    now: datetime | None = None,
) -> list[Departure]:
    """Construit la liste triée des prochains passages pour un arrêt."""
    now = now or datetime.now(UTC)
    tz = ZoneInfo(TIMEZONE)
    past_cutoff = now - DEPARTURE_PAST_TOLERANCE
    realtime = _parse_realtime(static_data, feed, stop_id) if feed is not None else {}
    departures: list[Departure] = []
    handled: set[tuple[str, date]] = set()
    rt_consumed: set[str] = set()

    def wanted(route_id: str) -> bool:
        if not line_filter:
            return True
        return bool(route_id) and route_id in line_filter

    # 1) Horaires théoriques, corrigés par le temps réel quand il existe.
    for stop_time, scheduled in static_data.scheduled_departures(
        stop_id, now - LATE_BUS_WINDOW, now + SCHEDULE_HORIZON
    ):
        trip_id = stop_time.trip_id
        service_day = (scheduled.astimezone(tz) - timedelta(hours=SERVICE_DAY_END_HOUR)).date()
        trip_key = (trip_id, service_day)
        if trip_key in handled:
            continue  # course qui repasse deux fois à l'arrêt le même jour : premier passage
        route_id = _route_for_trip(static_data, trip_id)
        rt = realtime.get(trip_id)
        if rt is not None and (
            trip_id in rt_consumed or not _rt_matches_scheduled(rt[1], scheduled, service_day, now)
        ):
            rt = None
        if rt is not None:
            route_id = rt[0] or route_id
        if not wanted(route_id):
            continue

        if rt is None:
            if scheduled < past_cutoff:
                continue
            handled.add(trip_key)
            departures.append(
                _make_departure(
                    static_data,
                    trip_id,
                    route_id,
                    scheduled=scheduled,
                    estimated=scheduled,
                    realtime=False,
                    delay_minutes=None,
                )
            )
            continue

        info = rt[1]
        handled.add(trip_key)
        rt_consumed.add(trip_id)
        if info.canceled or info.skipped:
            continue
        if info.estimated is not None:
            estimated = info.estimated
            delay = info.delay_seconds
            if delay is None:
                delay = int((estimated - scheduled).total_seconds())
        else:
            delay = _propagated_delay(info.other_updates, stop_time.stop_sequence)
            if delay is _BUS_PASSED:
                continue
            if delay is None:
                # Course présente dans le flux mais sans information
                # exploitable pour cet arrêt : horaire théorique.
                if scheduled < past_cutoff:
                    continue
                departures.append(
                    _make_departure(
                        static_data,
                        trip_id,
                        route_id,
                        scheduled=scheduled,
                        estimated=scheduled,
                        realtime=False,
                        delay_minutes=None,
                    )
                )
                continue
            estimated = scheduled + timedelta(seconds=delay)
        if scheduled - estimated > MAX_PLAUSIBLE_EARLINESS:
            # Bus déjà à quai au terminus : le flux annonce « maintenant » pour
            # ses prochains départs. Un bus ne part pas si tôt : horaire théorique.
            departures.append(
                _make_departure(
                    static_data,
                    trip_id,
                    route_id,
                    scheduled=scheduled,
                    estimated=scheduled,
                    realtime=False,
                    delay_minutes=None,
                )
            )
            continue
        if estimated < past_cutoff:
            continue
        departures.append(
            _make_departure(
                static_data,
                trip_id,
                route_id,
                scheduled=scheduled,
                estimated=estimated,
                realtime=True,
                delay_minutes=round(delay / 60),
            )
        )

    # 2) Courses temps réel absentes des horaires théoriques (courses
    #    ajoutées, GTFS statique pas encore à jour, etc.).
    for trip_id, (route_id, info) in realtime.items():
        if trip_id in rt_consumed or info.canceled or info.skipped or info.estimated is None:
            continue
        if info.estimated < past_cutoff or not wanted(route_id):
            continue
        departures.append(
            _make_departure(
                static_data,
                trip_id,
                route_id,
                scheduled=None,
                estimated=info.estimated,
                realtime=True,
                delay_minutes=(
                    round(info.delay_seconds / 60) if info.delay_seconds is not None else None
                ),
            )
        )

    if vehicles:
        for dep in departures:
            ref = vehicles.get(dep.trip_id)
            if ref is not None:
                dep.vehicle, dep.vehicle_lat, dep.vehicle_lon = ref.label, ref.lat, ref.lon

    departures.sort(key=lambda dep: dep.estimated)
    return departures[:MAX_KEPT_DEPARTURES]


def _is_alert_active(alert, now_ts: int) -> bool:
    """Indique si l'alerte est active à l'instant `now_ts` selon `active_period`."""
    if not alert.active_period:
        return True
    for period in alert.active_period:
        start = period.start or 0
        end = period.end or 0
        if (start == 0 or now_ts >= start) and (end == 0 or now_ts <= end):
            return True
    return False


def extract_active_alerts(
    static_data: GtfsStaticData,
    feed: gtfs_realtime_pb2.FeedMessage,
    *,
    stop_ids: set[str] | None = None,
    route_ids: set[str] | None = None,
    line_filter: set[str] | None = None,
    now: datetime | None = None,
) -> list[Alert]:
    """Extrait les perturbations actives correspondant aux arrêts et lignes demandés."""
    now_ts = int((now or datetime.now(UTC)).timestamp())
    alerts: list[Alert] = []
    for entity in feed.entity:
        if not entity.HasField("alert"):
            continue
        alert = entity.alert
        if not _is_alert_active(alert, now_ts):
            continue

        matched_routes: list[str] = []
        seen_routes: set[str] = set()
        concerns_stop = False
        for informed in alert.informed_entity:
            if stop_ids and informed.stop_id and informed.stop_id in stop_ids:
                concerns_stop = True
            if informed.route_id:
                if line_filter and informed.route_id not in line_filter:
                    continue
                if route_ids is not None and informed.route_id not in route_ids:
                    continue
                if informed.route_id not in seen_routes:
                    seen_routes.add(informed.route_id)
                    matched_routes.append(informed.route_id)

        if not concerns_stop and not matched_routes:
            continue

        header = _best_translation(alert.header_text)
        description = _best_translation(alert.description_text)
        if not header and not description:
            continue

        matched_routes.sort(key=lambda rid: _line_sort_key(static_data.route_info(rid).short_name))
        matched_lines = tuple(static_data.route_info(rid).short_name for rid in matched_routes)
        alerts.append(
            Alert(
                route_id=matched_routes[0] if matched_routes else None,
                line=", ".join(matched_lines) if matched_lines else None,
                header=header,
                description=description,
                route_ids=tuple(matched_routes),
                lines=matched_lines,
            )
        )
    return alerts


def _vehicles_from_trip_updates(feed: gtfs_realtime_pb2.FeedMessage) -> dict[str, VehicleRef]:
    """trip_id -> bus, d'après le champ `vehicle` des TripUpdates (sans position)."""
    found: dict[str, VehicleRef] = {}
    for entity in feed.entity:
        if not entity.HasField("trip_update"):
            continue
        update = entity.trip_update
        if not update.trip.trip_id or not update.HasField("vehicle"):
            continue
        label = update.vehicle.label or update.vehicle.id
        if label:
            found[update.trip.trip_id] = VehicleRef(label)
    return found


def _vehicles_from_positions(
    feed: gtfs_realtime_pb2.FeedMessage, known: dict[str, VehicleRef]
) -> dict[str, VehicleRef]:
    """trip_id -> bus avec sa position, d'après le flux VehiclePositions."""
    found: dict[str, VehicleRef] = {}
    for entity in feed.entity:
        if not entity.HasField("vehicle"):
            continue
        pos = entity.vehicle
        trip_id = pos.trip.trip_id if pos.HasField("trip") else ""
        if not trip_id:
            continue
        label = (
            pos.vehicle.label
            or pos.vehicle.id
            or (known[trip_id].label if trip_id in known else "")
        )
        if not label:
            continue
        lat = pos.position.latitude if pos.HasField("position") else None
        lon = pos.position.longitude if pos.HasField("position") else None
        found[trip_id] = VehicleRef(label, lat, lon)
    return found


def _stu_delay(stu) -> int | None:
    """Retard (en secondes) annoncé par une mise à jour d'arrêt."""
    if stu.HasField("departure") and stu.departure.HasField("delay"):
        return stu.departure.delay
    if stu.HasField("arrival") and stu.arrival.HasField("delay"):
        return stu.arrival.delay
    return None


def _effective_time(stu) -> datetime | None:
    """Détermine l'heure de passage effective (départ, sinon arrivée)."""
    epoch: int | None = None
    if stu.HasField("departure") and stu.departure.HasField("time"):
        epoch = stu.departure.time
    elif stu.HasField("arrival") and stu.arrival.HasField("time"):
        epoch = stu.arrival.time
    if not epoch:
        return None
    return datetime.fromtimestamp(epoch, tz=UTC)


def _propagated_delay(updates: list[tuple[int | None, int | None]], our_sequence: int | None):
    """Retard à appliquer à notre arrêt d'après les arrêts voisins (règle GTFS-RT).

    - Retourne `_BUS_PASSED` si toutes les mises à jour concernent des arrêts
      situés après le nôtre : le bus est déjà passé.
    - Retourne le retard de la dernière mise à jour située avant notre arrêt
      (le retard se propage aux arrêts suivants).
    - Retourne None si on ne peut rien conclure.
    """
    if our_sequence is None:
        return None
    known = [(seq, delay) for seq, delay in updates if seq is not None]
    if not known:
        return None
    before = [(seq, delay) for seq, delay in known if seq < our_sequence]
    if not before:
        return _BUS_PASSED
    return max(before, key=lambda item: item[0])[1]


def _best_translation(translated_string) -> str:
    """Choisit la traduction française si disponible, sinon la première."""
    fr_text = ""
    fallback = ""
    for translation in translated_string.translation:
        if not fallback:
            fallback = translation.text
        if translation.language in ("fr", "fr-FR"):
            fr_text = translation.text
            break
    return fr_text or fallback
