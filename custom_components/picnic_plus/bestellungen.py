"""Open grocery orders (Picnic via API, Flaschenpost from the parcel list)."""

from __future__ import annotations

import logging
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .bilder import image_url
from .kategorien import SONSTIGES, categorize, category_rank

_LOGGER = logging.getLogger(__name__)

PARCEL_LIST = "todo.pakete"
OTHER_SHOPS = ("Flaschenpost",)
_MAX_CATEGORY_LOOKUPS = 15


def _local(ts: str | None):
    if not ts:
        return None
    parsed = dt_util.parse_datetime(ts)
    return dt_util.as_local(parsed) if parsed else None


def _sort(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(items, key=lambda i: (category_rank(i["category"]), i["name"].lower()))


def fetch_picnic_open(client, category_cache: dict[str, str]) -> list[dict[str, Any]]:
    """Blocking: Picnic deliveries that are not delivered yet, with line items."""
    from . import _euro, _g, _items, _line_quantity  # noqa: PLC0415

    orders: list[dict[str, Any]] = []
    lookups = 0
    for summary in client.get_current_deliveries():
        delivery_id = _g(summary, "delivery_id") or _g(summary, "id")
        if not delivery_id:
            continue
        delivery = client.get_delivery(delivery_id)
        slot = _g(delivery, "slot") or _g(summary, "slot")
        start = _local(_g(slot, "window_start"))
        end = _local(_g(slot, "window_end"))
        total = 0
        items: list[dict[str, Any]] = []
        for order in _g(delivery, "orders", []) or []:
            total += _g(order, "checkout_total_price") or _g(order, "total_price") or 0
            for line in _items(order):
                for article in _items(line):
                    pid = _g(article, "id")
                    if not pid:
                        continue
                    name = _g(article, "name") or "?"
                    category = categorize(name)
                    if category == SONSTIGES:
                        if pid not in category_cache and lookups < _MAX_CATEGORY_LOOKUPS:
                            lookups += 1
                            try:
                                art = client.get_article(pid, add_category=True)
                                cat = _g(art, "category")
                                category_cache[pid] = categorize(_g(cat, "name") or "")
                            except Exception as err:  # noqa: BLE001
                                _LOGGER.debug("Kategorie für %s unbekannt: %s", pid, err)
                                category_cache[pid] = SONSTIGES
                        category = category_cache.get(pid, SONSTIGES)
                    images = _g(article, "image_ids", []) or []
                    items.append(
                        {
                            "name": name,
                            "amount": _line_quantity(line, article),
                            "unit": _g(article, "unit_quantity") or "",
                            "category": category,
                            "image_url": image_url(images[0]) if images else None,
                        }
                    )
        orders.append(
            {
                "shop": "Picnic",
                "id": delivery_id,
                "date": start.date().isoformat() if start else None,
                "window": f"{start:%H:%M}–{end:%H:%M}" if start and end else "",
                "status": _g(delivery, "status") or _g(summary, "status") or "",
                "total": f"{_euro(total)} €" if total else "",
                "items": _sort(items),
            }
        )
    return orders


_AMOUNT = re.compile(r"^\s*(\d+)\s*[x×]\s*(.+)$")


def _field(description: str, key: str) -> str:
    for line in (description or "").splitlines():
        if line.startswith(key + ":"):
            return line[len(key) + 1 :].strip()
    return ""


async def fetch_parcel_orders(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Open orders of other grocery shops, parsed from the parcel list."""
    if hass.states.get(PARCEL_LIST) is None:
        return []
    resp = await hass.services.async_call(
        "todo",
        "get_items",
        {"status": ["needs_action"]},
        target={"entity_id": PARCEL_LIST},
        blocking=True,
        return_response=True,
    )
    orders: list[dict[str, Any]] = []
    for item in (resp or {}).get(PARCEL_LIST, {}).get("items", []):
        desc = item.get("description") or ""
        shop = _field(desc, "Shop")
        if shop not in OTHER_SHOPS:
            continue
        items = []
        for part in _field(desc, "Artikel").split(";"):
            part = part.strip()
            if not part:
                continue
            m = _AMOUNT.match(part)
            amount, name = (int(m.group(1)), m.group(2).strip()) if m else (1, part)
            items.append(
                {
                    "name": name,
                    "amount": amount,
                    "unit": "",
                    "category": categorize(name),
                    "image_url": None,
                }
            )
        ort = _field(desc, "Ort")
        window = re.search(r"(\d{1,2}:\d{2}\s*[–-]\s*\d{1,2}:\d{2})", ort)
        total = re.search(r"(\d+,\d{2}\s*€)", ort)
        orders.append(
            {
                "shop": shop,
                "id": _field(desc, "Bestellung"),
                "date": item.get("due") or _field(desc, "Erwartet") or None,
                "window": window.group(1).replace(" ", "") if window else "",
                "status": _field(desc, "Status"),
                "total": total.group(1) if total else "",
                "items": _sort(items),
            }
        )
    return orders
