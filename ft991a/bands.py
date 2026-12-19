"""US (ITU Region 2) amateur bands the FT-991A covers, for colors and the band strip."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Band:
    name: str
    lo_hz: int
    hi_hz: int
    jump_hz: int        # where a click on the band strip tunes to (FT8 or a common calling freq)
    color: str


BANDS = [
    Band("160m", 1_800_000, 2_000_000, 1_840_000, "#b07cff"),
    Band("80m", 3_500_000, 4_000_000, 3_573_000, "#8f8bff"),
    Band("60m", 5_330_500, 5_406_500, 5_357_000, "#6fa0ff"),
    Band("40m", 7_000_000, 7_300_000, 7_074_000, "#4fb8ff"),
    Band("30m", 10_100_000, 10_150_000, 10_136_000, "#38d0e8"),
    Band("20m", 14_000_000, 14_350_000, 14_074_000, "#36d9b0"),
    Band("17m", 18_068_000, 18_168_000, 18_100_000, "#4fe08a"),
    Band("15m", 21_000_000, 21_450_000, 21_074_000, "#8fe05a"),
    Band("12m", 24_890_000, 24_990_000, 24_915_000, "#c8e04a"),
    Band("10m", 28_000_000, 29_700_000, 28_074_000, "#ffd84a"),
    Band("6m", 50_000_000, 54_000_000, 50_313_000, "#ffb43a"),
    Band("2m", 144_000_000, 148_000_000, 146_520_000, "#ff8a4a"),
    Band("70cm", 420_000_000, 450_000_000, 446_000_000, "#ff6b7a"),
]

GENERAL_COLOR = "#8a929c"


def band_for(hz: int | None) -> Band | None:
    if hz is None:
        return None
    for b in BANDS:
        if b.lo_hz <= hz <= b.hi_hz:
            return b
    return None


def band_name(hz: int | None) -> str:
    b = band_for(hz)
    return b.name if b else "GEN"


def band_color(hz: int | None) -> str:
    b = band_for(hz)
    return b.color if b else GENERAL_COLOR
