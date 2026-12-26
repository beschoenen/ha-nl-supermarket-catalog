"""NL Supermarket Catalog: Dutch supermarket products for Shopping List Catalog."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_time_interval

from .const import DOMAIN, TICK
from .coordinator import ISSUE_STALE, SupermarketConfigEntry, SupermarketCoordinator, issue_id, storage
from .source import async_get_client

PLATFORMS = [Platform.BUTTON, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: SupermarketConfigEntry) -> bool:
    """Set up one shop."""
    coordinator = SupermarketCoordinator(hass, entry)
    await coordinator.async_setup()
    entry.runtime_data = coordinator
    entry.async_on_unload(async_track_time_interval(hass, coordinator.async_tick, TICK))
    # Tiles and options change without a reload.
    entry.async_on_unload(entry.add_update_listener(_async_entry_updated))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def _async_entry_updated(hass: HomeAssistant, entry: SupermarketConfigEntry) -> None:
    await entry.runtime_data.async_write_catalog()


async def async_unload_entry(hass: HomeAssistant, entry: SupermarketConfigEntry) -> bool:
    """Unload one shop. The catalog file stays as it is."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    for kind in ("catalog_error", "missing_products"):
        ir.async_delete_issue(hass, DOMAIN, issue_id(kind, entry.entry_id))
    others = hass.config_entries.async_entries(DOMAIN)
    if not any(other is not entry and other.state is ConfigEntryState.LOADED for other in others):
        ir.async_delete_issue(hass, DOMAIN, ISSUE_STALE)
        async_get_client(hass).async_clear()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: SupermarketConfigEntry) -> None:
    """Remove the stored products of a shop. The catalog file stays."""
    await storage(hass, entry.entry_id).async_remove()
