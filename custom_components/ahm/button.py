"""Preset recall buttons for the AHM."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AhmConfigEntry
from .entity import AhmEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: AhmConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    runtime = entry.runtime_data
    async_add_entities(
        AhmPresetButton(entry, runtime.client, preset)
        for preset in range(1, runtime.presets + 1)
    )


class AhmPresetButton(AhmEntity, ButtonEntity):
    """Recall one preset (1-500)."""

    _attr_translation_key = "preset_recall"
    _attr_icon = "mdi:playlist-play"

    def __init__(self, entry, client, preset: int) -> None:
        super().__init__(entry, client)
        self._preset = preset
        self._attr_unique_id = f"{entry.entry_id}_preset_{preset}"
        self._attr_translation_placeholders = {"preset": str(preset)}

    async def async_press(self) -> None:
        await self._client.recall_preset(self._preset)
