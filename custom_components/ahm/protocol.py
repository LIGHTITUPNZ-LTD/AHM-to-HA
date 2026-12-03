"""Pure-Python helpers for the Allen & Heath AHM TCP/IP protocol (v1.5).

No Home Assistant imports here so the module can be unit-tested stand-alone.

The protocol is plain MIDI bytes over TCP (port 51325, or 51327 with TLS).
"""

from __future__ import annotations

from typing import NamedTuple

# --- Groups ---------------------------------------------------------------
GROUP_INPUT = "input"
GROUP_ZONE = "zone"
GROUP_CONTROL_GROUP = "control_group"
GROUP_ROOM = "room"

# Group -> MIDI channel N
GROUP_TO_N: dict[str, int] = {
    GROUP_INPUT: 0,
    GROUP_ZONE: 1,
    GROUP_CONTROL_GROUP: 2,
    GROUP_ROOM: 3,
}
N_TO_GROUP: dict[int, str] = {v: k for k, v in GROUP_TO_N.items()}

# Group -> number of channels (1-based user numbering)
GROUP_SIZE: dict[str, int] = {
    GROUP_INPUT: 64,  # CH 00-3F
    GROUP_ZONE: 64,  # CH 00-3F
    GROUP_CONTROL_GROUP: 32,  # CH 00-1F
    GROUP_ROOM: 16,  # CH 00-0F
}

# --- Message constants ----------------------------------------------------
SYSEX_HEADER = bytes([0xF0, 0x00, 0x00, 0x1A, 0x50, 0x12, 0x01, 0x00])
NRPN_LEVEL_PARAM = 0x17
MAX_PRESET = 500

# Message kinds produced by the parser
KIND_MUTE = "mute"
KIND_LEVEL = "level"
KIND_PRESET = "preset"
KIND_NRPN = "nrpn"  # any other NRPN parameter (trim, gain, pad, ...)
KIND_SYSEX = "sysex"

_MAX_SYSEX_LEN = 4096


class Message(NamedTuple):
    """A decoded message from the AHM.

    kind    one of the KIND_* constants
    group   input/zone/control_group/room, or None (preset, sysex)
    number  1-based channel number (or preset number for presets)
    value   mute: bool (True = muted); level/nrpn/preset: int; sysex: bytes
    param   NRPN parameter id (only for KIND_NRPN)
    """

    kind: str
    group: str | None
    number: int
    value: bool | int | bytes
    param: int | None = None


# --- Level table (AHM TCP/IP Protocol v1.5, "Channel Level") ----------------
# (raw LV, dBu).  LV 00 = -inf.  Values between published points are linearly
# interpolated (the table is 11 steps per 5 dB, i.e. 2.2 steps/dB).
LEVEL_TABLE: tuple[tuple[int, float], ...] = (
    (127, 10.0),
    (116, 5.0),
    (105, 0.0),
    (94, -5.0),
    (83, -10.0),
    (72, -15.0),
    (61, -20.0),
    (50, -25.0),
    (39, -30.0),
    (28, -35.0),
    (17, -40.0),
    (6, -45.0),
    (1, -48.0),
)


def level_to_db(raw: int) -> float | None:
    """Convert raw level 0-127 to dB. Returns None for -inf (raw 0)."""
    if raw <= 0:
        return None
    raw = min(raw, 127)
    for (hi_raw, hi_db), (lo_raw, lo_db) in zip(LEVEL_TABLE, LEVEL_TABLE[1:]):
        if lo_raw <= raw <= hi_raw:
            frac = (raw - lo_raw) / (hi_raw - lo_raw)
            return round(lo_db + frac * (hi_db - lo_db), 1)
    return -48.0  # pragma: no cover - unreachable (raw >= 1 is covered)


def db_to_level(db: float | None) -> int:
    """Convert dB to the nearest raw level (None or <= -48 dB handled)."""
    if db is None:
        return 0
    if db >= 10.0:
        return 127
    if db <= -48.0:
        return 1 if db > -50.0 else 0
    for (hi_raw, hi_db), (lo_raw, lo_db) in zip(LEVEL_TABLE, LEVEL_TABLE[1:]):
        if lo_db <= db <= hi_db:
            frac = (db - lo_db) / (hi_db - lo_db)
            return round(lo_raw + frac * (hi_raw - lo_raw))
    return 0  # pragma: no cover


# --- Channel specs ("1-8, 12, 32") -----------------------------------------
def parse_channel_spec(text: str | None, group: str) -> list[int]:
    """Parse '1-8, 12' into a sorted unique list of 1-based channel numbers.

    Raises ValueError on bad syntax or numbers outside the group's range.
    """
    if text is None or not str(text).strip():
        return []
    size = GROUP_SIZE[group]
    result: set[int] = set()
    for part in str(text).split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            lo_s, _, hi_s = part.partition("-")
            lo, hi = int(lo_s.strip()), int(hi_s.strip())
            if lo > hi:
                raise ValueError(f"bad range {part}")
            nums = range(lo, hi + 1)
        else:
            nums = [int(part)]
        for n in nums:
            if not 1 <= n <= size:
                raise ValueError(f"{group} {n} out of range 1-{size}")
            result.add(n)
    return sorted(result)


# --- Message builders -------------------------------------------------------
def _ch(group: str, number: int) -> tuple[int, int]:
    n = GROUP_TO_N[group]
    if not 1 <= number <= GROUP_SIZE[group]:
        raise ValueError(f"{group} {number} out of range")
    return n, number - 1


def build_mute(group: str, number: int, muted: bool) -> bytes:
    """9N CH 7F 9N CH 00 (mute on) / 9N CH 3F 9N CH 00 (mute off)."""
    n, ch = _ch(group, number)
    return bytes([0x90 | n, ch, 0x7F if muted else 0x3F, 0x90 | n, ch, 0x00])


def build_set_level(group: str, number: int, level: int) -> bytes:
    """BN 63 CH BN 62 17 BN 06 LV."""
    n, ch = _ch(group, number)
    if not 0 <= level <= 127:
        raise ValueError("level must be 0-127")
    b = 0xB0 | n
    return bytes([b, 0x63, ch, b, 0x62, NRPN_LEVEL_PARAM, b, 0x06, level])


def build_get_mute(group: str, number: int) -> bytes:
    """SysEx header, 0N 01 09 CH F7."""
    n, ch = _ch(group, number)
    return SYSEX_HEADER + bytes([n, 0x01, 0x09, ch, 0xF7])


def build_get_level(group: str, number: int) -> bytes:
    """SysEx header, 0N 01 0B 17 CH F7."""
    n, ch = _ch(group, number)
    return SYSEX_HEADER + bytes([n, 0x01, 0x0B, NRPN_LEVEL_PARAM, ch, 0xF7])


def build_preset_recall(preset: int) -> bytes:
    """B0 00 BK C0 SS where preset = BK*128 + SS + 1 (1..500)."""
    if not 1 <= preset <= MAX_PRESET:
        raise ValueError(f"preset must be 1-{MAX_PRESET}")
    bank, ss = divmod(preset - 1, 128)
    return bytes([0xB0, 0x00, bank, 0xC0, ss])


# --- Streaming parser -------------------------------------------------------
def _data_len(status: int) -> int:
    """Number of data bytes for a channel-voice status byte."""
    return 1 if (status & 0xF0) in (0xC0, 0xD0) else 2


class MidiStreamParser:
    """Incremental MIDI parser: feed() arbitrary TCP chunks, get Messages.

    Handles running status, split messages across chunks, interleaved realtime
    bytes, SysEx, NRPN (CC 63/62/06) and bank-select + program-change presets.
    """

    def __init__(self) -> None:
        self._running: int | None = None
        self._data: list[int] = []
        self._sysex: bytearray | None = None
        # NRPN selection per MIDI channel: [param MSB (CC63), param LSB (CC62)]
        self._nrpn: dict[int, list[int | None]] = {}
        self._bank = 0

    def reset(self) -> None:
        """Forget all partial state (call after a reconnect)."""
        self.__init__()

    def feed(self, data: bytes) -> list[Message]:
        out: list[Message] = []
        for byte in data:
            if byte >= 0xF8:  # realtime: ignore, doesn't disturb anything
                continue
            if byte >= 0x80:
                self._status_byte(byte, out)
            else:
                self._data_byte(byte, out)
        return out

    # -- internals --
    def _status_byte(self, byte: int, out: list[Message]) -> None:
        if byte == 0xF0:
            self._sysex = bytearray()
            self._running = None
            self._data = []
        elif byte == 0xF7:
            if self._sysex is not None:
                out.append(Message(KIND_SYSEX, None, 0, bytes(self._sysex)))
            self._sysex = None
            self._running = None
            self._data = []
        elif byte >= 0xF1:  # other system common
            self._sysex = None
            self._running = None
            self._data = []
        else:  # channel voice status
            self._sysex = None  # a status byte aborts an unterminated SysEx
            self._running = byte
            self._data = []

    def _data_byte(self, byte: int, out: list[Message]) -> None:
        if self._sysex is not None:
            if len(self._sysex) < _MAX_SYSEX_LEN:
                self._sysex.append(byte)
            return
        if self._running is None:
            return  # stray data byte, ignore
        self._data.append(byte)
        if len(self._data) < _data_len(self._running):
            return
        data, self._data = self._data, []  # running status keeps self._running
        self._channel_message(self._running, data, out)

    def _channel_message(self, status: int, data: list[int], out: list[Message]) -> None:
        kind, midi_ch = status & 0xF0, status & 0x0F
        if kind == 0x90:
            note, vel = data
            if vel == 0:
                return  # Note On vel 0 == note off: ignored per spec
            group = N_TO_GROUP.get(midi_ch)
            if group is not None and note < GROUP_SIZE[group]:
                out.append(Message(KIND_MUTE, group, note + 1, vel >= 0x40))
        elif kind == 0xB0:
            cc, val = data
            if cc == 0x63:
                self._nrpn[midi_ch] = [val, None]
            elif cc == 0x62:
                sel = self._nrpn.setdefault(midi_ch, [None, None])
                sel[1] = val
            elif cc == 0x06:
                sel = self._nrpn.get(midi_ch)
                if sel and sel[0] is not None and sel[1] is not None:
                    self._nrpn_value(midi_ch, sel[0], sel[1], val, out)
            elif cc == 0x00 and midi_ch == 0:
                self._bank = val
        elif kind == 0xC0 and midi_ch == 0:
            preset = self._bank * 128 + data[0] + 1
            out.append(Message(KIND_PRESET, None, preset, preset))

    @staticmethod
    def _nrpn_value(midi_ch: int, ch: int, param: int, val: int, out: list[Message]) -> None:
        group = N_TO_GROUP.get(midi_ch)
        if group is None or ch >= GROUP_SIZE[group]:
            return
        if param == NRPN_LEVEL_PARAM:
            out.append(Message(KIND_LEVEL, group, ch + 1, val))
        else:
            out.append(Message(KIND_NRPN, group, ch + 1, val, param))
