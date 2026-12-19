"""Offline tests for live state, the simulated radio, menu helpers and bands."""
import os
import unittest

from ft991a.bands import band_name, band_for
from ft991a.cat import Radio, RadioState, smeter_text, WritesDisabled, DEMO_PORT
from ft991a.menu_info import SPECS, GROUP_OF
from ft991a.menu_defs import MENU


class IfParsing(unittest.TestCase):
    def test_vfo_answer(self):
        st = RadioState.parse_if("IF001014074000+000000200000;")
        self.assertEqual((st.channel, st.freq_hz, st.mode_name, st.in_vfo), (1, 14_074_000, "USB", True))

    def test_memory_answer(self):
        st = RadioState.parse_if("IF003146940000+000000412002;")
        self.assertEqual((st.channel, st.mode_name, st.where, st.tone_mode, st.shift),
                         (3, "FM", "MEMORY", 2, 2))

    def test_real_answers(self):
        # read from Michael's FT-991A, 2026-12-19 (radio on 7.000 MHz LSB, VFO)
        st = RadioState.parse_if("IF001007000000+000000100000;")
        self.assertEqual((st.channel, st.freq_hz, st.mode_name, st.where), (1, 7_000_000, "LSB", "VFO"))
        self.assertEqual(int("SM0003;"[3:6]), 3)
        self.assertEqual(int("AG0072;"[3:6]), 72)
        self.assertEqual(int("RM5000;"[3:6]), 0)

    def test_smeter_text(self):
        self.assertEqual(smeter_text(0), "S0")
        self.assertEqual(smeter_text(130), "S9")
        self.assertEqual(smeter_text(255), "S9+60")


class SimulatedRadio(unittest.TestCase):
    def setUp(self):
        self.r = Radio(DEMO_PORT).open()

    def test_reads(self):
        self.assertEqual(self.r.vfo_a(), 14_074_000)
        self.assertEqual(self.r.read_memory(3).tag, "LOCAL RPT")
        self.assertIsNone(self.r.read_memory(50))
        self.assertEqual(len(self.r.read_all_menus()), len(MENU))
        self.assertTrue(0 <= self.r.read_smeter() <= 255)

    def test_live_control_needs_writes(self):
        with self.assertRaises(WritesDisabled):
            self.r.set_vfo_a(7_074_000)
        with self.assertRaises(WritesDisabled):
            self.r.recall_memory(3)
        self.r.allow_writes = True
        self.r.set_vfo_a(7_074_000)
        self.assertEqual(self.r.read_state().freq_hz, 7_074_000)
        self.r.recall_memory(3)
        st = self.r.read_state()
        self.assertEqual((st.where, st.freq_hz), ("MEMORY", 146_940_000))
        self.r.set_level("AF", 120)
        self.assertEqual(self.r.read_level("AF"), 120)

    def test_menu_write_verified(self):
        self.r.allow_writes = True
        self.assertEqual(self.r.write_menu(6, "3"), "3")


class MenuInfo(unittest.TestCase):
    def test_every_menu_has_a_group(self):
        self.assertEqual(set(GROUP_OF), set(MENU))

    def test_choice_labels(self):
        self.assertEqual(SPECS[6].label_for("3"), "ORANGE")
        self.assertEqual(SPECS[104].label_for("67"), "4000 Hz")
        self.assertEqual(SPECS[104].label_for("02"), "750 Hz")
        self.assertEqual(len(SPECS[153].choices), 100)

    def test_ranges(self):
        sp = SPECS[1]
        self.assertEqual((sp.kind, sp.lo, sp.hi, sp.step, sp.unit), ("range", 20, 4000, 20, "msec"))
        sp = SPECS[120]
        self.assertEqual((sp.lo, sp.hi), (-20, 10))
        self.assertEqual(sp.label_for("-05"), "-5")


class Bands(unittest.TestCase):
    def test_band_names(self):
        self.assertEqual(band_name(14_074_000), "20m")
        self.assertEqual(band_name(146_520_000), "2m")
        self.assertEqual(band_name(10_000_000), "GEN")
        self.assertIsNone(band_for(None))


@unittest.skipUnless(os.environ.get("FT991A_GUI_TEST"), "set FT991A_GUI_TEST=1 to open the Qt window")
class QtSmoke(unittest.TestCase):
    def test_window_builds(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from ft991a.qt.app import MainWindow
        app = QApplication.instance() or QApplication([])
        w = MainWindow()
        w.show()
        app.processEvents()
        self.assertEqual(w.stack.count(), 4)
        w.close()
