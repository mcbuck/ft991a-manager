"""Tkinter GUI for FT-991A Manager."""
from __future__ import annotations

import csv
import json
import os
import queue
import threading
import traceback
import tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox, filedialog

from . import __version__
from .backup import BACKUP_DIR, make_backup, save_backup, load_backup, plan_restore
from .cat import Radio, RadioError, BAUD_RATES, PROTECTED_MENUS, available_ports, normalize_menu_value
from .memory import (MemoryChannel, CHANNELS, MODES, MODE_CODES, TONE_MODES, SHIFTS, channel_label,
                     CSV_FIELDS, to_csv_row, from_csv_row)
from .menu_defs import MENU

SETTINGS = Path(__file__).resolve().parent.parent / "settings.json"


def load_settings():
    try:
        return json.loads(SETTINGS.read_text())
    except Exception:
        return {"port": "COM4", "baud": 4800}


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"FT-991A Manager {__version__}")
        self.geometry("1000x680")
        self.minsize(820, 520)

        self.radio: Radio | None = None
        self.mems: dict[int, MemoryChannel | None] = {}      # as last read from radio
        self.pending_mems: dict[int, MemoryChannel] = {}     # edited, not yet written
        self.menus: dict[int, str] = {}
        self.pending_menus: dict[int, str] = {}
        self.session_backup: Path | None = None
        self.busy = False
        self._q: queue.Queue = queue.Queue()

        s = load_settings()
        self.port_var = tk.StringVar(value=s.get("port", "COM4"))
        self.baud_var = tk.StringVar(value=str(s.get("baud", 4800)))
        self.allow_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(value="Not connected")

        self._build_top()
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=6, pady=(0, 4))
        self._build_memories(nb)
        self._build_menus(nb)
        self._build_backup(nb)
        self._build_bottom()
        self.after(50, self._poll)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------------ layout
    def _build_top(self):
        f = ttk.Frame(self, padding=6)
        f.pack(fill="x")
        ttk.Label(f, text="Port").pack(side="left")
        ports = [p for p, _ in available_ports()] or ["COM4"]
        self.port_cb = ttk.Combobox(f, textvariable=self.port_var, values=ports, width=8)
        self.port_cb.pack(side="left", padx=4)
        ttk.Label(f, text="Baud").pack(side="left")
        ttk.Combobox(f, textvariable=self.baud_var, values=[str(b) for b in BAUD_RATES],
                     width=7, state="readonly").pack(side="left", padx=4)
        self.conn_btn = ttk.Button(f, text="Connect", command=self.toggle_connect)
        self.conn_btn.pack(side="left", padx=6)
        ttk.Label(f, textvariable=self.status_var).pack(side="left", padx=6)
        self.allow_cb = tk.Checkbutton(f, text="Allow writes to radio", variable=self.allow_var,
                                       command=self._on_allow, fg="#b00000",
                                       selectcolor="#ffe0e0")
        self.allow_cb.pack(side="right")

    def _build_bottom(self):
        f = ttk.Frame(self, padding=(6, 0, 6, 6))
        f.pack(fill="x")
        self.prog = ttk.Progressbar(f, length=220)
        self.prog.pack(side="right")
        self.prog_lbl = ttk.Label(f, text="")
        self.prog_lbl.pack(side="right", padx=6)

    def _tree(self, parent, cols, widths):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        tv = ttk.Treeview(frame, columns=cols, show="headings", selectmode="extended")
        for c, w in zip(cols, widths):
            tv.heading(c, text=c)
            tv.column(c, width=w, anchor="w", stretch=c in ("Tag", "Name", "Allowed values"))
        sb = ttk.Scrollbar(frame, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        tv.tag_configure("pending", background="#fff3b0")
        tv.tag_configure("empty", foreground="#999999")
        tv.tag_configure("protected", foreground="#777777")
        return tv

    def _build_memories(self, nb):
        tab = ttk.Frame(nb, padding=6)
        nb.add(tab, text="Memory channels")
        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=(0, 4))
        ttk.Button(bar, text="Read all from radio", command=self.read_memories).pack(side="left")
        ttk.Button(bar, text="Edit…", command=self.edit_memory).pack(side="left", padx=4)
        ttk.Button(bar, text="Discard edits", command=self.discard_mem_edits).pack(side="left")
        ttk.Button(bar, text="Write edits to radio", command=self.write_memories).pack(side="left", padx=4)
        ttk.Button(bar, text="Import CSV…", command=self.import_csv).pack(side="right")
        ttk.Button(bar, text="Export CSV…", command=self.export_csv).pack(side="right", padx=4)
        self.show_empty = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text="Show empty", variable=self.show_empty,
                        command=self.refresh_mem_tree).pack(side="right", padx=8)
        cols = ("Ch", "Tag", "Frequency (MHz)", "Mode", "Shift", "Tone", "Clarifier", "")
        self.mem_tv = self._tree(tab, cols, (60, 140, 120, 90, 70, 110, 110, 70))
        self.mem_tv.bind("<Double-1>", lambda e: self.edit_memory())
        self.refresh_mem_tree()

    def _build_menus(self, nb):
        tab = ttk.Frame(nb, padding=6)
        nb.add(tab, text="Menu settings")
        bar = ttk.Frame(tab)
        bar.pack(fill="x", pady=(0, 4))
        ttk.Button(bar, text="Read all from radio", command=self.read_menus).pack(side="left")
        ttk.Button(bar, text="Edit…", command=self.edit_menu).pack(side="left", padx=4)
        ttk.Button(bar, text="Discard edits", command=self.discard_menu_edits).pack(side="left")
        ttk.Button(bar, text="Write edits to radio", command=self.write_menus).pack(side="left", padx=4)
        ttk.Label(bar, text="Filter").pack(side="right")
        self.menu_filter = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.menu_filter, width=18)
        e.pack(side="right", padx=4)
        self.menu_filter.trace_add("write", lambda *a: self.refresh_menu_tree())
        cols = ("No", "Name", "Value", "Allowed values", "")
        self.menu_tv = self._tree(tab, cols, (50, 190, 90, 520, 70))
        self.menu_tv.bind("<Double-1>", lambda e: self.edit_menu())
        self.refresh_menu_tree()

    def _build_backup(self, nb):
        tab = ttk.Frame(nb, padding=10)
        nb.add(tab, text="Backup / restore")
        ttk.Label(tab, text="A backup reads every memory channel and every menu item from the radio "
                            "and saves them to a JSON file. Reading never changes the radio.",
                  wraplength=760).pack(anchor="w")
        row = ttk.Frame(tab)
        row.pack(anchor="w", pady=8)
        ttk.Button(row, text="Back up radio now", command=self.backup_now).pack(side="left")
        ttk.Button(row, text="Restore from backup…", command=self.restore).pack(side="left", padx=6)
        ttk.Button(row, text="Open backups folder", command=self.open_backups).pack(side="left")
        ttk.Button(row, text="Load backup into view (no radio)", command=self.view_backup).pack(side="left", padx=6)
        ttk.Label(tab, text="Restore compares the backup with the radio and writes only what differs, "
                            "after you confirm the list. Menus 031-033 (CAT link) and 087 are never written.",
                  wraplength=760).pack(anchor="w")
        ttk.Label(tab, text="Log").pack(anchor="w", pady=(10, 0))
        self.log_txt = tk.Text(tab, height=18, wrap="word")
        self.log_txt.pack(fill="both", expand=True)

    # ------------------------------------------------------------------ helpers
    def log(self, msg):
        self.log_txt.insert("end", msg + "\n")
        self.log_txt.see("end")

    def _poll(self):
        try:
            while True:
                fn = self._q.get_nowait()
                fn()
        except queue.Empty:
            pass
        self.after(50, self._poll)

    def ui(self, fn):
        """Run fn on the Tk thread."""
        self._q.put(fn)

    def run_bg(self, label, work, done=None):
        """Run work(progress) on a thread; done(result) on the Tk thread."""
        if self.busy:
            messagebox.showinfo("Busy", "Another radio operation is still running.")
            return
        self.busy = True
        self.prog_lbl.config(text=label)
        self.prog["value"] = 0

        def progress(i, n):
            self.ui(lambda: (self.prog.configure(maximum=n, value=i)))

        def runner():
            try:
                res = work(progress)
                err = None
            except Exception as e:     # noqa: BLE001
                res, err = None, e
                traceback.print_exc()

            def finish():
                self.busy = False
                self.prog_lbl.config(text="")
                if err:
                    self.log(f"ERROR during {label}: {err}")
                    messagebox.showerror(label, str(err))
                elif done:
                    done(res)
            self.ui(finish)
        threading.Thread(target=runner, daemon=True).start()

    def need_radio(self):
        if not (self.radio and self.radio.is_open):
            messagebox.showwarning("Not connected", "Connect to the radio first.")
            return False
        return True

    def need_writes(self):
        if not self.need_radio():
            return False
        if not self.allow_var.get():
            messagebox.showwarning("Writes are off",
                                   "Tick 'Allow writes to radio' (top right) before writing.")
            return False
        return True

    # ------------------------------------------------------------------ connection
    def toggle_connect(self):
        if self.radio and self.radio.is_open:
            self.radio.close()
            self.radio = None
            self.allow_var.set(False)
            self.status_var.set("Not connected")
            self.conn_btn.config(text="Connect")
            self.log("Disconnected.")
            return
        port, baud = self.port_var.get(), int(self.baud_var.get())

        def work(progress):
            return Radio(port, baud).open()

        def done(r):
            self.radio = r
            r.allow_writes = False
            self.allow_var.set(False)
            self.status_var.set(f"Connected: FT-991A on {port} @ {baud}")
            self.conn_btn.config(text="Disconnect")
            self.log(f"Connected to FT-991A on {port} at {baud} baud.")
            SETTINGS.write_text(json.dumps({"port": port, "baud": baud}))
        self.run_bg("Connecting", work, done)

    def _on_allow(self):
        if self.allow_var.get():
            if not (self.radio and self.radio.is_open):
                self.allow_var.set(False)
                return
            ok = messagebox.askyesno(
                "Allow writes",
                "Allow this app to change memories and settings on the radio?\n\n"
                "Before the first write, the app takes a full backup automatically. "
                "Every write is read back to verify it.")
            if not ok:
                self.allow_var.set(False)
        if self.radio:
            self.radio.allow_writes = self.allow_var.get()

    def _on_close(self):
        if self.pending_mems or self.pending_menus:
            if not messagebox.askyesno("Unsaved edits", "You have edits not written to the radio. Quit anyway?"):
                return
        if self.radio:
            self.radio.close()
        self.destroy()

    def ensure_session_backup(self, progress):
        """Called on the worker thread before the first write of a session."""
        if self.session_backup:
            return
        mems = self.radio.read_all_memories(progress)
        menus = self.radio.read_all_menus(progress)
        path = save_backup(make_backup(mems, menus, note="automatic backup before first write"))
        self.session_backup = path
        self.ui(lambda: self.log(f"Automatic backup saved: {path}"))

    # ------------------------------------------------------------------ memories
    def mem_view(self, ch):
        return self.pending_mems.get(ch, self.mems.get(ch))

    def refresh_mem_tree(self):
        tv = self.mem_tv
        sel = tv.selection()
        tv.delete(*tv.get_children())
        for ch in CHANNELS:
            mc = self.mem_view(ch)
            if mc is None and not self.show_empty.get() and ch not in self.pending_mems:
                continue
            tags = ()
            if ch in self.pending_mems:
                tags = ("pending",)
            if mc is None:
                state = "" if ch in self.mems else "not read"
                vals = (channel_label(ch), "", "", "", "", "", "", state or "empty")
                tags = ("empty",)
            else:
                clar = "" if not (mc.rx_clar or mc.tx_clar or mc.clar_offset) else \
                    f"{mc.clar_offset:+d} Hz {'RX' if mc.rx_clar else ''}{'TX' if mc.tx_clar else ''}"
                vals = (mc.label, mc.tag, f"{mc.freq_hz / 1e6:.6f}", mc.mode_name, SHIFTS[mc.shift],
                        TONE_MODES[mc.tone_mode], clar, "edited" if ch in self.pending_mems else "")
            tv.insert("", "end", iid=str(ch), values=vals, tags=tags)
        for s in sel:
            if tv.exists(s):
                tv.selection_add(s)

    def read_memories(self):
        if not self.need_radio():
            return

        def done(res):
            self.mems = res
            self.refresh_mem_tree()
            self.log(f"Read {len(res)} channels, {sum(1 for m in res.values() if m)} in use.")
        self.run_bg("Reading memories", lambda p: self.radio.read_all_memories(p), done)

    def edit_memory(self):
        sel = self.mem_tv.selection()
        if not sel:
            return
        ch = int(sel[0])
        cur = self.mem_view(ch)
        MemoryDialog(self, ch, cur, self._on_mem_edited)

    def _on_mem_edited(self, mc: MemoryChannel):
        orig = self.mems.get(mc.channel)
        if orig is not None and orig.same_settings(mc):
            self.pending_mems.pop(mc.channel, None)
        else:
            self.pending_mems[mc.channel] = mc
        self.refresh_mem_tree()

    def discard_mem_edits(self):
        self.pending_mems.clear()
        self.refresh_mem_tree()

    def write_memories(self):
        if not self.pending_mems:
            messagebox.showinfo("Nothing to write", "No edited channels.")
            return
        if not self.need_writes():
            return
        items = [self.pending_mems[k] for k in sorted(self.pending_mems)]
        lines = []
        for mc in items:
            old = self.mems.get(mc.channel)
            lines.append(f"{mc.label}: {old.summary() if old else '(empty)'}  ->  {mc.summary()}")
        if not ConfirmDialog.ask(self, "Write memory channels",
                                 f"Write {len(items)} channel(s) to the radio?", lines):
            return

        def work(progress):
            self.ensure_session_backup(progress)
            results = []
            for i, mc in enumerate(items):
                try:
                    back = self.radio.write_memory(mc)
                    results.append((mc.channel, back, None))
                except Exception as e:      # noqa: BLE001
                    results.append((mc.channel, None, e))
                progress(i + 1, len(items))
            return results

        def done(results):
            for ch, back, err in results:
                if err:
                    self.log(f"Channel {channel_label(ch)}: FAILED: {err}")
                else:
                    self.mems[ch] = back
                    self.pending_mems.pop(ch, None)
                    self.log(f"Channel {back.label}: written and verified ({back.summary()}).")
            self.refresh_mem_tree()
            bad = [r for r in results if r[2]]
            if bad:
                messagebox.showerror("Some writes failed", f"{len(bad)} channel(s) failed. See the log tab.")
        self.run_bg("Writing memories", work, done)

    def export_csv(self):
        rows = [self.mem_view(ch) for ch in CHANNELS if self.mem_view(ch)]
        if not rows:
            messagebox.showinfo("Nothing to export", "Read the memories from the radio first.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")],
                                            initialfile="ft991a-memories.csv")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
            w.writeheader()
            for mc in rows:
                w.writerow(to_csv_row(mc))
        self.log(f"Exported {len(rows)} channels to {path}")

    def import_csv(self):
        path = filedialog.askopenfilename(filetypes=[("CSV", "*.csv")])
        if not path:
            return
        n, errors = 0, []
        with open(path, newline="", encoding="utf-8-sig") as f:
            for i, row in enumerate(csv.DictReader(f), start=2):
                try:
                    mc = from_csv_row(row)
                    mc.validate()
                    self._on_mem_edited(mc)
                    n += 1
                except Exception as e:      # noqa: BLE001
                    errors.append(f"line {i}: {e}")
        self.log(f"Imported {n} channels from {path} as edits (not yet written to the radio).")
        for e in errors:
            self.log("  " + e)
        if errors:
            messagebox.showwarning("Import", f"{len(errors)} row(s) skipped. See the log tab.")

    # ------------------------------------------------------------------ menus
    def refresh_menu_tree(self):
        tv = self.menu_tv
        tv.delete(*tv.get_children())
        flt = self.menu_filter.get().strip().lower()
        for n, (name, desc, _w) in sorted(MENU.items()):
            if flt and flt not in name.lower() and flt not in f"{n:03d}":
                continue
            val = self.pending_menus.get(n, self.menus.get(n, ""))
            tags, note = (), ""
            if n in self.pending_menus:
                tags, note = ("pending",), "edited"
            elif n in PROTECTED_MENUS:
                tags, note = ("protected",), "locked"
            tv.insert("", "end", iid=str(n), values=(f"{n:03d}", name, val, desc, note), tags=tags)

    def read_menus(self):
        if not self.need_radio():
            return

        def done(res):
            self.menus = res
            self.refresh_menu_tree()
            self.log(f"Read {len(res)} menu items.")
        self.run_bg("Reading menus", lambda p: self.radio.read_all_menus(p), done)

    def edit_menu(self):
        sel = self.menu_tv.selection()
        if not sel:
            return
        n = int(sel[0])
        if n in PROTECTED_MENUS:
            messagebox.showinfo("Locked", f"Menu {n:03d} is locked in this app: {PROTECTED_MENUS[n]}. "
                                          "Change it on the radio's front panel if you need to.")
            return
        if n not in self.menus:
            messagebox.showinfo("Read first", "Read the menu settings from the radio first.")
            return
        name, desc, _ = MENU[n]
        cur = self.pending_menus.get(n, self.menus[n])
        MenuDialog(self, n, name, desc, self.menus[n], cur, self._on_menu_edited)

    def _on_menu_edited(self, n, value):
        if value == self.menus.get(n):
            self.pending_menus.pop(n, None)
        else:
            self.pending_menus[n] = value
        self.refresh_menu_tree()

    def discard_menu_edits(self):
        self.pending_menus.clear()
        self.refresh_menu_tree()

    def write_menus(self):
        if not self.pending_menus:
            messagebox.showinfo("Nothing to write", "No edited menu items.")
            return
        if not self.need_writes():
            return
        items = sorted(self.pending_menus.items())
        lines = [f"{n:03d} {MENU[n][0]}: {self.menus.get(n)}  ->  {v}" for n, v in items]
        if not ConfirmDialog.ask(self, "Write menu settings",
                                 f"Write {len(items)} menu item(s) to the radio?", lines):
            return

        def work(progress):
            self.ensure_session_backup(progress)
            results = []
            for i, (n, v) in enumerate(items):
                try:
                    results.append((n, self.radio.write_menu(n, v, self.menus.get(n)), None))
                except Exception as e:      # noqa: BLE001
                    results.append((n, None, e))
                progress(i + 1, len(items))
            return results

        def done(results):
            for n, back, err in results:
                if err:
                    self.log(f"Menu {n:03d}: FAILED: {err}")
                else:
                    self.menus[n] = back
                    self.pending_menus.pop(n, None)
                    self.log(f"Menu {n:03d} {MENU[n][0]}: set to {back} and verified.")
            self.refresh_menu_tree()
            if any(r[2] for r in results):
                messagebox.showerror("Some writes failed", "See the log tab.")
        self.run_bg("Writing menus", work, done)

    # ------------------------------------------------------------------ backup / restore
    def backup_now(self):
        if not self.need_radio():
            return

        def work(progress):
            mems = self.radio.read_all_memories(progress)
            menus = self.radio.read_all_menus(progress)
            return mems, menus, save_backup(make_backup(mems, menus, note="manual backup"))

        def done(res):
            mems, menus, path = res
            self.mems, self.menus = mems, menus
            self.session_backup = self.session_backup or path
            self.refresh_mem_tree()
            self.refresh_menu_tree()
            self.log(f"Backup saved: {path}")
        self.run_bg("Backing up", work, done)

    def open_backups(self):
        BACKUP_DIR.mkdir(exist_ok=True)
        os.startfile(BACKUP_DIR)     # Windows

    def view_backup(self):
        path = filedialog.askopenfilename(initialdir=BACKUP_DIR, filetypes=[("Backup", "*.json")])
        if not path:
            return
        data, mems, menus = load_backup(path)
        if self.pending_mems or self.pending_menus:
            if not messagebox.askyesno("Discard edits", "Loading a backup into the view discards current edits. Continue?"):
                return
        self.pending_mems.clear()
        self.pending_menus.clear()
        self.mems, self.menus = mems, menus
        self.refresh_mem_tree()
        self.refresh_menu_tree()
        self.log(f"Showing backup from {data.get('created')} ({path}). Nothing was sent to the radio. "
                 "Read from radio again before editing.")

    def restore(self):
        if not self.need_writes():
            return
        path = filedialog.askopenfilename(initialdir=BACKUP_DIR, filetypes=[("Backup", "*.json")])
        if not path:
            return
        data, bmems, bmenus = load_backup(path)

        def plan(progress):
            self.ensure_session_backup(progress)
            rm = self.radio.read_all_memories(progress)
            rn = self.radio.read_all_menus(progress)
            return rm, rn, plan_restore(bmems, bmenus, rm, rn)

        def planned(res):
            rm, rn, (mw, nw, notes) = res
            self.mems, self.menus = rm, rn
            self.refresh_mem_tree()
            self.refresh_menu_tree()
            for n in notes:
                self.log(n)
            if not mw and not nw:
                messagebox.showinfo("Restore", "The radio already matches this backup.")
                return
            lines = [f"Channel {m.label}: {rm[m.channel].summary() if rm.get(m.channel) else '(empty)'}"
                     f"  ->  {m.summary()}" for m in mw]
            lines += [f"Menu {n:03d} {MENU[n][0]}: {have} -> {want}" for n, have, want in nw]
            lines += [f"NOTE: {x}" for x in notes]
            if not ConfirmDialog.ask(self, "Restore", f"Restore from {data.get('created')}: "
                                     f"{len(mw)} channel(s) and {len(nw)} menu item(s) will change.", lines):
                return
            self.pending_mems = {m.channel: m for m in mw}
            self.pending_menus = {n: want for n, _h, want in nw}
            self._apply_all()
        self.run_bg("Comparing with backup", plan, planned)

    def _apply_all(self):
        mems = [self.pending_mems[k] for k in sorted(self.pending_mems)]
        menus = sorted(self.pending_menus.items())

        def work(progress):
            out = []
            total = len(mems) + len(menus)
            for i, mc in enumerate(mems):
                try:
                    out.append(("m", mc.channel, self.radio.write_memory(mc), None))
                except Exception as e:      # noqa: BLE001
                    out.append(("m", mc.channel, None, e))
                progress(i + 1, total)
            for j, (n, v) in enumerate(menus):
                try:
                    out.append(("n", n, self.radio.write_menu(n, v, self.menus.get(n)), None))
                except Exception as e:      # noqa: BLE001
                    out.append(("n", n, None, e))
                progress(len(mems) + j + 1, total)
            return out

        def done(out):
            fails = 0
            for kind, key, back, err in out:
                what = f"Channel {channel_label(key)}" if kind == "m" else f"Menu {key:03d}"
                if err:
                    fails += 1
                    self.log(f"{what}: FAILED: {err}")
                    continue
                if kind == "m":
                    self.mems[key] = back
                    self.pending_mems.pop(key, None)
                else:
                    self.menus[key] = back
                    self.pending_menus.pop(key, None)
                self.log(f"{what}: restored and verified.")
            self.refresh_mem_tree()
            self.refresh_menu_tree()
            msg = "Restore finished." if not fails else f"Restore finished with {fails} failure(s). See the log."
            messagebox.showinfo("Restore", msg)
        self.run_bg("Restoring", work, done)


class ConfirmDialog(tk.Toplevel):
    @classmethod
    def ask(cls, parent, title, heading, lines):
        d = cls(parent, title, heading, lines)
        parent.wait_window(d)
        return d.result

    def __init__(self, parent, title, heading, lines):
        super().__init__(parent)
        self.title(title)
        self.result = False
        self.transient(parent)
        self.grab_set()
        ttk.Label(self, text=heading, padding=8, font=("Segoe UI", 10, "bold")).pack(anchor="w")
        t = tk.Text(self, width=100, height=min(20, max(4, len(lines) + 1)), wrap="none")
        t.insert("1.0", "\n".join(lines))
        t.config(state="disabled")
        t.pack(fill="both", expand=True, padx=8)
        b = ttk.Frame(self, padding=8)
        b.pack(fill="x")
        ttk.Button(b, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(b, text="Write to radio", command=self._ok).pack(side="right", padx=6)

    def _ok(self):
        self.result = True
        self.destroy()


class MemoryDialog(tk.Toplevel):
    def __init__(self, parent, ch, mc: MemoryChannel | None, on_ok):
        super().__init__(parent)
        self.title(f"Memory channel {channel_label(ch)}")
        self.transient(parent)
        self.grab_set()
        self.ch, self.on_ok = ch, on_ok
        mc = mc or MemoryChannel(channel=ch, freq_hz=14_200_000, mode="2")
        self.vars = {
            "tag": tk.StringVar(value=mc.tag),
            "freq": tk.StringVar(value=f"{mc.freq_hz / 1e6:.6f}"),
            "mode": tk.StringVar(value=mc.mode_name),
            "shift": tk.StringVar(value=SHIFTS[mc.shift]),
            "tone": tk.StringVar(value=TONE_MODES[mc.tone_mode]),
            "clar": tk.StringVar(value=str(mc.clar_offset)),
            "rx": tk.BooleanVar(value=mc.rx_clar),
            "tx": tk.BooleanVar(value=mc.tx_clar),
        }
        f = ttk.Frame(self, padding=10)
        f.pack(fill="both")
        r = 0

        def row(label, widget):
            nonlocal r
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=2)
            widget.grid(row=r, column=1, sticky="we", pady=2)
            r += 1
        row("Tag (max 12)", ttk.Entry(f, textvariable=self.vars["tag"], width=20))
        row("Frequency (MHz)", ttk.Entry(f, textvariable=self.vars["freq"], width=20))
        row("Mode", ttk.Combobox(f, textvariable=self.vars["mode"], values=list(MODES.values()), state="readonly"))
        row("Repeater shift", ttk.Combobox(f, textvariable=self.vars["shift"], values=list(SHIFTS.values()), state="readonly"))
        row("Tone squelch", ttk.Combobox(f, textvariable=self.vars["tone"], values=list(TONE_MODES.values()), state="readonly"))
        row("Clarifier offset (Hz)", ttk.Entry(f, textvariable=self.vars["clar"], width=20))
        row("", ttk.Checkbutton(f, text="RX clarifier on", variable=self.vars["rx"]))
        row("", ttk.Checkbutton(f, text="TX clarifier on", variable=self.vars["tx"]))
        ttk.Label(f, text="Tone frequency / DCS code and offset size can't be set per channel over CAT.",
                  foreground="#666", wraplength=300).grid(row=r, column=0, columnspan=2, sticky="w", pady=(6, 0))
        b = ttk.Frame(self, padding=8)
        b.pack(fill="x")
        ttk.Button(b, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(b, text="OK", command=self._ok).pack(side="right", padx=6)

    def _ok(self):
        v = self.vars
        try:
            mc = MemoryChannel(
                channel=self.ch, tag=v["tag"].get().rstrip(),
                freq_hz=round(float(v["freq"].get()) * 1e6),
                mode=MODE_CODES[v["mode"].get()],
                shift={s: k for k, s in SHIFTS.items()}[v["shift"].get()],
                tone_mode={s: k for k, s in TONE_MODES.items()}[v["tone"].get()],
                clar_offset=int(v["clar"].get() or 0),
                rx_clar=v["rx"].get(), tx_clar=v["tx"].get())
            mc.validate()
        except Exception as e:      # noqa: BLE001
            messagebox.showerror("Invalid", str(e), parent=self)
            return
        self.on_ok(mc)
        self.destroy()


class MenuDialog(tk.Toplevel):
    def __init__(self, parent, n, name, desc, radio_val, cur, on_ok):
        super().__init__(parent)
        self.title(f"Menu {n:03d} {name}")
        self.transient(parent)
        self.grab_set()
        self.n, self.radio_val, self.on_ok = n, radio_val, on_ok
        f = ttk.Frame(self, padding=10)
        f.pack(fill="both")
        ttk.Label(f, text=f"{n:03d}  {name}", font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ttk.Label(f, text=f"Allowed: {desc}", wraplength=460).pack(anchor="w", pady=4)
        ttk.Label(f, text=f"Radio currently: {radio_val}   (raw value, {len(radio_val)} characters)").pack(anchor="w")
        self.var = tk.StringVar(value=cur)
        e = ttk.Entry(f, textvariable=self.var, width=20)
        e.pack(anchor="w", pady=6)
        e.focus_set()
        ttk.Label(f, text="Type the raw number from the manual's table (e.g. 1, 050, +05). "
                          "Leading zeros are added for you.", foreground="#666", wraplength=460).pack(anchor="w")
        b = ttk.Frame(self, padding=8)
        b.pack(fill="x")
        ttk.Button(b, text="Cancel", command=self.destroy).pack(side="right")
        ttk.Button(b, text="OK", command=self._ok).pack(side="right", padx=6)
        self.bind("<Return>", lambda e: self._ok())

    def _ok(self):
        from .cat import check_menu_value
        val = normalize_menu_value(self.var.get(), self.radio_val)
        try:
            check_menu_value(self.n, val, self.radio_val)
        except RadioError as e:
            messagebox.showerror("Invalid", str(e), parent=self)
            return
        self.on_ok(self.n, val)
        self.destroy()


def run():
    App().mainloop()
    return 0
