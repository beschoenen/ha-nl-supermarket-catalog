"""Setup of shops, and of the tiles in their catalogs."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentry,
    ConfigSubentryData,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    ObjectSelector,
    ObjectSelectorConfig,
    ObjectSelectorField,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)

from .catalog import Catalog, CatalogError, read_catalog, relative_path, resolve_path, variant_entries, variant_name
from .const import (
    CATALOG_DIR,
    CONF_CATEGORY,
    CONF_IMPORT,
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
    MAX_INTERVAL_DAYS,
    MAX_PICK_RESULTS,
    MAX_PRODUCTS,
    MODE_FOLLOW,
    MODE_PICK,
    SHOPS,
    SUBENTRY_TILE,
)
from .coordinator import NAME_KEY, TEXT_KEY, SupermarketConfigEntry, ticked_products
from .matching import ProductIndex, is_valid_search
from .source import SourceError, async_get_client
from .suggestions import SUGGESTED_PRODUCTS, suggested_tiles

PREVIEW_PRODUCTS = 15
CONF_CHANGE_ORDER = "change_order"
CONF_PRODUCT = "product"


def _interval_selector() -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(min=1, max=MAX_INTERVAL_DAYS, step=1, mode=NumberSelectorMode.BOX, unit_of_measurement="d")
    )


def _list_catalogs(config_dir: str) -> list[str]:
    """Return the catalog files that exist. Runs in the executor."""
    return sorted(f"{CATALOG_DIR}/{path.name}" for path in (Path(config_dir) / CATALOG_DIR).glob("*.json"))


def _read_catalog(config_dir: str, value: str) -> tuple[str, Catalog]:
    """Return the stored form of a path and the catalog in it. Runs in the executor."""
    path = resolve_path(config_dir, value)
    return relative_path(config_dir, path), read_catalog(path)


def _stored(products: Mapping[str, str]) -> list[dict[str, str]]:
    return [{"id": key, "name": name} for key, name in products.items()]


def importable_tiles(catalog: Catalog, index: ProductIndex) -> list[dict[str, Any]]:
    """Return tile settings for the tiles that have at least one product of the shop."""
    by_name = index.by_name()
    by_label = {index.label(product): product for product in index.products.values()}
    tiles = []
    seen = set()
    for category, entries in catalog.items():
        for entry in entries:
            title = entry["title"].strip()
            products: dict[str, str] = {}
            known = False
            for name in filter(None, map(variant_name, variant_entries(entry))):
                named = by_name.get(name, [])
                product = named[0] if len(named) == 1 else by_label.get(name)
                if product:
                    products[product.id] = index.label(product)
                elif named:
                    products[f"{NAME_KEY}{name}"] = name
                else:
                    products[f"{TEXT_KEY}{name}"] = name
                    continue
                known = True
            if known and not entry.get("subtitle") and (category, title) not in seen:
                seen.add((category, title))
                tiles.append(
                    {
                        CONF_CATEGORY: category,
                        CONF_TITLE: title,
                        CONF_SEARCH: title,
                        CONF_MODE: MODE_PICK,
                        CONF_PRODUCTS: _stored(products),
                    }
                )
    return tiles


class SupermarketConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a shop."""

    VERSION = 1

    def __init__(self) -> None:
        self._shop = ""
        self._path = ""
        self._interval = DEFAULT_INTERVAL_DAYS
        self._tiles: list[dict[str, Any]] = []
        self._suggestions: dict[str, list[dict[str, Any]]] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: SupermarketConfigEntry) -> SupermarketOptionsFlow:
        """Change the update interval."""
        return SupermarketOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: SupermarketConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Tiles are subentries of a shop."""
        return {SUBENTRY_TILE: TileSubentryFlow}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the shop."""
        configured = {entry.unique_id for entry in self._async_current_entries(include_ignore=False)}
        shops = [SelectOptionDict(value=shop, label=name) for shop, name in SHOPS.items() if shop not in configured]
        if not shops:
            return self.async_abort(reason="all_shops_configured")
        if user_input is not None:
            self._shop = user_input[CONF_SHOP]
            # A dialog that was left open, for example in a closed browser tab, must not block a new one.
            await self.async_set_unique_id(self._shop, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            return await self.async_step_catalog()
        selector = SelectSelector(SelectSelectorConfig(options=shops, mode=SelectSelectorMode.LIST))
        return self.async_show_form(step_id="user", data_schema=vol.Schema({vol.Required(CONF_SHOP): selector}))

    async def async_step_catalog(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the catalog file and the update interval."""
        errors: dict[str, str] = {}
        placeholders = {"shop": SHOPS[self._shop], "error": ""}
        default = f"{CATALOG_DIR}/{SHOPS[self._shop].lower().replace(' ', '_')}.json"
        config_dir = self.hass.config.config_dir
        if user_input is not None:
            self._interval = int(user_input[CONF_INTERVAL])
            try:
                self._path, catalog = await self.hass.async_add_executor_job(
                    _read_catalog, config_dir, user_input[CONF_PATH]
                )
                if any(entry.data[CONF_PATH] == self._path for entry in self._async_current_entries()):
                    errors[CONF_PATH] = "path_in_use"
                else:
                    source = await async_get_client(self.hass).async_fetch()
                    products = source.shops.get(self._shop) if source else None
                    if not products:
                        raise SourceError(f"There are no products for {SHOPS[self._shop]}.")
                    index = await self.hass.async_add_executor_job(ProductIndex, products)
                    self._tiles = await self.hass.async_add_executor_job(importable_tiles, catalog, index)
                    taken = {tile["title"].strip().casefold() for tiles in catalog.values() for tile in tiles}
                    self._suggestions = await self.hass.async_add_executor_job(
                        suggested_tiles, self._shop, index, taken
                    )
                    return await (self.async_step_import() if self._tiles else self.async_step_suggestions())
            except CatalogError as err:
                errors[CONF_PATH] = "invalid_catalog"
                placeholders["error"] = str(err)
            except SourceError as err:
                errors["base"] = "cannot_connect"
                placeholders["error"] = str(err)

        used = {entry.data[CONF_PATH] for entry in self._async_current_entries()}
        existing = await self.hass.async_add_executor_job(_list_catalogs, config_dir)
        options = list(dict.fromkeys([default, *(path for path in existing if path not in used)]))
        values = user_input or {}
        schema = vol.Schema(
            {
                vol.Required(CONF_PATH, default=values.get(CONF_PATH, default)): SelectSelector(
                    SelectSelectorConfig(options=options, custom_value=True, mode=SelectSelectorMode.DROPDOWN)
                ),
                vol.Required(CONF_INTERVAL, default=self._interval): _interval_selector(),
            }
        )
        return self.async_show_form(
            step_id="catalog", data_schema=schema, errors=errors, description_placeholders=placeholders
        )

    async def async_step_import(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Offer to manage the tiles that the file already has."""
        if user_input is not None:
            if not user_input[CONF_IMPORT]:
                self._tiles = []
            return await self.async_step_suggestions()
        return self.async_show_form(
            step_id="import",
            data_schema=vol.Schema({vol.Required(CONF_IMPORT, default=True): BooleanSelector()}),
            description_placeholders={
                "path": self._path,
                "count": str(len(self._tiles)),
                "tiles": ", ".join(tile[CONF_TITLE] for tile in self._tiles),
            },
        )

    async def async_step_suggestions(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Offer standard tiles that the file does not have yet."""
        if user_input is not None or not self._suggestions:
            chosen = user_input or {}
            added = [
                tile
                for field, tiles in self._suggestions.items()
                for tile in tiles
                if tile[CONF_TITLE] in chosen.get(field, [])
            ]
            return self._async_create([*self._tiles, *added])
        schema = {}
        for field, tiles in self._suggestions.items():
            titles = [tile[CONF_TITLE] for tile in tiles]
            # Not a default: that would add the tiles of a category that is sent without a value.
            schema[vol.Optional(field, description={"suggested_value": titles})] = SelectSelector(
                SelectSelectorConfig(options=titles, multiple=True, mode=SelectSelectorMode.LIST)
            )
        return self.async_show_form(
            step_id="suggestions",
            data_schema=vol.Schema(schema),
            description_placeholders={"shop": SHOPS[self._shop], "limit": str(SUGGESTED_PRODUCTS)},
        )

    @callback
    def _async_create(self, tiles: list[dict[str, Any]]) -> ConfigFlowResult:
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=SHOPS[self._shop],
            data={CONF_SHOP: self._shop, CONF_PATH: self._path},
            description_placeholders={"path": self._path},
            options={CONF_INTERVAL: self._interval},
            subentries=[
                ConfigSubentryData(data=tile, subentry_type=SUBENTRY_TILE, title=_subentry_title(tile), unique_id=None)
                for tile in tiles
            ],
        )


class SupermarketOptionsFlow(OptionsFlow):
    """Change the update interval."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the interval."""
        if user_input is not None:
            return self.async_create_entry(data={CONF_INTERVAL: int(user_input[CONF_INTERVAL])})
        interval = self.config_entry.options.get(CONF_INTERVAL, DEFAULT_INTERVAL_DAYS)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({vol.Required(CONF_INTERVAL, default=interval): _interval_selector()}),
        )


def _subentry_title(tile: Mapping[str, Any]) -> str:
    return f"{tile[CONF_CATEGORY]}: {tile[CONF_TITLE]}"


class TileSubentryFlow(ConfigSubentryFlow):
    """Add or change a tile."""

    def __init__(self) -> None:
        self._tile: dict[str, Any] = {}
        self._current: ConfigSubentry | None = None
        self._rows: dict[str, tuple[str, str]] = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Add a tile."""
        return await self._async_step_tile("user", user_input)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Change a tile."""
        if self._current is None:
            self._current = self._get_reconfigure_subentry()
            self._tile = dict(self._current.data)
        return await self._async_step_tile("reconfigure", user_input)

    async def _async_step_tile(self, step_id: str, user_input: dict[str, Any] | None) -> SubentryFlowResult:
        entry: SupermarketConfigEntry = self._get_entry()
        if entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="entry_not_loaded")
        errors: dict[str, str] = {}
        placeholders = {"count": "", "limit": str(MAX_PICK_RESULTS)}
        others = [
            subentry.data
            for subentry in entry.subentries.values()
            if self._current is None or subentry.subentry_id != self._current.subentry_id
        ]
        if user_input is not None:
            values = {key: value.strip() for key, value in user_input.items()}
            self._tile.update(values)
            if not values[CONF_CATEGORY]:
                errors[CONF_CATEGORY] = "required"
            if not values[CONF_TITLE]:
                errors[CONF_TITLE] = "required"
            elif any(
                (other[CONF_CATEGORY], other[CONF_TITLE]) == (values[CONF_CATEGORY], values[CONF_TITLE])
                for other in others
            ):
                errors[CONF_TITLE] = "already_exists"
            if not is_valid_search(values[CONF_SEARCH]):
                errors[CONF_SEARCH] = "invalid_search"
            elif not errors:
                found = await self._async_find()
                picking = values[CONF_MODE] == MODE_PICK
                if not found and not (picking and self._tile.get(CONF_PRODUCTS)):
                    errors[CONF_SEARCH] = "no_products"
                elif picking and len(found) > MAX_PICK_RESULTS:
                    errors[CONF_SEARCH] = "too_many_products"
                    placeholders["count"] = str(len(found))
                else:
                    return await (self.async_step_pick() if picking else self.async_step_follow())

        categories = [other[CONF_CATEGORY] for other in others]
        try:
            _, catalog = await self.hass.async_add_executor_job(
                _read_catalog, self.hass.config.config_dir, entry.data[CONF_PATH]
            )
            categories = [*catalog, *categories]
        except CatalogError:
            pass  # The coordinator reports a damaged file.
        schema = vol.Schema(
            {
                vol.Required(CONF_CATEGORY): SelectSelector(
                    SelectSelectorConfig(
                        options=list(dict.fromkeys(categories)), custom_value=True, mode=SelectSelectorMode.DROPDOWN
                    )
                ),
                vol.Required(CONF_TITLE): TextSelector(),
                vol.Required(CONF_SEARCH): TextSelector(),
                vol.Required(CONF_MODE, default=MODE_PICK): SelectSelector(
                    SelectSelectorConfig(
                        options=[MODE_PICK, MODE_FOLLOW], translation_key=CONF_MODE, mode=SelectSelectorMode.LIST
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(schema, self._tile),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def async_step_pick(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Tick the products of the tile."""
        errors: dict[str, str] = {}
        index = self._get_entry().runtime_data.data.index
        ticked = ticked_products(self._tile)
        found = await self._async_find()
        # Ticked products stay in the list, also when the search does not find them.
        options = {}
        for key, name in ticked.items():
            if key in index.products:
                options[key] = index.label(index.products[key])
            else:
                listed = key.startswith(NAME_KEY) and index.has_name(key.removeprefix(NAME_KEY))
                options[key] = name if listed else f"{name} (?)"
        for product in found:
            size = f" ({product.size})" if product.size else ""
            options[product.id] = f"{product.name}{size}"
        if user_input is not None:
            if chosen := user_input[CONF_PRODUCTS]:
                products = {
                    key: index.label(index.products[key]) if key in index.products else ticked[key] for key in chosen
                }
                if user_input[CONF_CHANGE_ORDER] and len(products) > 1:
                    # The rows show the value of a select option, not its label.
                    labels = Counter(options[key] for key in products)
                    self._rows = {
                        options[key] if labels[options[key]] == 1 else f"{options[key]} [{key}]": (key, name)
                        for key, name in products.items()
                    }
                    return await self.async_step_order()
                return self._async_finish({CONF_PRODUCTS: _stored(products)})
            errors[CONF_PRODUCTS] = "required"
        selector = SelectSelector(
            SelectSelectorConfig(
                options=[SelectOptionDict(value=key, label=label) for key, label in options.items()],
                multiple=True,
                mode=SelectSelectorMode.LIST,
            )
        )
        return self.async_show_form(
            step_id="pick",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PRODUCTS, default=list(ticked)): selector,
                    vol.Required(CONF_CHANGE_ORDER, default=False): BooleanSelector(),
                }
            ),
            errors=errors,
            description_placeholders={"title": self._tile[CONF_TITLE], "count": str(len(found))},
        )

    async def async_step_order(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Change the order of the ticked products."""
        errors: dict[str, str] = {}
        if user_input is not None:
            # A row can also be removed or added twice.
            if products := dict(self._rows[row[CONF_PRODUCT]] for row in user_input[CONF_PRODUCTS]):
                return self._async_finish({CONF_PRODUCTS: _stored(products)})
            errors[CONF_PRODUCTS] = "required"
        product = SelectSelector(SelectSelectorConfig(options=list(self._rows), mode=SelectSelectorMode.DROPDOWN))
        # The select selector cannot change the order, a list of objects can.
        selector = ObjectSelector(
            ObjectSelectorConfig(
                fields={CONF_PRODUCT: ObjectSelectorField(selector=product, required=True)},
                multiple=True,
                label_field=CONF_PRODUCT,
                translation_key="order",
            )
        )
        rows = [{CONF_PRODUCT: label} for label in self._rows]
        return self.async_show_form(
            step_id="order",
            data_schema=vol.Schema({vol.Required(CONF_PRODUCTS, default=rows): selector}),
            errors=errors,
            description_placeholders={"title": self._tile[CONF_TITLE]},
        )

    async def async_step_follow(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Show what the search finds and ask for the maximum."""
        if user_input is not None:
            return self._async_finish({CONF_MAX_PRODUCTS: int(user_input[CONF_MAX_PRODUCTS])})
        index = self._get_entry().runtime_data.data.index
        found = await self._async_find()
        names = list(dict.fromkeys(map(index.label, found)))
        preview = [f"{number}. {name}" for number, name in enumerate(names[:PREVIEW_PRODUCTS], 1)]
        if len(names) > PREVIEW_PRODUCTS:
            preview.append("…")
        selector = NumberSelector(NumberSelectorConfig(min=1, max=MAX_PRODUCTS, step=1, mode=NumberSelectorMode.BOX))
        maximum = self._tile.get(CONF_MAX_PRODUCTS, DEFAULT_MAX_PRODUCTS)
        return self.async_show_form(
            step_id="follow",
            data_schema=vol.Schema({vol.Required(CONF_MAX_PRODUCTS, default=maximum): selector}),
            description_placeholders={
                "title": self._tile[CONF_TITLE],
                "count": str(len(names)),
                "preview": "\n".join(preview),
            },
        )

    async def _async_find(self) -> list[Any]:
        index = self._get_entry().runtime_data.data.index
        return await self.hass.async_add_executor_job(index.find, self._tile[CONF_SEARCH])

    @callback
    def _async_finish(self, result: dict[str, Any]) -> SubentryFlowResult:
        common = {key: self._tile[key] for key in (CONF_CATEGORY, CONF_TITLE, CONF_SEARCH, CONF_MODE)}
        data = {**common, **result}
        title = _subentry_title(data)
        if self._current is not None:
            return self.async_update_and_abort(self._get_entry(), self._current, title=title, data=data)
        return self.async_create_entry(title=title, data=data)
