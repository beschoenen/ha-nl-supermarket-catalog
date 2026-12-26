"""Base entity for NL Supermarket Catalog."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import SupermarketCoordinator


class SupermarketEntity(CoordinatorEntity[SupermarketCoordinator]):
    """An entity of one shop."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: SupermarketCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"{entry.title} products",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://github.com/supermarkt/checkjebon",
        )

    @property
    def available(self) -> bool:
        """The last products stay in use after a failed update."""
        return self.coordinator.data is not None
