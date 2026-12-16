# Changelog — PLC Ladder


## 0.5.0-wip - 2026-12-16 18:30

- **FX Tools tab** (new): Rosetta program viewer (copy / download), Read back + decode, Map scan, AD/DA live view, DA sweep
  (writes D132 only, confirmed `E10` frame, set back to 0 afterwards), Decode a file (tap `log.jsonl`, rosetta `.json`, hex).
  Runs as a background job with Stop, a heartbeat and the log streamed to the page; Monitor disconnects while it runs.
- **Rosetta**: 72-row test program to type into GX once (`rosetta/ROSETTA-PROGRAM.txt`), with `LDI M<row>` anchors so the
  stored program cuts into rows without knowing the unknown encodings. Replaces the tap capture: no installs on the GX laptop.
- Command-line tools `tools/rosetta.py`, `tools/fxscan.py`, `tools/fxwire.py` and the `FX-Tools.sh` / `.command` / `.bat` menu.
- Map scan fix: whole 64-byte blocks are watched, so a counting word whose high byte had not moved yet is still found.
- The research repo (fx-protocol-research 0.2.0-wip) is bundled in: `PAPER.md` (the full paper), `docs/FX3U-Clone-Research.pdf`,
  `docs/METHOD.md`, `docs/FRAME-CHEATSHEET.md`, `docs/ROSETTA.md`, `evidence/`, `CITATION.cff`. Third-party page copies moved to
  `docs/archive/raw-captures/` (gitignored, still in the zip).
- Guide PDF gains an FX Tools page. Tab bar wraps on phone-width screens.
- 74 tests (14 new). FX Tools is tested against a pretend PLC only.
## 0.4.2-wip — 2026-12-16
First full real-hardware session (FX3U clone, D8101 = 16241, 38400 7E1, CH340 USB adapter). Everything below was
checked on the PLC; details in docs/PROTOCOL.md and docs/archive/hardware-test-2026-12-16.md.
- **Program download works.** Found why it failed: the clone's `E7 760E` start frame toggles a write-enable latch,
  so every second download is silently ignored (still ACKed). That is also why GX Works2 downloads seemed random.
  Send to PLC now reads back every chunk. On a dud it reopens the bracket at once (about 1 s), commits (`B`) only
  after a full match, then re-arms the latch so the next download lands first time.
- **Cooldown timer + prompt.** If the PLC ignores every retry, the next send is held for 45 s. Send to PLC shows a
  countdown dialog ("Wait, then send automatically" / Cancel); the button and Monitor show the time left; the
  hold is kept in `~/PLCProbe/write_cooldown.json` across restarts. `WriteCooldown.after_commit` can add a fixed
  wait after every commit for a clone that really needs one (default 0).
- **Program read fixed.** E01 reads must start at 805C. A read starting lower returns a stale parameter view that looked
  like an empty PLC.
- **Forces fixed.** `E7`/`E8` + FX3U force map (M0 = 4000, Y0 = 5E00, M8000 = 6000). The old plain `7`/`8` form gets
  no reply on the clone. **RUN/STOP confirmed** (M8035 + M8036 / M8037) and no longer labelled experimental.
- **D registers on FX3:** read/write via `E00`/`E10` at 0x4000 (0x1000 is not D0 there). Chosen automatically
  from D8101.
- **Probe:** 7E1 at every speed first (38400 7E1 first). A setting counts only with a clean data frame and 3/3
  re-checks (8N1 at the right speed ACKs ENQ but garbles data). Second pass if nothing answers. New fingerprint lines:
  run state and the start of the program (disassembled).
- **Tap:** reads back every GX download it lets through (`TAP CHECK: LANDED / IGNORED`). An ignored download is
  replayed once (it then lands) and the latch is re-armed so GX's next download lands first time. Results go into
  report.txt.
- Settings default to 38400 7E1; 57600 7E1 added. Demo mode follows the chosen settings.
- Known wrong: LD M8013 encoded as 2F0D (read back as 2400). The M8000-group encoding still needs a GX capture.
- Docs: README, GX-TEST-PROGRAM.md, PROTOCOL.md and the archive index updated with the hardware results. The quick
  guide PDF is rebuilt for 0.4.2 by the new `tools/make_guide.py` (standard library only; screenshots in
  `docs/images/guide-*.jpg`), and now says when the Tap is still needed. fxlink / plcprobe version strings now match
  the app (0.4.2-wip).
- New `docs/RESEARCH-NOTES.md`: the research write-up (setup, serial sweep, identity, address maps, program memory,
  the write-enable toggle with the log of hypotheses tested, RUN/STOP, encodings, open questions).

## 0.4.1-wip — 2026-12-02
- **FX3U found.** GX Works2 connected to the clone at 38.4 kbps and called it an FX3U/FX3UC. An FX3U reports FX2N in
  D8001, so Monitor and the Probe now also read **D8101** and show the real FX3 type.
- `GX-Flasher-Program.txt` in the top folder: the flasher and clock programs as lines to type straight into the GX Works2 /
  GX Developer ladder editor, with the connection settings that worked. docs/GX-TEST-PROGRAM.md updated for FX3U(C) at 38.4k.
- Tap: GX-side settings now default to **same as PLC side** (GX used 38.4k, not 9600).
- Send to PLC confirmation says plainly that no write to a real PLC has succeeded yet.
- Research log in docs/PROTOCOL.md; PDF quick guide added (docs/PLC-Ladder-Guide.pdf).

## 0.4.0-wip — 2026-11-12
- **One circuit, three views.** New **Schematic** tab (electrical circuit: +24 V and 0 V rails, NO/NC switch symbols, lamps,
  relay coils, timer/counter/instruction boxes, ground) and **Logic** tab (AND / OR / NOT / NAND / NOR / XOR / XNOR gates).
  They edit the same program as the Ladder tab: draw it in any of them and it appears in the other two. Click a symbol to
  edit it in the shared inspector; the Terminate button is on every rung's header.
- The program is now an expression tree, so any series/parallel nesting works (parallel of series, series of parallels),
  plus **NOT** groups (compile to INV). A pattern like (A·¬B)+(¬A·B) is drawn as one XOR gate in the Logic tab.
- Inspector: + in series (AND), + in parallel (OR), Wrap in NOT, Select enclosing group.
- Each rung shows its boolean equation. Live view colours the wires and switches in all three views.
- Old saved programs are converted automatically. Compiler accepts both the old `groups` and the new `expr` format.
- Example now includes XOR and NAND rungs. 6 new compiler tests. Compiled bytes for NOT groups (INV = FFFD) are a guess.

## 0.3.1-wip — 2026-11-09
- **One-step Windows install** `Install-Windows-with-Tap.bat`: Python (winget) + pyserial + com0com virtual COM pair + desktop
  shortcut, so GX Developer and the Tap run on the same laptop. Setup no longer needs tkinter.
- The Tap tab reads the pair the installer made, tells you which COM port to choose in GX Developer, and pre-fills the tap side.
- New docs/WINDOWS.md. (Windows scripts: syntax-checked only, never run on real Windows.)

## 0.3.0-wip — 2026-11-09
- **Flasher test** and **1 s clock test** programs built in (and documented in docs/GX-TEST-PROGRAM.md) to build in GX Developer
  and write to the PLC: a visible 1 Hz pulse on Y0 and a known program to check the encoding against.
- **Compare with PLC** tab: reads the PLC's program memory and checks it word by word against what the app compiles, row per
  instruction, with a copyable report. Answers "how does GX really encode this?" without any interception.
- Tap: separate **GX-side settings** (GX at 9600 while the clone sits at 38400).
- Special relays M8000-M8255 (e.g. M8013, the 1 s clock) compile (group F) and can be read for live view.
- Program read stops at END only on a word boundary.

## 0.2.2-wip — 2026-11-09
- Send to PLC: first real try reported "write not acknowledged". Program-write frames now wait up to 3 s (flash is slow, the
  old 0.6 s limit was probably too short); if the unexplained E77 start frame is refused it is skipped and noted; errors name the
  exact step and say what came back (timeout / NAK / raw bytes); a failed download releases E77 and writes the old program back.

## 0.2.1-wip — 2026-11-09
- **First real-hardware result:** the Probe found a clone answering at **38400 baud 7E1**, reporting FX2N V2.41 (D8001 = 24241);
  ENQ, basic read, E0 read, 64-byte read and bad-checksum refusal all behave as documented. Notes in docs/PROTOCOL.md.
- **Send to PLC** button on the Ladder tab: PLC must be in STOP; backs up the existing program to `~/PLCProbe/backups/`
  first; replays GX's captured download sequence (E77, E11 chunks at 0x805C, E87, B); reads it back and compares; restores
  the backup if the check fails. Asks for confirmation and turns writing on for the session. UNVERIFIED on a real PLC.
- Serial port lists hide inactive/phantom ports (ttyS with no hardware, macOS bluetooth/debug), USB adapters first,
  your last-used port preselected; "show inactive ports" tick box to see everything.
- After a successful Probe, Monitor (and the other dropdowns) adopt the settings it found.

## 0.2.0-wip — 2026-11-09
- **PLC Panel and PLC Probe are now tabs inside PLC Ladder** (Monitor and Probe). One app, one launcher. Ladder is the main program.
- **Fixed:** the Panel and Probe launchers ran `python3 x` (a never-filled placeholder) and failed with "can't open file". The
  separate tkinter apps are gone, so tkinter is no longer needed anywhere.
- **Terminate-rung button** on each rung's right power rail: joins the rung to an Output / Set / Reset coil, Timer, Counter or
  Instruction. Unterminated rungs get a dashed red wire and a pulsing button, and a clear compile message.
- **Timers and counters** (`OUT T0 K50`, `OUT C0 K5`, presets K or D) and **applied instructions** (CMP ZCP MOV BMOV FMOV XCH ADD
  SUB MUL DIV INC DEC WAND WOR WXOR ZRST; opcode word = 2 x FNC + 16). Operand encodings are best guesses and flagged as such.
- **Live view:** contacts/coils light up from the real PLC while connected (read only).
- Monitor: connect, watch list, force, write D, RUN/STOP (all writes gated behind "Enable writing" + confirmation), read program.
- Probe: settings search/fingerprint, hex/log decoder and disassembler, GX tap (writes blocked by default), "Check in decoder".
- Windows launcher installs pyserial on first run; `windows/` com0com scripts now start PLC Ladder (untested on real Windows).
- Series "+" button now sits on the wire; coils and boxes are drawn inside the rail, joined by a bus when a rung has several loads.
- Tests: 39 (compiler, new elements, API, demo monitor flow, probe and tap jobs against the simulated PLC).

## 0.1.0-wip — 2026-11-06
- First version. Local web app: draw ladder logic in the browser, compile live. NO/NC contacts, parallel branches, OUT/SET/RST.
- Compiles to an instruction list and FX program words/bytes; the one captured real program reproduces exactly.
- Export program.txt and program.bin. Pure standard-library Python server + vanilla-JS front end.
