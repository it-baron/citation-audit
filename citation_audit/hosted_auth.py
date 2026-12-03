"""Platform entitlement boundary; credentials are never cached or persisted."""

import ipaddress
import json
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

from aiohttp import ClientError, ClientSession, ClientTimeout


@dataclass(frozen=True)
class Authorized:
    account_id: str


@dataclass(frozen=True)
class Denied:
    status: int
    error: str


def parse_entitlement(raw: object, now: datetime) -> Authorized | Denied:
    if not isinstance(raw, dict):
        return Denied(503, "entitlement_unavailable")
    account = raw.get("accountId")
    if not isinstance(account, str) or not account.strip() or len(account) > 1024:
        return Denied(503, "entitlement_unavailable")
    if raw.get("service") != "citation-audit" or raw.get("entitlement") != "unlimited":
        return Denied(503, "entitlement_unavailable")
    if "grantType" in raw:
        if (
            raw["grantType"] != "administrator"
            or "subscriptionStatus" in raw
            or "validUntil" in raw
        ):
            return Denied(503, "entitlement_unavailable")
        return Authorized(account)
    if raw.get("subscriptionStatus") != "active":
        return Denied(403, "subscription_required")
    until = raw.get("validUntil")
    if not isinstance(until, str):
        return Denied(503, "entitlement_unavailable")
    # Boundary parsing is deliberately separate from authorization decisions.
    parsed = parse_expiry(until)
    if parsed is None:
        return Denied(503, "entitlement_unavailable")
    if parsed <= now:
        return Denied(403, "subscription_required")
    return Authorized(account)


def parse_expiry(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def valid_key(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_-]{8,512}", value))


def parse_client_ip(value: str) -> str | None:
    if "%" in value:
        return None
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        return str(address.ipv4_mapped)
    return str(address)


class PlatformAuthorizer:
    def __init__(
        self,
        endpoint: str,
        client: ClientSession,
        *,
        internal_token: str,
        allow_loopback: bool = False,
    ):
        parsed = urlsplit(endpoint)
        local_test = (
            allow_loopback
            and parsed.scheme == "http"
            and parsed.hostname in ("127.0.0.1", "::1")
        )
        if (
            (parsed.scheme != "https" and not local_test)
            or parsed.username
            or parsed.password
            or parsed.fragment
            or parsed.query
            or not parsed.hostname
        ):
            raise ValueError("Entitlement endpoint requires HTTPS without credentials")
        if (
            not local_test
            and endpoint != "https://platform.aileron-tech.com/api/entitlements/check"
        ):
            raise ValueError("Unsupported platform entitlement endpoint")
        if not 32 <= len(internal_token) <= 512 or any(
            not 33 <= ord(c) <= 126 for c in internal_token
        ):
            raise ValueError("A configured internal service token is required")
        self.internal_token = internal_token
        self.endpoint = endpoint
        self.client = client

    async def authorize(self, key: str, client_ip: str) -> Authorized | Denied:
        if not valid_key(key):
            return Denied(401, "invalid_api_key")
        parsed_ip = parse_client_ip(client_ip)
        if parsed_ip is None:
            return Denied(400, "invalid_client_ip")
        try:
            async with self.client.post(
                self.endpoint,
                headers={
                    "X-Api-Key": key,
                    "X-Aileron-Service-Token": self.internal_token,
                    "X-Aileron-Original-Client-IP": parsed_ip,
                },
                json={"service": "citation-audit"},
                allow_redirects=False,
                timeout=ClientTimeout(total=5),
            ) as response:
                if response.status == 401:
                    return Denied(401, "invalid_api_key")
                if response.status not in (200, 403):
                    return Denied(503, "entitlement_unavailable")
                payload = bytearray()
                async for chunk in response.content.iter_chunked(4096):
                    payload.extend(chunk)
                    if len(payload) > 16384:
                        return Denied(503, "entitlement_unavailable")
                raw = json.loads(payload)
                if response.status == 403:
                    reason = raw.get("error") if isinstance(raw, dict) else None
                    return Denied(
                        403,
                        reason
                        if reason in ("subscription_required", "ip_not_allowed")
                        else "access_denied",
                    )
                return parse_entitlement(raw, datetime.now(UTC))
        except (ClientError, TimeoutError, ValueError, UnicodeDecodeError) as exc:
            logging.warning("Entitlement service unavailable (%s)", type(exc).__name__)
            return Denied(503, "entitlement_unavailable")
