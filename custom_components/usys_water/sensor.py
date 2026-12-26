"""Sensors of a water meter."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, tzinfo
from decimal import Decimal
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription
from homeassistant.const import EntityCategory, UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import UsysConfigEntry
from .entity import UsysEntity, add_meter_entities
from .portal import Meter
from .usage import last_complete_day, month_to_date

PARALLEL_UPDATES = 0

type Result = tuple[Decimal | datetime | None, dict[str, Any]]


def _last_day(meter: Meter, tz: tzinfo) -> Result:
    if (result := last_complete_day(meter.readings, tz)) is None:
        return None, {}
    day, use = result
    return use * 1000, {"date": day.isoformat()}


def _month(meter: Meter, tz: tzinfo) -> Result:
    if (result := month_to_date(meter.readings, tz)) is None:
        return None, {}
    since, use = result
    return use, {"since": since.astimezone(tz).isoformat()}


@dataclass(frozen=True, kw_only=True)
class UsysSensorDescription(SensorEntityDescription):
    """Value and attributes of a sensor."""

    value: Callable[[Meter, tzinfo], Result]


# Without a state class on purpose. Home Assistant would record statistics at the time of
# download, hours late, and offer them for the Energy panel beside the correct ones.
SENSORS = (
    UsysSensorDescription(
        key="meter_reading",
        translation_key="meter_reading",
        device_class=SensorDeviceClass.WATER,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        suggested_display_precision=3,
        value=lambda meter, tz: (meter.last_state, {}),
    ),
    UsysSensorDescription(
        key="last_day",
        translation_key="last_day",
        device_class=SensorDeviceClass.WATER,
        native_unit_of_measurement=UnitOfVolume.LITERS,
        suggested_display_precision=0,
        value=_last_day,
    ),
    UsysSensorDescription(
        key="this_month",
        translation_key="this_month",
        device_class=SensorDeviceClass.WATER,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        suggested_display_precision=3,
        value=_month,
    ),
    UsysSensorDescription(
        key="last_reading",
        translation_key="last_reading",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda meter, tz: (meter.last_time, {}),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: UsysConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add sensors of all meters."""
    add_meter_entities(entry, async_add_entities, UsysSensor, SENSORS)


class UsysSensor(UsysEntity, SensorEntity):
    """One value of one meter."""

    entity_description: UsysSensorDescription

    @property
    def _result(self) -> Result:
        if self.meter is None:
            return None, {}
        return self.entity_description.value(self.meter, dt_util.get_default_time_zone())

    @property
    def native_value(self) -> Decimal | datetime | None:
        return self._result[0]

    @property
    def extra_state_attributes(self) -> Mapping[str, Any]:
        return self._result[1]
