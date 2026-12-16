# Rosetta: every missing encoding from one GX session

<p align="center"><img src="images/rosetta-flow.svg" alt="One GX session, then never again" width="100%"><br><sub>Type it once in GX, write it, switch to RUN. Everything after that happens on the Linux laptop.</sub></p>

The open questions were all of the same kind: how does GX store a timer, a counter, a special relay, an applied
instruction, an AD/DA register? Rosetta asks all of them in one program. You type it into GX Works2 once, write it to
the PLC, and close GX for good. The decoding happens on the Linux laptop with read-only tools.

**Nothing is installed on the GX laptop and it stays offline.** The tap is not needed: the PLC itself keeps the words
GX wrote, and reading program memory back from `805C` is confirmed. A tap log still works as an input if one ever
exists (see the end of this part).

Status (2026-12-16): the program, decoder and scanner are written and tested against a pretend PLC only (14 automated
tests). **Nothing here has met GX or the clone yet.** The demo encodings in the tests are made up; they prove the
tools, not the PLC.

## What one session answers

| Section | Rows | What it settles |
| --- | --- | --- |
| 1 New device types as contacts | 12 | Device group and numbering for T (100 ms, 10 ms, retentive), C (16- and 32-bit), S, M8000/M8013, M above 255, M1536, octal X17 and Y21 |
| 2 Contact flavours | 9 | Operation codes for ANI, OR, ORI, ANDP, ANDF, ORP, INV, compare contacts AND= and ANDD= |
| 3 Timers and counters | 6 | Timer and counter coils with K presets, a D preset, a 32-bit preset above 32767 |
| 4 Set / reset / pulse | 9 | SET/RST on S, M, T, C and D; PLS and PLF |
| 5 Applied instructions | 19 | MOV, MOVP, DMOV, ADD, SUB, MUL, DIV, INC, DEC, CMP, BMOV, FMOV, and how K, H, D, T, C, KnX, KnM and Z-indexed operands are stored |
| 6 Built-in AD/DA | 4 | `MOV D8030 D130`, `MOV D8031 D131`, `MOV D132 D8033`, `MOV D133 D8034` |
| 7 Master control | 2 | MC N0 and MCR N0 |
| 8 Live signals | 8 | Things that move by themselves in RUN, so the scanner can find where T, C and S live in RAM |
| 9 Drawn rungs | 3 | MPS/MPP, ORB and ANB, which GX makes from a drawing |

## How it decodes without knowing the answers

- **Anchors.** Every row begins with `LDI M<row>`: `LDI M0`, `LDI M1`, `LDI M2` ... The decoder looks for any word
  value `B` where `B+0, B+1, B+2 ...` appear in order. That cuts the stored program into rows even if every other
  encoding is unknown. (The prediction is `3800 + n`; if LDI turns out different, the decoder still finds them.)
- **One unknown per row.** Each row also ends with a coil whose shape is known (`OUT M1xx`). The decoder checks it,
  strips it, and whatever words are left belong to the one unknown instruction.
- **Odd numbers.** Operands use values that appear nowhere else (K1234, K123456, H1F2E, K89, T201...). The decoder hunts
  for each one in the words, whole or split byte by byte, and says where it found it.
- **A failed download shows up.** If the anchors are missing, the decoder says the download probably did not land: the
  clone ignores every second download and still tells GX it worked. Write again from GX, then read back again.

The 1 Hz Y0 flasher test from before is not repeated here. Rosetta covers its timer and M8013 questions, and its rows
never drive a Y output. (The old `LD M8013` test read back as `2400`, the first word of the factory program. That may
have been a wrong encoding or a dud download. Rosetta settles it either way.)

## The session, step by step

**On the GX laptop (once):**

1. GX Works2: **Project -> New**, FXCPU, **FX3U/FX3UC**, Simple project, Ladder.
2. Type the program from [`rosetta/ROSETTA-PROGRAM.txt`](../rosetta/ROSETTA-PROGRAM.txt). In the empty ladder, type
   each line and press Enter (`LDI M0`, Enter, `AND T5`, Enter, `OUT M100`, Enter ...). Draw the last three rungs as
   shown. It takes about 30 minutes. **Keep the order exactly.**
3. **Convert** (F4). It must compile without errors. Optionally save the project (it is your backup of the typing).
4. Online -> **Write to PLC** (Program + Parameter), PLC in STOP, COM5 at 38.4 kbps as before.
5. Switch the PLC to **RUN**. Close GX. That is the last time.

**On the Linux laptop (as often as you like):**

6. Open PLC Ladder's **FX Tools** tab (same buttons), or double-click **FX-Tools.sh**, or run the commands below:

| Menu | Command | Reads or writes | Result |
| --- | --- | --- | --- |
| 1 Rosetta readback | `python3 tools/rosetta.py readback` | reads program memory | Row-by-row table of GX's words, and the rules they imply |
| 2 Map scan | `python3 tools/fxscan.py map --seconds 40` | reads basic `0000-0FFF` | Where T values, C values, S bits and T/C contacts live (from T12 counting, C11 counting, S31 and T13 blinking, T10 = 123 ...) |
| 3 AD/DA live view | `python3 tools/fxscan.py adda` | reads D8000-D8079, D130-D133 | Turn a pot on each AD input: the registers that follow your hand are the AD channels |
| 4 DA sweep | `python3 tools/fxscan.py adda --sweep-da D132` | **writes D132** (confirmed `E10` frame) | D132 steps 0/250/500/750/1000 every 8 s; Rosetta copies it into D8033. Measure DA0 with a meter |

7. Send the `rosetta/results` folder (each run saves a `.md` report and a `.json`).

If readback says the anchors are missing, power-cycle the PLC, open GX once more, **Write to PLC** again, and read back.
That is the dud-download quirk, not a typing problem. It is the only reason GX might be needed a second time.

## Safety

- Rosetta never writes a Y output. The flasher, counters and clock rows only move internal relays.
- The DA outputs start at 0 (D132 = D133 = 0). Menu 4 drives DA0 up to full scale. Disconnect anything on the DA
  output that must not move.
- Every tool except menu 4 (and `--set`) is read-only.

## What it cannot answer

- **Force addresses** (what GX sends to force X, S, T or C) and **monitor read addresses** are only visible on the
  wire. Map scan finds the RAM addresses, which is usually what forces and monitor reads use. The tap would confirm
  it, if it ever runs.
- **Pointer instructions** (CJ, CALL with P labels) and **STL** are left out. They need extra GX editing steps that
  could stop the session with compile errors.
- The vendor register map for the AD/DA (D8030, D8031, D8033, D8034) comes from one similar board's manual
  ([roudon.com FX3U manual](https://www.roudon.com/file/fx3u-manual-686615437159.pdf)). Menu 3 shows which registers
  really move on this board.

## If a tap log exists

`python3 tools/rosetta.py decode ~/PLCProbe/tap_<date>/log.jsonl` rebuilds program memory from GX's `E11` writes, and
from `E01` reads with the PLC's replies, then decodes it the same way. With no file given, it picks the newest tap
folder.
