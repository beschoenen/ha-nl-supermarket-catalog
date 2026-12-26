"""The merge of managed tiles into the catalog file."""

import json

import pytest

from custom_components.nl_supermarket_catalog import catalog as catalog_module
from custom_components.nl_supermarket_catalog.catalog import (
    CatalogError,
    Tile,
    Variant,
    merge_tiles,
    read_catalog,
    resolve_path,
    update_catalog_file,
)


def tile(title="Melk", category="Zuivel", names=("AH Melk",), id="1"):
    return Tile(id, category, title, tuple(Variant(f"wi{name}", name, name) for name in names))


def test_new_tile_keeps_other_tiles():
    data = {"Fruit": [{"title": "Appel", "image": "/local/appel.png"}]}
    merged, written = merge_tiles(data, [tile()], {})
    assert merged == {**data, "Zuivel": [{"title": "Melk", "types": ["AH Melk"]}]}
    assert written["1"]["variants"] == {"wiAH Melk": "AH Melk"}
    assert merge_tiles(merged, [tile()], written) == (merged, written)


def test_update_keeps_images_and_additions():
    data, written = merge_tiles({}, [tile(names=("A", "B"))], {})
    product = data["Zuivel"][0]
    product["image"] = "/local/melk.png"
    product["types"] = [{"name": "A", "image": "/local/a.png"}, "B", "Mijn melk"]
    merged, _ = merge_tiles(data, [tile(names=("A", "C"))], written)
    assert merged["Zuivel"][0] == {
        "title": "Melk",
        "image": "/local/melk.png",
        "types": [{"name": "A", "image": "/local/a.png"}, "C", "Mijn melk"],
    }


def test_renamed_product_keeps_its_image():
    data, written = merge_tiles({}, [Tile("1", "Zuivel", "Melk", (Variant("wi1", "Oud", "Oud"),))], {})
    data["Zuivel"][0]["types"] = [{"name": "Oud", "icon": "mdi:cow"}]
    merged, _ = merge_tiles(data, [Tile("1", "Zuivel", "Melk", (Variant("wi1", "Nieuw", "Nieuw"),))], written)
    assert merged["Zuivel"][0]["types"] == [{"name": "Nieuw", "icon": "mdi:cow"}]


def test_take_over_replaces_the_name_without_marked_size():
    data = {"Zuivel": [{"title": "Melk", "types": "Melk 1 L, Eigen"}]}
    merged, _ = merge_tiles(data, [Tile("1", "Zuivel", "Melk", (Variant("1PAK", "Melk [1 L]", "Melk 1 L"),))], {})
    assert merged["Zuivel"][0]["types"] == ["Melk [1 L]", "Eigen"]


def test_rename_and_move():
    data, written = merge_tiles({"Zuivel": [{"title": "Kaas"}]}, [tile()], {})
    data["Zuivel"][1]["image"] = "x"
    renamed, written = merge_tiles(data, [tile("Verse melk")], written)
    assert [product["title"] for product in renamed["Zuivel"]] == ["Kaas", "Verse melk"]
    moved, written = merge_tiles(renamed, [tile("Verse melk", "Koeling")], written)
    assert moved == {
        "Zuivel": [{"title": "Kaas"}],
        "Koeling": [{"title": "Verse melk", "image": "x", "types": ["AH Melk"]}],
    }


def test_remove_tile_and_empty_category():
    data, written = merge_tiles({"Fruit": []}, [tile(), tile("Kaas", "Kaas", id="2")], {})
    merged, written = merge_tiles(data, [tile()], written)
    assert list(merged) == ["Fruit", "Zuivel"]
    assert list(written) == ["1"]


def test_tile_with_subtitle_is_not_taken_over():
    data = {"Zuivel": [{"title": "Melk", "subtitle": "Lactosevrij"}, {"title": "Melk"}]}
    merged, _ = merge_tiles(data, [tile()], {})
    assert merged["Zuivel"] == [data["Zuivel"][0], {"title": "Melk", "types": ["AH Melk"]}]


def test_file_is_written_with_backup_only_when_changed(tmp_path):
    path = tmp_path / "new" / "ah.json"
    written = update_catalog_file(path, [], {})
    assert read_catalog(path) == {}
    written = update_catalog_file(path, [tile()], written)
    assert json.loads((tmp_path / "new" / "ah.json.supermarket.bak").read_text()) == {}
    before = path.stat().st_mtime_ns
    update_catalog_file(path, [tile()], written)
    assert path.stat().st_mtime_ns == before


def test_save_from_the_card_during_the_merge_is_kept(tmp_path, monkeypatch):
    path = tmp_path / "ah.json"
    path.write_text("{}")
    copies = []

    def copy(source, target):
        if not copies:
            path.write_text('{"Fruit": [{"title": "Appel"}]}')
        copies.append(target)

    monkeypatch.setattr(catalog_module.shutil, "copy2", copy)
    update_catalog_file(path, [tile()], {})
    assert list(read_catalog(path)) == ["Fruit", "Zuivel"]
    assert len(copies) == 2


@pytest.mark.parametrize("text", ["{", "[]", '{"a": 1}', '{"a": [1]}', '{"a": [{"name": "x"}]}'])
def test_damaged_file_is_not_changed(tmp_path, text):
    path = tmp_path / "ah.json"
    path.write_text(text)
    with pytest.raises(CatalogError):
        update_catalog_file(path, [tile()], {})
    assert path.read_text() == text


def test_too_large(tmp_path):
    path = tmp_path / "ah.json"
    with pytest.raises(CatalogError, match="1 MB"):
        update_catalog_file(path, [tile(names=("x" * 1_000_000,))], {})
    assert not path.exists()


@pytest.mark.parametrize("value", ["../x.json", "/etc/x.json", "a.yaml", "", ".storage/x.json"])
def test_path_outside_the_configuration(tmp_path, value):
    with pytest.raises(CatalogError):
        resolve_path(str(tmp_path), value)
