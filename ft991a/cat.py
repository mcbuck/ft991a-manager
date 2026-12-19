"""Low-level CAT link to a Yaesu FT-991A over a serial (USB) port.

Every command is ASCII text ending in ';'. Set commands get no answer, so every
write here is followed by a read-back to verify it.
"""
from __future__ import annotations

import threading
import time

import serial
from serial.tools import list_ports

from .memory import MemoryChannel, CHANNELS, MODES
from .menu_defs import MENU

RADIO_ID = "0670"          # FT-991 / FT-991A answer to "ID;"
BAUD_RATES = (4800, 9600, 19200, 38400)   # menu 031 CAT RATE

# Menu items the app never writes: changing them would cut the CAT link
# (031 rate, 032 timeout, 033 RTS) or they are read-only (087 radio ID).
PROTECTED_MENUS = {31: "changes the CAT link itself", 32: "changes the CAT link itself",
                   33: "changes the CAT link itself", 87: "read-only (radio ID)"}


DEMO_PORT = "DEMO"         # a simulated radio, for trying the app without hardware

# RM meter selectors (FT-991A CAT reference, RM command)
METERS = {"S": None, "COMP": 3, "ALC": 4, "PO": 5, "SWR": 6}
# Front-panel level controls: CAT command, max raw value
LEVELS = {"AF": ("AG0", 255), "RF": ("RG0", 255), "SQL": ("SQ0", 100)}


class RadioError(Exception):
    pass


class WritesDisabled(RadioError):
    pass


def available_ports():
    return [(p.device, p.description) for p in list_ports.comports()]


class Radio:
    def __init__(self, port: str = "COM4", baud: int = 4800, timeout: float = 1.0):
        self.port, self.baud, self.timeout = port, baud, timeout
        self.ser: serial.Serial | None = None
        self.allow_writes = False      # flipped only by an explicit user action
        self._lock = threading.Lock()

    # ---- link -----------------------------------------------------------
    def open(self):
        if self.port.upper() == DEMO_PORT:
            from .sim import FakeSerial
            self.ser = FakeSerial()
        else:
            self.ser = serial.Serial(self.port, self.baud, bytesize=8, parity="N",
                                     stopbits=serial.STOPBITS_TWO, timeout=self.timeout,
                                     rtscts=False)
        time.sleep(0.1)
        rid = self.command("ID;")
        if rid != f"ID{RADIO_ID};":
            self.close()
            raise RadioError(f"No FT-991A answer on {self.port} at {self.baud} baud (got {rid!r}). "
                             "Check menu 031 CAT RATE and that you picked the Enhanced COM port.")
        return self

    def close(self):
        if self.ser:
            self.ser.close()
        self.ser = None

    @property
    def is_open(self):
        return bool(self.ser and self.ser.is_open)

    def __enter__(self):
        return self.open()

    def __exit__(self, *exc):
        self.close()

    def command(self, cmd: str, expect_answer: bool = True, retries: int = 2) -> str:
        """Send one command; return the answer text (including ';') or ''."""
        if not self.is_open:
            raise RadioError("Not connected")
        with self._lock:
            for attempt in range(retries + 1):
                self.ser.reset_input_buffer()
                self.ser.write(cmd.encode("ascii"))
                if not expect_answer:
                    time.sleep(0.05)
                    return ""
                raw = self.ser.read_until(b";", 128)
                if raw.endswith(b";"):
                    return raw.decode("ascii", errors="replace")
            raise RadioError(f"No answer to {cmd!r} (got {raw!r})")

    def _require_writes(self):
        if not self.allow_writes:
            raise WritesDisabled("Writing to the radio is turned off. Tick 'Allow writes' first.")

    # ---- general --------------------------------------------------------
    def vfo_a(self) -> int:
        return int(self.command("FA;")[2:-1])

    def vfo_or_memory(self) -> str:
        """IF answer P7: 0 VFO, 1 memory, 2 memory tune, 3 QMB, 4 QMB-MT, 5 PMS, 6 HOME."""
        return self.command("IF;")[22]

    # ---- live state (read-only polling) -----------------------------------
    def read_state(self) -> "RadioState":
        return RadioState.parse_if(self.command("IF;"))

    def read_smeter(self) -> int:
        """Raw S-meter, 0-255 (SM0;)."""
        return int(self.command("SM0;")[3:6])

    def read_meter(self, kind: str) -> int:
        """Raw 0-255 reading of an RM meter (PO, SWR, ALC, COMP) or the S-meter."""
        sel = METERS[kind]
        if sel is None:
            return self.read_smeter()
        ans = self.command(f"RM{sel};")
        return int(ans[3:6])

    def is_transmitting(self) -> bool:
        return self.command("TX;")[2:3] in ("1", "2")

    def read_level(self, name: str) -> int:
        cmd, _mx = LEVELS[name]
        return int(self.command(f"{cmd};")[3:6])

    # ---- live control (only with writes allowed) ----------------------------
    # These change what the radio is doing right now, not stored memories or menus.
    def set_vfo_a(self, hz: int):
        self._require_writes()
        if not 30_000 <= hz <= 470_000_000:
            raise RadioError(f"{hz} Hz is outside the FT-991A's range")
        self.command(f"FA{hz:09d};", expect_answer=False)

    def recall_memory(self, ch: int):
        """Like turning to a memory channel on the radio (MC command)."""
        self._require_writes()
        if ch not in CHANNELS:
            raise RadioError(f"No memory channel {ch}")
        self.command(f"MC{ch:03d};", expect_answer=False)

    def set_level(self, name: str, value: int):
        self._require_writes()
        cmd, mx = LEVELS[name]
        value = max(0, min(mx, int(value)))
        self.command(f"{cmd}{value:03d};", expect_answer=False)

    # ---- memories -------------------------------------------------------
    def read_memory(self, ch: int) -> MemoryChannel | None:
        """None means the channel is empty (radio answers '?;')."""
        ans = self.command(f"MT{ch:03d};")
        if ans == "?;":
            return None
        return MemoryChannel.parse_mt(ans)

    def write_memory(self, mc: MemoryChannel) -> MemoryChannel:
        self._require_writes()
        mc.validate()
        was_vfo = self.vfo_or_memory() == "0"
        self.command(mc.to_mt_set(), expect_answer=False)
        time.sleep(0.15)
        # Tested 2026-12-15: an MT write switches the radio from VFO to memory mode
        # on that channel. "VM;" (the V/M key) puts it back where the user had it.
        if was_vfo and self.vfo_or_memory() == "1":
            self.command("VM;", expect_answer=False)
            time.sleep(0.2)
        back = self.read_memory(mc.channel)
        if back is None or not back.same_settings(mc):
            raise RadioError(f"Channel {mc.label}: read-back does not match what was written "
                             f"(radio now has: {back.summary() if back else 'empty'}).")
        return back

    def read_all_memories(self, progress=None):
        out = {}
        for i, ch in enumerate(CHANNELS):
            out[ch] = self.read_memory(ch)
            if progress:
                progress(i + 1, len(CHANNELS))
        return out

    # ---- menus ----------------------------------------------------------
    def read_menu(self, n: int) -> str:
        ans = self.command(f"EX{n:03d};")
        if ans == "?;" or not ans.startswith(f"EX{n:03d}"):
            raise RadioError(f"Menu {n:03d}: unexpected answer {ans!r}")
        return ans[5:-1]

    def write_menu(self, n: int, value: str, current: str | None = None) -> str:
        self._require_writes()
        if n in PROTECTED_MENUS:
            raise RadioError(f"Menu {n:03d} is protected: {PROTECTED_MENUS[n]}.")
        if current is None:
            current = self.read_menu(n)
        check_menu_value(n, value, current)
        self.command(f"EX{n:03d}{value};", expect_answer=False)
        time.sleep(0.15)
        back = self.read_menu(n)
        if back != value:
            raise RadioError(f"Menu {n:03d}: wrote {value!r} but radio reports {back!r} "
                             "(value probably out of range).")
        return back

    def read_all_menus(self, progress=None):
        out = {}
        for i, n in enumerate(sorted(MENU)):
            out[n] = self.read_menu(n)
            if progress:
                progress(i + 1, len(MENU))
        return out


class RadioState:
    """What the radio is doing now, from the IF answer.

    IF layout (same fields as MT, no tag): IF ccc fffffffff [+-]oooo r t m v n 00 s ;
    """
    __slots__ = ("channel", "freq_hz", "clar_offset", "rx_clar", "tx_clar", "mode", "vfo_mem",
                 "tone_mode", "shift")

    VFO_MEM = {"0": "VFO", "1": "MEMORY", "2": "MEM TUNE", "3": "QMB", "4": "QMB-MT",
               "5": "PMS", "6": "HOME"}

    @classmethod
    def parse_if(cls, ans: str) -> "RadioState":
        if not (ans.startswith("IF") and ans.endswith(";")) or len(ans) < 28:
            raise RadioError(f"Bad IF answer: {ans!r}")
        st = cls()
        st.channel = int(ans[2:5])
        st.freq_hz = int(ans[5:14])
        st.clar_offset = int(ans[14:19])
        st.rx_clar = ans[19] == "1"
        st.tx_clar = ans[20] == "1"
        st.mode = ans[21]
        st.vfo_mem = ans[22]
        st.tone_mode = int(ans[23])
        st.shift = int(ans[26])
        return st

    @property
    def mode_name(self):
        return MODES.get(self.mode, f"?{self.mode}")

    @property
    def where(self):
        return self.VFO_MEM.get(self.vfo_mem, "?")

    @property
    def in_vfo(self):
        return self.vfo_mem == "0"


def smeter_text(raw: int) -> str:
    """Approximate S units from the raw 0-255 S-meter (S9 is about 130 on Yaesu radios)."""
    if raw <= 130:
        return f"S{round(raw / 130 * 9)}"
    return f"S9+{round((raw - 130) / 125 * 60)}"


def normalize_menu_value(value: str, current: str) -> str:
    """Pad a user-typed value to the width/format the radio uses for that item."""
    value = value.strip()
    if current and current[0] in "+-":
        sign = value[0] if value[:1] in "+-" else "+"
        digits = value.lstrip("+-")
        if digits.isdigit():
            return sign + digits.zfill(len(current) - 1)
        return value
    if value.isdigit() and current.isdigit():
        return value.zfill(len(current))
    return value


def check_menu_value(n: int, value: str, current: str):
    if len(value) != len(current):
        raise RadioError(f"Menu {n:03d}: value must be {len(current)} characters like {current!r}.")
    if current[0] in "+-":
        if value[0] not in "+-" or not value[1:].isdigit():
            raise RadioError(f"Menu {n:03d}: value must look like {current!r} (sign then digits).")
    elif current.isdigit() and not value.isdigit():
        raise RadioError(f"Menu {n:03d}: value must be digits only.")
    if ";" in value:
        raise RadioError("';' is not allowed.")
