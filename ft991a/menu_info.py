"""Friendlier view of the EX menu table: groups, dropdown choices and number ranges.

Everything here is derived from the 'allowed values' text in menu_defs.MENU. Where
the text can't be read reliably the editor falls back to typing the raw value.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .menu_defs import MENU

GROUPS = [
    ("AGC, noise and filters", [*range(1, 4), *range(23, 26), *range(111, 115)]),
    ("Display and scope", [*range(4, 10), *range(115, 119), 88, 89]),
    ("CW and keyer", [*range(12, 23), *range(50, 62)]),
    ("SSB", list(range(102, 111))),
    ("AM", list(range(41, 50))),
    ("FM and repeater", list(range(74, 87))),
    ("Data and digital", list(range(62, 74))),
    ("RTTY", list(range(92, 102))),
    ("Speech EQ", list(range(119, 137))),
    ("TX power, tuner and VOX", list(range(137, 149))),
    ("C4FM and WIRES-X", [10, 11, 90, 91, *range(150, 154)]),
    ("General, GPS and CAT", [*range(26, 41), 87, 149]),
]
GROUP_OF = {n: g for g, ns in GROUPS for n in ns}

# Read the text as a typed value instead (formats the parser can't model well).
RAW_ONLY = {27, 87, 100, 151}


@dataclass
class MenuSpec:
    n: int
    name: str
    desc: str
    group: str
    choices: list[tuple[int, str]] | None = None   # (raw code, label)
    lo: int | None = None                          # numeric range of the raw value
    hi: int | None = None
    step: int = 1
    unit: str = ""

    @property
    def kind(self):
        if self.choices:
            return "choice"
        if self.lo is not None:
            return "range"
        return "raw"

    def label_for(self, raw: str) -> str:
        """How a raw value reads to a person, e.g. '3' -> 'ORANGE'."""
        if raw in (None, ""):
            return ""
        if self.choices:
            try:
                code = int(raw)
            except ValueError:
                return raw
            for c, lab in self.choices:
                if c == code:
                    return lab
            return raw
        if self.lo is not None:
            try:
                v = int(raw)
            except ValueError:
                return raw
            return f"{v:+d}" if self.lo < 0 else f"{v}{(' ' + self.unit) if self.unit else ''}"
        return raw


def _parse_choices(desc: str):
    s = re.sub(r"\(.*?\)", " ", desc)
    if not re.search(r"\d+\s*:", s):
        return None
    out: list[tuple[int, str]] = []
    pending_range = False
    for tok in re.split(r"(~)|\s+(?=\d+\s*:)", s):
        if tok is None or not tok.strip():
            continue
        if tok == "~":
            pending_range = True
            continue
        m = re.match(r"\s*(\d+)\s*:\s*(.*?)\s*$", tok)
        if not m:
            if out:                       # text after ~ that isn't a pair (e.g. '50 ~ 3000')
                out[-1] = (out[-1][0], f"{out[-1][1]} ~ {tok.strip()}")
                pending_range = False
            continue
        code, label = int(m.group(1)), m.group(2).strip()
        if pending_range and out:
            c0, l0 = out[-1]
            n0 = re.match(r"^(\D*?)(\d+)(.*)$", l0)
            n1 = re.match(r"^(\D*?)(\d+)(.*)$", label)
            if n0 and n1 and n0.group(1) == n1.group(1) and code > c0 + 1:
                prefix, unit = n1.group(1), n1.group(3).strip()
                width = len(n0.group(2)) if n0.group(2).startswith("0") else 0
                v0, v1 = int(n0.group(2)), int(n1.group(2))
                step = (v1 - v0) / (code - c0)
                for c in range(c0 + 1, code):
                    v = round(v0 + step * (c - c0))
                    out.append((c, f"{prefix}{v:0{width}d} {unit}".strip()))
            pending_range = False
        out.append((code, label))
    codes = [c for c, _ in out]
    if len(out) < 2 or len(set(codes)) != len(codes):
        return None
    # '01: 100  02: 200 ... 07: 700 Hz' -> give the bare numbers the last label's unit
    mu = re.match(r"^\d+\s*([A-Za-z]+)$", out[-1][1])
    if mu:
        out = [(c, f"{lab} {mu.group(1)}" if lab.isdigit() else lab) for c, lab in out]
    return out


def _parse_range(desc: str):
    part = desc
    m = re.search(r"P2\s*=\s*([^,)]*)", desc)
    if m:
        part = m.group(1)
    nums = [int(x) for x in re.findall(r"[+-]?\d+", part.replace("or", " "))]
    if len(nums) < 2:
        return None
    lo, hi = min(nums), max(nums)
    step = 1
    ms = re.search(r"(\d+)\s*(?:m?sec|k?Hz)\s*(?:/step|steps)", desc)
    if ms:
        step = int(ms.group(1))
    unit = ""
    mu = re.search(r"\d\s*(msec|sec|min|kHz|Hz)\b", desc.split("(")[0])
    if mu and m and not re.search(r"\d\.\d", desc):
        unit = mu.group(1)
    elif mu and not m:
        unit = mu.group(1)
    return lo, hi, step, unit


def spec(n: int) -> MenuSpec:
    name, desc, _w = MENU[n]
    sp = MenuSpec(n=n, name=name, desc=desc, group=GROUP_OF.get(n, "Other"))
    if n in RAW_ONLY:
        return sp
    ch = _parse_choices(desc)
    if ch:
        sp.choices = ch
        return sp
    rg = _parse_range(desc)
    if rg:
        sp.lo, sp.hi, sp.step, sp.unit = rg
    return sp


SPECS = {n: spec(n) for n in MENU}
