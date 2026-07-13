"""Configurable tariff-rate numbers for MPWiK Wrocław (PLN per m³)."""
from __future__ import annotations

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import MpwikRuntime, rates_signal
from .const import DOMAIN, MANUFACTURER

RATE_DEFINITIONS = (
    ("water", "water_rate", "mdi:water-plus"),
    ("sewage", "sewage_rate", "mdi:water-minus"),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the tariff-rate number entities."""
    runtime: MpwikRuntime = hass.data[DOMAIN][entry.entry_id]
    entities = [
        MpwikRateNumber(runtime, entry.entry_id, rate_key, translation_key, icon)
        for rate_key, translation_key, icon in RATE_DEFINITIONS
    ]
    async_add_entities(entities)


class MpwikRateNumber(RestoreNumber):
    """A user-settable tariff rate in PLN/m³, shared with the cost sensors."""

    _attr_has_entity_name = True
    _attr_native_unit_of_measurement = "PLN/m³"
    _attr_native_min_value = 0.0
    _attr_native_max_value = 100.0
    _attr_native_step = 0.01
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        runtime: MpwikRuntime,
        entry_id: str,
        rate_key: str,
        translation_key: str,
        icon: str,
    ) -> None:
        self._runtime = runtime
        self._entry_id = entry_id
        self._rate_key = rate_key
        self._attr_translation_key = translation_key
        self._attr_icon = icon
        self._attr_unique_id = f"{entry_id}_{rate_key}_rate"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"tariff_{entry_id}")},
            name="MPWiK Wrocław — taryfa",
            manufacturer=MANUFACTURER,
            model="Tariff settings",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last is not None and last.native_value is not None:
            self._runtime.rates[self._rate_key] = float(last.native_value)

    @property
    def native_value(self) -> float | None:
        return self._runtime.rates.get(self._rate_key)

    async def async_set_native_value(self, value: float) -> None:
        self._runtime.rates[self._rate_key] = float(value)
        self.async_write_ha_state()
        async_dispatcher_send(self.hass, rates_signal(self._entry_id))
