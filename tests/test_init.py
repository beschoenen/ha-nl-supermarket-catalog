"""Setup, automatic updates and repair issues."""

import json
from datetime import timedelta

import pytest
from homeassistant.config_entries import ConfigEntryState, ConfigSubentry
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.nl_supermarket_catalog.const import DOMAIN

from .conftest import AH, downloads, mock_source, setup, source


def add_tile(hass, entry, **data):
    data = {"category": "Zuivel", "title": "Melk", "search": "halfvolle melk", **data}
    subentry = ConfigSubentry(data=data, subentry_type="tile", title="x", unique_id=None)
    hass.config_entries.async_add_subentry(entry, subentry)
    return subentry


async def pass_time(hass, freezer, **delta):
    freezer.tick(timedelta(**delta))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


def names(path, category="Zuivel"):
    return json.loads(path.read_text())[category][0].get("types", [])


async def press(hass):
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.albert_heijn_products_update_now"}, blocking=True
    )
    await hass.async_block_till_done()


async def test_tile_changes_are_written_without_reload(hass, entry, catalog_file, aioclient_mock):
    mock_source(aioclient_mock)
    await setup(hass, entry)
    assert json.loads(catalog_file.read_text()) == {}
    coordinator = entry.runtime_data

    tile = add_tile(hass, entry, mode="follow", max_products=2)
    await hass.async_block_till_done()
    assert names(catalog_file) == ["AH Halfvolle melk [0,5 l]", "AH Halfvolle melk [1 l]"]

    hass.config_entries.async_remove_subentry(entry, tile.subentry_id)
    await hass.async_block_till_done()
    assert json.loads(catalog_file.read_text()) == {}
    assert entry.runtime_data is coordinator
    assert downloads(aioclient_mock) == 1


async def test_order_of_products_survives_a_restart(hass, entry, catalog_file, aioclient_mock):
    mock_source(aioclient_mock)
    await setup(hass, entry)
    products = [{"id": "wi5", "name": "AH Roma tomaten"}, {"id": "wi3", "name": "x"}, {"id": "wi4", "name": "x"}]
    tile = add_tile(hass, entry, mode="pick", products=products)
    await hass.async_block_till_done()
    before = catalog_file.read_text()
    assert names(catalog_file) == ["AH Roma tomaten", "Campina Halfvolle melk", "AH Tomaten"]
    # Home Assistant sorts the keys when it stores config entries.
    stored = json.loads(json.dumps(dict(tile.data), sort_keys=True))
    hass.config_entries.async_update_subentry(entry, tile, data=stored)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert catalog_file.read_text() == before


async def test_interval_in_days_survives_a_restart(hass, entry, catalog_file, aioclient_mock, freezer):
    mock_source(aioclient_mock)
    await setup(hass, entry)
    await pass_time(hass, freezer, days=2)
    assert downloads(aioclient_mock) == 1

    assert await hass.config_entries.async_unload(entry.entry_id)
    await setup(hass, entry)
    await pass_time(hass, freezer, hours=20)
    assert downloads(aioclient_mock) == 1

    add_tile(hass, entry, mode="follow", max_products=8)
    mock_source(aioclient_mock, source(ah=[*AH, ("Melkunie Halfvolle melk", "wi7/x", "1 l")]), etag="v2")
    await pass_time(hass, freezer, hours=5)
    assert downloads(aioclient_mock) == 1
    assert "Melkunie Halfvolle melk" in names(catalog_file)
    await pass_time(hass, freezer, days=2)
    assert downloads(aioclient_mock) == 1


async def test_daily_update_does_not_drift(hass, entry, aioclient_mock, freezer):
    mock_source(aioclient_mock)
    hass.config_entries.async_update_entry(entry, options={"interval_days": 1})
    await setup(hass, entry)
    checks = []
    for hour in range(1, 73):
        # Each tick is a little before the time of day of the last check.
        freezer.tick(timedelta(minutes=59, seconds=59))
        before = entry.runtime_data.data.checked
        await entry.runtime_data.async_tick(dt_util.utcnow())
        if entry.runtime_data.data.checked != before:
            checks.append(hour)
    assert checks == [24, 48, 72]


async def test_tile_change_during_an_update(hass, entry, catalog_file, aioclient_mock, freezer):
    mock_source(aioclient_mock)
    await setup(hass, entry)
    freezer.tick(timedelta(minutes=11))
    async_fire_time_changed(hass)
    mock_source(aioclient_mock, source(ah=[*AH, ("Melkunie Halfvolle melk", "wi7/x", "1 l")]), etag="v2")
    add_tile(hass, entry, mode="follow", max_products=8)
    await press(hass)
    assert "Melkunie Halfvolle melk" in names(catalog_file)
    assert entry.runtime_data.data.etag == "v2"


async def test_not_modified(hass, entry, aioclient_mock, freezer):
    mock_source(aioclient_mock)
    await setup(hass, entry)
    checked = entry.runtime_data.data.checked
    mock_source(aioclient_mock, "", status=304)
    await pass_time(hass, freezer, days=3, hours=1)
    assert aioclient_mock.mock_calls[0][3]["If-None-Match"] == "v1"
    assert entry.runtime_data.data.checked > checked
    assert len(entry.runtime_data.data.index.products) == len(AH)


@pytest.mark.parametrize(
    "reply", [{"text": "x"}, {"status": 500}, {"exc": TimeoutError()}, {"text": source(ah=AH[:2])}]
)
async def test_failed_update_keeps_the_catalog(hass, entry, catalog_file, aioclient_mock, freezer, reply):
    mock_source(aioclient_mock)
    await setup(hass, entry)
    add_tile(hass, entry, mode="pick", products=[{"id": "wi3", "name": "Campina Halfvolle melk"}])
    await hass.async_block_till_done()
    before = catalog_file.read_text()

    mock_source(aioclient_mock, **{"etag": "v2", **reply})
    await pass_time(hass, freezer, days=4)
    assert downloads(aioclient_mock) == 1
    assert catalog_file.read_text() == before
    assert hass.states.get("sensor.albert_heijn_products_missing_products").state == "0"
    with pytest.raises(HomeAssistantError):
        await press(hass)

    mock_source(aioclient_mock, etag="v3")
    await pass_time(hass, freezer, hours=2)
    assert downloads(aioclient_mock) == 0
    await pass_time(hass, freezer, hours=5)
    assert downloads(aioclient_mock) == 1
    assert entry.runtime_data.last_update_success


async def test_missing_product_is_kept_and_reported(hass, entry, catalog_file, aioclient_mock, freezer):
    mock_source(aioclient_mock)
    await setup(hass, entry)
    ticked = {"wi2": "AH Halfvolle melk [1 l]", "wi3": "Campina Halfvolle melk", "text:Eigen": "Eigen"}
    products = [{"id": key, "name": name} for key, name in ticked.items()]
    add_tile(hass, entry, mode="pick", products=products)
    await hass.async_block_till_done()
    issue = f"missing_products_{entry.entry_id}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue) is None

    freezer.tick(timedelta(minutes=11))
    async_fire_time_changed(hass)
    mock_source(aioclient_mock, source(ah=[product for product in AH if "wi3" not in product[1]]), etag="v2")
    await press(hass)
    assert names(catalog_file) == list(ticked.values())
    state = hass.states.get("sensor.albert_heijn_products_missing_products")
    assert (state.state, state.attributes["products"]) == ("1", ["Melk: Campina Halfvolle melk"])
    placeholders = ir.async_get(hass).async_get_issue(DOMAIN, issue).translation_placeholders
    assert placeholders["products"] == "- Melk: Campina Halfvolle melk"

    freezer.tick(timedelta(minutes=11))
    async_fire_time_changed(hass)
    mock_source(aioclient_mock, etag="v3")
    await press(hass)
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue) is None


async def test_old_source_is_reported(hass, entry, aioclient_mock, freezer):
    mock_source(aioclient_mock)
    await setup(hass, entry)
    assert ir.async_get(hass).async_get_issue(DOMAIN, "source_stale") is None
    mock_source(aioclient_mock, "", status=304)
    await pass_time(hass, freezer, days=15)
    assert ir.async_get(hass).async_get_issue(DOMAIN, "source_stale")
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert ir.async_get(hass).async_get_issue(DOMAIN, "source_stale") is None


async def test_damaged_catalog_is_reported(hass, entry, catalog_file, aioclient_mock):
    mock_source(aioclient_mock)
    catalog_file.write_text("{")
    await setup(hass, entry)
    issue = f"catalog_error_{entry.entry_id}"
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue)
    assert catalog_file.read_text() == "{"
    catalog_file.write_text("{}")
    await press(hass)
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue) is None


async def test_first_download_fails(hass, entry, aioclient_mock):
    mock_source(aioclient_mock, status=503)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_remove_shop_keeps_the_catalog(hass, entry, catalog_file, aioclient_mock, hass_storage):
    mock_source(aioclient_mock)
    await setup(hass, entry)
    assert f"{DOMAIN}.{entry.entry_id}" in hass_storage
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert catalog_file.exists()
    assert f"{DOMAIN}.{entry.entry_id}" not in hass_storage


async def test_path_of_the_catalog_is_shown(hass, entry, aioclient_mock):
    mock_source(aioclient_mock)
    await setup(hass, entry)
    assert hass.states.get("sensor.albert_heijn_products_catalog_file").state == "shopping_catalogs/ah.json"


async def test_unknown_source_date(hass, entry, aioclient_mock):
    mock_source(aioclient_mock, date="?")
    await setup(hass, entry)
    assert hass.states.get("sensor.albert_heijn_products_product_data_updated").state == "unknown"
    assert dt_util.parse_datetime(hass.states.get("sensor.albert_heijn_products_last_check").state)
