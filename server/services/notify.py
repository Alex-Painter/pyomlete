"""Push notifications to the household's phones, through Apple's push service (APNs).

Chef reaches the phone when something it did on its own is ready: the weekly
run planned a week, or a recipe finished saving in the background (a saved
idea, or a recipe the app started as a job). Each phone registers its push
token with `PUT /devices/{token}` and can turn each kind off. A Cook timer
is a local notification the phone schedules itself, so it never comes here.

Off unless APNS_KEY, APNS_KEY_ID and APNS_TEAM_ID are set: then `notify`
does nothing. Token auth: a short JWT signed with the .p8 key, reused for 50
minutes, as Apple asks. A token Apple says is gone is forgotten. A failure is
logged, which reaches PostHog, and never fails the work that sent it.
"""

import asyncio
import base64
import json
import logging
import os
import time
from typing import Literal

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature

from data_models import DeviceDocument

logger = logging.getLogger(__name__)

Kind = Literal["week_ready", "recipe_ready"]

HOSTS = {
    "production": "https://api.push.apple.com",
    "sandbox": "https://api.sandbox.push.apple.com",
}
TOKEN_LIFETIME = 50 * 60
# Apple's answers that mean the token will never work again.
GONE = {"BadDeviceToken", "Unregistered", "DeviceTokenNotForTopic"}

_jwt: tuple[str, float] | None = None
_client: httpx.AsyncClient | None = None
# Sends in flight, kept so they aren't collected before they finish.
_running: set[asyncio.Task] = set()


def configured() -> bool:
    return all(os.getenv(k) for k in ("APNS_KEY", "APNS_KEY_ID", "APNS_TEAM_ID"))


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _private_key() -> ec.EllipticCurvePrivateKey:
    # Railway keeps a variable on one line, so "\n" may arrive written out.
    pem = os.environ["APNS_KEY"].replace("\\n", "\n").encode()
    return serialization.load_pem_private_key(pem, password=None)


def provider_token(now: float | None = None) -> str:
    """The ES256 JWT APNs takes as a bearer token, made again every 50 minutes."""
    global _jwt
    now = time.time() if now is None else now
    if _jwt and now - _jwt[1] < TOKEN_LIFETIME:
        return _jwt[0]
    header = _b64(json.dumps({"alg": "ES256", "kid": os.environ["APNS_KEY_ID"]}).encode())
    claims = _b64(json.dumps({"iss": os.environ["APNS_TEAM_ID"], "iat": int(now)}).encode())
    signing_input = f"{header}.{claims}".encode()
    r, s = decode_dss_signature(_private_key().sign(signing_input, ec.ECDSA(hashes.SHA256())))
    token = f"{header}.{claims}.{_b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"
    _jwt = (token, now)
    return token


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        # APNs speaks only HTTP/2.
        _client = httpx.AsyncClient(http2=True, timeout=10)
    return _client


async def send(device: DeviceDocument, title: str, body: str, data: dict) -> bool:
    """Send one alert to one phone. Answers whether Apple took it."""
    payload = {"aps": {"alert": {"title": title, "body": body}, "sound": "default"}, **data}
    r = await _http().post(
        f"{HOSTS[device.environment]}/3/device/{device.id}",
        json=payload,
        headers={
            "authorization": f"bearer {provider_token()}",
            "apns-topic": os.getenv("APNS_TOPIC", "com.alexpainter.omlete"),
            "apns-push-type": "alert",
        },
    )
    if r.status_code == 200:
        return True
    reason = r.json().get("reason") if r.content else None
    if r.status_code == 410 or reason in GONE:
        logger.info("Forgetting push token %s…: %s", device.id[:8], reason)
        await device.delete()
        return False
    logger.error("APNs refused a %s push (%s %s)", data.get("kind"), r.status_code, reason)
    return False


async def notify(kind: Kind, title: str, body: str, **data) -> int:
    """Alert every phone that wants this kind. Answers how many took it."""
    if not configured():
        return 0
    devices = await DeviceDocument.find({kind: True}).to_list()
    sent = 0
    for device in devices:
        try:
            sent += await send(device, title, body, {"kind": kind, **data})
        except Exception:
            logger.exception("A %s push to %s… failed", kind, device.id[:8])
    return sent


def notify_later(kind: Kind, title: str, body: str, **data) -> None:
    """`notify` in the background, for work that shouldn't wait on Apple."""
    if not configured():
        return

    async def run():
        try:
            await notify(kind, title, body, **data)
        except Exception:
            logger.exception("Sending %s pushes failed", kind)

    task = asyncio.create_task(run())
    _running.add(task)
    task.add_done_callback(_running.discard)


async def register(
    token: str, environment: Literal["production", "sandbox"], week_ready: bool, recipe_ready: bool
) -> DeviceDocument:
    """Keep a phone's push token and the kinds it wants. Sending it again changes only what differs."""
    device = await DeviceDocument.get(token)
    if device is None:
        device = DeviceDocument(id=token, environment=environment)
    device.environment, device.week_ready, device.recipe_ready = environment, week_ready, recipe_ready
    await device.save()
    return device


async def forget(token: str) -> None:
    device = await DeviceDocument.get(token)
    if device:
        await device.delete()
