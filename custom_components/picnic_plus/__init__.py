"""Picnic Plus: search, order history and re-ordering for the Picnic integration.

Reuses the API client of Home Assistant's built-in Picnic integration, so no
extra login is needed.
"""

from __future__ import annotations

import logging
import re
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .bilder import ImageFetcher, PicnicImageView, image_url
from .sensor import ORDERS_KEY, SELECTION_KEY
from .const import (
    DEFAULT_ALTERNATIVES,
    DEFAULT_DELIVERIES,
    DEFAULT_HISTORY_LIST,
    DOMAIN,
    PICNIC_DOMAIN,
    SHOP,
    STORAGE_KEY,
    STORAGE_VERSION,
)
from .zeitlimit import ensure_timeout

_LOGGER = logging.getLogger(__name__)

PLATFORMS = ["sensor"]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

SERVICE_SEARCH = "search"
SERVICE_SYNC_HISTORY = "sync_history"
SERVICE_REORDER = "reorder"
SERVICE_ADD_PRODUCT = "add_product"
SERVICE_HISTORY = "history"
SERVICE_IMAGE_CHECK = "image_check"
SERVICE_REFRESH_ORDERS = "refresh_orders"
IMAGE_CHECK_SCHEMA = vol.Schema({vol.Required("image_id"): cv.string})

SEARCH_SCHEMA = vol.Schema(
    {
        vol.Required("term"): cv.string,
        vol.Optional("limit", default=10): vol.All(vol.Coerce(int), vol.Range(1, 50)),
        vol.Optional("publish", default=False): cv.boolean,
    }
)
SYNC_SCHEMA = vol.Schema(
    {
        vol.Optional("deliveries", default=DEFAULT_DELIVERIES): vol.All(
            vol.Coerce(int), vol.Range(1, 200)
        ),
        vol.Optional("todo_entity", default=DEFAULT_HISTORY_LIST): cv.entity_id,
        vol.Optional("write_todo", default=True): cv.boolean,
        vol.Optional("rebuild", default=False): cv.boolean,
    }
)
REORDER_SCHEMA = vol.Schema(
    {
        vol.Required("keyword"): cv.string,
        vol.Optional("amount", default=1): vol.All(vol.Coerce(int), vol.Range(1, 50)),
        vol.Optional("add_to_cart", default=True): cv.boolean,
        vol.Optional("alternatives", default=DEFAULT_ALTERNATIVES): vol.All(
            vol.Coerce(int), vol.Range(0, 20)
        ),
    }
)
ADD_SCHEMA = vol.Schema(
    {
        vol.Required("product_id"): cv.string,
        vol.Optional("amount", default=1): vol.All(vol.Coerce(int), vol.Range(1, 50)),
    }
)
HISTORY_SCHEMA = vol.Schema({vol.Optional("keyword", default=""): cv.string})


# --------------------------------------------------------------------------- #
# Helpers that work with both the pydantic models (python-picnic-api2 >= 2)
# and the plain dicts of older library versions.
# --------------------------------------------------------------------------- #
def _g(obj: Any, key: str, default: Any = None) -> Any:
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _items(obj: Any) -> list:
    if isinstance(obj, dict) and "items" in obj:
        return obj["items"] or []
    if isinstance(obj, list):
        return obj
    return _g(obj, "items", []) or []


def _euro(cents: int | None) -> str:
    if cents is None:
        return ""
    return f"{cents / 100:.2f}".replace(".", ",")


def _norm(text: str) -> str:
    text = text.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(a, b)
    return re.sub(r"[^a-z0-9%,. ]+", " ", text).strip()


_UNIT = r"(?:g|gr|kg|ml|l|ltr|liter|st(?:ü|ue)ck|stk|pck|packung|dose|dosen|glas|gläser|bund|netz)"


def clean_term(text: str) -> dict[str, Any]:
    """Turn a human shopping-list entry into a search keyword.

    "Cashews 100 g" -> "Cashews", "Forelle (1, ungeschuppt)" -> "Forelle".
    Entries naming several products ("Reis oder Quinoa", "Essig, Lorbeer")
    are flagged ``unclear``; ``parts`` then holds each product on its own.
    """
    raw = text.strip()
    rest = re.sub(r"^[0-9]+ *[x×]? +", "", raw)
    rest = re.sub(r"\([^)]*\)", " ", rest)
    # Quantities first, so "0,5 l" does not count as a list separator.
    rest = re.sub(r"\bca\.? *(?=[0-9])", " ", rest, flags=re.I)
    rest = re.sub(rf"\b[0-9]+(?:[.,][0-9]+)? *{_UNIT}\b\.?", " ", rest, flags=re.I)
    rest = re.sub(r"\b[0-9]+ *sorten\b", " ", rest, flags=re.I)
    rest = re.sub(r"\b(?:falls|wenn) nicht (?:da|vorhanden)\b", " ", rest, flags=re.I)

    def _tidy(part: str) -> str:
        return re.sub(r"\s+", " ", part).strip(" -–.")

    parts = [
        p
        for p in (_tidy(x) for x in re.split(r"\boder\b|,|;|/|\bbzw\.?", rest, flags=re.I))
        if p
    ]
    unclear = len(parts) > 1
    keyword = parts[0] if parts else _tidy(rest)
    return {"keyword": keyword or raw, "unclear": unclear, "parts": parts or [raw]}


def _line_quantity(line: Any, article: Any) -> int:
    for dec in _g(article, "decorators", []) or []:
        if _g(dec, "type") == "QUANTITY" and _g(dec, "quantity"):
            return int(_g(dec, "quantity"))
    return 1


def _picnic_client(hass: HomeAssistant):
    entries: list[ConfigEntry] = [
        e
        for e in hass.config_entries.async_entries(PICNIC_DOMAIN)
        if e.state is ConfigEntryState.LOADED
    ]
    if not entries:
        raise HomeAssistantError(
            "Die Picnic-Integration ist nicht geladen. Bitte zuerst Picnic einrichten."
        )
    runtime = entries[0].runtime_data
    client = _g(runtime, "picnic_api_client")
    if client is None:
        raise HomeAssistantError("Picnic-API-Client nicht gefunden.")
    ensure_timeout(client)
    return client


def _product_dict(item: Any) -> dict[str, Any]:
    price = _g(item, "display_price")
    if price is None:
        price = _g(item, "price")
    image_id = _g(item, "image_id")
    return {
        "id": _g(item, "id"),
        "name": _g(item, "name"),
        "image_id": image_id,
        "image_url": image_url(image_id),
        "unit_quantity": _g(item, "unit_quantity"),
        "price": price,
        "price_text": f"{_euro(price)} €" if price is not None else "",
    }


# --------------------------------------------------------------------------- #
# Blocking API work (runs in the executor)
# --------------------------------------------------------------------------- #
def _search(client, term: str, limit: int) -> list[dict[str, Any]]:
    result = client.search(term)
    found: list[dict[str, Any]] = []
    # Library 2.x: SearchResult with .items. Older: list of groups with "items".
    groups = [result] if not isinstance(result, list) else result
    for group in groups:
        for item in _items(group):
            if not _g(item, "id") or not _g(item, "name"):
                continue
            found.append(_product_dict(item))
            if len(found) >= limit:
                return found
    return found


def _fetch_deliveries(client, limit: int, known: set[str]) -> list[dict[str, Any]]:
    """Return line items of completed deliveries that are not yet known."""
    summaries = client.get_deliveries()
    done = [s for s in summaries if _g(s, "status") == "COMPLETED"][:limit]
    out: list[dict[str, Any]] = []
    for summary in done:
        delivery_id = _g(summary, "delivery_id") or _g(summary, "id")
        if not delivery_id or delivery_id in known:
            continue
        delivery = client.get_delivery(delivery_id)
        slot = _g(delivery, "slot") or _g(summary, "slot")
        date = (_g(slot, "window_start") or _g(delivery, "creation_time") or "")[:10]
        lines: list[dict[str, Any]] = []
        for order in _g(delivery, "orders", []) or []:
            for line in _items(order):
                for article in _items(line):
                    if not _g(article, "id"):
                        continue
                    count = _line_quantity(line, article)
                    # The article's own "price" is not reliable in delivery
                    # payloads; the line total divided by the count is.
                    line_price = _g(line, "display_price") or _g(line, "price")
                    price = round(line_price / count) if line_price else None
                    lines.append(
                        {
                            "id": _g(article, "id"),
                            "name": _g(article, "name") or "?",
                            "unit_quantity": _g(article, "unit_quantity") or "",
                            "price": price,
                            "count": count,
                        }
                    )
        out.append({"delivery_id": delivery_id, "date": date, "lines": lines})
    return out


def _cart_has(cart: Any, product_id: str) -> bool:
    for line in _items(cart):
        for article in _items(line):
            if _g(article, "id") == product_id:
                return True
    return False


def _is_available(client, product_id: str) -> bool | None:
    """True/False if Picnic says so, None when it cannot be determined."""
    try:
        article = client.get_article(product_id)
    except Exception:  # noqa: BLE001 - parser errors are not fatal here
        return None
    return article is not None


def _add(client, product_id: str, amount: int) -> bool:
    cart = client.add_product(product_id, amount)
    return _cart_has(cart, product_id)


# --------------------------------------------------------------------------- #
# History store
# --------------------------------------------------------------------------- #
class History:
    """Persists the products ordered at Picnic."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._store: Store = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self.data: dict[str, Any] = {"deliveries": [], "products": {}}

    async def async_load(self) -> None:
        if stored := await self._store.async_load():
            self.data = stored

    async def async_save(self) -> None:
        await self._store.async_save(self.data)

    @property
    def products(self) -> dict[str, dict[str, Any]]:
        return self.data["products"]

    def add_delivery(self, delivery: dict[str, Any]) -> list[str]:
        if delivery["delivery_id"] in self.data["deliveries"]:
            return []
        self.data["deliveries"].append(delivery["delivery_id"])
        changed: list[str] = []
        for line in delivery["lines"]:
            prod = self.products.setdefault(
                line["id"],
                {"id": line["id"], "orders": 0, "deliveries": [], "last": ""},
            )
            prod["name"] = line["name"]
            prod["unit_quantity"] = line["unit_quantity"]
            if line["price"] is not None:
                prod["price"] = line["price"]
            if delivery["delivery_id"] not in prod["deliveries"]:
                prod["orders"] += 1
                prod["deliveries"] = (prod["deliveries"] + [delivery["delivery_id"]])[-10:]
            if delivery["date"] >= prod.get("last", ""):
                prod["last"] = delivery["date"]
                prod["last_count"] = line["count"]
            if line["id"] not in changed:
                changed.append(line["id"])
        return changed

    def find(self, keyword: str) -> list[dict[str, Any]]:
        """Products matching every word, best match first.

        German compounds carry their meaning in the last part, so a name
        token that *ends* with the keyword ("Vollmilch", "H-Milch") scores
        higher than one that only starts with it ("Milchreis").
        """
        words = _norm(keyword).split()
        if not words:
            return []
        scored: list[tuple[float, dict[str, Any]]] = []
        for prod in self.products.values():
            tokens = _norm(prod.get("name", "")).split()
            total = 0.0
            for word in words:
                best = 0.0
                for tok in tokens:
                    if len(word) <= 2:
                        # Short words ("L", "XL", "S") are sizes: exact match only.
                        if tok.strip(".") == word:
                            best = 3.0
                        continue
                    if tok == word or tok.endswith(word):
                        best = max(best, 3.0)
                    elif tok.startswith(word):
                        best = max(best, 1.0)
                    elif word in tok:
                        best = max(best, 0.5)
                if not best:
                    break
                total += best
            else:
                scored.append((total, prod))
        scored.sort(
            key=lambda sp: (sp[0], sp[1].get("last", ""), sp[1].get("orders", 0)),
            reverse=True,
        )
        return [prod for _, prod in scored]


def _description(prod: dict[str, Any]) -> str:
    lines = [
        f"Shop: {SHOP}",
        f"Produkt-ID: {prod['id']}",
        f"Packung: {prod.get('unit_quantity') or '-'}",
        f"Preis: {_euro(prod.get('price'))} €",
        f"Zuletzt: {prod.get('last', '')} ({prod.get('last_count', 1)}×)",
        f"Bestellungen: {prod.get('orders', 0)}",
    ]
    return "\n".join(lines)


async def _write_todo(
    hass: HomeAssistant, entity_id: str, products: list[dict[str, Any]]
) -> int:
    if not products:
        return 0
    resp = await hass.services.async_call(
        "todo",
        "get_items",
        {"entity_id": entity_id, "status": ["needs_action", "completed"]},
        blocking=True,
        return_response=True,
    )
    existing = (resp or {}).get(entity_id, {}).get("items", [])
    by_id: dict[str, dict[str, Any]] = {}
    for item in existing:
        desc = item.get("description") or ""
        if f"Shop: {SHOP}" in desc and (m := re.search(r"Produkt-ID: (\S+)", desc)):
            by_id[m.group(1)] = item
    written = 0
    for prod in products:
        summary = prod["name"]
        desc = _description(prod)
        if item := by_id.get(prod["id"]):
            if item.get("description") == desc and item.get("summary") == summary:
                continue
            await hass.services.async_call(
                "todo",
                "update_item",
                {
                    "entity_id": entity_id,
                    "item": item["uid"],
                    "rename": summary,
                    "description": desc,
                },
                blocking=True,
            )
        else:
            await hass.services.async_call(
                "todo",
                "add_item",
                {"entity_id": entity_id, "item": summary, "description": desc},
                blocking=True,
            )
        written += 1
    return written


# --------------------------------------------------------------------------- #
# Setup
# --------------------------------------------------------------------------- #
async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    history = History(hass)
    await history.async_load()
    hass.data[DOMAIN] = history
    fetcher = ImageFetcher(hass)
    hass.http.register_view(PicnicImageView(fetcher))

    async def handle_refresh_orders(call: ServiceCall) -> ServiceResponse:
        sensor = hass.data.get(ORDERS_KEY)
        if sensor is None:
            raise HomeAssistantError("Sensor 'Offene Bestellungen' ist nicht geladen.")
        await sensor.async_refresh()
        return {"orders": sensor.extra_state_attributes["orders"]}

    async def handle_image_check(call: ServiceCall) -> ServiceResponse:
        return {"results": await fetcher.check(call.data["image_id"])}

    async def _search_clean(client, term: str, limit: int) -> list[dict[str, Any]]:
        """Search the cleaned term; for an unclear entry, every part in turn."""
        cleaned = clean_term(term)
        terms = cleaned["parts"] if cleaned["unclear"] else [cleaned["keyword"]]
        per_term = max(2, -(-limit // len(terms)))
        found: list[dict[str, Any]] = []
        seen: set[str] = set()
        for t in terms:
            for prod in await hass.async_add_executor_job(_search, client, t, per_term):
                if prod["id"] not in seen:
                    seen.add(prod["id"])
                    found.append(prod)
        return found[:limit]

    async def handle_search(call: ServiceCall) -> ServiceResponse:
        client = _picnic_client(hass)
        products = await _search_clean(client, call.data["term"], call.data["limit"])
        cleaned = clean_term(call.data["term"])
        if call.data["publish"] and (sensor := hass.data.get(SELECTION_KEY)):
            sensor.publish(call.data["term"], products)
        return {
            "term": call.data["term"],
            "keyword": cleaned["keyword"],
            "unclear": cleaned["unclear"],
            "parts": cleaned["parts"],
            "products": products,
        }

    async def handle_sync(call: ServiceCall) -> ServiceResponse:
        client = _picnic_client(hass)
        if call.data["rebuild"]:
            history.data = {"deliveries": [], "products": {}}
        known = set(history.data["deliveries"])
        deliveries = await hass.async_add_executor_job(
            _fetch_deliveries, client, call.data["deliveries"], known
        )
        changed: list[str] = []
        for delivery in sorted(deliveries, key=lambda d: d["date"]):
            for pid in history.add_delivery(delivery):
                if pid not in changed:
                    changed.append(pid)
        await history.async_save()
        written = 0
        if call.data["write_todo"] and changed:
            written = await _write_todo(
                hass,
                call.data["todo_entity"],
                [history.products[p] for p in changed],
            )
        return {
            "new_deliveries": len(deliveries),
            "changed_products": len(changed),
            "todo_written": written,
            "known_products": len(history.products),
        }

    async def handle_history(call: ServiceCall) -> ServiceResponse:
        keyword = call.data["keyword"]
        products = (
            history.find(keyword)
            if keyword
            else sorted(
                history.products.values(), key=lambda p: p.get("last", ""), reverse=True
            )
        )
        return {"products": products}

    async def handle_add(call: ServiceCall) -> ServiceResponse:
        client = _picnic_client(hass)
        ok = await hass.async_add_executor_job(
            _add, client, call.data["product_id"], call.data["amount"]
        )
        return {"added": ok, "product_id": call.data["product_id"]}

    async def handle_reorder(call: ServiceCall) -> ServiceResponse:
        client = _picnic_client(hass)
        original: str = call.data["keyword"]
        cleaned = clean_term(original)
        keyword: str = cleaned["keyword"]
        amount: int = call.data["amount"]
        n_alt: int = call.data["alternatives"]

        async def alternatives(exclude: str | None) -> list[dict[str, Any]]:
            if not n_alt:
                return []
            found = await _search_clean(client, original, n_alt + 1)
            return [p for p in found if p["id"] != exclude][:n_alt]

        if cleaned["unclear"]:
            return {
                "status": "unclear",
                "keyword": keyword,
                "parts": cleaned["parts"],
                "message": f"„{original}“ nennt mehrere Produkte – bitte aufteilen oder eins wählen.",
                "alternatives": await alternatives(None),
            }

        hits = history.find(keyword)
        if not hits:
            return {
                "status": "not_in_history",
                "keyword": keyword,
                "message": f"„{keyword}“ wurde bei Picnic noch nicht bestellt.",
                "alternatives": await alternatives(None),
            }

        product = hits[0]
        available = await hass.async_add_executor_job(
            _is_available, client, product["id"]
        )
        if available is False:
            return {
                "status": "unavailable",
                "keyword": keyword,
                "product": product,
                "message": f"{product['name']} gibt es bei Picnic nicht mehr.",
                "alternatives": await alternatives(product["id"]),
            }

        added = False
        if call.data["add_to_cart"]:
            try:
                added = await hass.async_add_executor_job(
                    _add, client, product["id"], amount
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Picnic add_product failed: %s", err)
            if not added:
                return {
                    "status": "unavailable",
                    "keyword": keyword,
                    "product": product,
                    "message": f"{product['name']} konnte nicht in den Warenkorb gelegt werden.",
                    "alternatives": await alternatives(product["id"]),
                }
        return {
            "status": "added" if added else "found",
            "keyword": keyword,
            "product": product,
            "amount": amount,
            "message": f"{amount}× {product['name']} ({product.get('unit_quantity') or ''})"
            + (" in den Picnic-Warenkorb gelegt." if added else " gefunden."),
            "other_matches": hits[1:4],
        }

    hass.services.async_register(
        DOMAIN, SERVICE_SEARCH, handle_search, SEARCH_SCHEMA, SupportsResponse.ONLY
    )
    hass.services.async_register(
        DOMAIN, SERVICE_SYNC_HISTORY, handle_sync, SYNC_SCHEMA, SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN, SERVICE_HISTORY, handle_history, HISTORY_SCHEMA, SupportsResponse.ONLY
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_IMAGE_CHECK,
        handle_image_check,
        IMAGE_CHECK_SCHEMA,
        SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_REFRESH_ORDERS,
        handle_refresh_orders,
        vol.Schema({}),
        SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_ADD_PRODUCT, handle_add, ADD_SCHEMA, SupportsResponse.OPTIONAL
    )
    hass.services.async_register(
        DOMAIN, SERVICE_REORDER, handle_reorder, REORDER_SCHEMA, SupportsResponse.OPTIONAL
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.data.pop(SELECTION_KEY, None)
    hass.data.pop(ORDERS_KEY, None)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
