"""Polling of a customer portal."""
from __future__ import annotations

import logging
import random
from datetime import timedelta
from urllib.parse import urlsplit

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import CoreState, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import (
    CONF_BASE_URL,
    CONF_EXCLUDED_METERS,
    CONF_INTERVAL,
    CONF_PRICES,
    DEFAULT_INTERVAL,
    DOMAIN,
    FIRST_RETRY,
    MAX_JITTER,
)
from .history import MeterStatistics
from .portal import Meter, Period, PortalAuthError, PortalError, UsysPortal

_LOGGER = logging.getLogger(__name__)

type UsysConfigEntry = ConfigEntry[UsysCoordinator]


def meter_id(entry: UsysConfigEntry, meter_name: str) -> str:
    """Meter numbers may repeat between utilities, so the portal is part of the ID."""
    return f"{urlsplit(entry.data[CONF_BASE_URL]).netloc}|{meter_name}"


def create_session(hass: HomeAssistant) -> aiohttp.ClientSession:
    """Session with its own cookies, so that accounts do not mix."""
    return async_create_clientsession(hass, cookie_jar=aiohttp.CookieJar())


class UsysCoordinator(DataUpdateCoordinator[dict[str, Meter]]):
    """Data: tracked meters by name."""

    config_entry: UsysConfigEntry

    def __init__(self, hass: HomeAssistant, entry: UsysConfigEntry) -> None:
        self._interval = timedelta(hours=entry.options.get(CONF_INTERVAL, DEFAULT_INTERVAL))
        self._failures = 0
        self.found_meters: set[str] = set()
        self.portal = UsysPortal(
            create_session(hass),
            entry.data[CONF_BASE_URL],
            entry.data[CONF_EMAIL],
            entry.data[CONF_PASSWORD],
        )
        super().__init__(
            hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=self._next_interval()
        )

    def _next_interval(self) -> timedelta:
        return self._interval + random.random() * MAX_JITTER

    async def _async_update_data(self) -> dict[str, Meter]:
        self.update_interval = self._next_interval()
        try:
            meters = await self.portal.async_get_meters()
        except PortalAuthError as err:
            raise ConfigEntryAuthFailed(translation_domain=DOMAIN, translation_key="invalid_auth") from err
        except PortalError as err:
            wait = min(FIRST_RETRY * 2**min(self._failures, 10), self._interval)
            wait += random.random() * MAX_JITTER
            self._failures += 1
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                translation_placeholders={"error": str(err)},
                retry_after=wait.total_seconds(),
            ) from err
        self._failures = 0
        self.found_meters = set(meters)
        excluded = self.config_entry.options.get(CONF_EXCLUDED_METERS, [])
        tracked = {name: meter for name, meter in meters.items() if name not in excluded}
        if self.hass.state is CoreState.running:
            await self._store_statistics(tracked)
        else:
            self._store_statistics_after_start(tracked)
        return tracked

    def _store_statistics_after_start(self, meters: dict[str, Meter]) -> None:
        """The recorder stores nothing until Home Assistant has started.

        Waiting for it here would block the start, which waits for this integration.
        """

        @callback
        def store(hass: HomeAssistant) -> None:
            self.config_entry.async_create_background_task(
                hass, self._store_statistics(meters), f"{DOMAIN} statistics after start"
            )

        self.config_entry.async_on_unload(async_at_started(self.hass, store))

    async def _store_statistics(self, meters: dict[str, Meter]) -> None:
        try:
            await self._import_statistics(meters)
        except PortalError as err:
            # The sensors are fine. The next load tries again, nothing is lost.
            _LOGGER.warning("Loading older readings failed, will try again later: %s", err)
        except Exception:
            _LOGGER.exception("Storing statistics failed, will try again later")

    async def _import_statistics(self, meters: dict[str, Meter]) -> None:
        statistics = {
            name: MeterStatistics(self.hass, meter_id(self.config_entry, name), name) for name in meters
        }
        incomplete = [
            name for name, meter in meters.items()
            if await statistics[name].async_needs_history(meter.readings)
        ]
        history: dict[str, Meter] = {}
        if incomplete:
            # First run, or a long outage: load everything the portal offers, once.
            # Importing the recent part first would fix a wrong starting point.
            history = await self.portal.async_get_meters(Period.YEAR)
        for name, meter in meters.items():
            readings = meter.readings
            if name in incomplete and name in history:
                readings = history[name].readings | readings
            imported = await statistics[name].async_import(readings)
            if prices := self.config_entry.options.get(CONF_PRICES):
                await statistics[name].async_import_costs(prices, imported)
