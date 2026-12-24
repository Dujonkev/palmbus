"""Constantes pour l'intégration Palm Bus."""

from __future__ import annotations

from datetime import timedelta
import re

DOMAIN = "palmbus"
DEFAULT_NAME = "Palm Bus"
MANUFACTURER = "Palm déplacements (CA Cannes Pays de Lérins)"

DEFAULT_ROUTE_COLOR = "#0a5aa6"
DEFAULT_ROUTE_TEXT_COLOR = "#ffffff"
_HEX_COLOR_RE = re.compile(r"^[0-9a-fA-F]{6}$")


def sanitize_hex_color(value: str | None, default: str | None = DEFAULT_ROUTE_COLOR) -> str | None:
    """Valide une couleur hexadécimale GTFS (6 chiffres hexa) et ajoute « # »."""
    if not value:
        return default
    cleaned = value.strip().lstrip("#")
    if _HEX_COLOR_RE.match(cleaned):
        return f"#{cleaned}"
    return default


# --- Sources de données ouvertes (transport.data.gouv.fr) --------------------
# Fiche du jeu de données :
# https://transport.data.gouv.fr/datasets/horaires-theoriques-et-temps-reel-gtfs-gtfs-rt-du-reseau-palmbus-cannes-pays-de-lerins
#
# Lien pérenne data.gouv.fr vers le GTFS statique (toujours la dernière version).
STATIC_GTFS_URL = "https://www.data.gouv.fr/api/1/datasets/r/47bc8088-6c72-43ad-a959-a5bbdd1aa14f"

# Flux GTFS-RT (protobuf), mis à jour en continu, sans clé d'API.
GTFS_RT_TRIP_UPDATES_URL = (
    "https://proxy.transport.data.gouv.fr/resource/palmbus-cannes-gtfs-rt-trip-update"
)
GTFS_RT_VEHICLE_POSITIONS_URL = (
    "https://proxy.transport.data.gouv.fr/resource/palmbus-cannes-gtfs-rt-vehicle-position"
)
GTFS_RT_ALERTS_URL = (
    "https://proxy.transport.data.gouv.fr/resource/palmbus-cannes-gtfs-rt-service-alert"
)

TIMEZONE = "Europe/Paris"

# --- Configuration -----------------------------------------------------------
CONF_STOP_ID = "stop_id"
CONF_STOP_NAME = "stop_name"
CONF_LINE_FILTER = "line_filter"
CONF_MAX_DEPARTURES = "max_departures"
CONF_WALK_MINUTES = "walk_minutes"
DEFAULT_WALK_MINUTES = 0
CONF_AVAILABLE_LINES = "available_lines"

DEFAULT_MAX_DEPARTURES = 5
MIN_MAX_DEPARTURES = 1
MAX_MAX_DEPARTURES = 15

DEFAULT_SCAN_INTERVAL = timedelta(seconds=30)
STATIC_DATA_MAX_AGE = timedelta(hours=24)
STATIC_REFRESH_RETRY_INTERVAL = timedelta(minutes=15)
STOP_TIMES_CACHE_MAX_SIZE = 500

# Fenêtre de recherche des prochains passages théoriques (utilisée pour
# ignorer les données GTFS-RT aberrantes, ex : trajets déjà passés).
DEPARTURE_PAST_TOLERANCE = timedelta(minutes=2)
# Horaires théoriques : jusqu'où chercher les prochains passages, et depuis
# quand (un bus parti en retard peut encore être attendu).
SCHEDULE_HORIZON = timedelta(hours=24)
LATE_BUS_WINDOW = timedelta(hours=2)
# Avance maximale crédible : au-delà, l'heure temps réel est ignorée.
MAX_PLAUSIBLE_EARLINESS = timedelta(minutes=10)
# Nombre de passages conservés en mémoire (alimente les capteurs par ligne).
MAX_KEPT_DEPARTURES = 60

MAX_SEARCH_RESULTS = 25

ATTR_LINE = "ligne"
ATTR_HEADSIGN = "direction"
ATTR_SCHEDULED_TIME = "horaire_theorique"
ATTR_ESTIMATED_TIME = "horaire_estime"
ATTR_DELAY = "retard_minutes"
ATTR_REALTIME = "temps_reel"
ATTR_ROUTE_COLOR = "couleur_ligne"
ATTR_NEXT_DEPARTURES = "prochains_passages"
ATTR_STOP_NAME = "nom_arret"
ATTR_LINES = "lignes"
ATTR_ALERTS = "perturbations"
ATTR_BUS = "bus"
ATTR_BUS_LAT = "latitude_bus"
ATTR_BUS_LON = "longitude_bus"

# --- Carte des bus en temps réel ---------------------------------------------
CONF_MODE = "mode"
MODE_VEHICLES = "vehicles"
VEHICLES_UNIQUE_ID = "palmbus_vehicles"
VEHICLES_SCAN_INTERVAL = timedelta(seconds=15)
# Un bus absent du flux depuis plus longtemps disparaît de la carte.
VEHICLE_STALE_AFTER = timedelta(minutes=5)
# Au-delà, le bus est oublié et son entité supprimée (elle sera recréée
# automatiquement s'il reprend du service).
VEHICLE_PURGE_AFTER = timedelta(hours=1)

ATTR_VEHICLE = "vehicule"
ATTR_SPEED = "vitesse_kmh"
ATTR_BEARING = "cap"
ATTR_STATUS = "statut"
ATTR_STOP = "arret"
ATTR_LAST_REPORT = "derniere_position"

# --- Arrêts autour de moi ------------------------------------------------------
MODE_NEARBY = "nearby"
CONF_TRACKED_ENTITY = "tracked_entity"
CONF_RADIUS = "radius"
CONF_MAX_STOPS = "max_stops"
DEFAULT_RADIUS = 400
MIN_RADIUS = 100
MAX_RADIUS = 2000
DEFAULT_MAX_STOPS = 2
MAX_MAX_STOPS = 5
ATTR_STOP_DISTANCE = "distance_arret_m"
ATTR_NEARBY_STOPS = "arrets_proches"
