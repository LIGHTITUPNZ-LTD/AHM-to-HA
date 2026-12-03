"""Stand-alone tests (no Home Assistant needed): python3 tests/test_ahm.py"""

import asyncio
import importlib.util
import pathlib
import sys
import unittest

PKG_DIR = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "ahm"


def _load_pkg():
    """Register the package without running __init__.py (which needs HA)."""
    spec = importlib.util.spec_from_file_location(
        "ahm_pkg", PKG_DIR / "__init__.py", submodule_search_locations=[str(PKG_DIR)]
    )
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ahm_pkg"] = mod  # deliberately not exec'd
    return mod


_load_pkg()
import ahm_pkg.client as client_mod  # noqa: E402
import ahm_pkg.protocol as p  # noqa: E402

M = p.Message


class ParserTests(unittest.TestCase):
    def setUp(self):
        self.parser = p.MidiStreamParser()

    def feed(self, *b):
        return self.parser.feed(bytes(b))

    def test_mute_on_off_sequence(self):
        # Mute on input 1 then note-off style velocity 0 is ignored
        self.assertEqual(self.feed(0x90, 0x00, 0x7F, 0x90, 0x00, 0x00), [M("mute", "input", 1, True)])
        self.assertEqual(self.feed(0x90, 0x00, 0x3F, 0x90, 0x00, 0x00), [M("mute", "input", 1, False)])

    def test_velocity_boundaries(self):
        self.assertEqual(self.feed(0x91, 0x03, 0x01), [M("mute", "zone", 4, False)])
        self.assertEqual(self.feed(0x91, 0x03, 0x40), [M("mute", "zone", 4, True)])
        self.assertEqual(self.feed(0x81, 0x03, 0x7F), [])  # note off ignored

    def test_control_group_32_mute(self):
        self.assertEqual(self.feed(0x92, 0x1F, 0x7F), [M("mute", "control_group", 32, True)])
        self.assertEqual(self.feed(0x92, 0x1F, 0x3F), [M("mute", "control_group", 32, False)])

    def test_out_of_range_channel_ignored(self):
        self.assertEqual(self.feed(0x92, 0x20, 0x7F), [])  # control group 33 doesn't exist
        self.assertEqual(self.feed(0x94, 0x00, 0x7F), [])  # MIDI channel 5 unknown

    def test_running_status(self):
        out = self.feed(0x90, 0x00, 0x7F, 0x01, 0x3F, 0x02, 0x7F)
        self.assertEqual(
            out,
            [M("mute", "input", 1, True), M("mute", "input", 2, False), M("mute", "input", 3, True)],
        )

    def test_nrpn_level(self):
        self.assertEqual(
            self.feed(0xB1, 0x63, 0x02, 0xB1, 0x62, 0x17, 0xB1, 0x06, 0x69),
            [M("level", "zone", 3, 0x69)],
        )

    def test_nrpn_level_running_status(self):
        out = self.feed(0xB0, 0x63, 0x00, 0x62, 0x17, 0x06, 0x7F)
        self.assertEqual(out, [M("level", "input", 1, 127)])

    def test_nrpn_other_param(self):
        out = self.feed(0xB0, 0x63, 0x05, 0xB0, 0x62, 0x19, 0xB0, 0x06, 0x20)
        self.assertEqual(out, [M("nrpn", "input", 6, 0x20, 0x19)])

    def test_split_across_chunks(self):
        msg = bytes([0xB0, 0x63, 0x07, 0xB0, 0x62, 0x17, 0xB0, 0x06, 0x50])
        out = []
        for i in range(len(msg)):  # byte at a time
            out += self.parser.feed(msg[i : i + 1])
        self.assertEqual(out, [M("level", "input", 8, 0x50)])

    def test_realtime_bytes_interleaved(self):
        self.assertEqual(self.feed(0x90, 0xF8, 0x00, 0xFE, 0x7F), [M("mute", "input", 1, True)])

    def test_preset_banks(self):
        self.assertEqual(self.feed(0xB0, 0x00, 0x00, 0xC0, 0x00), [M("preset", None, 1, 1)])
        self.assertEqual(self.feed(0xB0, 0x00, 0x03, 0xC0, 0x73), [M("preset", None, 500, 500)])
        self.assertEqual(self.feed(0xB0, 0x00, 0x01, 0xC0, 0x00), [M("preset", None, 129, 129)])

    def test_sysex_and_abort(self):
        out = self.feed(0xF0, 0x00, 0x00, 0x1A, 0x50, 0x12, 0x01, 0x00, 0x00, 0x08, 0x01, 0xF7)
        self.assertEqual(out, [M("sysex", None, 0, bytes([0, 0, 0x1A, 0x50, 0x12, 1, 0, 0, 8, 1]))])
        # SysEx interrupted by a channel message: sysex discarded, message parsed
        out = self.feed(0xF0, 0x01, 0x02, 0x90, 0x00, 0x7F)
        self.assertEqual(out, [M("mute", "input", 1, True)])
        # stray F7 and stray data are harmless
        self.assertEqual(self.feed(0xF7, 0x05, 0x06), [])

    def test_sysex_cancels_running_status(self):
        self.feed(0x90, 0x00, 0x7F)
        self.feed(0xF0, 0xF7)
        self.assertEqual(self.feed(0x01, 0x7F), [])  # no running status any more


class BuilderTests(unittest.TestCase):
    def test_builders_match_spec(self):
        self.assertEqual(p.build_mute("input", 1, True), bytes.fromhex("90007F900000"))
        self.assertEqual(p.build_mute("zone", 2, False), bytes.fromhex("91013F910100"))
        self.assertEqual(p.build_set_level("control_group", 32, 0x69), bytes.fromhex("B2631FB26217B20669"))
        self.assertEqual(p.build_get_mute("zone", 1), bytes.fromhex("F00000 1A50120100 01010900F7".replace(" ", "")))
        self.assertEqual(p.build_get_level("input", 3), bytes.fromhex("F000001A50120100" + "0001" + "0B1702F7"))
        self.assertEqual(p.build_preset_recall(1), bytes.fromhex("B00000C000"))
        self.assertEqual(p.build_preset_recall(129), bytes.fromhex("B00001C000"))
        self.assertEqual(p.build_preset_recall(500), bytes.fromhex("B00003C073"))
        for bad in (0, 501):
            with self.assertRaises(ValueError):
                p.build_preset_recall(bad)
        with self.assertRaises(ValueError):
            p.build_mute("control_group", 33, True)

    def test_roundtrip_through_parser(self):
        parser = p.MidiStreamParser()
        self.assertEqual(parser.feed(p.build_mute("zone", 64, True)), [M("mute", "zone", 64, True)])
        self.assertEqual(parser.feed(p.build_set_level("input", 64, 5)), [M("level", "input", 64, 5)])

    def test_level_table(self):
        self.assertIsNone(p.level_to_db(0))
        self.assertEqual(p.level_to_db(127), 10.0)
        self.assertEqual(p.level_to_db(105), 0.0)
        self.assertEqual(p.level_to_db(94), -5.0)
        self.assertEqual(p.level_to_db(1), -48.0)
        self.assertEqual(p.level_to_db(6), -45.0)
        self.assertEqual(p.db_to_level(0.0), 105)
        self.assertEqual(p.db_to_level(10), 127)
        self.assertEqual(p.db_to_level(None), 0)

    def test_channel_spec(self):
        self.assertEqual(p.parse_channel_spec("1-3, 8, 2", "input"), [1, 2, 3, 8])
        self.assertEqual(p.parse_channel_spec("", "zone"), [])
        self.assertEqual(p.parse_channel_spec("32", "control_group"), [32])
        for bad in ("33", "0", "5-2", "a", "1-"):
            with self.assertRaises(ValueError):
                p.parse_channel_spec(bad, "control_group")


class ClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_connect_query_receive_reconnect(self):
        received = []  # bytes the fake AHM got
        connections = []

        async def handler(reader, writer):
            connections.append(writer)
            try:
                while data := await reader.read(1024):
                    received.append(data)
            except ConnectionError:
                pass

        server = await asyncio.start_server(handler, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        client = client_mod.AhmClient(
            "127.0.0.1", port, [("input", 1), ("control_group", 32)], min_backoff=0.05, max_backoff=0.2
        )
        events, conn = [], []
        client.add_listener(lambda m, local: events.append((m, local)))
        client.add_connection_listener(conn.append)
        task = asyncio.create_task(client.run())

        async def until(cond, t=3):
            for _ in range(int(t / 0.02)):
                if cond():
                    return
                await asyncio.sleep(0.02)
            self.fail("timeout")

        await until(lambda: client.connected and received)
        await asyncio.sleep(0.1)
        blob = b"".join(received)
        self.assertIn(p.build_get_mute("input", 1), blob)
        self.assertIn(p.build_get_level("control_group", 32), blob)

        # unit pushes a (split) mute change: dummy-mute button press on CG 32
        connections[0].write(bytes([0x92, 0x1F]))
        await connections[0].drain()
        await asyncio.sleep(0.05)
        connections[0].write(bytes([0x7F]))
        await until(lambda: events)
        self.assertEqual(events[0], (M("mute", "control_group", 32, True), False))
        self.assertTrue(client.mutes[("control_group", 32)])

        # our own commands are written and reported as local
        await client.set_mute("input", 1, True)
        await client.set_level("input", 1, 105)
        await client.recall_preset(1)
        await asyncio.sleep(0.1)
        blob = b"".join(received)
        for expected in (p.build_mute("input", 1, True), p.build_set_level("input", 1, 105), p.build_preset_recall(1)):
            self.assertIn(expected, blob)
        self.assertTrue(events[-1][1] or events[-2][1])

        # drop the connection: client must reconnect and re-query
        n_before = len(connections)
        connections[0].close()
        await until(lambda: conn[-1:] == [False])
        await until(lambda: len(connections) > n_before and client.connected)
        self.assertEqual(conn, [True, False, True])

        await client.stop()
        await asyncio.wait_for(task, 3)  # run() must exit by itself after stop()
        for w in connections:
            w.close()
        server.close()
        await asyncio.wait_for(server.wait_closed(), 3)

    async def test_keepalive_detects_dead_peer(self):
        async def handler(reader, writer):
            await asyncio.sleep(10)  # never answers

        server = await asyncio.start_server(handler, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        client = client_mod.AhmClient("127.0.0.1", port, keepalive_interval=0.1, min_backoff=0.05)
        conn = []
        client.add_connection_listener(conn.append)
        task = asyncio.create_task(client.run())
        for _ in range(100):
            if False in conn:
                break
            await asyncio.sleep(0.05)
        self.assertIn(False, conn)
        await client.stop()
        await asyncio.wait_for(task, 3)
        server.close()

    async def test_send_when_disconnected_raises(self):
        client = client_mod.AhmClient("127.0.0.1", 1)
        with self.assertRaises(ConnectionError):
            await client.set_mute("input", 1, True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
