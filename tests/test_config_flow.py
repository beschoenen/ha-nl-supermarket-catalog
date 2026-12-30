"""The setup of shops and tiles."""

import json
from pathlib import Path

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType, InvalidData

from custom_components.nl_supermarket_catalog import suggestions
from custom_components.nl_supermarket_catalog.const import DOMAIN

from .conftest import downloads, mock_source, setup, source

CATALOG = {
    "Zuivel": [{"title": "Melk", "types": ["AH Halfvolle melk", "Campina Halfvolle melk", "Eigen melk"]}],
    "Groente": [{"title": "Tomaten", "types": ["AH Tomaten"]}, {"title": "Zelf", "types": ["Gala"]}, {"title": "Leeg"}],
}


async def start(hass, shop="ah"):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"shop": shop})
    assert result["step_id"] == "catalog"
    return result


async def configure(hass, result, **data):
    return await hass.config_entries.flow.async_configure(result["flow_id"], data)


async def test_new_shops_share_one_download(hass, config_dir, aioclient_mock):
    mock_source(aioclient_mock)
    for shop, path in (("ah", "albert_heijn"), ("jumbo", "jumbo"), ("plus", "plus")):
        result = await start(hass, shop)
        path = f"shopping_catalogs/{path}.json"
        assert result["data_schema"]({})["path"] == path
        result = await configure(hass, result, path=path, interval_days=2)
        assert result["step_id"] == "suggestions"
        result = await configure(hass, result)
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["options"] == {"interval_days": 2}
        assert result["description_placeholders"] == {"path": path}
        await hass.async_block_till_done()
        assert json.loads((config_dir / path).read_text()) == {}
    assert downloads(aioclient_mock) == 1
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["reason"] == "all_shops_configured"


@pytest.mark.parametrize(("accept", "tiles"), [(True, 2), (False, 0)])
async def test_import_does_not_change_the_catalog(hass, catalog_file, aioclient_mock, accept, tiles):
    mock_source(aioclient_mock)
    catalog_file.write_text(json.dumps(CATALOG))
    result = await start(hass)
    result = await configure(hass, result, path="shopping_catalogs/ah.json", interval_days=1)
    assert result["step_id"] == "import"
    assert result["description_placeholders"]["tiles"] == "Melk, Tomaten"
    # The file already has the only tiles that could be suggested.
    result = await configure(hass, result, import_tiles=accept)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = result["result"]
    assert len(entry.subentries) == tiles
    assert json.loads(catalog_file.read_text()) == CATALOG
    assert entry.runtime_data.data.missing == []
    if accept:
        assert next(iter(entry.subentries.values())).data["products"] == [
            {"id": "name:AH Halfvolle melk", "name": "AH Halfvolle melk"},
            {"id": "wi3", "name": "Campina Halfvolle melk"},
            {"id": "text:Eigen melk", "name": "Eigen melk"},
        ]


async def test_shop_errors(hass, entry, catalog_file, config_dir, aioclient_mock):
    mock_source(aioclient_mock, status=500)
    (config_dir / "bad.json").write_text("[]")
    result = await start(hass, "plus")
    for path, errors in (
        ("../x.json", {"path": "invalid_catalog"}),
        ("bad.json", {"path": "invalid_catalog"}),
        ("shopping_catalogs/ah.json", {"path": "path_in_use"}),
        ("shopping_catalogs/plus.json", {"base": "cannot_connect"}),
    ):
        result = await configure(hass, result, path=path, interval_days=1)
        assert result["errors"] == errors
    mock_source(aioclient_mock)
    result = await configure(hass, result, path="shopping_catalogs/plus.json", interval_days=1)
    assert result["step_id"] == "suggestions"
    result = await configure(hass, result)
    assert result["type"] is FlowResultType.CREATE_ENTRY


def suggested(result):
    return {str(key): key.description["suggested_value"] for key in result["data_schema"].schema}


async def test_suggested_tiles(hass, catalog_file, aioclient_mock):
    mock_source(aioclient_mock)
    result = await start(hass)
    result = await configure(hass, result, path="shopping_catalogs/ah.json", interval_days=1)
    # Only tiles with products in this shop, and all of them are ticked.
    assert suggested(result) == {"produce": ["Tomaten"], "dairy": ["Melk"]}
    with pytest.raises(InvalidData):
        await configure(hass, result, dairy=["Kaviaar"])
    # A category that is not sent has no ticked tiles.
    result = await configure(hass, result, dairy=["Melk"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    (subentry,) = result["result"].subentries.values()
    assert subentry.title == "Zuivel en eieren: Melk"
    assert json.loads(catalog_file.read_text()) == {
        "Zuivel en eieren": [{"title": "Melk", "types": ["AH Halfvolle melk [0,5 l]", "AH Halfvolle melk [1 l]"]}]
    }


async def test_unfinished_setup_does_not_block_a_new_one(hass, config_dir, aioclient_mock):
    mock_source(aioclient_mock)
    await start(hass)
    result = await start(hass)
    result = await configure(hass, result, path="shopping_catalogs/ah.json", interval_days=1)
    result = await configure(hass, result)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # The unfinished setup is gone, so it can not replace the new shop.
    assert hass.config_entries.flow.async_progress() == []


async def test_suggestions_after_import(hass, catalog_file, aioclient_mock):
    mock_source(aioclient_mock)
    catalog_file.write_text(json.dumps({"Zuivel": [{"title": "melk ", "types": ["Campina Halfvolle melk"]}]}))
    result = await start(hass)
    result = await configure(hass, result, path="shopping_catalogs/ah.json", interval_days=1)
    result = await configure(hass, result, import_tiles=True)
    # A tile with this name exists, in another category.
    assert suggested(result) == {"produce": ["Tomaten"]}
    result = await configure(hass, result, produce=["Tomaten"])
    titles = [subentry.title for subentry in result["result"].subentries.values()]
    assert titles == ["Zuivel: melk", "Groente en fruit: Tomaten"]


def test_every_suggested_field_has_a_label():
    folder = Path(suggestions.__file__).parent / "translations"
    categories = {field: category for field, (category, _) in suggestions._TILES.items()}
    for language in ("en", "nl"):
        step = json.loads((folder / f"{language}.json").read_text())["config"]["step"]["suggestions"]
        assert step["data"] == categories


async def test_options(hass, entry, aioclient_mock):
    mock_source(aioclient_mock)
    await setup(hass, entry)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(result["flow_id"], {"interval_days": 0})
    await hass.config_entries.options.async_configure(result["flow_id"], {"interval_days": 7})
    await hass.async_block_till_done()
    assert entry.runtime_data.interval.days == 7


async def test_tile_flow(hass, entry, catalog_file, aioclient_mock):
    mock_source(aioclient_mock)
    await setup(hass, entry)
    flows = hass.config_entries.subentries

    async def step(result, **data):
        return await flows.async_configure(result["flow_id"], data)

    tile = {"category": "Zuivel", "title": "Melk", "search": "melk", "mode": "pick"}
    result = await flows.async_init((entry.entry_id, "tile"), context={"source": SOURCE_USER})
    result = await step(result, **{**tile, "search": "-melk"})
    assert result["errors"] == {"search": "invalid_search"}
    result = await step(result, **{**tile, "search": "kaviaar"})
    assert result["errors"] == {"search": "no_products"}
    result = await step(result, **{**tile, "category": " "})
    assert result["errors"] == {"category": "required"}
    result = await step(result, **tile)
    assert result["step_id"] == "pick"
    options = result["data_schema"].schema["products"].config["options"]
    assert [option["label"] for option in options][:2] == ["AH Halfvolle melk (0,5 l)", "AH Halfvolle melk (1 l)"]
    result = await step(result, products=[])
    assert result["errors"] == {"products": "required"}
    result = await step(result, products=["wi2", "wi3"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    catalog = {"Zuivel": [{"title": "Melk", "types": ["AH Halfvolle melk [1 l]", "Campina Halfvolle melk"]}]}
    assert json.loads(catalog_file.read_text()) == catalog

    result = await flows.async_init((entry.entry_id, "tile"), context={"source": SOURCE_USER})
    result = await step(result, **tile)
    assert result["errors"] == {"title": "already_exists"}

    (subentry,) = entry.subentries.values()
    result = await entry.start_subentry_reconfigure_flow(hass, subentry.subentry_id)
    assert result["step_id"] == "reconfigure"
    # Ticked products stay in the list when the new search does not find them.
    result = await step(result, category="Koeling", title="Verse melk", search="campina melk", mode="pick")
    options = result["data_schema"].schema["products"].config["options"]
    assert {option["value"] for option in options} == {"wi2", "wi3"}
    result = await step(result, products=["wi2"])
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    catalog = {"Koeling": [{"title": "Verse melk", "types": ["AH Halfvolle melk [1 l]"]}]}
    assert json.loads(catalog_file.read_text()) == catalog

    result = await entry.start_subentry_reconfigure_flow(hass, subentry.subentry_id)
    result = await step(result, category="Koeling", title="Verse melk", search="*melk", mode="follow")
    assert result["step_id"] == "follow"
    assert result["description_placeholders"]["count"] == "3"
    result = await step(result, max_products=1)
    await hass.async_block_till_done()
    catalog = {"Koeling": [{"title": "Verse melk", "types": ["AH Halfvolle melk [0,5 l]"]}]}
    assert json.loads(catalog_file.read_text()) == catalog
    (subentry,) = entry.subentries.values()
    assert "products" not in subentry.data


async def test_order_of_products(hass, entry, catalog_file, aioclient_mock):
    mock_source(aioclient_mock)
    await setup(hass, entry)
    flows = hass.config_entries.subentries

    async def step(result, **data):
        return await flows.async_configure(result["flow_id"], data)

    def rows(*names):
        return [{"product": name} for name in names]

    tile = {"category": "Zuivel", "title": "Melk", "search": "melk", "mode": "pick"}
    result = await flows.async_init((entry.entry_id, "tile"), context={"source": SOURCE_USER})
    result = await step(result, **tile)
    result = await step(result, products=["wi2", "wi3"], change_order=True)
    assert result["step_id"] == "order"
    products = next(key for key in result["data_schema"].schema if key == "products")
    ah, campina = "AH Halfvolle melk (1 l)", "Campina Halfvolle melk (1 l)"
    assert products.default() == rows(ah, campina)
    result = await step(result, products=[])
    assert result["errors"] == {"products": "required"}
    with pytest.raises(InvalidData):
        await step(result, products=rows("AH Halfvolle melk (0,5 l)"))
    result = await step(result, products=rows(campina, ah, campina))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    catalog = {"Zuivel": [{"title": "Melk", "types": ["Campina Halfvolle melk", "AH Halfvolle melk [1 l]"]}]}
    assert json.loads(catalog_file.read_text()) == catalog

    # The new order is the start of the next change, and one product has no order.
    (subentry,) = entry.subentries.values()
    result = await entry.start_subentry_reconfigure_flow(hass, subentry.subentry_id)
    result = await step(result, **tile)
    products = next(key for key in result["data_schema"].schema if key == "products")
    assert products.default() == ["wi3", "wi2"]
    result = await step(result, products=["wi3"], change_order=True)
    assert result["reason"] == "reconfigure_successful"


async def test_order_of_products_with_the_same_name(hass, entry, aioclient_mock):
    mock_source(aioclient_mock, source(ah=[("AH Friet", f"wi{number}/friet", "600 g") for number in (1, 2)]))
    await setup(hass, entry)
    flows = hass.config_entries.subentries
    result = await flows.async_init((entry.entry_id, "tile"), context={"source": SOURCE_USER})
    tile = {"category": "Diepvries", "title": "Friet", "search": "friet", "mode": "pick"}
    result = await flows.async_configure(result["flow_id"], tile)
    result = await flows.async_configure(result["flow_id"], {"products": ["wi1", "wi2"], "change_order": True})
    rows = [{"product": f"AH Friet (600 g) [wi{number}]"} for number in (2, 1)]
    await flows.async_configure(result["flow_id"], {"products": rows})
    (subentry,) = entry.subentries.values()
    assert [product["id"] for product in subentry.data["products"]] == ["wi2", "wi1"]


@pytest.mark.parametrize(("count", "step"), [(300, "pick"), (301, "user")])
async def test_products_always_have_checkboxes(hass, entry, aioclient_mock, count, step):
    products = [(f"Yoghurt {number:03}", f"wi{number}/yoghurt", "1 l") for number in range(count)]
    mock_source(aioclient_mock, source(ah=products))
    await setup(hass, entry)
    flows = hass.config_entries.subentries
    result = await flows.async_init((entry.entry_id, "tile"), context={"source": SOURCE_USER})
    tile = {"category": "Zuivel", "title": "Yoghurt", "search": "yoghurt", "mode": "pick"}
    result = await flows.async_configure(result["flow_id"], tile)
    assert result["step_id"] == step
    if step == "pick":
        config = result["data_schema"].schema["products"].config
        assert (config["mode"], len(config["options"])) == ("list", count)
    else:
        assert result["errors"] == {"search": "too_many_products"}
