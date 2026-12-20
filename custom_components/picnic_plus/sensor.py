"""Sensor showing the current Picnic alternatives (with images) for the dashboard."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DOMAIN

SELECTION_KEY = f"{DOMAIN}_selection_sensor"


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    sensor = PicnicSelectionSensor()
    hass.data[SELECTION_KEY] = sensor
    async_add_entities([sensor])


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
