"""Diagnostics that can be attached to a public bug report.

Only listed facts are included, nothing is copied and then redacted. Left out on purpose:
the account, meter numbers, addresses, and meter states or use, which show when nobody
was home.
"""
from __future__ import annotations

from datetime import timedelta
from itertools import pairwise
from typing import Any

from homeassistant.core import HomeAssistant

from .const import (
    CONF_BASE_URL,
    CONF_DAILY_LIMIT,
    CONF_EXCLUDED_METERS,
    CONF_INTERVAL,
    CONF_LEAK_TOLERANCE,
    CONF_LEAK_WINDOW,
    CONF_PRICES,
    OTHER_UTILITY,
    UTILITIES,
)
from .coordinator import UsysConfigEntry
from .portal import Meter

HOUR = timedelta(hours=1)


def _describe(meter: Meter) -> dict[str, Any]:
    times = sorted(meter.readings)
    steps = [later - earlier for earlier, later in pairwise(times)]
    return {
        "readings": len(times),
        "first_reading": times[0].isoformat() if times else None,
        "last_reading": times[-1].isoformat() if times else None,
        "not_on_the_hour": sum(bool(t.minute or t.second or t.microsecond) for t in times),
        "gaps": sum(step > HOUR for step in steps),
        "longest_gap_hours": max(steps, default=timedelta()) / HOUR,
        "decreases": sum(meter.readings[b] < meter.readings[a] for a, b in pairwise(times)),
    }


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: UsysConfigEntry) -> dict[str, Any]:
    """Describe the state of one account without personal data."""
    coordinator = entry.runtime_data
    options = entry.options
    base_url = entry.data[CONF_BASE_URL]
    error = coordinator.last_exception
    interval = coordinator.update_interval
    return {
        "utility": next((key for key, (_, url) in UTILITIES.items() if url == base_url), OTHER_UTILITY),
        "options": {
            CONF_INTERVAL: options.get(CONF_INTERVAL),
            CONF_LEAK_WINDOW: options.get(CONF_LEAK_WINDOW),
            CONF_LEAK_TOLERANCE: options.get(CONF_LEAK_TOLERANCE),
            "daily_limit_set": options.get(CONF_DAILY_LIMIT) is not None,
            "prices": len(options.get(CONF_PRICES, [])),
            "excluded_meters": len(options.get(CONF_EXCLUDED_METERS, [])),
        },
        "last_load": {
            "success": coordinator.last_update_success,
            "error": type(error).__name__ if error else None,
            # Messages of the client never contain page content.
            "cause": str(error.__cause__) if error and error.__cause__ else None,
            "next_interval_minutes": round(interval.total_seconds() / 60) if interval else None,
        },
        "meters": [_describe(meter) for _, meter in sorted(coordinator.data.items())],
    }
