"""Diagnostics must be safe to publish."""
import json

from custom_components.usys_water.diagnostics import async_get_config_entry_diagnostics
from custom_components.usys_water.portal import PortalConnectionError

from .conftest import EMAIL, PASSWORD
from .test_binary_sensor import NORMAL, start
from .test_coordinator import advance


async def test_diagnostics_have_no_personal_data(hass, entry, portal, freezer):
    await start(hass, entry, portal, freezer, NORMAL, excluded_meters=["Secret 9"], daily_limit_l=4321)
    portal.get.side_effect = PortalConnectionError("the portal answered HTTP 503")
    await advance(hass, freezer, hours=6, minutes=15)
    result = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(result)
    states = [str(state) for state in entry.runtime_data.data["A 1"].readings.values()]
    for private in (EMAIL, PASSWORD, "A 1", "Secret 9", "4321", *states[1:]):
        assert private not in text
    assert result["utility"] == "vak_beroun"
    assert result["last_load"]["cause"] == "the portal answered HTTP 503"
    assert result["meters"] == [{
        "readings": 61, "first_reading": "2026-11-30T20:00:00+00:00",
        "last_reading": "2026-12-03T08:00:00+00:00", "not_on_the_hour": 0,
        "gaps": 0, "longest_gap_hours": 1, "decreases": 0}]
