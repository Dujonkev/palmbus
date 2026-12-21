"""Gestion des réparations (Repair issues) pour Palm Bus."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN

ISSUE_STOP_REMOVED = "stop_removed"
ISSUE_TRACKED_ENTITY_MISSING = "tracked_entity_missing"


def _stop_issue_id(entry_id: str) -> str:
    return f"{ISSUE_STOP_REMOVED}_{entry_id}"


def _tracked_entity_issue_id(entry_id: str) -> str:
    return f"{ISSUE_TRACKED_ENTITY_MISSING}_{entry_id}"


def async_report_missing_stop(
    hass: HomeAssistant,
    entry: ConfigEntry | None,
    stop_id: str,
    stop_name: str,
) -> None:
    """Signale qu'un arrêt configuré n'existe plus dans le GTFS statique."""
    if entry is None:
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        _stop_issue_id(entry.entry_id),
        is_fixable=False,
        is_persistent=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_STOP_REMOVED,
        translation_placeholders={"stop_name": stop_name, "stop_id": stop_id},
    )


def async_clear_missing_stop(hass: HomeAssistant, entry: ConfigEntry | None) -> None:
    """Supprime la réparation lorsque l'arrêt réapparaît ou est reconfiguré."""
    if entry is None:
        return
    ir.async_delete_issue(hass, DOMAIN, _stop_issue_id(entry.entry_id))


def async_report_missing_tracked_entity(
    hass: HomeAssistant,
    entry: ConfigEntry | None,
    entity_id: str,
) -> None:
    """Signale que l'entité suivie en mode « autour de moi » n'existe plus."""
    if entry is None:
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        _tracked_entity_issue_id(entry.entry_id),
        is_fixable=False,
        is_persistent=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=ISSUE_TRACKED_ENTITY_MISSING,
        translation_placeholders={"entity_id": entity_id, "entry_title": entry.title},
    )


def async_clear_missing_tracked_entity(hass: HomeAssistant, entry: ConfigEntry | None) -> None:
    """Supprime la réparation lorsque l'entité suivie est de nouveau présente."""
    if entry is None:
        return
    ir.async_delete_issue(hass, DOMAIN, _tracked_entity_issue_id(entry.entry_id))


def async_clear_entry_issues(hass: HomeAssistant, entry_id: str) -> None:
    """Nettoie toutes les réparations associées à une entrée supprimée."""
    ir.async_delete_issue(hass, DOMAIN, _stop_issue_id(entry_id))
    ir.async_delete_issue(hass, DOMAIN, _tracked_entity_issue_id(entry_id))
