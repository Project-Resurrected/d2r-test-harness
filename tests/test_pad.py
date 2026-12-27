import ctypes
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import pad  # noqa: E402


class PlanTests(unittest.TestCase):
    def test_press_is_down_then_up(self):
        (down, wait), (up, _) = pad.plan(["press", "a"], pad.State())
        self.assertEqual(down.buttons, 0x1000)
        self.assertEqual(wait, 0.1)
        self.assertEqual(up.buttons, 0)

    def test_stick_up_for_500ms(self):
        (moved, wait), (back, _) = pad.plan(["stick", "L", "0.0", "1.0", "500ms"], pad.State())
        self.assertEqual((moved.lx, moved.ly, wait), (0, 32767, 0.5))
        self.assertEqual((back.lx, back.ly), (0, 0))

    def test_hold_keeps_other_state_and_triggers(self):
        s = pad.plan(["hold", "RT"], pad.plan(["hold", "lb"], pad.State())[0][0])[0][0]
        self.assertEqual((s.buttons, s.rt), (0x0100, 255))
        self.assertEqual(pad.plan(["release", "all"], s)[0][0].buttons, 0)
        stuck = pad.State(lx=32767, ry=-5)
        freed = pad.plan(["release", "all"], stuck)[0][0]
        self.assertEqual((freed.lx, freed.ly, freed.rx, freed.ry), (0, 0, 0, 0))

    def test_keys_survive_pad_commands(self):
        s = pad.plan(["key", "hold", "ctrl"], pad.State())[0][0]
        self.assertEqual(s.keys, {0x11})
        self.assertEqual(pad.plan(["press", "A"], s)[1][0].keys, {0x11})
        self.assertEqual(pad.plan(["key", "release", "all"], s)[0][0].keys, set())

    def test_file_line_round_trip(self):
        s = pad.State(buttons=0x9000, lt=255, lx=-32767, ry=5, keys={17, 160})
        self.assertEqual(pad.State.parse(s.line()), s)

    def test_durations(self):
        self.assertEqual(pad.parse_duration("2s"), 2.0)
        self.assertEqual(pad.parse_duration("250ms"), 0.25)

    def test_bad_input_is_refused(self):
        for bad in (["press", "Z"], ["stick", "L", "2", "0"], ["stick", "M", "0", "0"], ["jump"], ["key", "hold", "nope"], []):
            with self.assertRaises(pad.PadError):
                pad.plan(bad, pad.State())


class WriteTests(unittest.TestCase):
    """Windows refuses to replace the state file while the plugin has it open (#7)."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / pad.PAD_FILE
        pad.write_state(self.path, pad.State())
        self.pressed = pad.State(buttons=0x1000)

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_write_waits_for_the_plugins_read(self):
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateFileW.restype = ctypes.c_void_p
        # GENERIC_READ, FILE_SHARE_READ | WRITE | DELETE, OPEN_EXISTING, as src/pad.cpp opens it
        handle = ctypes.c_void_p(kernel32.CreateFileW(str(self.path), 0x80000000, 7, None, 3, 0x80, None))
        self.assertNotEqual(handle.value, ctypes.c_void_p(-1).value)
        waits = []

        def finish_read(seconds):
            waits.append(seconds)
            if len(waits) == 3:
                kernel32.CloseHandle(handle)

        try:
            with mock.patch.object(pad.time, "sleep", finish_read):
                pad.write_state(self.path, self.pressed)
        finally:
            if len(waits) < 3:
                kernel32.CloseHandle(handle)
        self.assertEqual(len(waits), 3)
        self.assertEqual(pad.read_state(self.path), self.pressed)

    def test_write_gives_up_after_a_short_time(self):
        with mock.patch.object(pad.os, "replace", side_effect=PermissionError) as replace, \
                mock.patch.object(pad.time, "sleep") as sleep, self.assertRaises(PermissionError):
            pad.write_state(self.path, self.pressed)
        self.assertEqual(replace.call_count, 20)
        self.assertLess(sum(call.args[0] for call in sleep.call_args_list), 0.5)


if __name__ == "__main__":
    unittest.main()
