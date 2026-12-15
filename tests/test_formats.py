"""Offline tests: no radio needed.  Run:  .venv\\Scripts\\python -m unittest"""
import unittest

from ft991a.memory import MemoryChannel, channel_label, parse_channel_label, to_csv_row, from_csv_row
from ft991a.cat import normalize_menu_value, check_menu_value, RadioError

REAL_MT = "MT001007000000+0000001000000            ;"   # read from Michael's radio, 2026-12-15


class MemoryFormat(unittest.TestCase):
    def test_parse_real_answer(self):
        mc = MemoryChannel.parse_mt(REAL_MT)
        self.assertEqual((mc.channel, mc.freq_hz, mc.mode_name, mc.tag), (1, 7_000_000, "LSB", ""))

    def test_set_string_layout(self):
        mc = MemoryChannel(channel=12, freq_hz=146_520_000, mode="4", tag="CALLING",
                           clar_offset=-120, rx_clar=True, tone_mode=2, shift=1)
        s = mc.to_mt_set()
        self.assertEqual(len(s), 41)          # MT + 38 + ';' -- matches the manual's 41 positions
        self.assertTrue(s.endswith("0CALLING     ;"))
        back = MemoryChannel.parse_mt(s)      # set and answer share the layout
        self.assertTrue(back.same_settings(mc))
        self.assertEqual(s[2:28], "012146520000-0120104020010")  # ...tone 2, 00, shift 1, fixed 0

    def test_real_answer_round_trips(self):
        self.assertEqual(MemoryChannel.parse_mt(REAL_MT).to_mt_set(), REAL_MT)

    def test_labels(self):
        for ch, lab in [(1, "001"), (99, "099"), (100, "P-1L"), (101, "P-1U"), (117, "P-9U")]:
            self.assertEqual(channel_label(ch), lab)
            self.assertEqual(parse_channel_label(lab), ch)

    def test_csv_round_trip(self):
        mc = MemoryChannel(channel=105, freq_hz=7_074_000, mode="C", tag="FT8")
        self.assertTrue(from_csv_row(to_csv_row(mc)).same_settings(mc))

    def test_validation(self):
        with self.assertRaises(ValueError):
            MemoryChannel(channel=1, freq_hz=7_000_000, tag="X;Y").validate()
        with self.assertRaises(ValueError):
            MemoryChannel(channel=1, freq_hz=10).validate()


class MenuValues(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(normalize_menu_value("50", "100"), "050")
        self.assertEqual(normalize_menu_value("5", "+05"), "+05")
        self.assertEqual(normalize_menu_value("-3", "+05"), "-03")

    def test_check(self):
        check_menu_value(137, "050", "100")
        with self.assertRaises(RadioError):
            check_menu_value(137, "50", "100")
        with self.assertRaises(RadioError):
            check_menu_value(35, "05", "+05")


if __name__ == "__main__":
    unittest.main()
