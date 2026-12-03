"""Asyncio TCP client for the Allen & Heath AHM (MIDI over TCP)."""

from __future__ import annotations

import asyncio
import logging
import random
import socket
from collections.abc import Callable, Iterable

from .protocol import (
    GROUP_INPUT,
    KIND_LEVEL,
    KIND_MUTE,
    KIND_PRESET,
    Message,
    MidiStreamParser,
    build_get_level,
    build_get_mute,
    build_mute,
    build_preset_recall,
    build_set_level,
)

_LOGGER = logging.getLogger(__name__)

CONNECT_TIMEOUT = 10.0
KEEPALIVE_INTERVAL = 30.0
MIN_BACKOFF = 1.0
MAX_BACKOFF = 60.0

# callback(message, local) - local is True for optimistic updates caused by our
# own commands, False for messages received from the unit.
MessageListener = Callable[[Message, bool], None]
ConnectionListener = Callable[[bool], None]


class AhmClient:
    """Persistent, auto-reconnecting connection to one AHM."""

    def __init__(
        self,
        host: str,
        port: int,
        queries: Iterable[tuple[str, int]] = (),
        *,
        keepalive_interval: float = KEEPALIVE_INTERVAL,
        min_backoff: float = MIN_BACKOFF,
        max_backoff: float = MAX_BACKOFF,
    ) -> None:
        self.host = host
        self.port = port
        self.queries = list(queries)  # (group, number) to poll on connect
        self.mutes: dict[tuple[str, int], bool] = {}
        self.levels: dict[tuple[str, int], int] = {}
        self.connected = False
        self._keepalive_interval = keepalive_interval
        self._min_backoff = min_backoff
        self._max_backoff = max_backoff
        self._parser = MidiStreamParser()
        self._writer: asyncio.StreamWriter | None = None
        self._stopping = False
        self._msg_listeners: list[MessageListener] = []
        self._conn_listeners: list[ConnectionListener] = []

    # -- listeners --
    def add_listener(self, cb: MessageListener) -> Callable[[], None]:
        self._msg_listeners.append(cb)
        return lambda: self._msg_listeners.remove(cb)

    def add_connection_listener(self, cb: ConnectionListener) -> Callable[[], None]:
        self._conn_listeners.append(cb)
        return lambda: self._conn_listeners.remove(cb)

    def _emit(self, msg: Message, local: bool) -> None:
        for cb in list(self._msg_listeners):
            try:
                cb(msg, local)
            except Exception:  # noqa: BLE001 - never let a listener kill the loop
                _LOGGER.exception("Error in AHM message listener")

    def _set_connected(self, connected: bool) -> None:
        if self.connected == connected:
            return
        self.connected = connected
        for cb in list(self._conn_listeners):
            try:
                cb(connected)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Error in AHM connection listener")

    # -- lifecycle --
    async def run(self) -> None:
        """Connect and keep reconnecting until stop() / cancellation."""
        backoff = self._min_backoff
        while not self._stopping:
            try:
                await self._session()
                backoff = self._min_backoff  # clean connect+close: retry quickly
            except asyncio.CancelledError:
                raise
            except (OSError, asyncio.TimeoutError, ConnectionError) as err:
                _LOGGER.debug("AHM %s:%s connection problem: %r", self.host, self.port, err)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("Unexpected error in AHM client")
            finally:
                self._set_connected(False)
                await self._close()
            if self._stopping:
                break
            delay = backoff * random.uniform(0.9, 1.1)
            _LOGGER.debug("AHM reconnecting in %.1fs", delay)
            await asyncio.sleep(delay)
            backoff = min(backoff * 2, self._max_backoff)

    async def stop(self) -> None:
        self._stopping = True
        await self._close()

    async def _close(self) -> None:
        writer, self._writer = self._writer, None
        if writer is not None:
            writer.close()
            try:
                await writer.wait_closed()
            except (OSError, asyncio.CancelledError):
                pass

    async def _session(self) -> None:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), CONNECT_TIMEOUT
        )
        self._writer = writer
        sock = writer.get_extra_info("socket")
        if sock is not None:
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
            except OSError:
                pass
        self._parser.reset()
        _LOGGER.debug("AHM connected to %s:%s", self.host, self.port)
        self._set_connected(True)
        await self._initial_query()

        awaiting_heartbeat = False
        while True:
            try:
                data = await asyncio.wait_for(reader.read(1024), self._keepalive_interval)
            except asyncio.TimeoutError:
                if awaiting_heartbeat:
                    raise ConnectionError("no response to keepalive") from None
                # Poll one mute state: the unit always answers.
                await self._write(build_get_mute(GROUP_INPUT, 1))
                awaiting_heartbeat = True
                continue
            if not data:
                raise ConnectionError("connection closed by AHM")
            awaiting_heartbeat = False
            for msg in self._parser.feed(data):
                self._handle(msg)

    async def _initial_query(self) -> None:
        for group, number in self.queries:
            await self._write(build_get_mute(group, number))
            await self._write(build_get_level(group, number))
            await asyncio.sleep(0.005)  # don't flood the unit

    def _handle(self, msg: Message) -> None:
        if msg.kind == KIND_MUTE:
            self.mutes[(msg.group, msg.number)] = bool(msg.value)
        elif msg.kind == KIND_LEVEL:
            self.levels[(msg.group, msg.number)] = int(msg.value)
        elif msg.kind != KIND_PRESET:
            _LOGGER.debug("AHM ignoring %s message: %s", msg.kind, msg)
            return
        self._emit(msg, False)

    # -- sending --
    async def _write(self, data: bytes) -> None:
        writer = self._writer
        if writer is None or not self.connected:
            raise ConnectionError("not connected to AHM")
        writer.write(data)
        await writer.drain()

    async def set_mute(self, group: str, number: int, muted: bool) -> None:
        await self._write(build_mute(group, number, muted))
        self.mutes[(group, number)] = muted
        self._emit(Message(KIND_MUTE, group, number, muted), True)

    async def set_level(self, group: str, number: int, level: int) -> None:
        await self._write(build_set_level(group, number, level))
        self.levels[(group, number)] = level
        self._emit(Message(KIND_LEVEL, group, number, level), True)

    async def recall_preset(self, preset: int) -> None:
        await self._write(build_preset_recall(preset))

    async def query(self, group: str, number: int) -> None:
        """Ask the unit to report mute + level for one channel."""
        await self._write(build_get_mute(group, number))
        await self._write(build_get_level(group, number))
