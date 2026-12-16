# PLC Ladder

**Draw ladder logic, compile it to Mitsubishi FX program bytes, watch and control a live clone PLC, and debug the wire
protocol — all in one small local web app. No vendor software, no cloud.**

> ⚠️ **Work in progress. Reverse-engineered.** Version **0.5.0-wip**, built 2026-12-16. Reads, forces, RUN/STOP and
> program download were checked on a real FX3U clone (38400 7E1) on 2026-12-16. Contacts, coils and END are confirmed;
> timers, counters, special relays (M8013) and applied instructions still use best-guess encodings until the Rosetta
> session (FX Tools tab) reads GX's real ones out of the PLC. No warranty.

![PLC Ladder - live view](docs/images/ladder.webp)

PLC Ladder runs a tiny web server on your own computer and opens in your browser. **Ladder is the main program**; the two
tools that used to be separate apps now live in tabs beside it:

| Tab | What it does | Was |
|---|---|---|
| **Ladder** | Draw rungs, compile live, export, and (when connected) light up the diagram from the real PLC | PLC Ladder |
| **Monitor** | Connect, watch X/Y/M/S/T/C/D, force bits, write D registers, read the PLC's program, RUN/STOP | PLC Panel |
| **Probe** | Find the serial settings, fingerprint the PLC, decode captured bytes, tap GX Developer's traffic | PLC Probe |
| **FX Tools** | Rosetta: one GX session for every missing encoding. Read it back, scan memory for T/C/S, AD/DA view, DA sweep | new in 0.5 |

It is a **web app** on purpose: Python standard library only, **no tkinter**, so it runs the same on Bazzite, a
locked-down PC or a Mac.

## Run it

Double-click the launcher for your system (it sets up what it needs):

- **Windows with the GX tap (one step):** `Install-Windows-with-Tap.bat` — see [`docs/WINDOWS.md`](docs/WINDOWS.md)
- **Linux:** `PLC-Ladder-Linux.sh`  ·  **macOS:** `PLC-Ladder-Mac.command`  ·  **Windows:** `PLC-Ladder-Windows.bat`

…or `python3 ladder_server.py` (opens `http://127.0.0.1:8733`; `--no-browser` and `--port N` available). On Windows the
launcher installs `pyserial` once, quietly, so serial ports work. **No PLC handy? Press "Try demo PLC" in Monitor.**

## FX Tools: GX once, then never again

![FX Tools tab](docs/images/fxtools.webp)

<p align="center"><img src="docs/images/rosetta-flow.svg" alt="One GX session" width="100%"></p>

1. **FX Tools → Show the Rosetta program** (also [`rosetta/ROSETTA-PROGRAM.txt`](rosetta/ROSETTA-PROGRAM.txt)). Type its 72
   rows into GX Works2 (FX3U/FX3UC), Convert, Write to PLC, RUN, close GX. Nothing gets installed on the GX laptop.
2. **Read back + decode**: GX's words, row by row (read-only).
3. **Map scan**: where T, C and S live in memory (read-only).
4. **AD/DA live view** and **DA sweep** (writes D132 only, then back to 0).
5. Send the `rosetta/results` folder.

The same tools run without the app: `FX-Tools.sh` / `.command` / `.bat`, or `python3 tools/rosetta.py` and
`python3 tools/fxscan.py`. How it works: [`docs/ROSETTA.md`](docs/ROSETTA.md). **Tested against a pretend PLC only.**

## The research

Everything learned about the clone's programming port is written up as a paper: [`PAPER.md`](PAPER.md) (also
[`docs/FX3U-Clone-Research.pdf`](docs/FX3U-Clone-Research.pdf), 18 pages): the serial link, the address maps, the hidden toggle
that makes every second download vanish, the reverse-engineering method, Rosetta, and a frame cheat-sheet.
Quick app guide as PDF: [`docs/PLC-Ladder-Guide.pdf`](docs/PLC-Ladder-Guide.pdf).

## Schematic and Logic (same program, other views)
The **Schematic** tab draws your program as an electrical circuit and the **Logic** tab as logic gates. All three tabs edit one
model: change a switch in the schematic and the ladder and the gates change too. Series = AND, parallel = OR, "Wrap in NOT" =
inverter (INV). Gate views are a drawing of the same logic, not a separate program, and the XOR/NAND shapes are recognised
from the structure. Not verified on hardware (nothing about INV encoding has been checked against a real PLC).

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

Pick the serial port and settings (`38400 7E1` on the FX3U clone; `9600 7E1` is the standard for genuine PLCs) → **Connect**. Add devices to the watch list (`X0 Y1 M10 T0 C0 D0
D8001`). Everything is **read-only until you tick "Enable writing"** (with a confirmation); only then do **Force ON/OFF**,
**Set D** and **RUN/STOP** work. RUN forces M8035 + M8036 and STOP forces M8037 (confirmed on the FX3U clone,
2026-12-16). A remote RUN does not survive a power cycle: the RUN/STOP switch decides at power-up. Keep a backup of the
PLC program first.

## Send to PLC (program download)

Ladder → **Send to PLC…**. The PLC must be in STOP. The old program is backed up to `~/PLCProbe/backups/` first. Then:
start frame `E7 760E` → program chunks (`E11` at 805C) → **each chunk read back** → `E8 760E` → commit `B`.

The FX3U clone **ignores every second download**: its start frame toggles a write-enable latch, and it answers "OK"
either way. (This is why GX Works2 downloads seemed to fail at random.) PLC Ladder handles it:
- a chunk that did not land is noticed straight away; the bracket is reopened and the chunk written again (about 1 s);
- after a successful download it re-arms the latch, so the next download, yours or GX's, lands first time;
- nothing is committed until the whole program reads back correctly, so a dud never leaves half a program;
- if the PLC ignores every retry, the next send is **held for 45 s** and a **countdown prompt** offers to wait and
  send automatically (the hold is remembered in `~/PLCProbe/write_cooldown.json`, so it survives an app restart).

## Checking against GX Developer

Use the Rosetta session (FX Tools tab, above). The older one-program route (Flasher test → Compare with PLC) is kept in
[`docs/GX-TEST-PROGRAM.md`](docs/GX-TEST-PROGRAM.md).

## Probe

- **Find settings** — tries 7E1 at every speed first (38400 for the FX3U clone, 9600 for genuine PLCs), then other
  framings, with read-only requests. A setting only counts when a read comes back as a clean data frame and passes 3
  re-checks (at the right speed but wrong framing the clone still ACKs ENQ, which used to fool it). A second pass runs
  if nothing answers. Then it fingerprints the PLC: type (D8001 + D8101), run state, and the start of the program.
  Results are saved in `~/PLCProbe/…`.
- **Decode bytes** — paste hex or a `log.jsonl` from a probe/tap and get plain English, or disassemble program bytes.
- **Tap GX** — sit between GX Developer and the PLC, pass the bytes through, record and decode both directions. Writes
  from GX are **blocked** unless you tick *Let writes through*. With writes let through, the tap **reads every download
  back** once GX goes quiet and prints `TAP CHECK: … LANDED` or `IGNORED`; an ignored one is **replayed once** by the
  tap (it then lands), and the write-enable latch is re-armed so GX's next download lands first time. Windows needs a com0com pair: run
  `windows\Setup-FxTap.bat` once (untested on real Windows). On Linux leave the GX-side port blank.

The old command-line tool still works: `python3 plcprobe.py probe|decode|disasm|tap --help`.

## The opcode scheme (and its big caveats)

A step is a 16-bit word: `(operation << 12) | (device-type nibble << 8) | (device number)`. That reproduces the one
real program we have — `02 24 03 C5 0F 00` = `LD X2 / OUT Y3 / END`. Beyond that sample it is **unverified**.

- **Applied instructions:** the opcode word is `2 × FNC + 16` (it matches every entry in the clone firmware table:
  CMP 0x24, MOV 0x28, ADD 0x38, INC 0x40…). The *operands* (K = `0x8000|K`, D = `0x8600|n`) are a **best guess**.
- **Timers/counters:** `OUT T0 K50` = OUT word + preset word, also a best guess from the firmware notes.
- Device numbers above 255 (large M/S ranges) use a best-effort block scheme; D presets are limited to D0–D255.

Treat all bytes beyond LD/OUT/END as a hypothesis to confirm with the Rosetta session (FX Tools). The app flags every
guess in *Messages*. LD/OUT for X, Y and M and END are confirmed by running programs on the clone; `LD M8013` as
`2F0D` read back as the factory program (a wrong code, or a dud download; Rosetta settles it).

## How it's built

- `ladder.py` — compiler: ladder model → instruction list → FX words. Pure and tested.
- `plcservice.py` — the live session (monitor/force/write/read program) and the probe/tap background job.
- `plccore.py` / `fxlink.py` — the FX protocol client and shared protocol library.
- `ladder_server.py` — standard-library web server + JSON API. `plcprobe.py` — the command-line probe.
- `web/` — `index.html`, `style.css`, `app.js`. Vanilla JS, no framework, no external libraries.
- `windows/` — com0com virtual-port setup for the Tap on Windows.
- `fxtools_service.py` + `tools/rosetta.py`, `tools/fxscan.py`, `tools/fxwire.py` — the FX Tools tab and its command-line tools.
- `tools/make_guide.py` — rebuilds `docs/PLC-Ladder-Guide.pdf` (standard library only): `python3 tools/make_guide.py`.
- `tools/make_paper.py` + `tools/make_pdf.py` — rebuild `PAPER.md` and `docs/FX3U-Clone-Research.pdf` from the docs.

Research notes ([`docs/RESEARCH-NOTES.md`](docs/RESEARCH-NOTES.md): everything learned on the real PLC), the method
([`docs/METHOD.md`](docs/METHOD.md)), the frame cheat-sheet, protocol log and the archived source material (the Chinese protocol
docs in our own words, clone firmware notes) are in [`docs/`](docs/). Verbatim copies of third-party pages stay in
`docs/archive/raw-captures/`, which is in the zip but not published (`.gitignore`). Tests:
`python3 -m unittest discover -s tests` (74 tests, no hardware needed).

## Licence

PolyForm Noncommercial 1.0.0 — free for non-commercial use, with credit to Matthew Armstrong
(<https://github.com/The-Dorkknight>). See `LICENSE.md`.

Required Notice: Copyright Matthew Armstrong
