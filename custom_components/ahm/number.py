"""Fader level numbers (raw 0-127, with a dB attribute)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AhmConfigEntry
from .entity import AhmChannelEntity
from .protocol import KIND_LEVEL, level_to_db


async def async_setup_entry(
    hass: HomeAssistant, entry: AhmConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    runtime = entry.runtime_data
    async_add_entities(
        AhmLevelNumber(entry, runtime.client, group, number)
        for group, number in runtime.channels()
    )


class AhmLevelNumber(AhmChannelEntity, NumberEntity):
    """Fader level. Raw 0 (-inf) to 127 (+10 dB); 105 = 0 dB."""

    _kind = KIND_LEVEL
    _attr_translation_key = "level"
    _attr_icon = "mdi:tune-vertical"
    _attr_native_min_value = 0
    _attr_native_max_value = 127
    _attr_native_step = 1
    _attr_mode = NumberMode.SLIDER

    def __init__(self, entry, client, group: str, number: int) -> None:
        super().__init__(entry, client, group, number)
        self._attr_unique_id = f"{entry.entry_id}_level_{group}_{number}"

    @property
    def native_value(self) -> float | None:
        return self._client.levels.get((self._group, self._number))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        raw = self.native_value
        if raw is None:
            return {}
        # None means -inf. Interpolated between the points in the protocol table.
        return {"level_db": level_to_db(int(raw)), "level_raw": int(raw)}

    async def async_set_native_value(self, value: float) -> None:
        await self._client.set_level(self._group, self._number, int(value))
