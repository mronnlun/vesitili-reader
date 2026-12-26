"""A fake Vesitili portal that answers like the recorded one."""

from datetime import date, datetime, timedelta

import pytest
from aiohttp import web

# Imported here so that the test kit's own custom_components folder does not hide ours
import custom_components.vesitili.client  # noqa: F401

CUSTOMER = "1000001"
PLACE = "20002"
METER = "12345678"
WM = "/portal/api/customers/c-guid/consumptionplaces/p-guid/watermeters/m-guid/"


class FakePortal:
    """In-memory portal. `readings` maps date -> (time, value)."""

    def __init__(self) -> None:
        self.readings: dict[date, tuple[str, float]] = {}
        self.latest: tuple[datetime, float] | None = None
        # The last reading of a day. The portal never shows the ones between the first and the last.
        self.last: dict[date, tuple[str, float]] = {}
        self.period_requests: list[tuple[date, date]] = []
        self.meter_ids: dict[date, str] = {}
        self.payer_start: str | None = "19.05.2014"
        self.remote = True
        self.logins = 0
        self.ranges: list[tuple[date, date]] = []
        self.fail_with: int | None = None
        self.fail_period_after: int | None = None
        self.challenge = ""

    def fill(self, start: date, values: list[float], time: str = "03:37:45") -> None:
        for i, value in enumerate(values):
            self.readings[start + timedelta(days=i)] = (time, value)

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/openid/authorize", self._authorize)
        app.router.add_get("/openid/login", self._after_login)
        app.router.add_get("/Identity/Account/Login", self._form)
        app.router.add_post("/Identity/Account/Login", self._post)
        app.router.add_post("/openid/token", self._token)
        app.router.add_get("/portal/api/customers", self._customers)
        app.router.add_get(WM + "dailyremoteconsumptionreadings", self._daily)
        app.router.add_get(WM + "periodtotalconsumption", self._period)
        app.router.add_get(WM + "invoicepayerstartdate", self._payer_start)
        return app

    async def _authorize(self, request):
        assert request.query["code_challenge_method"] == "S256"
        self.challenge = request.query["code_challenge"]
        raise web.HTTPFound("/Identity/Account/Login?ReturnUrl=%2Fopenid%2Flogin%3Fa%3D1%26b%3D2")

    async def _form(self, request):
        return web.Response(
            content_type="text/html",
            text="""<form method="get"><input type="radio" name="SignInTypePrivateCustomer" value="20"></form>
            <form id="account" method="post"><input type="text" name="Input.UserName" value="">
            <input type="hidden" name="SignInType" value="20" />
            <input type="text" name="Input.Password">
            <input type="hidden" name="SignInTypePrivateCustomer" value="10" />
            <input name="__RequestVerificationToken" type="hidden" value="a&amp;b" /></form>""",
        )

    async def _post(self, request):
        form = await request.post()
        assert form["__RequestVerificationToken"] == "a&b"
        assert form["SignInTypePrivateCustomer"] == "10"
        assert request.query["ReturnUrl"] == "/openid/login?a=1&b=2"
        if (form["Input.UserName"], form["Input.Password"]) != (CUSTOMER, PLACE):
            return await self._form(request)
        raise web.HTTPFound(request.query["ReturnUrl"])

    async def _after_login(self, request):
        raise web.HTTPFound("/portal/authentication/login-callback?code=the-code&state=x")

    async def _token(self, request):
        from base64 import urlsafe_b64encode
        from hashlib import sha256

        form = await request.post()
        digest = sha256(form["code_verifier"].encode()).digest()
        assert urlsafe_b64encode(digest).rstrip(b"=").decode() == self.challenge
        assert form["code"] == "the-code"
        self.logins += 1
        return web.json_response({"access_token": "tok", "expires_in": 1800})

    def _check(self, request):
        if self.fail_with:
            raise web.HTTPServiceUnavailable()
        if request.headers.get("Authorization") != "Bearer tok":
            raise web.HTTPUnauthorized()

    async def _customers(self, request):
        self._check(request)
        old = {"guid": "old", "id": "1", "isRemoteWaterMeter": False, "installationDate": "01.01.2010"}
        meter = {
            "guid": "m-guid",
            "id": METER,
            "isRemoteWaterMeter": self.remote,
            "installationDate": "15.04.2021",
        }
        place = {"guid": "p-guid", "consumptionPlaceId": PLACE, "waterMeters": [old, meter]}
        return web.json_response([{"guid": "c-guid", "consumptionPlaces": [place]}])

    @staticmethod
    def _range(request):
        q = {k: v for k, v in request.query.items()}
        return tuple(
            date(int(q[p + "Year"]), int(q[p + "Month"]), int(q[p + "Day"])) for p in ("Start", "End")
        )

    async def _daily(self, request):
        self._check(request)
        start, end = self._range(request)
        assert (end - start).days <= 731
        self.ranges.append((start, end))
        rows = []
        for i in range((end - start).days + 1):
            day = start + timedelta(days=i)
            if day not in self.readings:
                rows.append(
                    {
                        "readingDate": f"{day:%d.%m.%Y} 12:00:00",
                        "reading": None,
                        "waterMeterId": None,
                        "consumption": None,
                    }
                )
                continue
            time, value = self.readings[day]
            following = self.readings.get(day + timedelta(days=1))
            rows.append(
                {
                    "readingDate": f"{day:%d.%m.%Y} {time}",
                    "reading": value,
                    "waterMeterId": self.meter_ids.get(day, METER),
                    "consumption": round(following[1] - value, 3) if following else None,
                }
            )
        return web.json_response({"dailyRemoteConsumptionReadings": rows})

    async def _period(self, request):
        self._check(request)
        start, end = self._range(request)
        if self.fail_period_after is not None and len(self.period_requests) >= self.fail_period_after:
            raise web.HTTPServiceUnavailable()
        self.period_requests.append((start, end))
        time, value = self.readings[start]
        rows = [{"readingDate": f"{start:%d.%m.%Y} {time}.317", "startReading": value, "endReading": None}]
        ends = [
            (datetime.fromisoformat(f"{day} {time}"), value)
            for day, (time, value) in self.last.items()
            if start <= day <= end
        ]
        if self.latest and start <= self.latest[0].date() <= end:
            ends.append(self.latest)
        if ends:
            time, value = max(ends)
            rows.append(
                {"readingDate": f"{time:%d.%m.%Y %H:%M:%S}.700", "startReading": None, "endReading": value}
            )
        return web.json_response({"dailyRemoteConsumptions": rows, "periodTotalConsumption": {}})

    async def _payer_start(self, request):
        self._check(request)
        return web.json_response(self.payer_start)


@pytest.fixture
def portal() -> FakePortal:
    return FakePortal()


@pytest.fixture
async def portal_url(portal, socket_enabled, aiohttp_server) -> str:
    server = await aiohttp_server(portal.app())
    return str(server.make_url("")).rstrip("/")


@pytest.fixture
def ha(recorder_mock, enable_custom_integrations, hass, hass_storage, portal_url, monkeypatch):
    """Home Assistant with a real in-memory recorder, talking to the fake portal."""
    import aiohttp

    monkeypatch.setattr("custom_components.vesitili.client.BASE_URL", portal_url)
    monkeypatch.setattr(
        "custom_components.vesitili.coordinator.CookieJar", lambda: aiohttp.CookieJar(unsafe=True)
    )
    return hass
