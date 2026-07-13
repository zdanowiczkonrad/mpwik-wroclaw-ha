"""Client for the MPWiK Wrocław eBOK portal.

Handles authentication (Google reCAPTCHA v3 replay) and the reverse-engineered
``frontend-api/v1`` endpoints. See ``docs/API.md`` for the full protocol notes.
"""
from __future__ import annotations

import base64
import json
import logging
import re
from datetime import datetime
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .const import (
    API_BASE,
    CONTEXT_URL,
    LOGIN_MFA_URL,
    LOGIN_PAGE_URL,
    LOGIN_URL,
    RECAPTCHA_ANCHOR,
    RECAPTCHA_API_JS,
    RECAPTCHA_RELOAD,
    RECAPTCHA_SITE_KEY,
    SESSION_INFO_URL,
    USER_AGENT,
)

_LOGGER = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r'id="recaptcha-token"\s+value="([^"]+)"')
_RRESP_RE = re.compile(r'\["rresp","([^"]+)"')
_VERSION_RE = re.compile(r"releases/([A-Za-z0-9_-]+)/")
_META_RE_TMPL = r'<meta\s+name="{name}"\s+content="([^"]*)"'


class MpwikError(Exception):
    """Base error for the MPWiK client."""


class MpwikAuthError(MpwikError):
    """Authentication failed (bad credentials)."""


class MpwikRecaptchaError(MpwikAuthError):
    """Login was rejected by reCAPTCHA (typically a low bot score).

    reCAPTCHA v3 scores requests from datacenter/cloud IPs near zero and the
    backend answers 403. From a residential IP (a normal Home Assistant host)
    the score is high and login succeeds.
    """


class MpwikMfaRequired(MpwikAuthError):
    """The account requires SMS MFA, which is not supported headlessly."""


def _unescape_meta(value: str) -> str:
    """Undo the minimal HTML entity escaping used in the meta tags."""
    return (
        value.replace("&quot;", '"')
        .replace("&#34;", '"')
        .replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&#39;", "'")
    )


def create_session(hass: HomeAssistant) -> aiohttp.ClientSession:
    """Create an isolated HTTP session for one eBOK account."""
    return async_create_clientsession(
        hass,
        auto_cleanup=False,
        cookie_jar=aiohttp.CookieJar(),
        headers={"User-Agent": USER_AGENT},
    )


class MpwikClient:
    """Async client for a single eBOK account."""

    def __init__(
        self, session: aiohttp.ClientSession, email: str, password: str
    ) -> None:
        self._email = email
        self._password = password
        # The session is created by the caller (see create_session) with its own
        # cookie jar and User-Agent so Imperva/JSESSIONID cookies are isolated
        # per config entry.
        self._session = session
        self._logged_in = False
        self.account_id: str | None = None
        self.user_login: str | None = None

    async def close(self) -> None:
        """Close the underlying HTTP session."""
        await self._session.close()

    # -- authentication -----------------------------------------------------

    async def _recaptcha_version(self) -> str:
        async with self._session.get(
            RECAPTCHA_API_JS, params={"render": RECAPTCHA_SITE_KEY}
        ) as resp:
            text = await resp.text()
        match = _VERSION_RE.search(text)
        if not match:
            raise MpwikError("Could not determine reCAPTCHA version")
        return match.group(1)

    async def _recaptcha_token(self, action: str) -> str:
        """Mint a reCAPTCHA v3 token without a browser."""
        version = await self._recaptcha_version()
        origin = "https://ebok.mpwik.wroc.pl:443"
        co = base64.b64encode(origin.encode()).decode().rstrip("=")

        async with self._session.get(
            RECAPTCHA_ANCHOR,
            params={
                "ar": "1",
                "k": RECAPTCHA_SITE_KEY,
                "co": co,
                "hl": "pl",
                "v": version,
                "size": "invisible",
                "cb": "hass",
            },
        ) as resp:
            anchor = await resp.text()
        match = _TOKEN_RE.search(anchor)
        if not match:
            raise MpwikError("reCAPTCHA anchor did not return a token")
        c_token = match.group(1)

        async with self._session.post(
            RECAPTCHA_RELOAD,
            params={"k": RECAPTCHA_SITE_KEY},
            data={
                "v": version,
                "reason": "q",
                "c": c_token,
                "k": RECAPTCHA_SITE_KEY,
                "co": co,
                "hl": "pl",
                "size": "invisible",
                "action": action,
            },
        ) as resp:
            reload_body = await resp.text()
        match = _RRESP_RE.search(reload_body)
        if not match:
            raise MpwikError("reCAPTCHA reload did not return a token")
        return match.group(1)

    async def async_login(self, sms_token: str | None = None) -> None:
        """Log in and establish an authenticated session."""
        # 1. Prime Imperva + JSESSIONID cookies.
        async with self._session.get(LOGIN_PAGE_URL) as resp:
            await resp.read()

        # 2. reCAPTCHA v3 token for the "login" action.
        token = await self._recaptcha_token("login")

        # 3. Submit credentials.
        headers = {
            "Content-Type": "application/json",
            "X-RECAPTCHA-TOKEN": token,
            "Origin": "https://ebok.mpwik.wroc.pl",
            "Referer": LOGIN_PAGE_URL,
        }
        async with self._session.post(
            LOGIN_URL,
            data=json.dumps({"login": self._email, "password": self._password}),
            headers=headers,
        ) as resp:
            status = resp.status
            body_text = await resp.text()

        if status == 403:
            raise MpwikRecaptchaError(
                "Login rejected by reCAPTCHA (HTTP 403). This usually means the "
                "request IP scored too low — Home Assistant must reach the portal "
                "from a residential connection, not a datacenter/VPN IP."
            )
        if status == 401:
            raise MpwikAuthError("Invalid e-mail or password")
        if status not in (200, 202):
            raise MpwikError(f"Unexpected login response {status}: {body_text[:200]}")

        try:
            body = json.loads(body_text) if body_text else {}
        except ValueError:
            body = {}
        if body.get("mfaPhone") and not sms_token:
            raise MpwikMfaRequired(
                "This account requires SMS confirmation, which is not supported."
            )
        if sms_token:
            await self._submit_mfa(sms_token)

        # 4. Verify the session is really established.
        info = await self._get_json(SESSION_INFO_URL)
        if not info.get("user_login"):
            raise MpwikAuthError("Login did not establish a session")
        self.account_id = info.get("account_id")
        self.user_login = info.get("user_login")
        self._logged_in = True

    async def _submit_mfa(self, sms_token: str) -> None:
        token = await self._recaptcha_token("login")
        async with self._session.post(
            LOGIN_MFA_URL,
            data=json.dumps({"login": self._email, "sms_token": sms_token}),
            headers={
                "Content-Type": "application/json",
                "X-RECAPTCHA-TOKEN": token,
            },
        ) as resp:
            if resp.status not in (200, 202):
                raise MpwikAuthError("SMS confirmation failed")

    async def async_ensure_login(self) -> None:
        """Log in if the current session is missing or expired."""
        if self._logged_in:
            try:
                info = await self._get_json(SESSION_INFO_URL)
                if info.get("user_login"):
                    return
            except MpwikError:
                pass
        self._logged_in = False
        await self.async_login()

    # -- low level ----------------------------------------------------------

    async def _get_json(self, url: str, **params: Any) -> Any:
        query = {k: v for k, v in params.items() if v is not None}
        async with self._session.get(url, params=query or None) as resp:
            if resp.status == 401 or resp.status == 403:
                raise MpwikAuthError(f"Not authenticated for {url} ({resp.status})")
            if resp.status == 404:
                return None
            resp.raise_for_status()
            return await resp.json(content_type=None)

    async def _api(self, path: str, **params: Any) -> Any:
        return await self._get_json(f"{API_BASE}{path}", **params)

    # -- discovery ----------------------------------------------------------

    async def async_get_payers(self) -> list[dict[str, Any]]:
        """Return the account's payers by parsing the authenticated page HTML."""
        async with self._session.get(CONTEXT_URL) as resp:
            html = await resp.text()
        match = re.search(_META_RE_TMPL.format(name="user.podmioty"), html)
        if not match:
            raise MpwikError("Could not find payer list in account context")
        raw = _unescape_meta(match.group(1))
        try:
            payers = json.loads(raw)
        except ValueError as err:
            raise MpwikError(f"Could not parse payer list: {err}") from err
        return payers

    async def async_get_points(self, payer: str) -> list[dict[str, Any]]:
        data = await self._api(
            f"/podmioty/{payer}/punkty-sieci", status="AKTYWNE"
        )
        return (data or {}).get("punkty", [])

    async def async_get_meters(self, payer: str, numer: str) -> list[dict[str, Any]]:
        data = await self._api(
            f"/podmioty/{payer}/punkty-sieci/{numer}/liczniki", status="AKTYWNE"
        )
        return (data or {}).get("liczniki", [])

    # -- readings -----------------------------------------------------------

    async def async_get_monthly_readings(
        self, payer: str, numer: str
    ) -> list[dict[str, Any]]:
        data = await self._api(
            f"/podmioty/{payer}/punkty-sieci/{numer}/odczyty/miesieczne"
        )
        return (data or {}).get("odczyty", [])

    async def async_get_daily_readings(
        self, payer: str, numer: str, date_from: datetime, date_to: datetime
    ) -> list[dict[str, Any]]:
        data = await self._api(
            f"/podmioty/{payer}/punkty-sieci/{numer}/odczyty/dobowe",
            dataOd=date_from.strftime("%Y-%m-%dT%H:%M:%S"),
            dataDo=date_to.strftime("%Y-%m-%dT%H:%M:%S"),
        )
        return (data or {}).get("odczyty", [])

    async def async_get_submeter_monthly(
        self, payer: str, numer: str
    ) -> list[dict[str, Any]]:
        """Subordinate (submeter) monthly usage to deduct, e.g. a garden meter."""
        data = await self._api(
            f"/podmioty/{payer}/punkty-sieci/{numer}/zuzycia-podrzedne/miesieczne"
        )
        return (data or {}).get("zuzycia", [])

    # -- finances -----------------------------------------------------------

    async def async_get_balance(self, payer: str) -> dict[str, Any]:
        return await self._api(f"/podmioty/{payer}/podsumowanie-salda") or {}

    async def async_get_invoices(self, payer: str) -> list[dict[str, Any]]:
        return await self._api(f"/podmioty/{payer}/faktury") or []
