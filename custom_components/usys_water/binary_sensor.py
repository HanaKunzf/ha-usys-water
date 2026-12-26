"""Warnings about a suspected leak and excessive use.

They depend only on the time of the readings, never on the time of download. When the
readings are incomplete or too old, the state is unknown, never OK.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, tzinfo
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .const import (
    CONF_DAILY_LIMIT,
    CONF_LEAK_TOLERANCE,
    CONF_LEAK_WINDOW,
    DEFAULT_LEAK_TOLERANCE,
    DEFAULT_LEAK_WINDOW,
    MAX_READING_AGE,
)
from .coordinator import UsysConfigEntry
from .entity import UsysEntity, add_meter_entities
from .portal import Meter
from .usage import highest_recent_day, lowest_hour

PARALLEL_UPDATES = 0

type Result = tuple[bool | None, dict[str, Any]]


def _leak(meter: Meter, tz: tzinfo, options: Mapping[str, Any]) -> Result:
    lowest = lowest_hour(meter.readings, options.get(CONF_LEAK_WINDOW, DEFAULT_LEAK_WINDOW))
    if lowest is None:
        return None, {}
    litres = float(lowest * 1000)
    return litres > options.get(CONF_LEAK_TOLERANCE, DEFAULT_LEAK_TOLERANCE), {"lowest_hour_l": litres}


def _daily_use(meter: Meter, tz: tzinfo, options: Mapping[str, Any]) -> Result:
    if (result := highest_recent_day(meter.readings, tz)) is None:
        return None, {}
    day, use = result
    litres = float(use * 1000)
    return litres > options[CONF_DAILY_LIMIT], {"date": day.isoformat(), "use_l": litres}


@dataclass(frozen=True, kw_only=True)
class UsysWarningDescription(BinarySensorEntityDescription):
    """Rule of a warning."""

    check: Callable[[Meter, tzinfo, Mapping[str, Any]], Result]


LEAK = UsysWarningDescription(
    key="suspected_leak",
    translation_key="suspected_leak",
    device_class=BinarySensorDeviceClass.PROBLEM,
    check=_leak,
)
DAILY_USE = UsysWarningDescription(
    key="excessive_daily_use",
    translation_key="excessive_daily_use",
    device_class=BinarySensorDeviceClass.PROBLEM,
    check=_daily_use,
)


async def async_setup_entry(
    hass: HomeAssistant, entry: UsysConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add warnings of all meters. Daily use is checked only when a limit is set."""
    warnings = [LEAK]
    if entry.options.get(CONF_DAILY_LIMIT) is not None:
        warnings.append(DAILY_USE)
    else:
        registry = er.async_get(hass)
        for item in er.async_entries_for_config_entry(registry, entry.entry_id):
            if item.unique_id.endswith(f"|{DAILY_USE.key}"):
                registry.async_remove(item.entity_id)
    add_meter_entities(entry, async_add_entities, UsysWarning, warnings)


class UsysWarning(UsysEntity, BinarySensorEntity):
    """One warning of one meter."""

    entity_description: UsysWarningDescription

    async def async_added_to_hass(self) -> None:
        """Notice readings getting too old, also while the portal is unreachable."""
        await super().async_added_to_hass()

        @callback
        def refresh(now: datetime) -> None:
            self.async_write_ha_state()

        # Readings are taken on the hour, so that is when they reach the age limit.
        self.async_on_remove(async_track_time_change(self.hass, refresh, minute=0, second=1))

    @property
    def _result(self) -> Result:
        meter = self.meter
        if meter is None or not meter.readings or dt_util.utcnow() - meter.last_time > MAX_READING_AGE:
            return None, {}
        return self.entity_description.check(
            meter, dt_util.get_default_time_zone(), self.coordinator.config_entry.options
        )

    @property
    def is_on(self) -> bool | None:
        return self._result[0]

    @property
    def extra_state_attributes(self) -> Mapping[str, Any]:
        return self._result[1]
