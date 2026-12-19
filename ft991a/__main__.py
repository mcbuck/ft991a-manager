"""Entry point.

  python -m ft991a                 open the GUI (Qt front panel; falls back to the classic GUI)
  python -m ft991a classic         open the classic tkinter GUI
  python -m ft991a info            read-only: check the link, show VFO-A
  python -m ft991a backup          read-only: save all memories + menus to backups/
Options for info/backup: --port COM4 --baud 4800   (--port DEMO uses a simulated radio)
"""
import argparse
import sys


def main(argv=None):
    p = argparse.ArgumentParser(prog="ft991a")
    p.add_argument("action", nargs="?", default="gui", choices=["gui", "classic", "info", "backup"])
    p.add_argument("--port", default="COM4")
    p.add_argument("--baud", type=int, default=4800)
    a = p.parse_args(argv)
    if a.action == "gui":
        try:
            from .qt.app import run
        except ImportError as e:     # PySide6 not installed yet
            print(f"Qt GUI unavailable ({e}); opening the classic GUI.", file=sys.stderr)
            from .gui import run
        return run()
    if a.action == "classic":
        from .gui import run
        return run()

    from .cat import Radio
    with Radio(a.port, a.baud) as r:
        if a.action == "info":
            print(f"FT-991A answered on {a.port} at {a.baud} baud. VFO-A {r.vfo_a() / 1e6:.6f} MHz")
            return 0
        from .backup import make_backup, save_backup
        def prog(label):
            return lambda i, n: print(f"\r{label} {i}/{n}", end="", flush=True)
        mems = r.read_all_memories(prog("memories")); print()
        menus = r.read_all_menus(prog("menus")); print()
        path = save_backup(make_backup(mems, menus, note="CLI backup"))
        used = sum(1 for m in mems.values() if m)
        print(f"Saved {used} used channels and {len(menus)} menu items to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
