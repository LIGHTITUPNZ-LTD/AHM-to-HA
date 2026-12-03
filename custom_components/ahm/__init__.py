"""Allen & Heath AHM integration (MIDI over TCP, local push)."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .client import AhmClient
from .const import (
    CONF_CONTROL_GROUPS,
    CONF_INPUTS,
    CONF_PRESETS,
    CONF_ZONES,
    DEFAULT_CONTROL_GROUPS,
    DEFAULT_INPUTS,
    DEFAULT_PRESETS,
    DEFAULT_ZONES,
    EVENT_AHM,
    SIGNAL_CONNECTION,
    SIGNAL_MESSAGE,
)
from .protocol import (
    GROUP_CONTROL_GROUP,
    GROUP_INPUT,
    GROUP_ZONE,
    KIND_PRESET,
    Message,
    parse_channel_spec,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SWITCH, Platform.NUMBER, Platform.BUTTON]


@dataclass
class AhmRuntimeData:
    """Runtime data stored on the config entry."""

    client: AhmClient
    inputs: list[int] = field(default_factory=list)
    zones: list[int] = field(default_factory=list)
    control_groups: list[int] = field(default_factory=list)
    presets: int = 0

    def channels(self) -> list[tuple[str, int]]:
        """All (group, number) pairs that get mute/level entities."""
        return (
            [(GROUP_INPUT, n) for n in self.inputs]
            + [(GROUP_ZONE, n) for n in self.zones]
            + [(GROUP_CONTROL_GROUP, n) for n in self.control_groups]
        )


type AhmConfigEntry = ConfigEntry[AhmRuntimeData]


async def async_setup_entry(hass: HomeAssistant, entry: AhmConfigEntry) -> bool:
    """Set up an AHM from a config entry."""
    opts = entry.options
    runtime = AhmRuntimeData(
        client=None,  # type: ignore[arg-type]  # set just below
        inputs=parse_channel_spec(opts.get(CONF_INPUTS, DEFAULT_INPUTS), GROUP_INPUT),
        zones=parse_channel_spec(opts.get(CONF_ZONES, DEFAULT_ZONES), GROUP_ZONE),
        control_groups=parse_channel_spec(
            opts.get(CONF_CONTROL_GROUPS, DEFAULT_CONTROL_GROUPS), GROUP_CONTROL_GROUP
        ),
        presets=int(opts.get(CONF_PRESETS, DEFAULT_PRESETS)),
    )
    client = AhmClient(entry.data[CONF_HOST], entry.data[CONF_PORT], runtime.channels())
    runtime.client = client

    msg_signal = SIGNAL_MESSAGE.format(entry.entry_id)
    conn_signal = SIGNAL_CONNECTION.format(entry.entry_id)

    @callback
    def _on_message(msg: Message, local: bool) -> None:
        # Entities always get the update (push, no polling) ...
        async_dispatcher_send(hass, msg_signal, msg)
        # ... but the bus event is only for changes that came from the unit,
        # so e.g. a dummy-mute button press can trigger automations.
        if not local:
            hass.bus.async_fire(
                EVENT_AHM,
                {
                    "type": msg.kind,
                    "group": "preset" if msg.kind == KIND_PRESET else msg.group,
                    "number": msg.number,
                    "value": msg.value,
                },
            )

    @callback
    def _on_connection(connected: bool) -> None:
        _LOGGER.debug("AHM %s %s", client.host, "connected" if connected else "disconnected")
        async_dispatcher_send(hass, conn_signal)

    client.add_listener(_on_message)
    client.add_connection_listener(_on_connection)

    entry.runtime_data = runtime
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    entry.async_create_background_task(hass, client.run(), f"ahm_client_{client.host}")
    return True


async def _async_update_listener(hass: HomeAssistant, entry: AhmConfigEntry) -> None:
    """Reload when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: AhmConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.client.stop()
    return unloaded
