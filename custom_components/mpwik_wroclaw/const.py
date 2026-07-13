"""Constants for the MPWiK Wrocław integration."""
from __future__ import annotations

from datetime import timedelta

DOMAIN = "mpwik_wroclaw"

# Config entry keys
CONF_EMAIL = "email"
CONF_PASSWORD = "password"

# Options keys
CONF_SUBMETER_POINTS = "submeter_points"
CONF_WATER_RATE = "water_rate"
CONF_SEWAGE_RATE = "sewage_rate"
CONF_SCAN_INTERVAL = "scan_interval"

# Defaults — Wrocław MPWiK gross tariff placeholders (PLN / m³).
# These are editable in the UI and via the rate number entities.
DEFAULT_WATER_RATE = 5.10
DEFAULT_SEWAGE_RATE = 8.87
DEFAULT_SCAN_INTERVAL_HOURS = 6
MIN_SCAN_INTERVAL_HOURS = 1
MAX_SCAN_INTERVAL_HOURS = 24

DEFAULT_UPDATE_INTERVAL = timedelta(hours=DEFAULT_SCAN_INTERVAL_HOURS)

# Site / endpoints
BASE_URL = "https://ebok.mpwik.wroc.pl"
API_BASE = f"{BASE_URL}/frontend-api/v1"
LOGIN_PAGE_URL = f"{BASE_URL}/login"
LOGIN_URL = f"{BASE_URL}/v1/login"
LOGIN_MFA_URL = f"{BASE_URL}/v1/login/mfa"
CONTEXT_URL = f"{BASE_URL}/trust/pulpit"
SESSION_INFO_URL = f"{API_BASE}/session/info"

RECAPTCHA_SITE_KEY = "6Lf8vB8mAAAAALHS9a5UlXv-xuyTB8Vp_VFxSecZ"
RECAPTCHA_API_JS = "https://www.google.com/recaptcha/api.js"
RECAPTCHA_ANCHOR = "https://www.google.com/recaptcha/api2/anchor"
RECAPTCHA_RELOAD = "https://www.google.com/recaptcha/api2/reload"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

MANUFACTURER = "MPWiK Wrocław"
