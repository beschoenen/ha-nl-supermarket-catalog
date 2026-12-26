"""Download of the Checkjebon product data."""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .const import (
    DOMAIN,
    MAX_SOURCE_BYTES,
    SHOPS,
    SOURCE_CACHE,
    SOURCE_COMMITS_URL,
    SOURCE_PATH,
    SOURCE_URL,
)
from .matching import Product

# Every link holds the article number of the shop; the rest of the link changes with the name.
_ID_PATTERNS = {
    "ah": re.compile(r"^(wi\d+)(?:/|$)"),
    "jumbo": re.compile(r"-(\d+[A-Z]{2,4})$"),
    "plus": re.compile(r"-(\d+)$"),
}
_TIMEOUT = aiohttp.ClientTimeout(total=120)


class SourceError(Exception):
    """The product data could not be downloaded or read."""


@dataclass(frozen=True)
class SourceData:
    """One version of the product data."""

    shops: dict[str, list[Product]]
    etag: str | None
    updated: datetime | None


def product_id(shop: str, link: str) -> str:
    """Return the article number in a product link, or the link itself."""
    match = _ID_PATTERNS[shop].search(link)
    return match[1] if match else link


def parse_source(raw: bytes) -> dict[str, list[Product]]:
    """Read the products of the supported shops. Runs in the executor."""
    try:
        data = json.loads(raw)
        shops = {}
        for shop in data:
            if (key := shop["n"]) not in SHOPS:
                continue
            products = {}
            for item in shop["d"]:
                name = " ".join(str(item["n"]).split())
                if name:
                    identifier = product_id(key, str(item["l"]))
                    products[identifier] = Product(identifier, name, " ".join(str(item.get("s") or "").split()))
            shops[key] = list(products.values())
    except (ValueError, KeyError, TypeError, AttributeError) as err:
        raise SourceError(f"The product data has an unknown format: {err!r}") from err
    return shops


class SourceClient:
    """Downloads the file that all shops share, once for shops that update at the same time."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._session = async_get_clientsession(hass)
        self._lock = asyncio.Lock()
        self._cached: SourceData | None = None
        self._cancel_expiry: Callable[[], None] | None = None

    async def async_fetch(self, etag: str | None = None) -> SourceData | None:
        """Return the product data, or None if it is still the version with this ETag."""
        async with self._lock:
            if self._cached is None:
                data = await self._async_download(etag)
                if data is None:
                    return None
                self._cached = data
                self._cancel_expiry = async_call_later(self._hass, SOURCE_CACHE, self._async_expire)
            if etag is not None and self._cached.etag == etag:
                return None
            return self._cached

    @callback
    def async_clear(self) -> None:
        """Forget the downloaded data."""
        if self._cancel_expiry is not None:
            self._cancel_expiry()
        self._async_expire()

    @callback
    def _async_expire(self, _now: datetime | None = None) -> None:
        self._cached = None
        self._cancel_expiry = None

    async def _async_download(self, etag: str | None) -> SourceData | None:
        headers = {"If-None-Match": etag} if etag else {}
        try:
            async with self._session.get(SOURCE_URL, headers=headers, timeout=_TIMEOUT) as response:
                if response.status == 304:
                    return None
                response.raise_for_status()
                raw = bytearray()
                async for chunk in response.content.iter_chunked(1 << 16):
                    raw += chunk
                    if len(raw) > MAX_SOURCE_BYTES:
                        raise SourceError("The product data is too large.")
                new_etag = response.headers.get("ETag")
        except (aiohttp.ClientError, TimeoutError) as err:
            raise SourceError(f"The product data could not be downloaded: {err!r}") from err
        shops = await self._hass.async_add_executor_job(parse_source, bytes(raw))
        return SourceData(shops, new_etag, await self._async_updated())

    async def _async_updated(self) -> datetime | None:
        """Return when the product data last changed. It is informative, so a failure is not an error."""
        try:
            async with self._session.get(
                SOURCE_COMMITS_URL, params={"path": SOURCE_PATH, "per_page": "1"}, timeout=_TIMEOUT
            ) as response:
                response.raise_for_status()
                commits: Any = await response.json()
            return dt_util.parse_datetime(commits[0]["commit"]["committer"]["date"])
        except aiohttp.ClientError, TimeoutError, ValueError, KeyError, IndexError, TypeError:
            return None


_CLIENT: HassKey[SourceClient] = HassKey(DOMAIN)


@callback
def async_get_client(hass: HomeAssistant) -> SourceClient:
    """Return the client that all shops share."""
    if _CLIENT not in hass.data:
        hass.data[_CLIENT] = SourceClient(hass)
    return hass.data[_CLIENT]
