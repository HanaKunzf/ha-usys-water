"""Common parts of all entities."""
from __future__ import annotations

from collections.abc import Callable, Sequence

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_BASE_URL, DOMAIN
from .coordinator import UsysConfigEntry, UsysCoordinator, meter_id
from .portal import Meter


class UsysEntity(CoordinatorEntity[UsysCoordinator]):
    """An entity of one meter."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: UsysCoordinator, meter_name: str, description: EntityDescription) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._meter_name = meter_name
        identifier = meter_id(coordinator.config_entry, meter_name)
        self._attr_unique_id = f"{identifier}|{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, identifier)},
            translation_key="meter",
            translation_placeholders={"number": meter_name},
            serial_number=meter_name,
            configuration_url=coordinator.config_entry.data[CONF_BASE_URL],
        )

    @property
    def meter(self) -> Meter | None:
        return self.coordinator.data.get(self._meter_name)

    @property
    def available(self) -> bool:
        """Keep the last known values during an outage. Their age has its own sensor."""
        return self.meter is not None


def add_meter_entities[T: EntityDescription](
    entry: UsysConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    entity: Callable[[UsysCoordinator, str, T], UsysEntity],
    descriptions: Sequence[T],
) -> None:
    """Add entities of all meters, including meters that appear later."""
    coordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def add_new_meters() -> None:
        new = set(coordinator.data) - known
        known.update(new)
        async_add_entities(
            entity(coordinator, name, description) for name in sorted(new) for description in descriptions
        )

    add_new_meters()
    entry.async_on_unload(coordinator.async_add_listener(add_new_meters))
