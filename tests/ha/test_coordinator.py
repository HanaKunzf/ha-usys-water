"""Polling, waiting after errors, and expired passwords."""
from datetime import timedelta

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import MAJOR_VERSION, MINOR_VERSION
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.usys_water.portal import Period, PortalAuthError, PortalConnectionError

from .conftest import EMAIL, PASSWORD, meter


def loads(portal):
    """Regular loads, without the one-time load of older history."""
    return sum(call.args != (Period.YEAR,) for call in portal.get.call_args_list)


async def advance(hass, freezer, **delta):
    freezer.tick(timedelta(**delta))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_default_interval(hass, entry, portal, freezer):
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert loads(portal) == 1
    await advance(hass, freezer, hours=5, minutes=55)
    assert loads(portal) == 1
    await advance(hass, freezer, minutes=20)
    assert loads(portal) == 2
    assert await hass.config_entries.async_unload(entry.entry_id)
    await advance(hass, freezer, hours=24)
    assert loads(portal) == 2


async def test_waits_longer_after_each_error_and_recovers(hass, entry, portal, freezer):
    assert await hass.config_entries.async_setup(entry.entry_id)
    coordinator = entry.runtime_data
    portal.get.side_effect = PortalConnectionError("offline")
    await advance(hass, freezer, hours=6, minutes=15)
    assert loads(portal) == 2
    assert coordinator.data  # The last known values stay available.
    calls = 2
    for wait in (30, 60, 120, 240, 360, 360):
        await advance(hass, freezer, minutes=wait - 1)
        assert loads(portal) == calls
        await advance(hass, freezer, minutes=12)
        calls += 1
        assert loads(portal) == calls
    portal.get.side_effect = None
    await advance(hass, freezer, hours=6, minutes=15)
    assert coordinator.last_update_success


@pytest.mark.skipif((MAJOR_VERSION, MINOR_VERSION) < (2026, 12), reason="wait is ignored before 2026.12")
async def test_offline_at_start_is_not_hammered(hass, entry, portal, freezer):
    portal.get.side_effect = PortalConnectionError("offline")
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    await advance(hass, freezer, minutes=29)
    assert loads(portal) == 1
    portal.get.side_effect = None
    await advance(hass, freezer, minutes=12)
    assert entry.state is ConfigEntryState.LOADED


async def test_rejected_password_asks_the_user_and_stops(hass, entry, portal, freezer, caplog):
    assert await hass.config_entries.async_setup(entry.entry_id)
    portal.get.side_effect = PortalAuthError("x")
    await advance(hass, freezer, hours=6, minutes=15)
    flows = hass.config_entries.flow.async_progress()
    assert [flow["step_id"] for flow in flows] == ["reauth_confirm"]
    await advance(hass, freezer, hours=48)
    assert loads(portal) == 2
    assert PASSWORD not in caplog.text
    assert EMAIL not in caplog.text


async def test_new_meter_is_tracked_automatically(hass, entry, portal, freezer):
    hass.config_entries.async_update_entry(entry, options={"interval_hours": 6, "excluded_meters": ["B 2"]})
    portal.get.return_value = {name: meter(name) for name in ("A 1", "B 2")}
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert list(entry.runtime_data.data) == ["A 1"]
    portal.get.return_value = {name: meter(name) for name in ("A 1", "B 2", "NEW 3")}
    await advance(hass, freezer, hours=6, minutes=15)
    assert list(entry.runtime_data.data) == ["A 1", "NEW 3"]
