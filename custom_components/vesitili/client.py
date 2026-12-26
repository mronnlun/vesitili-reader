"""Client for the Vesitili customer portal. Independent of Home Assistant."""

import secrets
from base64 import urlsafe_b64encode
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from hashlib import sha256
from html.parser import HTMLParser
from typing import Any

import aiohttp
from yarl import URL

BASE_URL = "https://vesitili.fi/vaasa"
TIMEOUT = aiohttp.ClientTimeout(total=60)
# The portal allows 731 days between the first and the last date.
MAX_DAYS = 730
# The portal rejects dates before this.
OLDEST_DATE = date(2020, 1, 1)


class VesitiliError(Exception):
    """The portal could not be reached or gave an unexpected answer."""


class InvalidLogin(VesitiliError):
    """The portal did not accept the customer and consumption place numbers."""


class NoRemoteMeter(VesitiliError):
    """The consumption place has no remotely read meter."""


@dataclass(frozen=True, slots=True)
class Meter:
    """A remotely read water meter."""

    number: str
    path: str


@dataclass(frozen=True, slots=True)
class Reading:
    """A meter reading. The time is Finnish local time, the value is m³."""

    time: datetime
    value: float
    meter_number: str
    consumption: float | None = None


class _LoginForm(HTMLParser):
    """Collects the input fields of the POST form."""

    def __init__(self) -> None:
        super().__init__()
        self.fields: dict[str, str] = {}
        self._inside = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "form":
            self._inside = (values.get("method") or "").lower() == "post"
        elif tag == "input" and self._inside and (name := values.get("name")):
            self.fields[name] = values.get("value") or ""

    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self._inside = False


def _parse_time(text: str) -> datetime:
    # Some answers have fractions of a second and others cut them off, for the same reading.
    return datetime.strptime(text[:19], "%d.%m.%Y %H:%M:%S")


def _parse_date(text: str) -> date:
    return datetime.strptime(text, "%d.%m.%Y").date()


def _range_params(start: date, end: date) -> dict[str, str]:
    return {
        f"{prefix}{part}": str(getattr(day, part.lower()))
        for prefix, day in (("Start", start), ("End", end))
        for part in ("Day", "Month", "Year")
    }


class VesitiliClient:
    """Reads water meter data as one customer.

    The session must be the client's own, because logging in clears its cookies.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        customer_number: str,
        place_number: str,
        base_url: str | None = None,
    ) -> None:
        self._session = session
        self._customer_number = customer_number
        self._place_number = place_number
        self._base_url = base_url or BASE_URL
        self._token = ""

    async def async_login(self) -> None:
        """Log in and keep the access token, which is valid for 30 minutes."""
        try:
            await self._async_login()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise VesitiliError(f"Login failed: {type(err).__name__}") from err
        except (KeyError, ValueError) as err:
            raise VesitiliError("The login page has changed") from err

    async def _async_login(self) -> None:
        self._session.cookie_jar.clear()
        verifier = secrets.token_urlsafe(48)
        challenge = urlsafe_b64encode(sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        redirect_uri = f"{self._base_url}/portal/authentication/login-callback"
        callback_path = URL(redirect_uri).path

        async with self._session.get(
            f"{self._base_url}/openid/authorize",
            params={
                "client_id": "Vesitili",
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": "VesitiliApi openid profile",
                "state": secrets.token_hex(16),
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "response_mode": "query",
                "signInType": "20",
                "language": "fi",
            },
            timeout=TIMEOUT,
        ) as response:
            response.raise_for_status()
            login_url = response.url
            fields = self._login_fields(await response.text())
        if "Input.UserName" not in fields:
            raise VesitiliError("The login page has changed")

        fields["Input.UserName"] = self._customer_number
        fields["Input.Password"] = self._place_number
        async with self._session.post(
            login_url, data=fields, allow_redirects=False, timeout=TIMEOUT
        ) as response:
            response.raise_for_status()
            if response.status == 200:
                if "Input.UserName" in self._login_fields(await response.text()):
                    raise InvalidLogin("The portal did not accept the numbers")
                raise VesitiliError("The login page has changed")
            url = response.url.join(URL(response.headers["Location"]))

        for _ in range(5):
            if url.path == callback_path:
                break
            async with self._session.get(url, allow_redirects=False, timeout=TIMEOUT) as response:
                response.raise_for_status()
                url = response.url.join(URL(response.headers["Location"]))
        else:
            raise VesitiliError("Login did not finish")

        async with self._session.post(
            f"{self._base_url}/openid/token",
            data={
                "grant_type": "authorization_code",
                "client_id": "Vesitili",
                "code": url.query["code"],
                "redirect_uri": redirect_uri,
                "code_verifier": verifier,
            },
            timeout=TIMEOUT,
        ) as response:
            response.raise_for_status()
            self._token = (await response.json())["access_token"]

    @staticmethod
    def _login_fields(page: str) -> dict[str, str]:
        form = _LoginForm()
        form.feed(page)
        return form.fields

    async def _async_get(self, path: str, params: dict[str, str] | None = None) -> Any:
        try:
            async with self._session.get(
                f"{self._base_url}/portal/api/{path}",
                params=params,
                headers={"Authorization": f"Bearer {self._token}"},
                timeout=TIMEOUT,
            ) as response:
                response.raise_for_status()
                return await response.json()
        except aiohttp.ClientResponseError as err:
            # The full message contains the URL, which identifies the customer.
            raise VesitiliError(f"The portal answered with HTTP {err.status}") from err
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise VesitiliError(f"Reading from the portal failed: {type(err).__name__}") from err

    async def async_get_meter(self) -> Meter:
        """Return the newest remotely read meter of the consumption place."""
        customers = await self._async_get("customers")
        try:
            meters = [
                (
                    _parse_date(meter["installationDate"]) if meter.get("installationDate") else date.min,
                    Meter(
                        meter["id"],
                        f"customers/{customer['guid']}/consumptionplaces/{place['guid']}"
                        f"/watermeters/{meter['guid']}",
                    ),
                )
                for customer in customers
                for place in customer["consumptionPlaces"]
                if str(place["consumptionPlaceId"]) == self._place_number
                for meter in place["waterMeters"]
                if meter["isRemoteWaterMeter"]
            ]
        except (KeyError, TypeError, ValueError) as err:
            raise VesitiliError("Unexpected customer data") from err
        if not meters:
            raise NoRemoteMeter("No remotely read meter")
        return max(meters, key=lambda item: item[0])[1]

    async def async_get_oldest_date(self, meter: Meter) -> date:
        """Return the first date the portal may give readings for."""
        answer = await self._async_get(f"{meter.path}/invoicepayerstartdate")
        try:
            return max(_parse_date(answer), OLDEST_DATE) if answer else OLDEST_DATE
        except (TypeError, ValueError) as err:
            raise VesitiliError("Unexpected start date") from err

    async def async_get_daily_readings(self, meter: Meter, start: date, end: date) -> list[Reading]:
        """Return the first reading of each day, oldest first. Days without a reading are left out."""
        readings = []
        while start <= end:
            part_end = min(end, start + timedelta(days=MAX_DAYS))
            answer = await self._async_get(
                f"{meter.path}/dailyremoteconsumptionreadings", _range_params(start, part_end)
            )
            try:
                readings += [
                    Reading(
                        _parse_time(row["readingDate"]),
                        float(row["reading"]),
                        row["waterMeterId"] or meter.number,
                        row["consumption"],
                    )
                    for row in answer["dailyRemoteConsumptionReadings"] or []
                    if row["reading"] is not None
                ]
            except (KeyError, TypeError, ValueError) as err:
                raise VesitiliError("Unexpected meter readings") from err
            start = part_end + timedelta(days=1)
        return sorted(readings, key=lambda reading: reading.time)

    async def async_get_latest_reading(self, meter: Meter, start: date, end: date) -> Reading | None:
        """Return the newest reading in the period, which can be newer than the day's first one."""
        answer = await self._async_get(
            f"{meter.path}/periodtotalconsumption",
            _range_params(start, end) | {"GetPeriodTotalConsumptionOnly": "true"},
        )
        try:
            return max(
                (
                    Reading(_parse_time(row["readingDate"]), float(row["endReading"]), meter.number)
                    for row in answer["dailyRemoteConsumptions"] or []
                    if row["endReading"] is not None
                ),
                key=lambda reading: reading.time,
                default=None,
            )
        except (KeyError, TypeError, ValueError) as err:
            raise VesitiliError("Unexpected latest reading") from err
