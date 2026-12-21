"""Config flow pour Palm Bus."""

from __future__ import annotations

import logging
from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import (
    CONF_AVAILABLE_LINES,
    CONF_LINE_FILTER,
    CONF_MAX_DEPARTURES,
    CONF_MAX_STOPS,
    CONF_WALK_MINUTES,
    DEFAULT_WALK_MINUTES,
    CONF_MODE,
    CONF_RADIUS,
    CONF_STOP_ID,
    CONF_STOP_NAME,
    CONF_TRACKED_ENTITY,
    DEFAULT_MAX_DEPARTURES,
    DEFAULT_MAX_STOPS,
    DEFAULT_RADIUS,
    DOMAIN,
    MAX_MAX_DEPARTURES,
    MAX_MAX_STOPS,
    MAX_RADIUS,
    MIN_MAX_DEPARTURES,
    MIN_RADIUS,
    MODE_NEARBY,
    MODE_VEHICLES,
    VEHICLES_UNIQUE_ID,
)
from .gtfs_static import (
    GtfsStaticData,
    RouteInfo,
    StopInfo,
    async_get_static_data,
    get_cached_static_data,
)

_LOGGER = logging.getLogger(__name__)


class PalmBusConfigFlow(ConfigFlow, domain=DOMAIN):
    """Gère la configuration d'un arrêt Palm Bus."""

    VERSION = 1

    def __init__(self) -> None:
        self._static_data: GtfsStaticData | None = None
        self._matches: dict[str, StopInfo] = {}
        self._selected_stop: StopInfo | None = None
        self._available_routes: list[RouteInfo] = []

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> PalmBusOptionsFlow:
        return PalmBusOptionsFlow()

    async def _async_ensure_static_data(self) -> str | None:
        """Charge le GTFS statique. Retourne un code d'erreur en cas d'échec."""
        if self._static_data is not None:
            return None
        try:
            self._static_data = await async_get_static_data(self.hass)
        except aiohttp.ClientError:
            return "cannot_connect"
        except Exception:  # pylint: disable=broad-except
            _LOGGER.exception("Erreur inattendue au chargement du GTFS Palm Bus")
            return "unknown"
        return None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> Any:
        """Choix : suivre un arrêt, ou afficher les bus sur la carte."""
        return self.async_show_menu(step_id="user", menu_options=["search", "nearby", "vehicles"])

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> Any:
        """Changer l'arrêt ou la personne suivie sans recréer l'entrée."""
        entry = self._get_reconfigure_entry()
        mode = entry.data.get(CONF_MODE)
        if mode == MODE_VEHICLES:
            # Seules les lignes sont réglables, déjà dans « Configurer ».
            return self.async_abort(reason="use_options")
        if mode == MODE_NEARBY:
            return await self.async_step_reconfigure_nearby()
        return await self.async_step_search()

    async def async_step_reconfigure_nearby(self, user_input: dict[str, Any] | None = None) -> Any:
        """Suivre une autre personne ou un autre appareil."""
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            entity_id = user_input[CONF_TRACKED_ENTITY]
            await self.async_set_unique_id(f"nearby_{entity_id}")
            self._abort_if_unique_id_configured()
            state = self.hass.states.get(entity_id)
            return self._async_update_entry(
                title=f"Palm Bus autour de {state.name if state else entity_id}",
                data={**entry.data, CONF_TRACKED_ENTITY: entity_id},
                options=dict(entry.options),
            )
        return self.async_show_form(
            step_id="reconfigure_nearby",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_TRACKED_ENTITY, default=entry.data[CONF_TRACKED_ENTITY]
                    ): EntitySelector(
                        EntitySelectorConfig(domain=["person", "device_tracker", "zone"])
                    )
                }
            ),
        )

    def _async_update_entry(
        self, *, title: str, data: dict[str, Any], options: dict[str, Any]
    ) -> Any:
        """Met à jour l'entrée en gardant ses entités et son appareil."""
        entry = self._get_reconfigure_entry()
        registry = dr.async_get(self.hass)
        for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
            if (DOMAIN, entry.unique_id) in device.identifiers:
                registry.async_update_device(device.id, new_identifiers={(DOMAIN, self.unique_id)})
        listening = bool(entry.update_listeners)
        self.hass.config_entries.async_update_entry(
            entry, unique_id=self.unique_id, title=title, data=data, options=options
        )
        if not listening:  # entrée en erreur : personne n'écoute la mise à jour
            self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return self.async_abort(reason="reconfigure_successful")

    async def async_step_nearby(self, user_input: dict[str, Any] | None = None) -> Any:
        """Prochains passages aux arrêts proches d'une personne ou d'un traceur."""
        errors: dict[str, str] = {}
        if user_input is not None:
            entity_id = user_input[CONF_TRACKED_ENTITY]
            await self.async_set_unique_id(f"nearby_{entity_id}")
            self._abort_if_unique_id_configured()
            error = await self._async_ensure_static_data()
            if error:
                errors["base"] = error
            else:
                state = self.hass.states.get(entity_id)
                name = state.name if state else entity_id
                return self.async_create_entry(
                    title=f"Palm Bus autour de {name}",
                    data={CONF_MODE: MODE_NEARBY, CONF_TRACKED_ENTITY: entity_id},
                    options={
                        CONF_RADIUS: int(user_input[CONF_RADIUS]),
                        CONF_MAX_STOPS: int(user_input[CONF_MAX_STOPS]),
                        CONF_MAX_DEPARTURES: DEFAULT_MAX_DEPARTURES,
                    },
                )
        return self.async_show_form(
            step_id="nearby",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_TRACKED_ENTITY): EntitySelector(
                        EntitySelectorConfig(domain=["person", "device_tracker", "zone"])
                    ),
                    **_nearby_schema(DEFAULT_RADIUS, DEFAULT_MAX_STOPS),
                }
            ),
            errors=errors,
        )

    async def async_step_vehicles(self, user_input: dict[str, Any] | None = None) -> Any:
        """Carte des bus en temps réel (une seule entrée possible)."""
        await self.async_set_unique_id(VEHICLES_UNIQUE_ID)
        self._abort_if_unique_id_configured()

        error = await self._async_ensure_static_data()
        if error:
            return self.async_abort(reason=error)
        assert self._static_data is not None
        routes = self._static_data.all_routes()

        if user_input is not None:
            selected = user_input.get(CONF_LINE_FILTER) or []
            line_filter = None if not selected or len(selected) == len(routes) else selected
            return self.async_create_entry(
                title="Bus en temps réel",
                data={
                    CONF_MODE: MODE_VEHICLES,
                    CONF_AVAILABLE_LINES: [
                        {"route_id": r.route_id, "short_name": r.short_name} for r in routes
                    ],
                },
                options={CONF_LINE_FILTER: line_filter},
            )

        return self.async_show_form(
            step_id="vehicles",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_LINE_FILTER, default=[]): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value=r.route_id, label=r.short_name)
                                for r in routes
                            ],
                            multiple=True,
                            mode=SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
        )

    async def async_step_search(self, user_input: dict[str, Any] | None = None) -> Any:
        errors: dict[str, str] = {}

        if user_input is not None:
            error = await self._async_ensure_static_data()
            if error:
                errors["base"] = error
            else:
                assert self._static_data is not None
                query = user_input["query"]
                matches = self._static_data.search_stops(query)
                if not matches:
                    errors["base"] = "no_stops_found"
                else:
                    self._matches = {stop.stop_id: stop for stop in matches}
                    return await self.async_step_stop()

        return self.async_show_form(
            step_id="search",
            data_schema=vol.Schema({vol.Required("query"): str}),
            errors=errors,
            description_placeholders={"example": "Hôtel de Ville"},
        )

    async def async_step_stop(self, user_input: dict[str, Any] | None = None) -> Any:
        errors: dict[str, str] = {}

        if user_input is not None:
            stop_id = user_input[CONF_STOP_ID]
            self._selected_stop = self._matches[stop_id]

            await self.async_set_unique_id(stop_id)
            self._abort_if_unique_id_configured()

            assert self._static_data is not None
            try:
                self._available_routes = await self._static_data.async_load_routes_for_stop(stop_id)
            except Exception:  # pylint: disable=broad-except
                _LOGGER.exception(
                    "Impossible de déterminer les lignes desservant l'arrêt %s", stop_id
                )
                self._available_routes = []

            return await self.async_step_lines()

        assert self._static_data is not None
        try:
            await self._static_data.async_load_stop_times_many(self._matches.keys())
        except Exception:  # pylint: disable=broad-except
            _LOGGER.debug(
                "Aperçu des lignes/directions indisponible pour la sélection d'arrêt",
                exc_info=True,
            )

        options = [
            SelectOptionDict(
                value=stop.stop_id,
                label=self._static_data.format_stop_label(stop),
            )
            for stop in sorted(self._matches.values(), key=lambda s: (s.name, s.stop_id))
        ]
        return self.async_show_form(
            step_id="stop",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_STOP_ID): SelectSelector(
                        SelectSelectorConfig(options=options, mode=SelectSelectorMode.LIST)
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_lines(self, user_input: dict[str, Any] | None = None) -> Any:
        assert self._selected_stop is not None

        if user_input is not None:
            selected_lines = user_input.get(CONF_LINE_FILTER) or []
            all_line_ids = [route.route_id for route in self._available_routes]
            # Si tout est sélectionné (ou aucune ligne connue), pas de filtre.
            line_filter = (
                None
                if not selected_lines or set(selected_lines) == set(all_line_ids)
                else selected_lines
            )

            data = {
                CONF_STOP_ID: self._selected_stop.stop_id,
                CONF_STOP_NAME: self._selected_stop.name,
                CONF_AVAILABLE_LINES: [
                    {"route_id": r.route_id, "short_name": r.short_name}
                    for r in self._available_routes
                ],
            }
            options = {
                CONF_LINE_FILTER: line_filter,
                CONF_MAX_DEPARTURES: user_input.get(CONF_MAX_DEPARTURES, DEFAULT_MAX_DEPARTURES),
            }
            if self.source == SOURCE_RECONFIGURE:
                # Le temps de marche dépend de l'arrêt : il repart à zéro avec lui.
                return self._async_update_entry(
                    title=self._selected_stop.name, data=data, options=options
                )
            return self.async_create_entry(
                title=self._selected_stop.name, data=data, options=options
            )

        line_options = [
            SelectOptionDict(value=route.route_id, label=route.short_name)
            for route in self._available_routes
        ]

        schema_dict: dict[Any, Any] = {}
        if line_options:
            schema_dict[vol.Optional(CONF_LINE_FILTER, default=[])] = SelectSelector(
                SelectSelectorConfig(
                    options=line_options,
                    multiple=True,
                    mode=SelectSelectorMode.LIST,
                )
            )
        schema_dict[vol.Optional(CONF_MAX_DEPARTURES, default=DEFAULT_MAX_DEPARTURES)] = vol.All(
            vol.Coerce(int), vol.Range(min=MIN_MAX_DEPARTURES, max=MAX_MAX_DEPARTURES)
        )

        return self.async_show_form(
            step_id="lines",
            data_schema=vol.Schema(schema_dict),
            description_placeholders={"stop_name": self._selected_stop.name},
        )


class PalmBusOptionsFlow(OptionsFlow):
    """Permet d'ajuster le filtre de lignes et le nombre de passages affichés."""

    def _available_lines(self) -> list[dict[str, str]]:
        """Retourne les lignes disponibles (fraîches depuis le GTFS si en mémoire)."""
        stored: list[dict[str, str]] = list(self.config_entry.data.get(CONF_AVAILABLE_LINES, []))
        static = get_cached_static_data(self.hass)
        if static is None:
            return stored
        mode = self.config_entry.data.get(CONF_MODE)
        if mode == MODE_VEHICLES:
            routes = static.all_routes()
            if routes:
                return [{"route_id": r.route_id, "short_name": r.short_name} for r in routes]
            return stored
        if mode != MODE_NEARBY:
            stop_id = self.config_entry.data.get(CONF_STOP_ID)
            if stop_id:
                routes = static.routes_for_stop_id(stop_id)
                if routes:
                    return [{"route_id": r.route_id, "short_name": r.short_name} for r in routes]
        return stored

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> Any:
        available_lines = self._available_lines()

        is_vehicles = self.config_entry.data.get(CONF_MODE) == MODE_VEHICLES
        is_nearby = self.config_entry.data.get(CONF_MODE) == MODE_NEARBY

        if user_input is not None:
            selected_lines = user_input.get(CONF_LINE_FILTER) or []
            all_line_ids = [line["route_id"] for line in available_lines]
            line_filter = (
                None
                if not selected_lines or set(selected_lines) == set(all_line_ids)
                else selected_lines
            )
            if is_vehicles:
                return self.async_create_entry(data={CONF_LINE_FILTER: line_filter})
            if is_nearby:
                return self.async_create_entry(
                    data={
                        CONF_RADIUS: int(user_input[CONF_RADIUS]),
                        CONF_MAX_STOPS: int(user_input[CONF_MAX_STOPS]),
                        CONF_MAX_DEPARTURES: user_input.get(
                            CONF_MAX_DEPARTURES, DEFAULT_MAX_DEPARTURES
                        ),
                    }
                )
            return self.async_create_entry(
                data={
                    CONF_LINE_FILTER: line_filter,
                    CONF_MAX_DEPARTURES: user_input.get(
                        CONF_MAX_DEPARTURES, DEFAULT_MAX_DEPARTURES
                    ),
                    CONF_WALK_MINUTES: int(user_input.get(CONF_WALK_MINUTES, DEFAULT_WALK_MINUTES)),
                }
            )

        current_filter = self.config_entry.options.get(CONF_LINE_FILTER) or [
            line["route_id"] for line in available_lines
        ]
        current_max = self.config_entry.options.get(CONF_MAX_DEPARTURES, DEFAULT_MAX_DEPARTURES)

        line_options = [
            SelectOptionDict(value=line["route_id"], label=line["short_name"])
            for line in available_lines
        ]

        schema_dict: dict[Any, Any] = {}
        if line_options:
            schema_dict[vol.Optional(CONF_LINE_FILTER, default=current_filter)] = SelectSelector(
                SelectSelectorConfig(
                    options=line_options,
                    multiple=True,
                    mode=SelectSelectorMode.LIST,
                )
            )
        if is_nearby:
            schema_dict.update(
                _nearby_schema(
                    self.config_entry.options.get(CONF_RADIUS, DEFAULT_RADIUS),
                    self.config_entry.options.get(CONF_MAX_STOPS, DEFAULT_MAX_STOPS),
                )
            )
        if not is_vehicles:
            schema_dict[vol.Optional(CONF_MAX_DEPARTURES, default=current_max)] = vol.All(
                vol.Coerce(int), vol.Range(min=MIN_MAX_DEPARTURES, max=MAX_MAX_DEPARTURES)
            )
        if not is_vehicles and not is_nearby:
            schema_dict[
                vol.Optional(
                    CONF_WALK_MINUTES,
                    default=self.config_entry.options.get(CONF_WALK_MINUTES, DEFAULT_WALK_MINUTES),
                )
            ] = NumberSelector(
                NumberSelectorConfig(
                    min=0,
                    max=60,
                    step=1,
                    unit_of_measurement="min",
                    mode=NumberSelectorMode.BOX,
                )
            )

        return self.async_show_form(step_id="init", data_schema=vol.Schema(schema_dict))


def _nearby_schema(radius: int, max_stops: int) -> dict[Any, Any]:
    """Rayon de recherche et nombre d'arrêts suivis (mode « autour de moi »)."""
    return {
        vol.Required(CONF_RADIUS, default=radius): NumberSelector(
            NumberSelectorConfig(
                min=MIN_RADIUS,
                max=MAX_RADIUS,
                step=50,
                unit_of_measurement="m",
                mode=NumberSelectorMode.SLIDER,
            )
        ),
        vol.Required(CONF_MAX_STOPS, default=max_stops): NumberSelector(
            NumberSelectorConfig(min=1, max=MAX_MAX_STOPS, step=1, mode=NumberSelectorMode.BOX)
        ),
    }
