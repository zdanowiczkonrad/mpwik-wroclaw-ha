"""Data update coordinator for MPWiK Wrocław."""
from __future__ import annotations

import calendar
import logging
from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import MpwikAuthError, MpwikClient, MpwikError
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _month_key(value: str | None) -> str | None:
    dt = _parse_dt(value)
    return dt.strftime("%Y-%m") if dt else None


class MpwikCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetches the whole account state on each refresh."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: MpwikClient,
        update_interval,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=update_interval,
        )
        self.entry = entry
        self.client = client

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            await self.client.async_ensure_login()
            return await self._collect()
        except MpwikAuthError as err:
            raise UpdateFailed(f"Authentication problem: {err}") from err
        except MpwikError as err:
            raise UpdateFailed(f"Error talking to eBOK: {err}") from err

    async def _collect(self) -> dict[str, Any]:
        now = dt_util.now()
        month_start = now.replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        days_in_month = calendar.monthrange(now.year, now.month)[1]
        month_end = month_start.replace(day=days_in_month, hour=23, minute=59, second=59)
        this_month = now.strftime("%Y-%m")

        payers = await self.client.async_get_payers()
        result: dict[str, Any] = {
            "account_id": self.client.account_id,
            "user_login": self.client.user_login,
            "payers": {},
        }

        for payer in payers:
            kod = str(payer.get("kod"))
            balance = await self.client.async_get_balance(kod)
            invoices = await self.client.async_get_invoices(kod)
            points = await self.client.async_get_points(kod)

            payer_data: dict[str, Any] = {
                "kod": kod,
                "nazwa": payer.get("nazwa"),
                "adres": payer.get("adres"),
                "balance": balance,
                "invoices": invoices,
                "last_invoice": invoices[0] if invoices else None,
                "points": {},
            }

            for point in points:
                numer = str(point.get("numer"))
                meters = await self.client.async_get_meters(kod, numer)
                monthly = await self.client.async_get_monthly_readings(kod, numer)
                submeter = await self.client.async_get_submeter_monthly(kod, numer)
                daily = await self.client.async_get_daily_readings(
                    kod, numer, month_start, month_end
                )

                # Own monthly consumption keyed by YYYY-MM. The latest entry is
                # the current month-to-date and matches the eBOK "SUMA" figure.
                monthly_by_key: dict[str, dict[str, Any]] = {}
                for reading in monthly:
                    key = _month_key(reading.get("data"))
                    if key:
                        monthly_by_key[key] = reading
                submeter_by_key: dict[str, float] = {}
                for entry in submeter:
                    key = _month_key(entry.get("data"))
                    if key:
                        submeter_by_key[key] = float(entry.get("zuzycie") or 0.0)

                # Billing month: current month if present, else the latest one.
                billing_key = (
                    this_month
                    if this_month in monthly_by_key
                    else (max(monthly_by_key) if monthly_by_key else None)
                )
                if billing_key:
                    billed_water = round(
                        float(monthly_by_key[billing_key].get("zuzycie") or 0.0), 3
                    )
                    submeter_usage = round(submeter_by_key.get(billing_key, 0.0), 3)
                else:
                    billed_water = 0.0
                    submeter_usage = 0.0
                billed_sewage = round(max(0.0, billed_water - submeter_usage), 3)

                # Latest cumulative meter reading (freshest of daily / monthly).
                candidates = list(daily) + list(monthly)
                latest = None
                if candidates:
                    latest = max(
                        candidates,
                        key=lambda r: _parse_dt(r.get("data")) or datetime.min,
                    )

                # Daily pace → average and month forecast.
                usage_values = [
                    float(r.get("zuzycie") or 0.0)
                    for r in daily
                    if _month_key(r.get("data")) == this_month
                ]
                if usage_values:
                    avg = sum(usage_values) / len(usage_values)
                    forecast = round(avg * days_in_month, 3)
                else:
                    avg = 0.0
                    forecast = 0.0

                payer_data["points"][numer] = {
                    "numer": numer,
                    "id_punktu": point.get("id_punktu"),
                    "adres": point.get("adres"),
                    "meter": meters[0] if meters else {},
                    "meters": meters,
                    "latest_reading": latest,
                    "billing_month": billing_key,
                    "month_usage": billed_water,
                    "month_average": round(avg, 3),
                    "month_forecast": forecast,
                    "submeter_month_usage": submeter_usage,
                    "has_submeter": bool(submeter),
                    "billed_water_m3": billed_water,
                    "billed_sewage_m3": billed_sewage,
                }

            result["payers"][kod] = payer_data

        return result
