"""The MPWiK Wrocław (eBOK) integration."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady

from .api import MpwikAuthError, MpwikClient, MpwikError, create_session
from .const import (
    CONF_EMAIL,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONF_SEWAGE_RATE,
    CONF_WATER_RATE,
    DEFAULT_SCAN_INTERVAL_HOURS,
    DEFAULT_SEWAGE_RATE,
    DEFAULT_WATER_RATE,
    DOMAIN,
)
from .coordinator import MpwikCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.NUMBER]


def rates_signal(entry_id: str) -> str:
    """Dispatcher signal fired when a tariff rate changes."""
    return f"{DOMAIN}_rates_{entry_id}"


@dataclass
class MpwikRuntime:
    """Shared runtime state for a config entry."""

    coordinator: MpwikCoordinator
    client: MpwikClient
    rates: dict[str, float] = field(default_factory=dict)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up MPWiK Wrocław from a config entry."""
    session = create_session(hass)
    client = MpwikClient(session, entry.data[CONF_EMAIL], entry.data[CONF_PASSWORD])
    try:
        await client.async_login()
    except MpwikAuthError as err:
        await client.close()
        raise ConfigEntryAuthFailed(str(err)) from err
    except MpwikError as err:
        await client.close()
        raise ConfigEntryNotReady(str(err)) from err

    interval_hours = entry.options.get(
        CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_HOURS
    )
    coordinator = MpwikCoordinator(
        hass, entry, client, timedelta(hours=interval_hours)
    )

    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        await client.close()
        raise

    runtime = MpwikRuntime(
        coordinator=coordinator,
        client=client,
        rates={
            "water": float(entry.options.get(CONF_WATER_RATE, DEFAULT_WATER_RATE)),
            "sewage": float(entry.options.get(CONF_SEWAGE_RATE, DEFAULT_SEWAGE_RATE)),
        },
    )
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = runtime

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    return True


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when options (submeters / interval) change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        runtime: MpwikRuntime = hass.data[DOMAIN].pop(entry.entry_id)
        await runtime.client.close()
    return unloaded
