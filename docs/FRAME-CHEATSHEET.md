# Frame cheat-sheet: what is confirmed on the FX3U clone

Everything here was checked on one eBay FX3U clone (D8101 = 16241, V2.41) on 2026-12-16. Items marked *source only* come from
public write-ups or the clone-firmware study and have **not** been tried on the PLC. Full context: [RESEARCH-NOTES.md](RESEARCH-NOTES.md).

## Link
- **38400 baud, 7 data bits, even parity, 1 stop (7E1).** Every other speed is silent.
- Control bytes: ENQ `05` (reply ACK `06`), STX `02`, ETX `03`, NAK `15`.
- Frame: `STX cmd body ETX sum` where `sum` = low byte of the sum of every byte after STX up to and including ETX, written as
  two ASCII hex digits. A wrong checksum gets no reply.
- A wrong framing (8N1, 8E1) still ACKs ENQ. Only accept a setting when a read returns a clean data frame.

Worked example (computed from the rule): read 4 bytes at `0E00` = body `0 0E00 04` -> bytes
`02 30 30 45 30 30 30 34 03 36 43` (`...6C`). The clone's answer on 2026-11-09 was `c8 00 b1 5e` = D8000 = 200 (watchdog, ms),
D8001 = 0x5EB1 = 24241.

## Reads (cmd `0` basic, `E00` extended)
| What | Frame body | Notes |
|---|---|---|
| X | `0 0080 nn` | |
| Y | `0 00A0 nn` | `E00 8BC0` does **not** show Y |
| M | `0 0100 nn` or `E00 8800 nn` | |
| Run byte | `0 01E0 01` | `08` = STOP, `09` = RUN |
| D8000.. | `0 0E00 nn` or `E00 8000 nn` | D8101 (real PLC type) at `0 0ECA` |
| D0.. | `E00 4000 nn` | `0 1000` answers but is **not** D0 on this clone |
| Program | `E01 805C nn` | **Must start at 805C**; a lower start returns a stale view that looks blank |

## Writes and forces
| What | Frame body | Notes |
|---|---|---|
| D0.. write | `E10 4000 02 <lo><hi>` | |
| Force M n on / off | `E7` / `E8` + (4000+n), low byte first (M0 = `0040`) | plain `7`/`8` get no reply |
| Force Y n | `E7` / `E8` + (5E00+n) (Y0 = `005E`) | in RUN the scan overwrites it |
| Remote RUN | force M8035 + M8036 (`E7 2360`, `E7 2460`) | does not survive a power cycle |
| Remote STOP | force M8037 (`E7 2560`) | clears M8035/M8036 |
| Force X, S, T, C | *source only* | untested |

## Program download (the whole trick)
1. STOP the PLC.
2. `E7 760E` (M8118 on), wait ~0.6 s. **This flips a write-enable latch.**
3. `E11 805C nn <data>` per chunk (up to 32 bytes).
4. Read each chunk back with `E01`. If it differs, the bracket was a **dud** (ACKed but ignored): `E8 760E`, reopen at once.
5. `E8 760E`, then `B` to commit to flash.
6. Optional but useful: an empty `E7 760E` / `E8 760E` pair re-arms the latch so the next download lands first time.

![write bracket](images/write-bracket.svg)

## Instruction words (little-endian 16-bit)
`(op << 12) | (device group << 8) | number`; ops: LD 2, LDI 3, AND 4, ANI 5, OR 6, ORI 7, OUT C, SET D, RST E.

| Word | Meaning | Status |
|---|---|---|
| `2400` | LD X0 | confirmed |
| `C500` to `C507` | OUT Y0 to Y7 | confirmed |
| `2800` to `2807` | LD M0 to M7 | confirmed |
| `000F` | END | confirmed |
| `2F0D` | LD M8013 | **wrong** (read back as `2400`) |
| `FFF8` / `FFF9` / `FFFD` | ANB / ORB / INV | source only |
| timers, counters, applied instructions | | source only; needs a GX capture |
