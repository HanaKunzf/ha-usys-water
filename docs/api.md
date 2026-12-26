# Portal behaviour: VAK Beroun (InternetUSYS)

[Česky](cs/api.md)

Source: one browser capture, 26 December 2026. All values below are invented.
**Seen** = in the capture. **Unknown** = not tested; do not rely on it.

## Protocol

ASP.NET WebForms, no JSON API. Each step is a form POST that returns the hidden state
(`__VIEWSTATE`, `__EVENTVALIDATION`, `__PREVIOUSPAGE`, ...) taken from the previous page.
The browser sends `X-MicrosoftAjax`, `X-Requested-With`, `__ASYNCPOST=true` and a
`ToolkitScriptManager1` field. The answer is a "delta": either

    1|#||4|28|pageRedirect||%2fConsumptionPlaceList.aspx|

or, on the data pages, updated page fragments including new hidden fields.

## Steps (seen)

| # | Request | Event | Result |
|---|---|---|---|
| 1 | GET `/` | | Login form, session cookie |
| 2 | POST `/Default.aspx` | `...LoginDialog1$edEmail`, `edPassword`, `btnLogin` | Redirect to `/ConsumptionPlaceList.aspx` |
| 3 | POST `/ConsumptionPlaceList.aspx` | target `...gvConsumptionPlaces`, argument `Show$0` | Redirect to `/UserData/MainInfo.aspx` |
| 4 | POST `/UserData/MainInfo.aspx` | target `...MainMenu1$btnProfileGraph` | Redirect to `/Userdata/ProfileGraph.aspx` |
| 5 | POST `/Userdata/ProfileGraph.aspx` | target `...GraphFilter1$edGraphLength` or `edViewType` | Chart data |
| 6 | same page | target `...MainMenu1$btnProfileData` | Redirect to `/Userdata/ProfileData.aspx` |

`captchaToken` and `crs` were posted empty and login succeeded. No reCAPTCHA script was loaded.

**MainInfo.aspx contains personal data**, including name and date of birth. Never log it,
store it or include it in diagnostics.

The place list may contain several rows for one consumption place, one per accounting
version of the contract. In a live test, two rows
led to the same meter.

**Confirmed outside a browser:** `tools/portal_probe.py` (plain HTTPS, own User-Agent) logged
in and read the data on 26 December 2026. After a fresh login ProfileData returned one month
without touching the filter.

The place list can be opened again with a plain GET in the same session, so a second read
right after the first needs no new login.

## Filters

- `edMeteringPoint`: meter
- `edGraphLength`: `W` week, `M` month, `Y` year, `U` other (custom dates, not captured)
- `edViewType` (ProfileGraph only): `H` hourly, `D` daily, `W` weekly

## Data

Both pages embed a DevExpress chart whose `storeData` is base64 of a JSON array with
JavaScript dates (months start at 0). The whole period arrives in one response; the
paged HTML table is not needed.

ProfileGraph, consumption:

    {"COL_ID":"1","GRAPH_ID":1,"COL_CDAT":new Date(2026,11,1,8,0,0),"COL_CONS":0.017,"COL_WD":0.017,"COL_WND":null,...}

ProfileData, meter state. The value's key is the meter's name:

    {"COL_ID":"1","COL_CDAT":new Date(2026,11,1,8,0,0),"COL_CONS":null,"DEVICE-<meter>":12.345}

Findings:

- Unit m³, hourly step. Resolution is mostly 0.001 m³, but finer values occur.
- `COL_CONS` at time T is the use in the hour **ending** at T: it equals state(T) - state(T-1 h)
  in all but one of over 2,000 hours. HA statistics are keyed by the **start** of the hour.
- Hourly values add up to the daily values on all 31 days compared.
- `Y` + `H` gave all hours since the meter was installed, less than a year earlier.
  How much history the portal keeps beyond that is unknown.
- The state series has one 5-hour step where the consumption series has no gap, so
  **take readings from ProfileData**; the chart may hide missing data.
- The state decreased once, by 0.001 m³. That must not count as a meter replacement.
- **Timestamps ignore summer time.** Daily use patterns appear one hour later after
  25 October 2026 (97-99 % of bootstrap samples); two control comparisons without a clock
  change show no shift. This is statistical evidence from one household.
- **Treat timestamps as UTC.** Water use that is known to have started in the hour
  after H:00 CET is stamped H:00, so that row covers H:00 to H+1:00 CET, which ends at H:00 UTC. A row stamped T therefore gets the statistics start T - 1 h, in UTC.
  (CET stamps marking the start of the hour would give the same result.) One observation.
- Seen delays, with timestamps read as UTC: about 5.5 h and about 2 h.
- In weekly view the chart still held daily rows.

## Unknown

- How an outage appears. Hours known to be without use show a repeated state, as expected.
- How long a session lasts, what an expired session or a wrong password returns, lockout.
- Several places or meters. The client supports them, tested only on a simulated portal.
- Whether data pages can be opened directly, skipping the navigation steps.
- Terms of use on automated access.

## Recommendation

Parse `storeData` from ProfileData; no headless browser is needed. The login and
navigation match vak-pardubice-vodomer (MIT), whose code can be adapted with attribution.
