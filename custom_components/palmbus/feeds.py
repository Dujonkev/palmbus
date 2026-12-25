"""Téléchargement mutualisé des flux GTFS-RT.

Chaque arrêt suivi (et la carte des bus) a son propre coordinateur, mais tous
lisent les mêmes flux. Ce cache évite de télécharger plusieurs fois le même
flux à quelques secondes d'intervalle : une requête en cours est partagée, et
le résultat est réutilisé pendant ``FEED_CACHE_TTL``.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import time

import aiohttp
from google.transit import gtfs_realtime_pb2

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN

FEED_CACHE_TTL = 10.0
FETCH_TIMEOUT = aiohttp.ClientTimeout(total=20)

_DATA_KEY = f"{DOMAIN}_feeds"


@dataclass
class _FeedCache:
    feeds: dict[str, tuple[float, gtfs_realtime_pb2.FeedMessage]] = field(default_factory=dict)
    locks: dict[str, asyncio.Lock] = field(default_factory=dict)


def error_text(err: Exception) -> str:
    """Raison lisible d'une erreur : un délai dépassé n'a pas de message."""
    return str(err) or type(err).__name__


def _parse_feed(content: bytes) -> gtfs_realtime_pb2.FeedMessage:
    """Analyse un message protobuf GTFS-RT (exécuté hors boucle asyncio)."""
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(content)
    return feed


async def async_get_feed(hass: HomeAssistant, url: str) -> gtfs_realtime_pb2.FeedMessage:
    """Renvoie le flux ``url``, depuis le cache s'il est récent.

    Le message renvoyé est partagé : il ne doit pas être modifié.
    """
    cache: _FeedCache = hass.data.setdefault(_DATA_KEY, _FeedCache())
    lock = cache.locks.setdefault(url, asyncio.Lock())
    async with lock:
        cached = cache.feeds.get(url)
        if cached is not None and time.monotonic() - cached[0] < FEED_CACHE_TTL:
            return cached[1]
        session = async_get_clientsession(hass)
        async with session.get(url, timeout=FETCH_TIMEOUT) as resp:
            resp.raise_for_status()
            content = await resp.read()
        feed = await hass.async_add_executor_job(_parse_feed, content)
        cache.feeds[url] = (time.monotonic(), feed)
        return feed
