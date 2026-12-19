# FT-991A Manager

A Windows desktop app (Python + Qt) to read, back up and edit a Yaesu FT-991A's memory
channels and menu settings over the USB CAT port, styled like the radio's front panel.

## The front panel

* **Live display**: frequency, mode, VFO/memory, tone and an S-meter (or PO / SWR / ALC / COMP
  while transmitting), read from the radio a few times a second. Reading never changes the radio.
* **Band strip**: shows which band you're on and where in it. Channels are colored by band.
* **Tuning from the app** (only with writes unlocked): turn the main dial (scroll or drag),
  scroll over a digit of the frequency, double-click the frequency to type one, click a band,
  press **Tune radio** (or Enter) on a channel, or use the AF / RF / SQL knobs and **V/M**.
* **Function keys** switch between MEMORY, MENU, BACKUP and LOG (Ctrl+1..4).
* **Memory list**: edit (F2 / double-click), copy and paste channels (Ctrl+C / Ctrl+V),
  undo / redo (Ctrl+Z / Ctrl+Y), **Store VFO to channel**, CSV import / export under **More**.
* **Menu settings** are grouped (AGC, CW, SSB, Speech EQ...) and edited with dropdowns and number
  boxes that show "ORANGE" or "750 Hz" instead of raw CAT numbers. The raw value is still shown.
* **Review before writing**: every write and every restore shows a side-by-side list of
  *radio now* and *will become*.
* **DEMO port**: pick `DEMO` in the Port box to try everything with a simulated radio.

The old tkinter window is still there: `python -m ft991a classic`.

## Start

Double-click **FT-991A Manager.bat**. It creates `.venv` the first time and installs or updates
the packages (`pyserial`, `PySide6`) whenever `requirements.txt` changes, so the first start after
an update takes a minute.

Command line, read-only:

```
.venv\Scripts\python -m ft991a info      # check the link
.venv\Scripts\python -m ft991a backup    # save all memories + menus to backups\
```

## Radio link

* Use the **Enhanced** COM port of the CP2105 (COM4 here). The Standard port is for PTT/keying.
* Baud must match menu **031 CAT RATE** (this radio: 4800). 8 data bits, no parity, 2 stop bits.

## Safety

* Reading never changes the radio. Writing is off until you press **WRITES LOCKED** (top right)
  and confirm. That one switch covers memories, menus and live control (tuning, knobs, recall).
* Before the first write in a session the app saves a full backup to `backups\`.
* Every write is read back and compared; mismatches are reported in the Log.
* Menus 031-033 (CAT rate/timeout/RTS) and 087 (radio ID) are never written by the app.
* Edits are held (amber rows) until you press **Write edits** or **N EDITS PENDING · REVIEW**
  and confirm the list.
* Live control (FA, MC, VM, AG, RG, SQ commands) changes what the radio is doing now, not stored
  memories or menus, so it does not trigger the automatic backup.

## What CAT can and can't do (FT-991A)

* Memories 001-099 and PMS P-1L..P-9U (100-117): frequency, mode, 12-char tag, clarifier,
  repeater shift direction, tone squelch mode. Uses the `MT` command.
* Not available per channel over CAT: CTCSS tone frequency, DCS code, repeater offset size,
  erasing a channel, the 60 m channels.
* Menus 001-153 via `EX`. Values are the raw numbers from the CAT manual's table, shown
  next to each item.

## Live display speed

At 4800 baud (menu 031) the display updates about twice a second. Setting **031 CAT RATE** to
38400 on the radio's front panel (and the Baud box to match) makes it smoother. The app never
changes menu 031 itself.

## Tests

```
.venv\Scripts\python -m unittest discover -s tests -t .
set FT991A_GUI_TEST=1   &   rem optional: also build the Qt window
```
