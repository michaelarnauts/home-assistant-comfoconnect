"""Base entity for the ComfoConnect integration."""

from __future__ import annotations

import re
import unicodedata

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from . import DOMAIN, SIGNAL_COMFOCONNECT_AVAILABILITY, ComfoConnectBridge

ENTITY_ID_TRANSLITERATION = str.maketrans(
    {
        "ä": "ae",
        "Ä": "Ae",
        "ö": "oe",
        "Ö": "Oe",
        "ü": "ue",
        "Ü": "Ue",
        "ß": "ss",
        "ẞ": "SS",
    }
)


def transliterate_entity_id_name(name: str) -> str:
    """Return an ASCII form for entity IDs while leaving the displayed name untouched."""
    name = name.translate(ENTITY_ID_TRANSLITERATION)
    return unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")


def sensor_translation_key_from_name(name: str) -> str:
    """Create a stable translation key from a sensor's English name."""
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


class ComfoConnectEntity(Entity):
    """An entity of the ventilation unit, available while the bridge has a session."""

    _attr_has_entity_name = True

    @property
    def suggested_object_id(self) -> str | None:
        """Return the entity name transliterated for Home Assistant's entity ID."""
        name = super().suggested_object_id
        return None if name is None else transliterate_entity_id_name(name)

    def __init__(self, ccb: ComfoConnectBridge) -> None:
        """Initialize the entity on the ventilation unit's device."""
        self._ccb = ccb
        self._attr_available = ccb.is_available
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, ccb.uuid)})

    async def async_added_to_hass(self) -> None:
        """Follow the bridge's availability."""
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_COMFOCONNECT_AVAILABILITY.format(self._ccb.uuid), self._handle_availability))

    @callback
    def _handle_availability(self, available: bool) -> None:
        """Handle bridge availability changes."""
        self._attr_available = available
        self.async_write_ha_state()
