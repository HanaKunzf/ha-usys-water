#!/usr/bin/env python3
"""Read-only check of the portal client against a real account.

    uv run tools/portal_probe.py            (needs .env, see .env.example)

Logs in once, prints the latest reading and 7 days of use, saves nothing.
The output contains no names, addresses, account or full meter numbers.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import aiohttp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "custom_components" / "usys_water"))
from portal import Meter, Period, PortalError, UsysPortal, normalize_base_url  # noqa: E402

DEFAULT_URL = "https://zakaznik.vakberoun.cz"
HOUR = timedelta(hours=1)


def daily_use(states: dict[datetime, Decimal], local: bool) -> dict[date, tuple[Decimal, int]]:
    """Use and number of measured hours per day.

    local=False: the portal's own days (by the UTC time stamp, as its daily chart does).
    local=True:  days in this computer's time zone, by the start of each hour.
    Hours next to a missing reading are left out rather than guessed.
    """
    days: dict[date, tuple[Decimal, int]] = {}
    for end, state in sorted(states.items()):
        if end - HOUR not in states:
            continue
        day = (end - HOUR).astimezone().date() if local else end.date()
        total, hours = days.get(day, (Decimal(0), 0))
        days[day] = (total + state - states[end - HOUR], hours + 1)
    return days


def report(meters: dict[str, Meter]) -> None:
    for number, meter in enumerate(meters.values(), 1):
        states, last = meter.readings, meter.last_time
        print(f"\nMeter {number} (ends with {meter.name[-3:]}): {len(states)} readings "
              f"since {min(states):%d.%m.%Y}")
        print(f"Latest reading: {meter.last_state:.3f} m3")
        print(f"  portal time {last:%d.%m.%Y %H:%M} = {last.astimezone():%d.%m.%Y %H:%M} here")
        portal_days, local_days = daily_use(states, False), daily_use(states, True)
        print("\nLitres per day   portal days    local days")
        for day in sorted(portal_days)[-8:]:
            cells = []
            for days in (portal_days, local_days):
                litres, hours = days.get(day, (Decimal(0), 0))
                cells.append(f"{litres * 1000:.0f}" + ("" if hours >= 23 else f" ({hours} h)"))
            print(f"{day:%d.%m.%Y}   {cells[0]:>14}{cells[1]:>14}")
    print("\nCompare 'portal days' with the Daily view on the portal.")
    print("(n h) marks a day with only n hours of data.")


def read_env(path: Path) -> dict[str, str]:
    if not path.exists():
        raise ValueError(f"{path} not found; copy .env.example to .env and fill it in")
    values = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        name, separator, value = line.strip().partition("=")
        if separator and not name.startswith("#"):
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            values[name.strip()] = value
    missing = [n for n in ("PORTAL_EMAIL", "PORTAL_PASSWORD") if not values.get(n)]
    if missing:
        raise ValueError(f"{path} has no value for: {', '.join(missing)}")
    return values


async def run(env: dict[str, str], period: Period, again: bool) -> None:
    async with aiohttp.ClientSession() as session:
        portal = UsysPortal(session, normalize_base_url(env.get("PORTAL_URL") or DEFAULT_URL),
                            env["PORTAL_EMAIL"], env["PORTAL_PASSWORD"])
        await portal.async_check_portal()
        print("Portal recognised, reading meters (one login attempt)")
        report(await portal.async_get_meters(period))
        if again:
            meters = await portal.async_get_meters()
            print(f"\nSecond read in the same session: {len(meters)} meter(s), "
                  f"logins in total: {portal.login_count}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print recent water use from the portal.")
    parser.add_argument("--env", type=Path, default=ROOT / ".env")
    parser.add_argument("--year", action="store_true", help="load the longest period")
    parser.add_argument("--again", action="store_true", help="read twice to check session reuse")
    args = parser.parse_args(argv)
    try:
        asyncio.run(run(read_env(args.env), Period.YEAR if args.year else Period.MONTH, args.again))
    except (PortalError, ValueError) as err:
        print(f"STOP: {err}.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
