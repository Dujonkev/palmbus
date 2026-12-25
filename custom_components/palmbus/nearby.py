"""Mode « arrêts autour de moi » : prochains passages aux arrêts proches d'une personne.

La position vient d'une entité `person`, `device_tracker` ou `zone` (attributs
`latitude` / `longitude`). Les arrêts situés dans le rayon choisi sont regroupés
par nom (les deux quais d'un même arrêt comptent pour un) et les plus proches
sont retenus. Leurs passages (théoriques corrigés par le temps réel) sont
fusionnés et triés.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import logging
import math

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.update_coordinator import UpdateFailed

from .const import GTFS_RT_ALERTS_URL, GTFS_RT_TRIP_UPDATES_URL, GTFS_RT_VEHICLE_POSITIONS_URL
from .coordinator import (
    Alert,
    Departure,
    PalmBusCoordinator,
    PalmBusData,
    VehicleRef,
    _vehicles_from_positions,
    _vehicles_from_trip_updates,
)
from .feeds import error_text
from .gtfs_static import GtfsStaticData, async_get_static_data
from .repairs import async_clear_missing_tracked_entity, async_report_missing_tracked_entity

_LOGGER = logging.getLogger(__name__)

EARTH_RADIUS_M = 6_371_000
# En dessous de ce déplacement, inutile de recalculer immédiatement.
MIN_MOVE_FOR_REFRESH_M = 50


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distance à vol d'oiseau (formule de haversine), en mètres."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


@dataclass
class NearbyStop:
    """Un arrêt (tous quais confondus) proche de la position suivie."""

    name: str
    distance: int
    stop_ids: list[str]


def find_nearby_stops(
    static_data: GtfsStaticData,
    lat: float,
    lon: float,
    radius: float,
    max_stops: int,
) -> list[NearbyStop]:
    """Arrêts dans le rayon, regroupés par nom, du plus proche au plus lointain."""
    grouped: dict[str, NearbyStop] = {}
    for stop in static_data.stops.values():
        if stop.lat is None or stop.lon is None:
            continue
        dist = distance_m(lat, lon, stop.lat, stop.lon)
        if dist > radius:
            continue
        key = stop.name.casefold()
        found = grouped.get(key)
        if found is None:
            grouped[key] = NearbyStop(stop.name, round(dist), [stop.stop_id])
        else:
            found.stop_ids.append(stop.stop_id)
            found.distance = min(found.distance, round(dist))
    return sorted(grouped.values(), key=lambda s: s.distance)[:max_stops]


class PalmBusNearbyCoordinator(PalmBusCoordinator):
    """Prochains passages aux arrêts proches d'une personne ou d'un appareil."""

    def __init__(
        self,
        hass: HomeAssistant,
        static_data: GtfsStaticData,
        *,
        config_entry: ConfigEntry,
        tracked_entity: str,
        radius: int,
        max_stops: int,
        max_departures: int,
    ) -> None:
        super().__init__(
            hass,
            static_data,
            config_entry=config_entry,
            stop_id=f"nearby_{config_entry.entry_id}",
            stop_name=config_entry.title,
            line_filter=None,
            max_departures=max_departures,
        )
        self.tracked_entity = tracked_entity
        self.radius = radius
        self.max_stops = max_stops
        self._last_position: tuple[float, float] | None = None

    # -- Suivi de la position -------------------------------------------------

    def _position(self) -> tuple[float, float] | None:
        state = self.hass.states.get(self.tracked_entity)
        if state is None:
            return None
        lat = state.attributes.get("latitude")
        lon = state.attributes.get("longitude")
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
            return None
        return float(lat), float(lon)

    @callback
    def async_start_tracking(self) -> None:
        """Recalcule dès que la position suivie change sensiblement."""

        @callback
        def _moved(event: Event[EventStateChangedData]) -> None:
            new = self._position()
            if new is None:
                return
            old = self._last_position
            if old is None or distance_m(*old, *new) >= MIN_MOVE_FOR_REFRESH_M:
                self.hass.async_create_task(self.async_request_refresh())

        self.config_entry.async_on_unload(
            async_track_state_change_event(self.hass, [self.tracked_entity], _moved)
        )

    # -- Mise à jour ----------------------------------------------------------

    async def _async_update_data(self) -> PalmBusData:
        try:
            self.static_data = await async_get_static_data(self.hass)
        except Exception:  # pylint: disable=broad-except
            _LOGGER.debug("GTFS statique non rafraîchi, données en mémoire", exc_info=True)

        state = self.hass.states.get(self.tracked_entity)
        if state is None:
            async_report_missing_tracked_entity(self.hass, self.config_entry, self.tracked_entity)
        else:
            async_clear_missing_tracked_entity(self.hass, self.config_entry)

        position = self._position()
        self._last_position = position
        if position is None:
            return PalmBusData(stop_name=self.stop_name, position_known=False)

        stops = find_nearby_stops(self.static_data, *position, self.radius, self.max_stops)
        nearby = [{"nom": s.name, "distance_m": s.distance, "ids": s.stop_ids} for s in stops]
        if not stops:
            return PalmBusData(stop_name=self.stop_name, nearby_stops=nearby)

        trip_feed = None
        try:
            trip_feed = await self._async_fetch_feed(GTFS_RT_TRIP_UPDATES_URL)
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.debug(
                "Flux temps réel indisponible, horaires théoriques seuls : %s", error_text(err)
            )

        vehicles: dict[str, VehicleRef] = {}
        if trip_feed is not None:
            vehicles.update(_vehicles_from_trip_updates(trip_feed))
        try:
            positions = await self._async_fetch_feed(GTFS_RT_VEHICLE_POSITIONS_URL)
            vehicles.update(_vehicles_from_positions(positions, vehicles))
        except Exception:  # pylint: disable=broad-except
            _LOGGER.debug("Flux des positions indisponible, ignoré", exc_info=True)

        by_trip: dict[tuple[str, date], Departure] = {}
        try:
            # Une seule lecture de stop_times.txt pour tous les arrêts proches.
            await self.static_data.async_load_stop_times_many(
                stop_id for stop in stops for stop_id in stop.stop_ids
            )
            for stop in stops:
                for stop_id in stop.stop_ids:
                    stop_times = await self.static_data.async_load_stop_times(stop_id)
                    for dep in self._build_departures(
                        trip_feed, stop_times, vehicles, stop_id=stop_id
                    ):
                        dep.stop_name = stop.name
                        dep.stop_distance = stop.distance
                        # Une course qui dessert deux arrêts proches : on garde
                        # l'arrêt le plus proche (sans confondre deux jours distincts).
                        trip_key = (dep.trip_id, (dep.scheduled or dep.estimated).date())
                        kept = by_trip.get(trip_key)
                        if kept is None or (kept.stop_distance or 0) > stop.distance:
                            by_trip[trip_key] = dep
        except Exception as err:  # pylint: disable=broad-except
            raise UpdateFailed(f"Horaires Palm Bus indisponibles : {error_text(err)}") from err

        departures = sorted(by_trip.values(), key=lambda d: d.estimated)

        alerts: list[Alert] = []
        try:
            alert_feed = await self._async_fetch_feed(GTFS_RT_ALERTS_URL)
            alerts = self._extract_alerts(
                alert_feed,
                stop_ids={sid for s in stops for sid in s.stop_ids},
                route_ids={d.route_id for d in departures if d.route_id},
            )
        except Exception:  # pylint: disable=broad-except
            _LOGGER.debug("Flux d'alertes indisponible, ignoré", exc_info=True)

        return PalmBusData(
            stop_name=self.stop_name,
            departures=departures[: self.max_departures],
            all_departures=departures,
            alerts=alerts,
            realtime_available=trip_feed is not None,
            nearby_stops=nearby,
        )
