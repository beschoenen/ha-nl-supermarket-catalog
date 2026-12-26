"""Button to update a shop directly."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import SupermarketConfigEntry
from .entity import SupermarketEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant, entry: SupermarketConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the update button of a shop."""
    async_add_entities([UpdateButton(entry.runtime_data, "update_now")])


class UpdateButton(SupermarketEntity, ButtonEntity):
    """Checks for new product data."""

    _attr_icon = "mdi:cloud-download-outline"

    async def async_press(self) -> None:
        """Update now, whatever the interval is."""
        await self.coordinator.async_update_now()
        if not self.coordinator.last_update_success:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                translation_placeholders={"error": str(self.coordinator.last_exception)},
            )
