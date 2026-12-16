# FX programming-port protocol — notes

This note covers the Mitsubishi FX programming-port protocol as used by PLC Ladder (and the earlier PLC Panel / PLC Probe), reverse-engineered from public write-ups and one
STM32 clone firmware. The sections are in date order. The essentials and the "Ladder compiler encodings" below were written from the
sources **before** any hardware test; the 2026-11-09, 2026-12-02 and 2026-12-16 sections record what was then checked on the
PLC and win wherever they disagree (for example the speed: the clone uses **38400** 7E1, not 9600). For the confirmed
frames in one place, see [`FRAME-CHEATSHEET.md`](FRAME-CHEATSHEET.md).

Essentials:
- Serial: 9600 baud, 7 data bits, even parity, 1 stop (SC-09 cable, RS-422 on genuine units).
- Control bytes: ENQ 05, ACK 06, NAK 15, STX 02, ETX 03. Frame: `STX cmd data ETX sum-hi sum-lo`.
- Checksum: low byte of the sum from the byte after STX through ETX, as two ASCII hex digits.
- Commands: `0` read, `1` write, `7`/`8` force on/off; `E`-prefixed extended forms (E00/E01/E10/E11 …).
- D register address = n*2 + 0x1000. Bit devices packed 8 per byte from per-type bases (X 0x80, Y 0xA0, M 0x100 …).
- Force address = read-group base*8 + device number, low byte first.
- Program memory from 0x805C as 16-bit little-endian words; END = 000F. Opcode: high nibble = operation
  (2 LD, 3 LDI, 4 AND, 5 ANI, 6 OR, 7 ORI, C OUT, D SET, E RST), next nibble = device type.

The full captured sources, checked frames and the clone-firmware findings are in [`archive/`](archive/). For the
blow-by-blow (every frame, every source URL, what was confirmed vs inferred) start at `archive/README.md`.


## Ladder compiler encodings (v0.2.0-wip)

| Item | Encoding | Confidence |
|---|---|---|
| Contact / coil | `(op<<12) + (device nibble<<8) + number`; ops LD 2, LDI 3, AND 4, ANI 5, OR 6, ORI 7, OUT C, SET D, RST E | matches the one real capture (LD X2 / OUT Y3 / END) |
| ANB / ORB / END | `FFF8` / `FFF9` / `000F` | from clone firmware table |
| Applied instruction word | `2 x FNC + 16` (CMP 10 -> 0x24, MOV 12 -> 0x28, ADD 20 -> 0x38, INC 24 -> 0x40, DEC 0x42 ...) | consistent with all the firmware table entries |
| Timer / counter | OUT word, then preset word `0x8000+K` or `0x8600+n` for D n | **best guess** from the firmware notes ("then a K value 80.. or a D value 86..") |
| Applied operands | constant `0x8000+K`, data register `0x8600+n`, other devices `(nibble<<8)+n` | **best guess** |

To settle the guesses: build a small program in GX with a timer and a MOV, capture the download with Probe -> Tap GX, and
compare the program bytes with what Ladder compiles for the same rungs.


## First real-hardware capture (2026-11-09, Probe -> Find settings, eBay clone, ttyUSB0)

- Answers at **38400 baud 7E1** only (9600/19200 at 7E1, 8E1, 8N1, 7N1 all silent). Not the standard 9600.
- ENQ -> ACK (5 ms). Basic read `0`, extended `E0` read and a 64-byte read all answer (20-30 ms).
- D8001 = 24241 -> FX2N/FX2NC V2.41. Special D8000.. read returned `c8 00 b1 5e`.
- A wrong checksum gets no reply (silent) - behaves like a real PLC. A zero-length read returns an empty DATA reply.
- Not yet captured: program memory read (Monitor -> Read program) and any write. Do those before trusting Send to PLC.

## GX Works2 connects (2026-12-02, the "FX3" clone with AD/DA)

- GX Works2 transfer setup: Serial USB, COM5, **38.4 kbps**, timeout 5 s -> *"Successfully connected with the FX3U/FX3UCCPU"*
  (photo from Matthew). So GX itself talks to this clone at 38400, the same speed the Probe found; GX does not need 9600.
- This fits the clone-firmware study: a real FX3U (and that STM32 clone) puts **FX2N (24xxx) in D8001 for compatibility** and its
  real type **FX3U (16xxx) in D8101**. The 2026-11-09 "FX2N V2.41" reading is therefore probably an FX3U clone too
  (not yet confirmed that both reports came from the same physical PLC).
- From 0.4.1 Monitor and the Probe also read D8101 (address 0E CA) and report "FX3U/FX3UC" when it holds 16xxx. Other FX3
  codes in the table (FX3G 28, FX3S 29) are from memory and unverified.
- The program address 0x8000 / 0x805C used by Read program, Compare and Send to PLC comes from that **FX3U** clone firmware,
  so it should apply here. Still unconfirmed on the real PLC; Compare with PLC after a GX write will settle it.
- Still open: the program-write sequence (the failed Send to PLC), timer/counter/FNC operand encodings, INV.


## Real-hardware session (2026-12-16, FX3U clone, CH340 on ttyUSB0)

Full write-up of the tests: [`archive/hardware-test-2026-12-16.md`](archive/hardware-test-2026-12-16.md).

**Serial.** Swept 300..230400 baud x 8 framings: only **38400** answers. 7E1 is correct. 7E2/7O1 also work (the adapter
tolerates them). 8N1/8E1 get an ACK to ENQ but garbled data, which is why the Probe now needs a clean data frame plus
3 re-checks before it accepts a setting. DTR/RTS make no difference.

**Identity.** D8001 = 24241 (FX2N V2.41, compatibility), D8101 = 16241 (FX3U V2.41), D8102 = 8 (8K steps). Clock unset
(1970-01-01).

**Confirmed reads.** X `0 0080`, Y `0 00A0`, M `0 0100` (or `E00 8800`), M8000.. `0 01E0` (08 = STOP, 09 = RUN),
D8000.. `0 0E00`, **D0.. `E00 4000`** (`0 1000` is not D0 on this clone), `E00 8BC0` does NOT reflect Y.

**Program read.** `E01 805C nn`. **The read must start at 805C.** A read that starts lower and runs past 805C returns
a stale parameter-buffer view (FFFF FFFF 0000 ...), which looks like an empty PLC. The clone shipped with
**LD X0 / OUT Y0 / END** (2400 C500 000F).

**Forces / RUN / STOP.** `E7`/`E8` + FX3U force map: M0 = `0040`, Y0 = `005E` (Y0..Y7 walked), M8035/36/37 =
`2360`/`2460`/`2560`. The FX2N map (`0000`, `000C`) also works. Plain `7`/`8` get no reply. Remote RUN = force M8035 +
M8036, STOP = force M8037: **confirmed**. A forced RUN does not survive a power cycle. Forcing Y in RUN is overwritten
by the scan when the program drives that output.

**Writes.** D: `E10 4000 02 <lo hi>`. Program: `E7 760E` -> ~0.6 s -> `E11 805C nn <data>` -> `E8 760E` -> `B`.
Writes survive a power cycle.

**The alternating write-enable (the big one).** Every `E7 760E` start frame **toggles** a write-enable latch. In
alternate brackets the clone ACKs `E11` but ignores it. This does not depend on time or on `B` (5/5 predictions
confirmed in one back-to-back run). A first theory of "a 35 s cooldown after B" was wrong: it only looked like that
because each retry opened a new bracket. Consequences:
- GX Works2 downloads land only every second time, and GX is not told (every frame is ACKed).
- Fix in PLC Ladder: read back each chunk. On a dud, close and reopen the bracket at once (about 1 s). Commit only after
  a full match. After a good download, send an empty `E7 760E`/`E8 760E` pair so the next one lands first time.
- Fix in the Tap: read back every GX download. If it was ignored, replay it once, then re-arm. Checked on the
  hardware with a stand-in GX: both downloads landed.
- A 45 s hold with a countdown prompt is still there as a fallback if a PLC ignores every retry.

**Encodings.** LD/OUT for X, Y and M (`24nn`, `C5nn`, `28nn`) and END (`000F`) confirmed by running programs (forcing
M0/M3/M5/M7 drove Y0/Y3/Y5/Y7). **LD M8013 as `2F0D` is wrong for this clone** (it read back as 2400). The M8000-group
encoding is still open: capture GX writing the Flasher with the Tap.
