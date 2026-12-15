"""FT-991A memory channel model and the MT (memory channel write/tag) format.

MT answer / set layout (CAT reference, 'MT MEMORY CHANNEL WRITE/TAG'):
  MT ccc fffffffff [+-]oooo r t m v n 00 s 0 TTTTTTTTTTTT ;
  ccc  channel 001-117          fffffffff  frequency in Hz
  oooo clarifier offset (Hz)    r/t        RX / TX clarifier on
  m    mode code                v          read: 0 VFO 1 memory, set: always 0
  n    tone mode                00         fixed
  s    repeater shift           0          fixed
  T    12-character tag (name), space padded

Not in this command (so not handled here yet): CTCSS tone frequency, DCS code,
repeater offset size, and the 60 m (5 MHz) channels.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict

# 001-099 regular, 100-117 PMS pairs P-1L, P-1U ... P-9L, P-9U
CHANNELS = list(range(1, 118))

MODES = {"1": "LSB", "2": "USB", "3": "CW", "4": "FM", "5": "AM", "6": "RTTY-LSB",
         "7": "CW-R", "8": "DATA-LSB", "9": "RTTY-USB", "A": "DATA-FM", "B": "FM-N",
         "C": "DATA-USB", "D": "AM-N", "E": "C4FM"}
MODE_CODES = {v: k for k, v in MODES.items()}

TONE_MODES = {0: "OFF", 1: "CTCSS ENC/DEC", 2: "CTCSS ENC", 3: "DCS ENC/DEC", 4: "DCS ENC"}
SHIFTS = {0: "Simplex", 1: "+", 2: "-"}

MIN_HZ, MAX_HZ = 30_000, 470_000_000


def channel_label(ch: int) -> str:
    if ch <= 99:
        return f"{ch:03d}"
    k = ch - 100
    return f"P-{k // 2 + 1}{'LU'[k % 2]}"


@dataclass
class MemoryChannel:
    channel: int
    freq_hz: int
    mode: str = "2"            # mode code, see MODES
    tag: str = ""
    clar_offset: int = 0       # Hz, -9999..9999
    rx_clar: bool = False
    tx_clar: bool = False
    tone_mode: int = 0
    shift: int = 0
    vfo_mem: str = "0"         # read-only P7 as the radio reported it

    @property
    def label(self):
        return channel_label(self.channel)

    @property
    def mode_name(self):
        return MODES.get(self.mode, f"?{self.mode}")

    # -- parse / format ---------------------------------------------------
    @classmethod
    def parse_mt(cls, ans: str) -> "MemoryChannel":
        if not (ans.startswith("MT") and ans.endswith(";")) or len(ans) < 41:
            raise ValueError(f"Bad MT answer: {ans!r}")
        b = ans[2:-1]
        return cls(
            channel=int(b[0:3]),
            freq_hz=int(b[3:12]),
            clar_offset=int(b[12:17]),
            rx_clar=b[17] == "1",
            tx_clar=b[18] == "1",
            mode=b[19],
            vfo_mem=b[20],
            tone_mode=int(b[21]),
            shift=int(b[24]),
            tag=b[26:38].rstrip(),
        )

    def to_mt_set(self) -> str:
        off = f"{'-' if self.clar_offset < 0 else '+'}{abs(self.clar_offset):04d}"
        return (f"MT{self.channel:03d}{self.freq_hz:09d}{off}"
                f"{int(self.rx_clar)}{int(self.tx_clar)}{self.mode}0{self.tone_mode}00"
                f"{self.shift}0{self.tag:<12.12};")

    def validate(self):
        if self.channel not in CHANNELS:
            raise ValueError(f"Channel must be 1-117, not {self.channel}")
        if not MIN_HZ <= self.freq_hz <= MAX_HZ:
            raise ValueError(f"{self.label}: frequency {self.freq_hz} Hz is outside 30 kHz-470 MHz")
        if self.mode not in MODES:
            raise ValueError(f"{self.label}: unknown mode code {self.mode!r}")
        if not -9999 <= self.clar_offset <= 9999:
            raise ValueError(f"{self.label}: clarifier offset must be -9999..9999 Hz")
        if self.tone_mode not in TONE_MODES or self.shift not in SHIFTS:
            raise ValueError(f"{self.label}: bad tone mode or shift")
        if len(self.tag) > 12 or ";" in self.tag or not all(32 <= ord(c) < 127 for c in self.tag):
            raise ValueError(f"{self.label}: tag must be up to 12 plain ASCII characters, no ';'")

    def same_settings(self, other: "MemoryChannel") -> bool:
        keys = ("channel", "freq_hz", "mode", "clar_offset", "rx_clar", "tx_clar", "tone_mode", "shift")
        return all(getattr(self, k) == getattr(other, k) for k in keys) and \
            self.tag.rstrip() == other.tag.rstrip()

    def summary(self):
        return f"{self.label} {self.freq_hz / 1e6:.5f} MHz {self.mode_name} '{self.tag}'"

    # -- dict / csv -------------------------------------------------------
    def to_dict(self):
        d = asdict(self)
        d["mode_name"] = self.mode_name
        return d

    @classmethod
    def from_dict(cls, d):
        d = dict(d)
        if "mode" not in d and "mode_name" in d:
            d["mode"] = MODE_CODES[d["mode_name"]]
        d.pop("mode_name", None)
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


CSV_FIELDS = ["channel", "tag", "freq_mhz", "mode", "shift", "tone_mode",
              "clar_offset", "rx_clar", "tx_clar"]


def to_csv_row(mc: MemoryChannel):
    return {"channel": mc.label, "tag": mc.tag, "freq_mhz": f"{mc.freq_hz / 1e6:.6f}",
            "mode": mc.mode_name, "shift": SHIFTS[mc.shift], "tone_mode": TONE_MODES[mc.tone_mode],
            "clar_offset": mc.clar_offset, "rx_clar": int(mc.rx_clar), "tx_clar": int(mc.tx_clar)}


def parse_channel_label(s: str) -> int:
    s = s.strip().upper()
    if s.startswith("P-") or s.startswith("P"):
        s2 = s.replace("P-", "").replace("P", "")
        n, side = int(s2[:-1]), s2[-1]
        return 100 + (n - 1) * 2 + (0 if side == "L" else 1)
    return int(s)


def from_csv_row(row) -> MemoryChannel:
    inv_shift = {v: k for k, v in SHIFTS.items()}
    inv_tone = {v: k for k, v in TONE_MODES.items()}
    return MemoryChannel(
        channel=parse_channel_label(row["channel"]),
        tag=(row.get("tag") or "").strip(),
        freq_hz=round(float(row["freq_mhz"]) * 1e6),
        mode=MODE_CODES[row["mode"].strip().upper()],
        shift=inv_shift.get((row.get("shift") or "Simplex").strip(), 0),
        tone_mode=inv_tone.get((row.get("tone_mode") or "OFF").strip(), 0),
        clar_offset=int(row.get("clar_offset") or 0),
        rx_clar=str(row.get("rx_clar", "0")).strip() in ("1", "True", "true", "yes"),
        tx_clar=str(row.get("tx_clar", "0")).strip() in ("1", "True", "true", "yes"),
    )
