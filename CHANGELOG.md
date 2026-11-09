# Changelog — PLC Ladder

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
