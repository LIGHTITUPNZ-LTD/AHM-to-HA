"""Base entities for the AHM integration."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .client import AhmClient
from .const import DOMAIN, MANUFACTURER, MODEL, SIGNAL_CONNECTION, SIGNAL_MESSAGE
from .protocol import Message

GROUP_LABELS = {
    "input": "Input",
    "zone": "Zone",
    "control_group": "Control group",
    "room": "Room",
}


class AhmEntity(Entity):
    """Common base: device info, availability follows the TCP connection."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry, client: AhmClient) -> None:
        self._client = client
        self._entry_id = entry.entry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer=MANUFACTURER,
            model=MODEL,
        )

    @property
    def available(self) -> bool:
        return self._client.connected

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_CONNECTION.format(self._entry_id), self._handle_connection
            )
        )

    @callback
    def _handle_connection(self) -> None:
        self.async_write_ha_state()


class AhmChannelEntity(AhmEntity):
    """An entity tied to one (group, number) and one message kind."""

    _kind: str

    def __init__(self, entry, client: AhmClient, group: str, number: int) -> None:
        super().__init__(entry, client)
        self._group = group
        self._number = number
        self._attr_translation_placeholders = {
            "channel": f"{GROUP_LABELS[group]} {number}"
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_MESSAGE.format(self._entry_id), self._handle_message
            )
        )

    @callback
    def _handle_message(self, msg: Message) -> None:
        if msg.kind == self._kind and msg.group == self._group and msg.number == self._number:
            self.async_write_ha_state()
