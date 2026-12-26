# Vesitili for Home Assistant: design

**Goal.** Show Vaasan Vesi water consumption in Home Assistant's Energy dashboard (water section, m³),
with no duplicated days and no water lost when the portal has gaps.

## The portal (recorded 2026-12-26)

- Base `https://vesitili.fi/vaasa`. Login is OpenID Connect, authorization code + PKCE, client `Vesitili`.
  The login form fields are `Input.UserName` (customer number) and `Input.Password` (consumption place
  number). The bearer token lasts 30 minutes. A rejected login shows the form again (HTTP 200).
- `portal/api/customers` lists consumption places and their meters. Other calls live under
  `customers/{guid}/consumptionplaces/{guid}/watermeters/{guid}/`:
  - `dailyremoteconsumptionreadings?StartDay=..&EndYear=..`: one row per day, at most 731 days per call.
    The portal's CSV is made from this. Each row is the **first** reading received that day; its
    `consumption` is the next day's reading minus its own, so it is null for today.
  - A day without a reading is a placeholder row: 12:00:00 and null `reading`. The day before it also
    has null `consumption`, so summing that column loses water.
  - `periodtotalconsumption?...&GetPeriodTotalConsumptionOnly=true`: gives the first and the last
    reading of the period, so asking for a single day gives that day's last reading. The meter reports
    about every 8 hours, and a reading in the middle of the day is only visible while it is the newest.
  - `hourlyremoteconsumptionreadings` and `hashourlyremotereadings`: empty and false for this meter.
  - `invoicepayerstartdate`: earliest date the customer may ask for. The portal rejects years before 2020.
- Times are Finnish local time without an offset.

## Approaches

1. **Long-term statistics written by the integration (chosen).** Can fill past days and correct them.
2. An ordinary sensor. Simpler, but cannot fill past days and books usage on the day it was fetched.
3. Both in the Energy dashboard. Easy to count the same water twice.

## Behaviour

- One statistic per consumption place, `vesitili:water_<place>`, one row per block. A block runs from one
  reading to the next and is stored at the hour it starts. That hour is the key, so importing it again
  overwrites it.
- A day has up to three blocks. For the last 30 days the last reading of each day is asked for once, which
  gives two. The middle reading is caught while it is the newest. Both are kept in Home Assistant's
  storage. Older days get one block each.
- Readings in between only split a day and never change its usage. One that does not fit between the
  day's first reading and the next day's is ignored.
- Rows can't be deleted, so a stored row that no longer starts a block (such as 0.1.0's rows at midnight)
  is given the running total before it, which makes its usage 0.
- A day's usage = next reading − that day's reading. Usage across missing days goes to the last day with
  a reading. Today's usage = newest reading − today's first reading, corrected on later updates.
- If the meter is replaced or a reading goes down, use the portal's `consumption`, or 0 if it is null.
- Setup asks for the two numbers and whether to import all old history. Otherwise the last 7 days are
  imported. Old history can also be turned on later in the options.
- Every 3 hours, re-read the last 30 days, or from 10 days before the last stored day if that is longer
  ago. This also catches up after downtime.
- Sensors: newest meter reading and when it was taken. The reading has no state class, so it cannot be
  added to the Energy dashboard next to the statistic and counted twice.
- The consumption place number is handled as a password. Neither number is logged.

## Structure

| File | Job |
|---|---|
| `client.py` | Login and API calls. No Home Assistant imports. |
| `totals.py` | Pure function: readings → one running total per block. |
| `memory.py` | Stores readings the portal stops showing. |
| `coordinator.py` | Chooses the range to read, writes statistics. |
| `config_flow.py` | Setup, re-authentication, options. |
| `sensor.py` | The two sensors. |

## Limits

- Requires Home Assistant 2025.11 or newer (`unit_class` in statistics metadata).
- Only Vaasan Vesi, and one remotely read meter per consumption place (the newest).
