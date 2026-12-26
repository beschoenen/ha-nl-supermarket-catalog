"""Diagnostic sensors of a shop."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import ShopData, SupermarketConfigEntry, SupermarketCoordinator
from .entity import SupermarketEntity

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class SupermarketSensorDescription(SensorEntityDescription):
    """A sensor and where its value comes from."""

    value: Callable[[ShopData], datetime | int | None]
    attributes: Callable[[ShopData], dict[str, Any]] | None = None


SENSORS = (
    SupermarketSensorDescription(
        key="last_check",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda data: data.checked,
    ),
    SupermarketSensorDescription(
        key="source_updated",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda data: data.updated,
    ),
    SupermarketSensorDescription(
        key="missing_products",
        icon="mdi:cart-remove",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda data: len(data.missing),
        attributes=lambda data: {"products": data.missing},
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: SupermarketConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the sensors of a shop."""
    async_add_entities(SupermarketSensor(entry.runtime_data, description) for description in SENSORS)


class SupermarketSensor(SupermarketEntity, SensorEntity):
    """A diagnostic value of a shop."""

    entity_description: SupermarketSensorDescription

    def __init__(self, coordinator: SupermarketCoordinator, description: SupermarketSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> datetime | int | None:
        """Return the value."""
        return self.entity_description.value(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the details."""
        attributes = self.entity_description.attributes
        return attributes(self.coordinator.data) if attributes else None
