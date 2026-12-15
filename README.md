# FT-991A Manager

A small Windows desktop app (Python + tkinter) to read, back up and edit a Yaesu FT-991A's
memory channels and menu settings over the USB CAT port.

## Start

Double-click **FT-991A Manager.bat** (it creates `.venv` and installs `pyserial` the first time).

Command line, read-only:

```
.venv\Scripts\python -m ft991a info      # check the link
.venv\Scripts\python -m ft991a backup    # save all memories + menus to backups\
```

## Radio link

* Use the **Enhanced** COM port of the CP2105 (COM4 here). The Standard port is for PTT/keying.
* Baud must match menu **031 CAT RATE** (this radio: 4800). 8 data bits, no parity, 2 stop bits.

## Safety

* Reading never changes the radio. Writing is off until you tick **Allow writes to radio**.
* Before the first write in a session the app saves a full backup to `backups\`.
* Every write is read back and compared; mismatches are reported in the Log.
* Menus 031-033 (CAT rate/timeout/RTS) and 087 (radio ID) are never written by the app.
* Edits are held (yellow rows) until you press **Write edits to radio** and confirm the list.

## What CAT can and can't do (FT-991A)

* Memories 001-099 and PMS P-1L..P-9U (100-117): frequency, mode, 12-char tag, clarifier,
  repeater shift direction, tone squelch mode. Uses the `MT` command.
* Not available per channel over CAT: CTCSS tone frequency, DCS code, repeater offset size,
  erasing a channel, the 60 m channels.
* Menus 001-153 via `EX`. Values are the raw numbers from the CAT manual's table, shown
  next to each item.

## Tests

```
.venv\Scripts\python -m unittest discover -s tests -t .
```
