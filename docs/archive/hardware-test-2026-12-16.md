# FX3U clone – hardware test, 2026-12-16 (ttyUSB0, CH340)

## Serial
- **38400 baud 7E1** only. ENQ -> ACK. DTR/RTS irrelevant. All other bauds silent.

## Identity / status
- D8001 = 24241 (FX2N V2.41 compat), **D8101 = 16241 (FX3U V2.41)**, D8102 = 8 (8K steps). No errors (D8004, D8061-69 = 0).
- RTC unset (1970-01-01, M8018 set). Watchdog D8000 = 200 ms.

## Reads (all confirmed)
| What | Frame | Note |
|---|---|---|
| D8000.. | `0 0E00 nn` or `E00 8000 nn` | |
| D0.. | `E00 4000 nn` | `0 1000` is NOT D0 on this clone |
| M0.. | `E00 8800 nn` or `0 0100 nn` | |
| M8000.. (run byte) | `0 01E0 01` | 08 = STOP, 09 = RUN |
| **Y0..** | `0 00A0 nn` | `E00 8BC0` does NOT reflect Y |
| X0.. | `0 0080 nn` | |
| **Program** | `E01 805C nn` | **The read must START at 805C.** A read starting below 805C that runs past it returns a stale parameter-buffer view (FFFF FFFF 0000…), which looks like a blank PLC. |

## Writes / forces (all ACK)
- Remote RUN: force M8035 + M8036: `E7 2360`, `E7 2460` -> run byte 09. **Confirmed.**
- Remote STOP: force M8037: `E7 2560` -> run byte 08 (clears 8035/8036). **Confirmed.**
- Force M: `E7 0040` / `E8 0040` = M0 (FX3U map 4000+n). FX2N map (`E7 0000`) also works.
- Force Y: `E7 005E` + n (FX3U map 5E00+n) or FX2N map 0C00+n. Y0..Y7 walked OK in STOP. In RUN the scan overwrites Y unless the program leaves it alone.
- Plain `7`/`8` 0500 force: no ACK.
- D write: `E10 4000 02 <lo hi>` works.

## Program write (working)
Sequence: STOP -> `E7 760E` (M8118 on) -> ~0.6 s -> `E11 805C nn <data>` -> `E8 760E` -> `B`. Each frame gets an ACK.
- **Every `E7 760E` toggles a write-enable latch.** In alternate brackets E11 is ACKed but ignored, whatever the delay
  and whether or not `B` was sent. Predicted 5/5 in one back-to-back run (land, dud, land without B, dud, land).
  An earlier "about 35 s cooldown after B" theory was wrong: it looked that way because each retry opened a new bracket.
- Without the E77 bracket, E11 is ACKed but ignored.
- Always verify with `E01 805C` after E11 and before `B`. On a dud, close the bracket (`E8 760E`) and reopen it at once.
- After a good download, an empty `E7 760E`/`E8 760E` pair re-arms the latch, so the next download (ours or GX's)
  lands first time. Checked: 3 downloads in a row through PLC Ladder, no retries; 2 through the Tap from a stand-in
  GX, both landed.
- Writes survive a power cycle (they are in flash).
- Confirmed in RUN: LD Mi/OUT Yi for i = 0..7 (34 bytes, 2 chunks); forcing M0/M3/M5/M7 drove Y0/Y3/Y5/Y7.
- LD M8013 written as 2F0D read back as 2400. That encoding is wrong for this clone. Capture GX to get the real code.

## Factory program found
`E01 805C` read on arrival (before any successful write) = 2400 C500 000F = **LD X0 / OUT Y0 / END**.

## Left in the PLC
Factory program LD X0 / OUT Y0 / END restored and committed. STOP, all Y off.

## Power-up
Forced RUN (M8035/M8036) does not survive a power cycle. The PLC came back in STOP.

## Next
1. Capture a GX Works2 "Write to PLC" with the FX Tap to get the exact sequence (and the real M8013 code).
