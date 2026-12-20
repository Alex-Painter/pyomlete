"""Chef's push notifications: phones register, and APNs gets a signed, well-formed alert."""

import base64
import json
from datetime import date, datetime, time, timedelta
from unittest.mock import AsyncMock

import httpx
import pytest
from beanie import init_beanie
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from httpx import ASGITransport, AsyncClient
from mongomock_motor import AsyncMongoMockClient

import main
from chef import run
from data_models import (
    ChefActionDocument,
    DeviceDocument,
    IngredientDocument,
    ListDocument,
    MealLogDocument,
    PreferenceDocument,
    RecipeDocument,
    SuggestionDocument,
    UserSettingsDocument,
    WeekPlanDocument,
)
from services import notify
from tests.test_chef_week import a_week, library, planner

KEY = ec.generate_private_key(ec.SECP256R1())
PEM = KEY.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
).decode()


@pytest.fixture
async def api():
    client = AsyncMongoMockClient()
    await init_beanie(
        database=client["omlete_test"],
        document_models=[
            DeviceDocument, IngredientDocument, RecipeDocument, ListDocument, UserSettingsDocument,
            SuggestionDocument, ChefActionDocument, MealLogDocument, PreferenceDocument,
            WeekPlanDocument,
        ],
    )
    async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://t") as c:
        yield c


@pytest.fixture
def apns(monkeypatch):
    """APNs configured, with Apple's answers scripted per token."""
    monkeypatch.setenv("APNS_KEY", PEM.replace("\n", "\\n"))
    monkeypatch.setenv("APNS_KEY_ID", "KEY123")
    monkeypatch.setenv("APNS_TEAM_ID", "TEAM456")
    monkeypatch.setattr(notify, "_jwt", None)
    sent: list[httpx.Request] = []
    answers: dict[str, httpx.Response] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return answers.get(request.url.path.rsplit("/", 1)[-1], httpx.Response(200))

    monkeypatch.setattr(notify, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    return sent, answers


def _unb64(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


async def test_a_phone_registers_and_changes_what_it_wants(api):
    r = await api.put("/api/devices/abc", json={"environment": "sandbox"})
    assert r.json() == {"environment": "sandbox", "week_ready": True, "recipe_ready": True}
    await api.put("/api/devices/abc", json={"environment": "sandbox", "recipe_ready": False})
    assert await DeviceDocument.find_all().count() == 1
    assert (await DeviceDocument.get("abc")).recipe_ready is False
    assert (await api.delete("/api/devices/abc")).status_code == 204
    assert await DeviceDocument.find_all().count() == 0


async def test_nothing_is_sent_without_a_key(api, monkeypatch):
    monkeypatch.delenv("APNS_KEY", raising=False)
    await api.put("/api/devices/abc", json={})
    assert await notify.notify("week_ready", "Your week is ready", "Hi") == 0


async def test_an_alert_is_signed_and_goes_to_each_phone_that_wants_it(api, apns):
    sent, _ = apns
    await api.put("/api/devices/prod", json={})
    await api.put("/api/devices/dev", json={"environment": "sandbox"})
    await api.put("/api/devices/quiet", json={"week_ready": False})
    assert await notify.notify("week_ready", "Your week is ready", "Fish on Friday", week_of="2026-12-26") == 2

    hosts = sorted(r.url.host for r in sent)
    assert hosts == ["api.push.apple.com", "api.sandbox.push.apple.com"]
    req = sent[0]
    assert req.headers["apns-topic"] == "com.alexpainter.omlete"
    assert req.headers["apns-push-type"] == "alert"
    body = json.loads(req.content)
    assert body["aps"]["alert"] == {"title": "Your week is ready", "body": "Fish on Friday"}
    assert body["kind"] == "week_ready" and body["week_of"] == "2026-12-26"

    header, claims, sig = req.headers["authorization"].removeprefix("bearer ").split(".")
    assert json.loads(_unb64(header)) == {"alg": "ES256", "kid": "KEY123"}
    assert json.loads(_unb64(claims))["iss"] == "TEAM456"
    raw = _unb64(sig)
    KEY.public_key().verify(
        encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
        f"{header}.{claims}".encode(),
        ec.ECDSA(hashes.SHA256()),
    )


async def test_the_signed_token_is_reused_for_fifty_minutes():
    import os

    os.environ.update(APNS_KEY=PEM, APNS_KEY_ID="K", APNS_TEAM_ID="T")
    try:
        notify._jwt = None
        first = notify.provider_token(now=1000)
        assert notify.provider_token(now=1000 + 49 * 60) == first
        assert notify.provider_token(now=1000 + 51 * 60) != first
    finally:
        for k in ("APNS_KEY", "APNS_KEY_ID", "APNS_TEAM_ID"):
            os.environ.pop(k)
        notify._jwt = None


async def test_a_token_apple_says_is_gone_is_forgotten(api, apns):
    _, answers = apns
    answers["old"] = httpx.Response(410, json={"reason": "Unregistered"})
    answers["broken"] = httpx.Response(500, json={"reason": "InternalServerError"})
    for token in ("old", "broken", "fine"):
        await api.put(f"/api/devices/{token}", json={})
    assert await notify.notify("recipe_ready", "Dal is ready", "Saved") == 1
    assert sorted(d.id for d in await DeviceDocument.find_all().to_list()) == ["broken", "fine"]


async def test_the_weekly_run_tells_the_phone(api, apns, monkeypatch):
    sent, _ = apns
    await api.put("/api/devices/phone", json={})
    monkeypatch.setattr(run.chef_memory, "distil", AsyncMock())
    recipes = await library()
    model, _ = planner(a_week(recipes))
    sunday = datetime.combine(date.today() + timedelta(days=(6 - date.today().weekday()) % 7), time(8, 30))
    with model:
        await run.weekly(sunday)
    assert [json.loads(r.content)["kind"] for r in sent] == ["week_ready"]
