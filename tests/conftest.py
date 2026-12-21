"""Fixtures communes : un petit réseau GTFS fictif et des flux GTFS-RT construits à la main."""

from __future__ import annotations

from collections.abc import Callable, Iterator
import atexit
import io
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import types
import zipfile
import zoneinfo

from google.transit import gtfs_realtime_pb2
import pytest

try:
    zoneinfo.ZoneInfo("Europe/Paris")
except zoneinfo.ZoneInfoNotFoundError:
    # Environnement Windows sans paquet « tzdata » : génère un vrai fichier TZif v2
    # officiel pour Europe/Paris afin que ZoneInfo("Europe/Paris") fonctionne en local.
    _tz_root = Path(tempfile.mkdtemp(prefix="palmbus_tz_"))
    _paris_file = _tz_root / "Europe" / "Paris"
    _paris_file.parent.mkdir(parents=True, exist_ok=True)
    _hdr = b"TZif2" + b"\x00" * 15 + struct.pack(">6I", 0, 0, 0, 0, 0, 0)
    _paris_file.write_bytes(_hdr + _hdr + b"\nCET-1CEST,M3.5.0,M10.5.0/3\n")
    zoneinfo.reset_tzpath([str(_tz_root)])
    atexit.register(shutil.rmtree, _tz_root, True)

try:
    from pytest_homeassistant_custom_component.common import get_test_config_dir

    _HAS_HA = True
except ImportError:
    get_test_config_dir = None
    _HAS_HA = False

if not _HAS_HA:
    # Stubs minimaux pour permettre l'exécution des tests purement Python dans un
    # venv léger sans Home Assistant complet (en CI, Home Assistant réel est chargé).
    def _ensure_module(name: str) -> types.ModuleType:
        if name in sys.modules:
            return sys.modules[name]
        mod = types.ModuleType(name)
        sys.modules[name] = mod
        if "." in name:
            parent_name, attr = name.rsplit(".", 1)
            parent = _ensure_module(parent_name)
            setattr(parent, attr, mod)
        return mod

    _ha = _ensure_module("homeassistant")
    _ce = _ensure_module("homeassistant.config_entries")
    _const = _ensure_module("homeassistant.const")
    _core = _ensure_module("homeassistant.core")
    _exc = _ensure_module("homeassistant.exceptions")
    _helpers = _ensure_module("homeassistant.helpers")
    _aio = _ensure_module("homeassistant.helpers.aiohttp_client")
    _cv = _ensure_module("homeassistant.helpers.config_validation")
    _dr = _ensure_module("homeassistant.helpers.device_registry")
    _er = _ensure_module("homeassistant.helpers.entity_registry")
    _ep = _ensure_module("homeassistant.helpers.entity_platform")
    _ev = _ensure_module("homeassistant.helpers.event")
    _ir = _ensure_module("homeassistant.helpers.issue_registry")
    _sel = _ensure_module("homeassistant.helpers.selector")
    _typ = _ensure_module("homeassistant.helpers.typing")
    _uc = _ensure_module("homeassistant.helpers.update_coordinator")
    _http = _ensure_module("homeassistant.components.http")
    _sensor = _ensure_module("homeassistant.components.sensor")
    _bsensor = _ensure_module("homeassistant.components.binary_sensor")
    _button = _ensure_module("homeassistant.components.button")
    _dt = _ensure_module("homeassistant.components.device_tracker")
    _event = _ensure_module("homeassistant.components.event")

    class _GenericStub:
        def __class_getitem__(cls, _item):
            return cls

        def __init__(self, *args, **kwargs):
            pass

    def _make_base(name: str) -> type:
        return type(name, (_GenericStub,), {})

    class _ConfigEntryState:
        LOADED = "loaded"

    class _Platform:
        SENSOR = "sensor"
        BINARY_SENSOR = "binary_sensor"
        EVENT = "event"
        BUTTON = "button"
        DEVICE_TRACKER = "device_tracker"

    class _EntityCategory:
        DIAGNOSTIC = "diagnostic"

    class _UnitOfTime:
        MINUTES = "min"

    class _IssueSeverity:
        WARNING = "warning"

    class _SupportsResponse:
        ONLY = "only"

    _ce.ConfigEntry = _GenericStub
    _ce.ConfigEntryState = _ConfigEntryState
    _ce.ConfigFlow = _GenericStub
    _ce.OptionsFlow = _GenericStub
    _ce.SOURCE_RECONFIGURE = "reconfigure"
    _const.Platform = _Platform
    _const.EntityCategory = _EntityCategory
    _const.UnitOfTime = _UnitOfTime
    _core.HomeAssistant = object
    _core.Event = _GenericStub
    _core.EventStateChangedData = object
    _core.ServiceCall = object
    _core.ServiceResponse = dict
    _core.SupportsResponse = _SupportsResponse
    _core.callback = lambda fn: fn
    _exc.ConfigEntryNotReady = Exception
    _exc.HomeAssistantError = Exception
    _exc.ServiceValidationError = Exception
    _aio.async_get_clientsession = lambda hass: None
    _cv.config_entry_only_config_schema = lambda domain: lambda c: c
    _cv.string = str
    _cv.boolean = bool
    _dr.DeviceEntryType = types.SimpleNamespace(SERVICE="service")
    _dr.DeviceInfo = dict
    _ep.AddConfigEntryEntitiesCallback = object
    _ep.AddEntitiesCallback = object
    _ev.async_track_state_change_event = lambda *a, **k: lambda: None
    _ir.IssueSeverity = _IssueSeverity
    _ir.async_create_issue = lambda *a, **k: None
    _ir.async_delete_issue = lambda *a, **k: None
    _typ.ConfigType = dict
    _uc.DataUpdateCoordinator = _make_base("DataUpdateCoordinator")
    _uc.CoordinatorEntity = _make_base("CoordinatorEntity")
    _uc.UpdateFailed = Exception
    _http.HomeAssistantView = object
    _http.StaticPathConfig = tuple
    _sensor.SensorDeviceClass = types.SimpleNamespace(TIMESTAMP="timestamp", DURATION="duration")
    _sensor.SensorStateClass = types.SimpleNamespace(MEASUREMENT="measurement")
    _sensor.SensorEntity = _make_base("SensorEntity")
    _bsensor.BinarySensorDeviceClass = types.SimpleNamespace(
        CONNECTIVITY="connectivity", PROBLEM="problem"
    )
    _bsensor.BinarySensorEntity = _make_base("BinarySensorEntity")
    _button.ButtonEntity = _make_base("ButtonEntity")
    _dt.SourceType = types.SimpleNamespace(GPS="gps")
    _dt.TrackerEntity = _make_base("TrackerEntity")
    _event.EventEntity = _make_base("EventEntity")
    for _name in (
        "EntitySelector",
        "EntitySelectorConfig",
        "NumberSelector",
        "NumberSelectorConfig",
        "NumberSelectorMode",
        "SelectOptionDict",
        "SelectSelector",
        "SelectSelectorConfig",
        "SelectSelectorMode",
    ):
        setattr(_sel, _name, _GenericStub)

from custom_components.palmbus.const import DOMAIN

_HA_ONLY_TEST_FILES = {
    "test_config_flow.py",
    "test_coordinator.py",
    "test_init.py",
    "test_nearby.py",
}


def pytest_ignore_collect(collection_path: Path) -> bool | None:
    """Ignore les tests d'intégration HA lorsqu'on tourne hors environnement HA."""
    if not _HAS_HA and collection_path.name in _HA_ONLY_TEST_FILES:
        return True
    return None


# Mercredi 25 novembre 2026, 08:00 à Paris (UTC+1).
NOW = "2026-11-25T07:00:00+00:00"

STOPS = """stop_id,stop_name,stop_lat,stop_lon
S0,Gare SNCF,43.5530,7.0200
S1,Hôtel de Ville,43.5510,7.0100
S2,La Bocca,43.5500,6.9800
"""

ROUTES = """route_id,route_short_name,route_long_name,route_color,route_text_color
R2,2,Gare - La Bocca,3FB5E8,FFFFFF
R21,21,Ligne de nuit,E30613,FFFFFF
"""

TRIPS = """route_id,service_id,trip_id,trip_headsign
R2,SEMAINE,T1,La Bocca
R2,SEMAINE,T2,La Bocca
R2,SEMAINE,T3,La Bocca
R21,SEMAINE,TNUIT,Gare SNCF
R2,FERIE,TFERIE,La Bocca
"""

CALENDAR = """service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date
SEMAINE,1,1,1,1,1,0,0,20260101,20271231
FERIE,0,0,0,0,0,0,0,20260101,20271231
"""

# FERIE ne circule que le 25/11/2026 ; SEMAINE est supprimé le 26/11/2026.
CALENDAR_DATES = """service_id,date,exception_type
FERIE,20261125,1
SEMAINE,20261126,2
"""

STOP_TIMES = """trip_id,arrival_time,departure_time,stop_id,stop_sequence
T1,07:50:00,07:50:00,S0,1
T1,08:05:00,08:05:00,S1,2
T1,08:15:00,08:15:00,S2,3
T2,08:20:00,08:20:00,S0,1
T2,08:30:00,08:30:00,S1,2
T2,08:40:00,08:40:00,S2,3
T3,08:50:00,08:50:00,S0,1
T3,09:00:00,09:00:00,S1,2
T3,09:10:00,09:10:00,S2,3
TNUIT,24:50:00,24:50:00,S2,1
TNUIT,25:10:00,25:10:00,S1,2
TFERIE,10:00:00,10:00:00,S1,1
"""


def build_gtfs_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("stops.txt", STOPS)
        archive.writestr("routes.txt", ROUTES)
        archive.writestr("trips.txt", TRIPS)
        archive.writestr("calendar.txt", CALENDAR)
        archive.writestr("calendar_dates.txt", CALENDAR_DATES)
        archive.writestr("stop_times.txt", STOP_TIMES)
    return buffer.getvalue()


@pytest.fixture
def gtfs_zip_path(tmp_path: Path) -> str:
    path = tmp_path / "gtfs_static.zip"
    path.write_bytes(build_gtfs_zip())
    return str(path)


def ts(iso: str) -> int:
    from datetime import datetime

    return int(datetime.fromisoformat(iso).timestamp())


@pytest.fixture
def trip_feed() -> Callable[..., bytes]:
    """Construit un flux TripUpdates.

    Chaque course : dict(trip_id, route_id="", canceled=False,
    updates=[dict(stop_id, seq, time=iso|None, delay=s|None, skipped=False)]).
    """

    def _build(*trips: dict) -> bytes:
        feed = gtfs_realtime_pb2.FeedMessage()
        feed.header.gtfs_realtime_version = "2.0"
        for index, trip in enumerate(trips):
            entity = feed.entity.add()
            entity.id = f"e{index}"
            update = entity.trip_update
            update.trip.trip_id = trip["trip_id"]
            if trip.get("route_id"):
                update.trip.route_id = trip["route_id"]
            if trip.get("start_date"):
                update.trip.start_date = trip["start_date"]
            if trip.get("canceled"):
                update.trip.schedule_relationship = update.trip.CANCELED
            for stu_def in trip.get("updates", []):
                stu = update.stop_time_update.add()
                stu.stop_id = stu_def["stop_id"]
                if stu_def.get("seq") is not None:
                    stu.stop_sequence = stu_def["seq"]
                if stu_def.get("skipped"):
                    stu.schedule_relationship = stu.SKIPPED
                    continue
                if stu_def.get("time"):
                    stu.departure.time = ts(stu_def["time"])
                if stu_def.get("delay") is not None:
                    stu.departure.delay = stu_def["delay"]
        return feed.SerializeToString()

    return _build


def vehicle_feed(*vehicles: dict) -> bytes:
    """Flux VehiclePositions : dict(id, trip_id, lat, lon)."""
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    for index, veh in enumerate(vehicles):
        entity = feed.entity.add()
        entity.id = f"v{index}"
        pos = entity.vehicle
        pos.vehicle.id = veh["id"]
        pos.vehicle.label = veh["id"]
        pos.trip.trip_id = veh.get("trip_id", "T1")
        pos.position.latitude = veh.get("lat", 43.55)
        pos.position.longitude = veh.get("lon", 7.01)
    return feed.SerializeToString()


def empty_feed() -> bytes:
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    return feed.SerializeToString()


if _HAS_HA:

    @pytest.fixture(autouse=True)
    def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
        """Active le chargement de custom_components/ dans les tests."""

    @pytest.fixture(autouse=True)
    def clean_gtfs_cache() -> Iterator[None]:
        """Supprime le cache GTFS disque entre les tests pour qu'ils restent indépendants."""
        assert get_test_config_dir is not None
        cache_dir = get_test_config_dir(DOMAIN)
        shutil.rmtree(cache_dir, ignore_errors=True)
        yield
        shutil.rmtree(cache_dir, ignore_errors=True)
