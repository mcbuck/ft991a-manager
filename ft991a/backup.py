"""Full backups (all memories + all menu items) as JSON, plus restore planning."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from .cat import PROTECTED_MENUS
from .memory import MemoryChannel
from .menu_defs import MENU

BACKUP_DIR = Path(__file__).resolve().parent.parent / "backups"


def make_backup(memories: dict, menus: dict, note: str = "") -> dict:
    return {
        "format": "ft991a-manager-backup",
        "version": 1,
        "radio": "FT-991A",
        "created": datetime.now().isoformat(timespec="seconds"),
        "note": note,
        "memories": {f"{ch:03d}": (mc.to_dict() if mc else None) for ch, mc in sorted(memories.items())},
        "menus": {f"{n:03d}": v for n, v in sorted(menus.items())},
    }


def save_backup(data: dict, path: Path | None = None) -> Path:
    if path is None:
        BACKUP_DIR.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = BACKUP_DIR / f"ft991a-backup-{stamp}.json"
    Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")
    return Path(path)


def load_backup(path) -> tuple[dict, dict, dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("format") != "ft991a-manager-backup":
        raise ValueError("Not an FT-991A manager backup file")
    mems = {int(k): (MemoryChannel.from_dict(v) if v else None) for k, v in data["memories"].items()}
    menus = {int(k): v for k, v in data["menus"].items()}
    return data, mems, menus


def plan_restore(backup_mems, backup_menus, radio_mems, radio_menus):
    """Return (memory_writes, menu_writes, notes): only what actually differs."""
    mem_writes, menu_writes, notes = [], [], []
    for ch, want in sorted(backup_mems.items()):
        have = radio_mems.get(ch)
        if want is None:
            if have is not None:
                notes.append(f"Channel {have.label} is empty in the backup but used on the radio; "
                             "CAT cannot erase a channel, so it is left as is.")
            continue
        if have is None or not have.same_settings(want):
            mem_writes.append(want)
    for n, want in sorted(backup_menus.items()):
        have = radio_menus.get(n)
        if have == want:
            continue
        if n in PROTECTED_MENUS:
            notes.append(f"Menu {n:03d} {MENU[n][0]} differs ({have} -> {want}) but is skipped: "
                         f"{PROTECTED_MENUS[n]}.")
            continue
        menu_writes.append((n, have, want))
    return mem_writes, menu_writes, notes
