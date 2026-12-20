"""Serve Picnic product images through Home Assistant.

The browser loads ``/api/picnic_plus/bild/<image_id>``; Home Assistant fetches
the picture from Picnic's CDN and caches it, so the dashboard does not depend
on the browser reaching Picnic directly or on the exact CDN file name.
"""

from __future__ import annotations

from collections import OrderedDict
import logging
import re

from aiohttp import ClientError, ClientTimeout, web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

_LOGGER = logging.getLogger(__name__)

IMAGE_PATH = "/api/picnic_plus/bild"
_ID_RE = re.compile(r"^[0-9a-fA-F]{16,128}$")
_HOSTS = ("de", "nl")
_FILES = ("small.webp", "small.png", "tile-small.webp", "medium.webp", "regular.webp")
_CACHE_MAX = 300
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Home Assistant picnic_plus)",
    "Accept": "image/avif,image/webp,image/png,image/*;q=0.8",
}


def image_url(image_id: str | None) -> str | None:
    """Local URL the dashboard uses for a Picnic image id."""
    return f"{IMAGE_PATH}/{image_id}" if image_id else None


def candidate_urls(image_id: str) -> list[str]:
    return [
        f"https://storefront-prod.{host}.picnicinternational.com/static/images/{image_id}/{name}"
        for host in _HOSTS
        for name in _FILES
    ]


class ImageFetcher:
    """Fetch and cache images; remembers which URL pattern works."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._cache: OrderedDict[str, tuple[bytes, str]] = OrderedDict()
        self._good_index: int | None = None

    async def _try(self, url: str) -> tuple[int, bytes | None, str]:
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(
                url, headers=_HEADERS, timeout=ClientTimeout(total=10)
            ) as resp:
                ctype = resp.headers.get("Content-Type", "")
                if resp.status == 200 and ctype.startswith("image/"):
                    return resp.status, await resp.read(), ctype
                return resp.status, None, ctype
        except (ClientError, TimeoutError) as err:
            _LOGGER.debug("Bild %s nicht ladbar: %s", url, err)
            return 0, None, str(err)

    async def check(self, image_id: str) -> list[dict]:
        """Status of every candidate URL (diagnostics)."""
        out = []
        for url in candidate_urls(image_id):
            status, data, ctype = await self._try(url)
            out.append(
                {"url": url, "status": status, "type": ctype, "bytes": len(data or b"")}
            )
        return out

    async def get(self, image_id: str) -> tuple[bytes, str] | None:
        if image_id in self._cache:
            self._cache.move_to_end(image_id)
            return self._cache[image_id]
        urls = candidate_urls(image_id)
        order = list(range(len(urls)))
        if self._good_index is not None:
            order.remove(self._good_index)
            order.insert(0, self._good_index)
        failures = []
        for idx in order:
            status, data, ctype = await self._try(urls[idx])
            if data:
                self._good_index = idx
                self._cache[image_id] = (data, ctype)
                while len(self._cache) > _CACHE_MAX:
                    self._cache.popitem(last=False)
                return data, ctype
            failures.append(f"{status}")
        _LOGGER.warning(
            "Picnic-Bild %s nicht gefunden (Status: %s)", image_id, ", ".join(failures)
        )
        return None


class PicnicImageView(HomeAssistantView):
    """Public, read-only proxy for Picnic product images (ids are validated)."""

    url = IMAGE_PATH + "/{image_id}"
    name = "api:picnic_plus:bild"
    requires_auth = False

    def __init__(self, fetcher: ImageFetcher) -> None:
        self._fetcher = fetcher

    async def get(self, request: web.Request, image_id: str) -> web.Response:
        if not _ID_RE.match(image_id):
            return web.Response(status=400)
        result = await self._fetcher.get(image_id)
        if result is None:
            return web.Response(status=404)
        data, ctype = result
        return web.Response(
            body=data,
            content_type=ctype.split(";")[0],
            headers={"Cache-Control": "public, max-age=604800"},
        )
