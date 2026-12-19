"""A simulated FT-991A behind a fake serial port, for the DEMO port and for tests.

It answers the CAT commands the app uses (ID, IF, FA, MT, MC, VM, EX, SM, RM, TX,
AG, RG, SQ) closely enough to try every screen without a radio. Nothing here
talks to real hardware.
"""
from __future__ import annotations

import math
import random
import re
import time

from .memory import MemoryChannel, CHANNELS
from .menu_defs import MENU

_DEMO_CHANNELS = [
    (1, 14_074_000, "2", "FT8 20M"), (2, 7_074_000, "2", "FT8 40M"),
    (3, 146_940_000, "4", "LOCAL RPT"), (4, 146_520_000, "4", "NAT SIMPLX"),
    (5, 10_000_000, "5", "WWV 10"), (6, 3_940_000, "1", "SSB NET"),
    (7, 446_000_000, "4", "UHF SIMPLX"), (8, 28_074_000, "2", "FT8 10M"),
    (9, 50_313_000, "2", "FT8 6M"), (10, 14_300_000, "2", "MARITIME"),
]


def _default_menu_value(n: int) -> str:
    name, desc, width = MENU[n]
    if n == 31:
        return "0"                        # CAT RATE 4800
    if n == 87:
        return "0670"
    if n == 27:
        return "-0700"
    signed = bool(re.search(r"P2\s*=\s*-", desc)) or desc.lstrip().startswith("-")
    if signed:
        return "+" + "0" * max(1, width - 1)
    m = re.search(r"P2\s*=\s*(\d+)", desc)
    if m:
        width = len(m.group(1))
        return m.group(1)                 # the smallest allowed raw value
    m = re.match(r"\s*(\d+)", desc)
    if m:
        return m.group(1).zfill(width)
    return "0" * width


class FakeSerial:
    """Duck-types the parts of serial.Serial that cat.Radio uses."""

    def __init__(self):
        self.is_open = True
        self._out = b""
        self.vfo_a = 14_074_000
        self.mode = "2"
        self.vfo_mem = "0"
        self.channel = 1
        self.mems: dict[int, MemoryChannel] = {}
        for ch, f, m, tag in _DEMO_CHANNELS:
            self.mems[ch] = MemoryChannel(channel=ch, freq_hz=f, mode=m, tag=tag,
                                          shift=2 if ch == 3 else 0, tone_mode=2 if ch == 3 else 0)
        self.menus = {n: _default_menu_value(n) for n in MENU}
        self.levels = {"AG0": 90, "RG0": 255, "SQ0": 0}
        self.t0 = time.monotonic()

    # -- serial API ----------------------------------------------------------
    def reset_input_buffer(self):
        self._out = b""

    def write(self, data: bytes):
        for cmd in data.decode("ascii").split(";"):
            if cmd:
                ans = self._handle(cmd)
                if ans is not None:
                    self._out += ans.encode("ascii")
        return len(data)

    def read_until(self, term=b";", size=128):
        i = self._out.find(term)
        if i < 0:
            out, self._out = self._out, b""
            return out
        out, self._out = self._out[:i + 1], self._out[i + 1:]
        return out

    def close(self):
        self.is_open = False

    # -- radio ---------------------------------------------------------------
    def _freq(self):
        if self.vfo_mem == "1" and self.channel in self.mems:
            return self.mems[self.channel]
        return None

    def _handle(self, cmd: str):
        op, arg = cmd[:2], cmd[2:]
        if op == "ID":
            return "ID0670;"
        if op == "FA":
            if arg:
                self.vfo_a = int(arg)
                self.vfo_mem = "0"
                return None
            return f"FA{self.vfo_a:09d};"
        if op == "IF":
            m = self._freq()
            f, mode = (m.freq_hz, m.mode) if m else (self.vfo_a, self.mode)
            tone, shift = (m.tone_mode, m.shift) if m else (0, 0)
            return f"IF{self.channel:03d}{f:09d}+000000{mode}{self.vfo_mem}{tone}00{shift};"
        if op == "MT":
            ch = int(arg[:3])
            if len(arg) == 3:
                mc = self.mems.get(ch)
                if mc is None:
                    return "?;"
                mc.vfo_mem = "0"
                return mc.to_mt_set()
            mc = MemoryChannel.parse_mt(f"MT{arg};")
            self.mems[ch] = mc
            self.channel, self.vfo_mem = ch, "1"     # like the real radio
            return None
        if op == "MC":
            if arg:
                ch = int(arg)
                if ch in CHANNELS:
                    self.channel, self.vfo_mem = ch, "1"
                return None
            return f"MC{self.channel:03d};"
        if op == "VM":
            self.vfo_mem = "0" if self.vfo_mem != "0" else "1"
            return None
        if op == "MD":
            if len(arg) > 1:
                self.mode = arg[1]
                return None
            return f"MD0{self.mode};"
        if op == "EX":
            n = int(arg[:3])
            if n not in self.menus:
                return "?;"
            if len(arg) > 3:
                if n != 87:
                    self.menus[n] = arg[3:]
                return None
            return f"EX{n:03d}{self.menus[n]};"
        if op == "SM":
            t = time.monotonic() - self.t0
            base = 70 + 40 * math.sin(t / 3.0) + 25 * math.sin(t * 1.7)
            return f"SM0{max(0, min(255, int(base + random.uniform(-12, 12)))):03d};"
        if op == "RM":
            return f"RM{arg[:1]}000;"
        if op == "TX":
            return "TX0;"
        if op in ("AG", "RG", "SQ"):
            key = op + arg[:1]
            if len(arg) > 1:
                self.levels[key] = int(arg[1:])
                return None
            return f"{key}{self.levels[key]:03d};"
        return "?;"
