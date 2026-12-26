"""Hourly long-term statistics for the Energy panel.

Every meter has its own external statistic, separate from the sensors. Each reading
is written to the hour in which the water was used, however late it arrives.

    state = meter state at the end of the hour
    sum   = state - offset, where the offset is the first imported state

The offset is recovered from the last stored row. Importing the same readings again
therefore gives the same rows, whichever period they come from.

Home Assistant cannot apply a price to an external statistic, so costs are a second
statistic, calculated from the stored water use and the price history.
"""
from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
    statistics_during_period,
)
from homeassistant.const import UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import slugify
from homeassistant.util.unit_conversion import VolumeConverter

from .const import DOMAIN
from .usage import running_costs

_LOGGER = logging.getLogger(__name__)

HOUR = timedelta(hours=1)
TOLERANCE = 0.000001


def statistic_id(meter_identifier: str) -> str:
    """ID of a meter's statistic. Changing this would orphan existing history."""
    return f"{DOMAIN}:{slugify(meter_identifier)}"


class MeterStatistics:
    """Stored statistic of one meter."""

    def __init__(self, hass: HomeAssistant, meter_identifier: str, meter_name: str) -> None:
        self._hass = hass
        self._meter_name = meter_name
        self.statistic_id = statistic_id(meter_identifier)
        self.cost_statistic_id = f"{self.statistic_id}_cost"

    async def async_needs_history(self, readings: Mapping[datetime, Decimal]) -> bool:
        """True if hours are missing between the stored rows and these readings."""
        last = await self._last_row()
        return last is None or min(readings) - HOUR > last[0] + HOUR

    async def async_import(self, readings: Mapping[datetime, Decimal]) -> list[StatisticData]:
        """Store new and changed hours. Return them."""
        # Only full hours can be stored. States are cumulative, so nothing is lost.
        hours = {
            when - HOUR: float(state)
            for when, state in sorted(readings.items())
            if not (when.minute or when.second or when.microsecond)
        }
        if not hours:
            return []
        first = next(iter(hours))
        last = await self._last_row()
        offset = hours[first] if last is None else last[1]
        stored = await self._rows_since(first)
        rows = []
        for start, state in hours.items():
            total = round(state - offset, 6)
            known = stored.get(start)
            if known and abs(known[0] - state) < TOLERANCE and abs(known[1] - total) < TOLERANCE:
                continue
            rows.append(StatisticData(start=start, state=state, sum=total))
        if rows:
            async_add_external_statistics(self._hass, await self._metadata(), rows)
            _LOGGER.debug("Stored %d of %d hours", len(rows), len(hours))
        return rows

    async def async_import_costs(
        self, prices: Sequence[Mapping[str, Any]], imported: Sequence[StatisticData]
    ) -> None:
        """Store new and changed costs.

        The rows just imported are passed in, because they may not be in the database yet
        and the recorder offers no reliable way to wait for them.
        """
        rows = await get_instance(self._hass).async_add_executor_job(self._changed_costs, prices, imported)
        if rows:
            async_add_external_statistics(self._hass, await self._cost_metadata(), rows)
            _LOGGER.debug("Stored costs of %d hours", len(rows))

    def _changed_costs(
        self, prices: Sequence[Mapping[str, Any]], imported: Sequence[StatisticData]
    ) -> list[StatisticData]:
        """Calculate all costs again, so that late corrections and new prices need no special care."""
        stored = statistics_during_period(
            self._hass, datetime.fromtimestamp(0, UTC), None,
            {self.statistic_id, self.cost_statistic_id}, "hour", None, {"sum"},
        )
        totals, known = (
            {
                datetime.fromtimestamp(row["start"], UTC): row["sum"]
                for row in stored.get(key, [])
                if row.get("sum") is not None
            }
            for key in (self.statistic_id, self.cost_statistic_id)
        )
        totals |= {row["start"]: row["sum"] for row in imported}
        return [
            StatisticData(start=start, state=cost, sum=cost)
            for start, cost in running_costs(sorted(totals.items()), prices).items()
            if start not in known or abs(known[start] - cost) > TOLERANCE
        ]

    async def _last_row(self) -> tuple[datetime, float] | None:
        """Start and offset (state - sum) of the last stored hour."""
        recorder = get_instance(self._hass)
        # Rows of a previous import may still be waiting in the queue.
        await recorder.async_block_till_done()
        result = await recorder.async_add_executor_job(
            get_last_statistics, self._hass, 1, self.statistic_id, False, {"state", "sum"}
        )
        for row in result.get(self.statistic_id, []):
            if row.get("state") is not None and row.get("sum") is not None:
                return datetime.fromtimestamp(row["start"], UTC), row["state"] - row["sum"]
        return None

    async def _rows_since(self, start: datetime) -> dict[datetime, tuple[float, float]]:
        result = await get_instance(self._hass).async_add_executor_job(
            statistics_during_period,
            self._hass, start, None, {self.statistic_id}, "hour", None, {"state", "sum"},
        )
        return {
            datetime.fromtimestamp(row["start"], UTC): (row["state"], row["sum"])
            for row in result.get(self.statistic_id, [])
            if row.get("state") is not None and row.get("sum") is not None
        }

    async def _name(self, key: str, default: str) -> str:
        texts = await async_get_translations(
            self._hass, self._hass.config.language, "device", [DOMAIN]
        )
        name = texts.get(f"component.{DOMAIN}.device.{key}.name", default)
        return name.format(number=self._meter_name)

    async def _metadata(self) -> StatisticMetaData:
        return StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name=await self._name("meter", "Water meter {number}"),
            source=DOMAIN,
            statistic_id=self.statistic_id,
            unit_class=VolumeConverter.UNIT_CLASS,
            unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        )

    async def _cost_metadata(self) -> StatisticMetaData:
        return StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name=await self._name("meter_cost", "Water meter {number} cost"),
            source=DOMAIN,
            statistic_id=self.cost_statistic_id,
            unit_class=None,
            unit_of_measurement=self._hass.config.currency,
        )
