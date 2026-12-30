"""The setup of shops and tiles."""

import json

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType, InvalidData

from custom_components.nl_supermarket_catalog.const import DOMAIN

from .conftest import downloads, mock_source, setup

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
    result = await configure(hass, result, import_tiles=accept)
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
    assert result["type"] is FlowResultType.CREATE_ENTRY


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
