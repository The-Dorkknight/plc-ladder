# PLC Ladder

**Draw ladder logic, compile it to Mitsubishi FX program bytes, watch and control a live clone PLC, and debug the wire
protocol — all in one small local web app. No vendor software, no cloud.**

> ⚠️ **Work in progress. Reverse-engineered. Never tested on real hardware.** The compiled bytes reproduce the one real
> program we captured; timers, counters and applied instructions use best-guess encodings. No warranty.

![PLC Ladder - live view](docs/images/ladder.webp)

PLC Ladder runs a tiny web server on your own computer and opens in your browser. **Ladder is the main program**; the two
tools that used to be separate apps now live in tabs beside it:

| Tab | What it does | Was |
|---|---|---|
| **Ladder** | Draw rungs, compile live, export, and (when connected) light up the diagram from the real PLC | PLC Ladder |
| **Monitor** | Connect, watch X/Y/M/S/T/C/D, force bits, write D registers, read the PLC's program, RUN/STOP | PLC Panel |
| **Probe** | Find the serial settings, fingerprint the PLC, decode captured bytes, tap GX Developer's traffic | PLC Probe |

It is a **web app** on purpose: Python standard library only, **no tkinter**, so it runs the same on Bazzite, a
locked-down PC or a Mac.

## Run it

Double-click the launcher for your system (it sets up what it needs):

- **Windows with the GX tap (one step):** `Install-Windows-with-Tap.bat` — see [`docs/WINDOWS.md`](docs/WINDOWS.md)
- **Linux:** `PLC-Ladder-Linux.sh`  ·  **macOS:** `PLC-Ladder-Mac.command`  ·  **Windows:** `PLC-Ladder-Windows.bat`

…or `python3 ladder_server.py` (opens `http://127.0.0.1:8733`; `--no-browser` and `--port N` available). On Windows the
launcher installs `pyserial` once, quietly, so serial ports work. **No PLC handy? Press "Try demo PLC" in Monitor.**

## Ladder

1. **+ Add rung**, or **Load example**.
2. Click any element: the inspector sets its **device**, **type** and details. **+** adds a contact in series; the
   inspector's **+ Parallel branch** adds an OR.
3. **Terminate the rung** with the round **⇥ button on the right-hand power rail**. It joins the rung to a coil / load:
   pick **Output coil, Set, Reset, Timer, Counter or Instruction**. A rung with nothing on its end shows a dashed red
   wire and a pulsing button until you terminate it; press it again to add more loads in parallel.
4. Watch the **Instruction list**, **Program bytes** and **Messages** update live; **Copy / Download** them.
   **Check in decoder** sends the bytes through the Probe's disassembler as a round-trip test.

| Element | Notes |
|---|---|
| Contacts | normally-open and normally-closed, in series and in parallel |
| Coils | OUT, SET, RST on X/Y/M/S/T/C (X and Y are octal, like GX) |
| **Timer** | `OUT T0 K50` — 100 ms ticks, the box shows the time (K50 = 5.0 s). Preset `K…` or `D…` |
| **Counter** | `OUT C0 K5` — counts rising edges; reset with a `RST C0` coil |
| **Instructions** | CMP, ZCP, MOV, BMOV, FMOV, XCH, ADD, SUB, MUL, DIV, INC, DEC, WAND, WOR, WXOR, ZRST |

**Live view** (tick it in the Ladder toolbar once Monitor is connected): contacts and coils turn green when they conduct
in the real PLC, everything else dims. Reads only; it never writes.

## Monitor

Pick the serial port and settings (typically `9600 7E1`) → **Connect**. Add devices to the watch list (`X0 Y1 M10 T0 C0 D0
D8001`). Everything is **read-only until you tick "Enable writing"** (with a confirmation); only then do **Force ON/OFF**,
**Set D** and **RUN/STOP** work. RUN/STOP forces special relays M8035–M8037 and is a guess; it may do nothing on your clone.
Keep a backup of the PLC program first.

## Checking against GX Developer

Build the **Flasher test** in GX, write it to the PLC, then Ladder -> **Compare with PLC**. See [`docs/GX-TEST-PROGRAM.md`](docs/GX-TEST-PROGRAM.md) for the full walk-through, including tapping GX while it writes.

## Probe

- **Find settings** — tries the usual serial settings with read-only requests and fingerprints the PLC; results are saved
  in `~/PLCProbe/…`.
- **Decode bytes** — paste hex or a `log.jsonl` from a probe/tap and get plain English, or disassemble program bytes.
- **Tap GX** — sit between GX Developer and the PLC, pass the bytes through, record and decode both directions. Writes
  from GX are **blocked** unless you tick *Let writes through*. Windows needs a com0com pair: run
  `windows\Setup-FxTap.bat` once (untested on real Windows). On Linux leave the GX-side port blank.

The old command-line tool still works: `python3 plcprobe.py probe|decode|disasm|tap --help`.

## The opcode scheme (and its big caveats)

A step is a 16-bit word: `(operation << 12) | (device-type nibble << 8) | (device number)`. That reproduces the one
real program we have — `02 24 03 C5 0F 00` = `LD X2 / OUT Y3 / END`. Beyond that sample it is **unverified**.

- **Applied instructions:** the opcode word is `2 × FNC + 16` (it matches every entry in the clone firmware table:
  CMP 0x24, MOV 0x28, ADD 0x38, INC 0x40…). The *operands* (K = `0x8000|K`, D = `0x8600|n`) are a **best guess**.
- **Timers/counters:** `OUT T0 K50` = OUT word + preset word, also a best guess from the firmware notes.
- Device numbers above 255 (large M/S ranges) use a best-effort block scheme; D presets are limited to D0–D255.

Treat all bytes as a hypothesis to confirm with a GX capture (Probe → Tap GX). The app flags every guess in *Messages*.
**There is deliberately no "send to PLC" button yet**: a program download is a write that has never been verified.

## How it's built

- `ladder.py` — compiler: ladder model → instruction list → FX words. Pure and tested.
- `plcservice.py` — the live session (monitor/force/write/read program) and the probe/tap background job.
- `plccore.py` / `fxlink.py` — the FX protocol client and shared protocol library.
- `ladder_server.py` — standard-library web server + JSON API. `plcprobe.py` — the command-line probe.
- `web/` — `index.html`, `style.css`, `app.js`. Vanilla JS, no framework, no external libraries.
- `windows/` — com0com virtual-port setup for the Tap on Windows.

Protocol notes and the archived source material (the Chinese protocol docs, clone firmware notes) are in
[`docs/`](docs/). Tests: `python3 -m unittest discover -s tests`.

## Licence

PolyForm Noncommercial 1.0.0 — free for non-commercial use, with credit to Matthew Armstrong
(<https://github.com/The-Dorkknight>). See `LICENSE.md`.

Required Notice: Copyright Matthew Armstrong
