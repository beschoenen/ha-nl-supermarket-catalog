"""Keeps the catalog of one shop up to date."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .catalog import CatalogError, Tile, Variant, Written, resolve_path, update_catalog_file
from .const import (
    CONF_CATEGORY,
    CONF_INTERVAL,
    CONF_MAX_PRODUCTS,
    CONF_MODE,
    CONF_PATH,
    CONF_PRODUCTS,
    CONF_SEARCH,
    CONF_SHOP,
    CONF_TITLE,
    DEFAULT_INTERVAL_DAYS,
    DEFAULT_MAX_PRODUCTS,
    DOMAIN,
    MODE_FOLLOW,
    RETRY_AFTER,
    SHOPS,
    STALE_AFTER,
    SUBENTRY_TILE,
    TICK_SLACK,
)
from .matching import Product, ProductIndex
from .source import SourceError, async_get_client

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
ISSUE_STALE = "source_stale"
MAX_LISTED = 10

# Keys of ticked products that are not one article: every size of a name, or text that the shop does not know.
NAME_KEY = "name:"
TEXT_KEY = "text:"

type SupermarketConfigEntry = ConfigEntry[SupermarketCoordinator]


@dataclass(frozen=True)
class ShopData:
    """The products of a shop and when they were checked."""

    index: ProductIndex
    checked: datetime
    updated: datetime | None
    etag: str | None
    missing: list[str] = field(default_factory=list)


def storage(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Return the store of a shop."""
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}")


def ticked_products(tile: Mapping[str, Any]) -> dict[str, str]:
    """Return the ID and the last known name of the ticked products of a tile."""
    return {product["id"]: product["name"] for product in tile.get(CONF_PRODUCTS, [])}


def issue_id(kind: str, entry_id: str) -> str:
    """Return the ID of a repair issue of one shop."""
    return f"{kind}_{entry_id}"


class SupermarketCoordinator(DataUpdateCoordinator[ShopData]):
    """Downloads the products of a shop and writes its tiles to the catalog file."""

    config_entry: SupermarketConfigEntry

    def __init__(self, hass: HomeAssistant, entry: SupermarketConfigEntry) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=entry.title, update_interval=None)
        self.shop: str = entry.data[CONF_SHOP]
        self._store = storage(hass, entry.entry_id)
        self._written: Written = {}
        self._attempted: datetime | None = None
        self._lock = asyncio.Lock()

    @property
    def interval(self) -> timedelta:
        """Return the time between two checks."""
        return timedelta(days=self.config_entry.options.get(CONF_INTERVAL, DEFAULT_INTERVAL_DAYS))

    async def async_setup(self) -> None:
        """Load the stored products, or download them the first time."""
        if stored := await self._store.async_load():
            self._written = stored["written"]
            self.data = ShopData(
                index=await self.hass.async_add_executor_job(
                    ProductIndex, [Product(*product) for product in stored["products"]]
                ),
                checked=dt_util.parse_datetime(stored["checked"], raise_on_error=True),
                updated=dt_util.parse_datetime(stored["updated"]) if stored["updated"] else None,
                etag=stored["etag"],
            )
        else:
            await self.async_config_entry_first_refresh()
        await self.async_write_catalog()

    async def async_tick(self, now: datetime) -> None:
        """Update when the interval has passed. A failed update is tried again after a few hours."""
        due = now - self.data.checked >= self.interval - TICK_SLACK
        waiting = self._attempted is not None and now - self._attempted < RETRY_AFTER - TICK_SLACK
        if due and (self.last_update_success or not waiting):
            await self.async_update_now()
        else:
            self._async_update_stale_issue()

    async def async_update_now(self) -> None:
        """Check for new product data and write the catalog."""
        await self.async_refresh()
        if self.last_update_success:
            await self.async_write_catalog()

    async def _async_update_data(self) -> ShopData:
        self._attempted = dt_util.utcnow()
        previous: ShopData | None = self.data
        try:
            source = await async_get_client(self.hass).async_fetch(previous.etag if previous else None)
        except SourceError as err:
            raise UpdateFailed(str(err)) from err
        if source is None:
            if previous is None:
                raise UpdateFailed("The server sent no product data.")
            return ShopData(previous.index, self._attempted, previous.updated, previous.etag, previous.missing)
        products = source.shops.get(self.shop, [])
        known = len(previous.index.products) if previous else 0
        if not products or len(products) < known / 2:
            raise UpdateFailed(
                f"The product data has {len(products)} products for {SHOPS[self.shop]}, before it had {known}. "
                "The current products are kept."
            )
        index = await self.hass.async_add_executor_job(ProductIndex, products)
        missing = previous.missing if previous else []
        return ShopData(index, self._attempted, source.updated, source.etag, missing)

    def _resolve_tiles(self, index: ProductIndex) -> tuple[list[Tile], list[str]]:
        """Return the tiles with their current products, and what is missing. Runs in the executor."""
        tiles = []
        missing = []
        for subentry in list(self.config_entry.subentries.values()):
            if subentry.subentry_type != SUBENTRY_TILE:
                continue
            tile = subentry.data
            variants: list[Variant] = []
            if tile[CONF_MODE] == MODE_FOLLOW:
                limit = tile.get(CONF_MAX_PRODUCTS, DEFAULT_MAX_PRODUCTS)
                labels = set()
                for product in index.find(tile[CONF_SEARCH]):
                    if len(labels) == limit:
                        break
                    if (label := index.label(product)) not in labels:
                        labels.add(label)
                        variants.append(Variant(product.id, label, product.name))
                if not variants:
                    missing.append(f"{tile[CONF_TITLE]}: {tile[CONF_SEARCH]}")
            else:
                for key, name in ticked_products(tile).items():
                    if product := index.products.get(key):
                        variants.append(Variant(key, index.label(product), product.name))
                        continue
                    variants.append(Variant(key, name, name))
                    if key.startswith(TEXT_KEY):
                        continue
                    if not (key.startswith(NAME_KEY) and index.has_name(key.removeprefix(NAME_KEY))):
                        missing.append(f"{tile[CONF_TITLE]}: {name}")
            tiles.append(Tile(subentry.subentry_id, tile[CONF_CATEGORY], tile[CONF_TITLE], tuple(variants)))
        return tiles, missing

    async def async_write_catalog(self) -> None:
        """Write the tiles to the catalog file, and report what needs attention."""
        async with self._lock:
            data = self.data
            entry = self.config_entry
            tiles, missing = await self.hass.async_add_executor_job(self._resolve_tiles, data.index)
            catalog_issue = issue_id("catalog_error", entry.entry_id)
            try:
                path = await self.hass.async_add_executor_job(
                    resolve_path, self.hass.config.config_dir, entry.data[CONF_PATH]
                )
                self._written = await self.hass.async_add_executor_job(update_catalog_file, path, tiles, self._written)
            except CatalogError as err:
                _LOGGER.error("%s: %s", entry.data[CONF_PATH], err)
                self._async_create_issue(catalog_issue, "catalog_error", {"error": str(err)}, ir.IssueSeverity.ERROR)
            else:
                ir.async_delete_issue(self.hass, DOMAIN, catalog_issue)
            await self._store.async_save(
                {
                    "checked": data.checked.isoformat(),
                    "updated": data.updated.isoformat() if data.updated else None,
                    "etag": data.etag,
                    "products": [list(product) for product in data.index.products.values()],
                    "written": self._written,
                }
            )
            # An update can have replaced the data in the meantime; it writes the catalog again after this.
            self.data = replace(self.data, missing=missing)
        self._async_update_missing_issue(missing)
        self._async_update_stale_issue()
        self.async_update_listeners()

    @callback
    def _async_create_issue(
        self, issue: str, kind: str, placeholders: dict[str, str], severity: ir.IssueSeverity = ir.IssueSeverity.WARNING
    ) -> None:
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue,
            is_fixable=False,
            severity=severity,
            translation_key=kind,
            translation_placeholders={
                "shop": SHOPS[self.shop],
                "path": self.config_entry.data[CONF_PATH],
                **placeholders,
            },
        )

    @callback
    def _async_update_missing_issue(self, missing: list[str]) -> None:
        issue = issue_id("missing_products", self.config_entry.entry_id)
        if not missing:
            ir.async_delete_issue(self.hass, DOMAIN, issue)
            return
        lines = [f"- {name}" for name in missing[:MAX_LISTED]]
        if len(missing) > MAX_LISTED:
            lines.append(f"- … (+{len(missing) - MAX_LISTED})")
        self._async_create_issue(issue, "missing_products", {"products": "\n".join(lines)})

    @callback
    def _async_update_stale_issue(self) -> None:
        """Report old product data once, because all shops use the same source."""
        dates = [
            entry.runtime_data.data.updated
            for entry in self.hass.config_entries.async_entries(DOMAIN)
            if entry.state is ConfigEntryState.LOADED and entry.runtime_data.data.updated
        ]
        if self.data.updated:
            dates.append(self.data.updated)
        if dates and dt_util.utcnow() - max(dates) > STALE_AFTER:
            updated = dt_util.as_local(max(dates)).date().isoformat()
            self._async_create_issue(ISSUE_STALE, ISSUE_STALE, {"date": updated})
        else:
            ir.async_delete_issue(self.hass, DOMAIN, ISSUE_STALE)
