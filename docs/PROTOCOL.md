# FX programming-port protocol — notes

PLC Panel speaks the Mitsubishi FX programming-port protocol, reverse-engineered from public write-ups and one
STM32 clone firmware. **None of it is verified against real hardware.**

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
