"""The catalog file that Shopping List Catalog reads."""

from __future__ import annotations

import copy
import json
import shutil
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from homeassistant.exceptions import HomeAssistantError
from homeassistant.util.file import write_utf8_file_atomic

from .const import MAX_CATALOG_BYTES

type Catalog = dict[str, list[dict[str, Any]]]
type Written = dict[str, dict[str, Any]]


class CatalogError(HomeAssistantError):
    """The catalog file can not be used."""


@dataclass(frozen=True)
class Variant:
    """A product on a tile. The raw name is the name before a size is added or marked."""

    key: str
    label: str
    raw_name: str


@dataclass(frozen=True)
class Tile:
    """A tile that this integration manages."""

    id: str
    category: str
    title: str
    variants: tuple[Variant, ...]


def resolve_path(config_dir: str, value: str) -> Path:
    """Return the path of a .json file inside the configuration directory."""
    root = Path(config_dir).resolve()
    path = (root / value.strip()).resolve()
    if path.suffix.lower() != ".json" or not path.is_relative_to(root) or ".storage" in path.parts:
        raise CatalogError("The catalog must be a .json file in the configuration directory.")
    return path


def relative_path(config_dir: str, path: Path) -> str:
    """Return the path relative to the configuration directory."""
    return path.relative_to(Path(config_dir).resolve()).as_posix()


def variant_name(entry: Any) -> str | None:
    """Return the name of a variant, which is a string or an object with a name."""
    name = entry.get("name") if isinstance(entry, dict) else entry
    return name.strip() if isinstance(name, str) and name.strip() else None


def variant_entries(product: Mapping[str, Any]) -> list[Any]:
    """Return the variants of a product as a list."""
    types = product.get("types")
    if isinstance(types, str):
        types = [part.strip() for part in types.split(",")]
    return [entry for entry in types if variant_name(entry)] if isinstance(types, list) else []


def read_catalog(path: Path) -> Catalog:
    """Read a catalog; a missing file is an empty catalog. Runs in the executor."""
    try:
        data = json.loads(path.read_bytes())
    except FileNotFoundError:
        return {}
    except OSError as err:
        raise CatalogError(f"The catalog could not be read: {err.strerror or err}") from err
    except ValueError as err:
        raise CatalogError(f"The catalog is not valid JSON: {err}") from err
    if not isinstance(data, dict) or not all(
        isinstance(products, list)
        and all(isinstance(product, dict) and isinstance(product.get("title"), str) for product in products)
        for products in data.values()
    ):
        raise CatalogError("The file is not a Shopping List Catalog file.")
    return data


def _locate(data: Catalog, category: str, title: str) -> int | None:
    """Return the index of a product, preferably one without a subtitle."""
    found = [index for index, product in enumerate(data.get(category, [])) if product["title"].strip() == title]
    return next((index for index in found if not data[category][index].get("subtitle")), found[0] if found else None)


def _pop(data: Catalog, category: str, index: int) -> dict[str, Any]:
    product = data[category].pop(index)
    if not data[category]:
        del data[category]
    return product


def _merge_variants(product: Mapping[str, Any], tile: Tile, before: Mapping[str, str]) -> list[Any]:
    """Return the variants of a tile, with what the user set on them or added in the card."""
    existing = {variant_name(entry): entry for entry in variant_entries(product)}
    handled = set(before.values())
    merged: dict[str, Any] = {}
    for variant in tile.variants:
        names = [name for name in (before.get(variant.key), variant.label, variant.raw_name) if name]
        handled.update(names)
        entry = next((existing[name] for name in names if isinstance(existing.get(name), dict)), None)
        merged.setdefault(variant.label, {**entry, "name": variant.label} if entry else variant.label)
    added = [entry for name, entry in existing.items() if name not in handled]
    return [*merged.values(), *added]


def merge_tiles(data: Catalog, tiles: Iterable[Tile], written: Written) -> tuple[Catalog, Written]:
    """Put the managed tiles in a catalog and leave everything else as it is.

    written holds what the previous merge wrote for each tile. The result is the catalog and the new written.
    """
    data = copy.deepcopy(data)
    tiles = list(tiles)
    current = {tile.id for tile in tiles}
    for tile_id, last in written.items():
        if tile_id not in current and (index := _locate(data, last["category"], last["title"])) is not None:
            _pop(data, last["category"], index)

    result: Written = {}
    for tile in tiles:
        last = written.get(tile.id)
        product: dict[str, Any] | None = None
        if last and (index := _locate(data, last["category"], last["title"])) is not None:
            if last["category"] == tile.category:
                product = data[tile.category][index]
            else:
                product = _pop(data, last["category"], index)
                data.setdefault(tile.category, []).append(product)
        if product is None and (index := _locate(data, tile.category, tile.title)) is not None:
            product = data[tile.category][index]
        if product is None:
            product = {}
            data.setdefault(tile.category, []).append(product)

        product["title"] = tile.title
        if variants := _merge_variants(product, tile, last["variants"] if last else {}):
            product["types"] = variants
        else:
            product.pop("types", None)
        result[tile.id] = {
            "category": tile.category,
            "title": tile.title,
            "variants": {variant.key: variant.label for variant in tile.variants},
        }
    return data, result


def _file_key(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_mtime_ns, stat.st_size


def update_catalog_file(path: Path, tiles: list[Tile], written: Written) -> Written:
    """Merge the managed tiles into the file, and write it if it changed. Runs in the executor."""
    for _attempt in range(3):
        key = _file_key(path)
        before = read_catalog(path)
        after, result = merge_tiles(before, tiles, written)
        if key is not None and after == before:
            return result
        text = json.dumps(after, indent=2, ensure_ascii=False) + "\n"
        if len(text.encode()) > MAX_CATALOG_BYTES:
            raise CatalogError("The catalog would be larger than 1 MB. Remove tiles or products.")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if key is not None:
                shutil.copy2(path, path.with_name(f"{path.name}.supermarket.bak"))
            # The card can save the same file. Merge again if it did.
            if _file_key(path) != key:
                continue
            write_utf8_file_atomic(str(path), text)
        except (OSError, HomeAssistantError) as err:
            raise CatalogError(f"The catalog could not be written: {err}") from err
        return result
    raise CatalogError("The catalog keeps changing. The update is tried again later.")
