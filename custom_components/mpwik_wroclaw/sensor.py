"""Sensors for MPWiK Wrocław."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfVolume
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import MpwikRuntime, rates_signal
from .const import CONF_SUBMETER_POINTS, DOMAIN, MANUFACTURER
from .coordinator import MpwikCoordinator

M3 = UnitOfVolume.CUBIC_METERS
CURRENCY_PLN = "PLN"


def _to_date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value)).date()
    except ValueError:
        return None


# -- entity descriptions ----------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class PointSensor(SensorEntityDescription):
    """Sensor derived from a network point's data."""

    value_fn: Callable[[dict[str, Any]], Any]


@dataclass(frozen=True, kw_only=True)
class PayerSensor(SensorEntityDescription):
    """Sensor derived from a payer's data."""

    value_fn: Callable[[dict[str, Any]], Any]


def _latest(point: dict[str, Any], key: str) -> Any:
    reading = point.get("latest_reading") or {}
    return reading.get(key)


POINT_SENSORS: tuple[PointSensor, ...] = (
    PointSensor(
        key="meter_reading",
        translation_key="meter_reading",
        native_unit_of_measurement=M3,
        device_class=SensorDeviceClass.WATER,
        state_class=SensorStateClass.TOTAL_INCREASING,
        icon="mdi:gauge",
        value_fn=lambda p: _latest(p, "wskazanie"),
    ),
    PointSensor(
        key="last_daily_usage",
        translation_key="last_daily_usage",
        native_unit_of_measurement=M3,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:water",
        value_fn=lambda p: _latest(p, "zuzycie"),
    ),
    PointSensor(
        key="month_usage",
        translation_key="month_usage",
        native_unit_of_measurement=M3,
        state_class=SensorStateClass.TOTAL,
        icon="mdi:water",
        value_fn=lambda p: p.get("month_usage"),
    ),
    PointSensor(
        key="month_average",
        translation_key="month_average",
        native_unit_of_measurement=M3,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:chart-line",
        value_fn=lambda p: p.get("month_average"),
    ),
    PointSensor(
        key="month_forecast",
        translation_key="month_forecast",
        native_unit_of_measurement=M3,
        state_class=SensorStateClass.MEASUREMENT,
        icon="mdi:chart-bell-curve",
        value_fn=lambda p: p.get("month_forecast"),
    ),
    PointSensor(
        key="meter_serial",
        translation_key="meter_serial",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:barcode",
        value_fn=lambda p: (p.get("meter") or {}).get("numer_fabryczny"),
    ),
    PointSensor(
        key="meter_diameter",
        translation_key="meter_diameter",
        native_unit_of_measurement="mm",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:diameter",
        value_fn=lambda p: (p.get("meter") or {}).get("srednica"),
    ),
    PointSensor(
        key="meter_legalization",
        translation_key="meter_legalization",
        device_class=SensorDeviceClass.DATE,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:calendar-check",
        value_fn=lambda p: _to_date((p.get("meter") or {}).get("termin_legalizacji")),
    ),
    PointSensor(
        key="meter_installed",
        translation_key="meter_installed",
        device_class=SensorDeviceClass.DATE,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:calendar-plus",
        value_fn=lambda p: _to_date((p.get("meter") or {}).get("data_zamontu")),
    ),
)

# Only for main points (submeter usage present) — the deduction volumes.
BILLING_SENSORS: tuple[PointSensor, ...] = (
    PointSensor(
        key="submeter_usage",
        translation_key="submeter_usage",
        native_unit_of_measurement=M3,
        state_class=SensorStateClass.TOTAL,
        icon="mdi:sprinkler-variant",
        value_fn=lambda p: p.get("submeter_month_usage"),
    ),
    PointSensor(
        key="billed_water",
        translation_key="billed_water",
        native_unit_of_measurement=M3,
        state_class=SensorStateClass.TOTAL,
        icon="mdi:water-plus",
        value_fn=lambda p: p.get("billed_water_m3"),
    ),
    PointSensor(
        key="billed_sewage",
        translation_key="billed_sewage",
        native_unit_of_measurement=M3,
        state_class=SensorStateClass.TOTAL,
        icon="mdi:water-minus",
        value_fn=lambda p: p.get("billed_sewage_m3"),
    ),
)

PAYER_SENSORS: tuple[PayerSensor, ...] = (
    PayerSensor(
        key="balance",
        translation_key="balance",
        native_unit_of_measurement=CURRENCY_PLN,
        device_class=SensorDeviceClass.MONETARY,
        icon="mdi:scale-balance",
        value_fn=lambda d: (d.get("balance") or {}).get("saldo"),
    ),
    PayerSensor(
        key="liabilities",
        translation_key="liabilities",
        native_unit_of_measurement=CURRENCY_PLN,
        device_class=SensorDeviceClass.MONETARY,
        icon="mdi:cash-minus",
        value_fn=lambda d: (d.get("balance") or {}).get("naleznosci_biezace"),
    ),
    PayerSensor(
        key="overpayment",
        translation_key="overpayment",
        native_unit_of_measurement=CURRENCY_PLN,
        device_class=SensorDeviceClass.MONETARY,
        icon="mdi:cash-plus",
        value_fn=lambda d: (d.get("balance") or {}).get("nadplata"),
    ),
    PayerSensor(
        key="last_invoice_amount",
        translation_key="last_invoice_amount",
        native_unit_of_measurement=CURRENCY_PLN,
        device_class=SensorDeviceClass.MONETARY,
        icon="mdi:file-document-outline",
        value_fn=lambda d: (d.get("last_invoice") or {}).get("brutto"),
    ),
    PayerSensor(
        key="last_invoice_due",
        translation_key="last_invoice_due",
        device_class=SensorDeviceClass.DATE,
        icon="mdi:calendar-clock",
        value_fn=lambda d: _to_date(
            (d.get("last_invoice") or {}).get("termin_platnosci")
        ),
    ),
    PayerSensor(
        key="last_invoice_status",
        translation_key="last_invoice_status",
        icon="mdi:receipt-text-check",
        value_fn=lambda d: (d.get("last_invoice") or {}).get("status"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up sensors from the coordinator data."""
    runtime: MpwikRuntime = hass.data[DOMAIN][entry.entry_id]
    coordinator = runtime.coordinator
    submeter_points: list[str] = list(
        entry.options.get(CONF_SUBMETER_POINTS, [])
    )

    entities: list[SensorEntity] = []
    data = coordinator.data or {}
    for kod, payer in data.get("payers", {}).items():
        for description in PAYER_SENSORS:
            entities.append(MpwikPayerSensorEntity(coordinator, kod, description))

        for numer, point in payer.get("points", {}).items():
            is_submeter = numer in submeter_points
            for description in POINT_SENSORS:
                entities.append(
                    MpwikPointSensorEntity(coordinator, kod, numer, description)
                )
            # Deduction/cost sensors only for real billing points.
            if not is_submeter:
                for description in BILLING_SENSORS:
                    entities.append(
                        MpwikPointSensorEntity(coordinator, kod, numer, description)
                    )
                entities.append(
                    MpwikCostSensorEntity(
                        coordinator, runtime, entry.entry_id, kod, numer, "water"
                    )
                )
                entities.append(
                    MpwikCostSensorEntity(
                        coordinator, runtime, entry.entry_id, kod, numer, "sewage"
                    )
                )
                entities.append(
                    MpwikCostSensorEntity(
                        coordinator, runtime, entry.entry_id, kod, numer, "total"
                    )
                )

    async_add_entities(entities)


# -- entities ---------------------------------------------------------------


class MpwikPointSensorEntity(CoordinatorEntity[MpwikCoordinator], SensorEntity):
    """A sensor tied to one network point."""

    _attr_has_entity_name = True
    entity_description: PointSensor

    def __init__(
        self,
        coordinator: MpwikCoordinator,
        payer: str,
        numer: str,
        description: PointSensor,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._payer = payer
        self._numer = numer
        self._attr_unique_id = f"{payer}_{numer}_{description.key}"
        point = self._point() or {}
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"point_{payer}_{numer}")},
            name=point.get("adres") or f"Punkt {numer}",
            manufacturer=MANUFACTURER,
            model="Water meter point",
            via_device=(DOMAIN, f"payer_{payer}"),
        )

    def _point(self) -> dict[str, Any] | None:
        data = self.coordinator.data or {}
        return (
            data.get("payers", {})
            .get(self._payer, {})
            .get("points", {})
            .get(self._numer)
        )

    @property
    def available(self) -> bool:
        return super().available and self._point() is not None

    @property
    def native_value(self) -> Any:
        point = self._point()
        if point is None:
            return None
        return self.entity_description.value_fn(point)


class MpwikCostSensorEntity(CoordinatorEntity[MpwikCoordinator], SensorEntity):
    """Monthly cost computed from billed volume × the configurable rate."""

    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_native_unit_of_measurement = CURRENCY_PLN
    _attr_state_class = SensorStateClass.TOTAL

    _KIND = {
        "water": ("cost_water", "mdi:cash", ("billed_water_m3", "water")),
        "sewage": ("cost_sewage", "mdi:cash", ("billed_sewage_m3", "sewage")),
        "total": ("cost_total", "mdi:cash-multiple", None),
    }

    def __init__(
        self,
        coordinator: MpwikCoordinator,
        runtime: MpwikRuntime,
        entry_id: str,
        payer: str,
        numer: str,
        kind: str,
    ) -> None:
        super().__init__(coordinator)
        self._runtime = runtime
        self._entry_id = entry_id
        self._payer = payer
        self._numer = numer
        self._kind = kind
        translation_key, icon, _ = self._KIND[kind]
        self._attr_translation_key = translation_key
        self._attr_icon = icon
        self._attr_unique_id = f"{payer}_{numer}_{translation_key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"point_{payer}_{numer}")},
        )

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                rates_signal(self._entry_id),
                self._handle_rate_change,
            )
        )

    @callback
    def _handle_rate_change(self) -> None:
        self.async_write_ha_state()

    def _point(self) -> dict[str, Any] | None:
        data = self.coordinator.data or {}
        return (
            data.get("payers", {})
            .get(self._payer, {})
            .get("points", {})
            .get(self._numer)
        )

    @property
    def available(self) -> bool:
        return super().available and self._point() is not None

    @property
    def native_value(self) -> float | None:
        point = self._point()
        if point is None:
            return None
        rates = self._runtime.rates
        if self._kind == "total":
            water = (point.get("billed_water_m3") or 0.0) * rates.get("water", 0.0)
            sewage = (point.get("billed_sewage_m3") or 0.0) * rates.get("sewage", 0.0)
            return round(water + sewage, 2)
        _, _, (volume_key, rate_key) = self._KIND[self._kind]
        volume = point.get(volume_key) or 0.0
        return round(volume * rates.get(rate_key, 0.0), 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        point = self._point() or {}
        rates = self._runtime.rates
        attrs: dict[str, Any] = {"billing_month": point.get("billing_month")}
        if self._kind == "water":
            attrs["rate"] = rates.get("water")
            attrs["volume_m3"] = point.get("billed_water_m3")
        elif self._kind == "sewage":
            attrs["rate"] = rates.get("sewage")
            attrs["volume_m3"] = point.get("billed_sewage_m3")
            attrs["submeter_deducted_m3"] = point.get("submeter_month_usage")
        return attrs


class MpwikPayerSensorEntity(CoordinatorEntity[MpwikCoordinator], SensorEntity):
    """A sensor tied to a payer (account-level finances)."""

    _attr_has_entity_name = True
    entity_description: PayerSensor

    def __init__(
        self,
        coordinator: MpwikCoordinator,
        payer: str,
        description: PayerSensor,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._payer = payer
        self._attr_unique_id = f"{payer}_{description.key}"
        data = self._payer_data() or {}
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"payer_{payer}")},
            name=f"MPWiK {data.get('nazwa') or payer}",
            manufacturer=MANUFACTURER,
            model="eBOK account",
        )

    def _payer_data(self) -> dict[str, Any] | None:
        data = self.coordinator.data or {}
        return data.get("payers", {}).get(self._payer)

    @property
    def available(self) -> bool:
        return super().available and self._payer_data() is not None

    @property
    def native_value(self) -> Any:
        data = self._payer_data()
        if data is None:
            return None
        return self.entity_description.value_fn(data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.key != "last_invoice_amount":
            return None
        data = self._payer_data() or {}
        invoice = data.get("last_invoice") or {}
        return {
            "number": invoice.get("numer"),
            "issued": invoice.get("data_wystawienia"),
            "status": invoice.get("status"),
            "to_pay": invoice.get("do_zaplaty"),
            "remaining": invoice.get("zostalo_do_zaplaty"),
        }
