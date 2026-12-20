"""Sensor showing the current Picnic alternatives (with images) for the dashboard."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from .const import DOMAIN

SELECTION_KEY = f"{DOMAIN}_selection_sensor"
ORDERS_KEY = f"{DOMAIN}_orders_sensor"
ORDERS_INTERVAL = timedelta(minutes=15)

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    sensor = PicnicSelectionSensor()
    hass.data[SELECTION_KEY] = sensor
    orders = OpenOrdersSensor(hass)
    hass.data[ORDERS_KEY] = orders
    async_add_entities([sensor, orders])


class PicnicSelectionSensor(SensorEntity):
    """State: the search term; attribute ``products``: the current hits."""

    _attr_name = "Picnic Auswahl"
    _attr_unique_id = "picnic_plus_auswahl"
    _attr_icon = "mdi:image-search"
    _attr_should_poll = False

    def __init__(self) -> None:
        self._term = "–"
        self._products: list[dict[str, Any]] = []
        self._updated: str | None = None

    @property
    def native_value(self) -> str:
        return self._term[:250]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"products": self._products, "updated": self._updated}

    @callback
    def publish(self, term: str, products: list[dict[str, Any]]) -> None:
        self._term = term or "–"
        self._products = products
        self._updated = dt_util.now().isoformat()
        self.async_write_ha_state()


class OpenOrdersSensor(SensorEntity):
    """State: number of open grocery orders; attribute ``orders`` with items."""

    _attr_name = "Offene Bestellungen"
    _attr_unique_id = "picnic_plus_offene_bestellungen"
    _attr_icon = "mdi:truck-delivery-outline"
    _attr_should_poll = False

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._orders: list[dict[str, Any]] = []
        self._updated: str | None = None
        self._error: str | None = None
        self._category_cache: dict[str, str] = {}

    @property
    def native_value(self) -> int:
        return len(self._orders)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"orders": self._orders, "updated": self._updated, "error": self._error}

    async def async_added_to_hass(self) -> None:
        from .bestellungen import PARCEL_LIST  # noqa: PLC0415

        async def _refresh(*_: Any) -> None:
            await self.async_refresh()

        self.async_on_remove(
            async_track_time_interval(self.hass, _refresh, ORDERS_INTERVAL)
        )
        self.async_on_remove(
            async_track_state_change_event(self.hass, [PARCEL_LIST], _refresh)
        )
        self.hass.async_create_task(self.async_refresh())

    async def async_refresh(self) -> None:
        from . import _picnic_client  # noqa: PLC0415
        from .bestellungen import fetch_parcel_orders, fetch_picnic_open  # noqa: PLC0415

        orders: list[dict[str, Any]] = []
        errors = []
        try:
            client = _picnic_client(self.hass)
            orders += await self.hass.async_add_executor_job(
                fetch_picnic_open, client, self._category_cache
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Offene Picnic-Bestellungen nicht lesbar: %s", err)
            errors.append(f"Picnic: {err}")
        try:
            orders += await fetch_parcel_orders(self.hass)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Paketliste nicht lesbar: %s", err)
            errors.append(f"Pakete: {err}")
        orders.sort(key=lambda o: (o.get("date") or "9999", o.get("window") or ""))
        self._orders = orders
        self._error = "; ".join(errors) or None
        self._updated = dt_util.now().isoformat()
        self.async_write_ha_state()
