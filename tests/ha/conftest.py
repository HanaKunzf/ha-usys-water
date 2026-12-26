"""Fixtures for tests inside Home Assistant. All data is invented."""
import logging
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components.recorder import Recorder, migration
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.helpers import recorder as recorder_helper
from pytest_homeassistant_custom_component.common import MockConfigEntry
from sqlalchemy.orm import Session

from custom_components.usys_water.const import CONF_BASE_URL, DOMAIN
from custom_components.usys_water.portal import Meter, UsysPortal

# The recorder fixture inspects annotations, which fails on early Python 3.14 releases for
# names imported only for type checking.
migration.Recorder = Recorder
recorder_helper.Session = Session

URL = "https://zakaznik.vakberoun.cz/"
EMAIL = "a@example.com"
PASSWORD = "Pri5erne-tajne"


def meter(name="A 1", state="1.5"):
    return Meter(name, {datetime(2026, 12, 1, 10, tzinfo=UTC): Decimal(state)})


@pytest.fixture(autouse=True)
def _enable_custom_integrations(recorder_mock, enable_custom_integrations):
    return


@pytest.fixture(autouse=True)
def _quiet_database():
    # Logging every SQL statement makes the tests many times slower.
    for name in ("sqlalchemy", "sqlalchemy.engine", "homeassistant.components.recorder"):
        logging.getLogger(name).setLevel(logging.WARNING)


@pytest.fixture(autouse=True)
def portal():
    """Replace all network calls of the client."""
    with (
        patch.object(UsysPortal, "async_check_portal", AsyncMock()) as check,
        patch.object(UsysPortal, "async_login", AsyncMock()) as login,
        patch.object(UsysPortal, "async_get_meters", AsyncMock(return_value={"A 1": meter()})) as get,
    ):
        yield type("Portal", (), {"check": check, "login": login, "get": get})


@pytest.fixture
def entry(hass):
    result = MockConfigEntry(
        domain=DOMAIN,
        title="VAK Beroun",
        unique_id=f"{URL}|{EMAIL}",
        data={CONF_BASE_URL: URL, CONF_EMAIL: EMAIL, CONF_PASSWORD: PASSWORD},
        options={"interval_hours": 6, "excluded_meters": []},
    )
    result.add_to_hass(hass)
    return result
