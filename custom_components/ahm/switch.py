"""Mute switches for the AHM (on = muted)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AhmConfigEntry
from .entity import AhmChannelEntity
from .protocol import KIND_MUTE


async def async_setup_entry(
    hass: HomeAssistant, entry: AhmConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    runtime = entry.runtime_data
    async_add_entities(
        AhmMuteSwitch(entry, runtime.client, group, number)
        for group, number in runtime.channels()
    )


class AhmMuteSwitch(AhmChannelEntity, SwitchEntity):
    """Mute of one input / zone / control group. ON means muted."""

    _kind = KIND_MUTE
    _attr_translation_key = "mute"
    _attr_icon = "mdi:volume-mute"

    def __init__(self, entry, client, group: str, number: int) -> None:
        super().__init__(entry, client, group, number)
        self._attr_unique_id = f"{entry.entry_id}_mute_{group}_{number}"

    @property
    def is_on(self) -> bool | None:
        return self._client.mutes.get((self._group, self._number))

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._client.set_mute(self._group, self._number, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._client.set_mute(self._group, self._number, False)
