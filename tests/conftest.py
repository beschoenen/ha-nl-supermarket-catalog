"""Test data: a small copy of the format of the product data."""

import json
from pathlib import Path

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.nl_supermarket_catalog.const import (
    CONF_INTERVAL,
    CONF_PATH,
    CONF_SHOP,
    DOMAIN,
    SOURCE_COMMITS_URL,
    SOURCE_URL,
)

AH = [
    ("AH Halfvolle melk", "wi1/ah-halfvolle-melk", "0,5 l"),
    ("AH Halfvolle melk", "wi2/ah-halfvolle-melk", "1 l"),
    ("Campina Halfvolle melk", "wi3/campina-halfvolle-melk", "1 l"),
    ("AH Tomaten", "wi4/ah-tomaten", "500 g"),
    ("AH Roma tomaten", "wi5/ah-roma-tomaten", "500 g"),
    ("AH Tomaten gepeld", "wi6/ah-tomaten-gepeld", "400 g"),
]
JUMBO = [
    ("Campina Halfvolle Melk 1 L", "campina-halfvolle-melk-1-l-1PAK", ""),
    ("Campina Halfvolle Melk 1 L", "campina-halfvolle-melk-1-l-1DSL", "6 x 1 L"),
    ("Jumbo Cola 6 x 330 ml", "jumbo-cola-6-x-330-ml-2STK", ""),
]
PLUS = [("PLUS Halfvolle melk", "plus-halfvolle-melk-pak-1000-ml-9", "Per 1000 ml")]


def source(ah=AH, jumbo=JUMBO, plus=PLUS) -> str:
    """Return product data in the format of the source."""
    return json.dumps(
        [
            {"n": shop, "d": [{"n": name, "l": link, "p": 1.0, "s": size} for name, link, size in products]}
            for shop, products in (("ah", ah), ("jumbo", jumbo), ("plus", plus), ("dirk", []))
        ]
    )


def mock_source(aioclient_mock: AiohttpClientMocker, text: str | None = None, etag="v1", date=None, **kwargs) -> None:
    """Serve the product data."""
    from homeassistant.util import dt as dt_util

    date = date or dt_util.utcnow().isoformat()
    aioclient_mock.clear_requests()
    aioclient_mock.get(SOURCE_URL, text=text if text is not None else source(), headers={"ETag": etag}, **kwargs)
    aioclient_mock.get(SOURCE_COMMITS_URL, json=[{"commit": {"committer": {"date": date}}}])


def downloads(aioclient_mock: AiohttpClientMocker) -> int:
    """Return how often the product data was requested."""
    return sum(str(call[1]) == SOURCE_URL for call in aioclient_mock.mock_calls)


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations):
    return


@pytest.fixture(autouse=True)
def config_dir(hass: HomeAssistant, tmp_path: Path) -> Path:
    """Give each test its own configuration directory."""
    hass.config.config_dir = str(tmp_path)
    return tmp_path


@pytest.fixture
def catalog_file(config_dir: Path) -> Path:
    """Return the path of the catalog in the tests."""
    path = config_dir / "shopping_catalogs" / "ah.json"
    path.parent.mkdir()
    return path


@pytest.fixture
def entry(hass: HomeAssistant, catalog_file: Path) -> MockConfigEntry:
    """Return a shop that is not set up yet."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Albert Heijn",
        unique_id="ah",
        data={CONF_SHOP: "ah", CONF_PATH: "shopping_catalogs/ah.json"},
        options={CONF_INTERVAL: 3},
    )
    entry.add_to_hass(hass)
    return entry


async def setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Set up a shop."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
