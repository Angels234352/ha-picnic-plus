"""Config flow for Picnic Plus: nothing to enter, it reuses the Picnic login."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import DOMAIN, PICNIC_DOMAIN


class PicnicPlusConfigFlow(ConfigFlow, domain=DOMAIN):
    """Single-step flow."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if not self.hass.config_entries.async_entries(PICNIC_DOMAIN):
            return self.async_abort(reason="picnic_missing")
        if user_input is not None:
            return self.async_create_entry(title="Picnic Plus", data={})
        return self.async_show_form(step_id="user")
