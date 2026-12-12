"""Serve the bundled dashboard cards without changing the user's Lovelace resources.

The cards are adapted from tinkerologie/ha-philips-airpurifier (Apache-2.0); the
source and its licence are in frontend/ at the root of this repository.
"""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

FRONTEND_PATH = Path(__file__).parent / "frontend"
FRONTEND_URL_BASE = "/philips_airplus_frontend"
FRONTEND_FILENAME = "philips-airplus-cards.js"
_REGISTERED = f"{DOMAIN}_frontend_registered"


def _bundle_digest() -> str:
    return hashlib.sha256((FRONTEND_PATH / FRONTEND_FILENAME).read_bytes()).hexdigest()[:12]


async def async_register_frontend(hass: HomeAssistant) -> None:
    """Register the card bundle once per Home Assistant run."""
    if hass.data.get(_REGISTERED):
        return
    try:
        digest = await hass.async_add_executor_job(_bundle_digest)
    except OSError:
        _LOGGER.warning("Dashboard card bundle is unreadable; reinstall the integration to restore the cards")
        return
    integration = await async_get_integration(hass, DOMAIN)
    await hass.http.async_register_static_paths(
        [StaticPathConfig(FRONTEND_URL_BASE, str(FRONTEND_PATH), cache_headers=True)]
    )
    add_extra_js_url(hass, f"{FRONTEND_URL_BASE}/{FRONTEND_FILENAME}?v={integration.version}-{digest}")
    hass.data[_REGISTERED] = True
