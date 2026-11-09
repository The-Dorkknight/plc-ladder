# Clone firmware study: STM32 "FX3U" PLC (gitee Timnothy-li/fx3u_plc-for-STM32)

- Repo: https://gitee.com/Timnothy-li/fx3u_plc-for-STM32 (fork: https://gitee.com/oldfox123/fx3u_plc-for-STM32)
- File studied: `Firmware/FX3U_V8.0/users/PLC_Com.c` (programming-port handler), supplied by the user 2026-11-06.
  Its Chinese comments arrived garbled (GBK read as UTF-8), so only code and numbers were used.
- **No licence in the repo**: its code is NOT copied into this project. Below are protocol facts in our own words.
- This is one Chinese clone's implementation, written to work with GX Developer / GX Works2. It shows what GX
  sends and expects, but it is not Mitsubishi documentation, and other clones may differ.

## Serial
- USART1 (PA9 TX, PA10 RX). 8-bit word with even parity on an STM32 = **7 data bits + even parity**, 1 stop.
- Starts at **115200**. While idle, any byte that is not ENQ or STX makes it ACK and step to the next speed:
  115200 -> 57600 -> 38400 -> 19200 -> 9600 -> back to 115200. So "speed switching" on this clone is just the host
  trying speeds; there is no speed-change command.
- ENQ -> ACK. Checksum = sum of bytes from the command through ETX, low byte, 2 ASCII hex digits. Bad sum -> NAK.

## Commands (first character after STX)
| Cmd | Meaning in this firmware |
|---|---|
| `0` | read bytes; addresses 0E02 and 0ECA are answered with D8001 / D8101 (PLC type) |
| `1` | write bytes |
| `4` | "is there an END instruction?" -> ACK |
| `7` / `8` | force bit on / off (4-digit address, low byte first) |
| `B` | finish a program download: buffered program block is written to flash |
| `F5..` | F5 + 11: read the program header word; F5 + 10: read one bit's state |
| `F8` | upload helper: reply `1` + address of the END instruction |
| `E` | extended, see below |

## Extended `E` commands
Six-character frames `E7aaaa` / `E8aaaa` are bit forces. Everything else is
`E` + 2-digit sub-command + 4-digit byte address + 2-digit count (+ data):

| Sub | Meaning |
|---|---|
| 00 | read devices / parameters (also the GX monitor buffer at 1790 / 17D0) |
| 10 | write devices / parameters (GX Works2 sets the clock this way via D8013-D8019) |
| 01 | read program memory (address 8000 = start of the parameter area) |
| 11 | write program memory (PLC switches to STOP first) |
| 77 / 87 | start / finish a program write (flash unlock / commit) |
| 41 | find END instruction |
| 60 / 62 / 63 | clear program memory / clear bit devices / clear data registers (61 also accepted) |

This is why the 2009 captures show "E00 / E01 / E10 / E11": they are E + sub-command, not E0/E1 + a 5-digit
address (the bytes are the same either way, so every earlier checksum still holds).

## Address maps (byte addresses for E00/E10; bit addresses for E7/E8 after undoing low-byte-first)
| Device | FX2N-style byte | FX3U-style byte | FX2N-style force bit | FX3U-style force bit |
|---|---|---|---|---|
| M0- | 0000 | 8800 | 0000 | 4000 |
| M1536- | 00C0 | 88C0 | 0600 | 4600 |
| Y0- | 0180 | 8BC0 | 0C00 | 5E00 |
| M8000- | 01C0 | 8C00 | 0E00 | 6000 |
| C contacts | 01E0 | - | 0F00 | 6200 |
| T contacts | 0200 | - | 1000 | 6300 |
| X0- | 0240 | 8CA0 | 1200 | 6500 |
| S0- | 0280 | 8CE0 (S1024: 8D60) | 1400 | 6700 (S1024: 6B00) |
| T coils | 0500 | - | 2800 | 9800 |
| C coils | - | - | - | 9700 |
| D0-D7999 | 4000 | 4000 | | |
| D8000- | 0E00 | 8000 | | |

Every FX1N force address in the gkong 105040 captures matches the FX2N-style force column.
On this firmware, plain `0` reads go through the FX3U-style map, so the old FX0N address D0 = 1000 is **not** D0
here. Use `E00` at 4000 for D registers on an FX3U-type clone.

## Remote RUN / STOP
Forces of special relays: M8035 (forced RUN mode) and M8036 (forced RUN) start the PLC, M8037 (forced STOP) stops
it. FX3U-style: `E7 2360`, `E7 2460`, `E7 2560`. In the FX1N capture GX forces M8118 on and off around the program
write (`E7 760E` / `E8 760E`, FX2N-style map); this firmware gives M8118 no special meaning.

## Special registers it reports
D8000 = 200 (watchdog ms), D8001 = 0x5EF6 = 24310 per its comment (type 24 = FX2N/FX2NC, V3.10), D8101 = 0x3F68 =
16232 (type 16 = FX3U), D8002 = 8 (8K steps), D8003 = 0x0010 = built-in memory (the "1000" reply in the 2009 capture),
M8000 + M8003 on after start (byte 01E0 = 09, which matches the run-status replies).

## Program memory
- Starts at 8000: 0x5C bytes of parameters (the default begins `10 00 D8 BA`), then the program from 805C as 16-bit
  little-endian words. **END = 000F**. An empty program is the parameter block followed by END.
- Our captured 3-step program `02 24 03 C5 0F 00` is the words 2402, C503, 000F, ending in END. Decoding the other two
  words needs the interpreter, `ladder.c`, from the same repo.

## Instruction opcodes (from ladder.c, same repo)

The program is 16-bit little-endian words from 805C. For a basic bit instruction the **high byte** encodes the
operation (high nibble) and device group (low nibble); the low 12 bits are the clone-internal bit address.

Operation (high nibble): 2 LD, 3 LDI, 4 AND, 5 ANI, 6 OR, 7 ORI, C OUT, D SET, E RST.
Device group (low nibble): 0-3 S, 4 X, 5 Y, 6 T, 7 T/C, 8-D M (256 each: M0-, M256-, ...), E C, F M8000-.

So `2402` = LD X-group, `C503` = OUT Y-group. Our captured program `02 24 03 C5 0F 00` = LD X / OUT Y / END.
(The firmware masks the operand with 0x0FFF and lets LD()/OUT() resolve the device number from the clone's own
PLC_IO.h map, which we don't have, so device NUMBERS are not decoded here - only operation and device type.)

Markers: **END = 000F**, FEND = 001C, a P label = B0 xx. Timer step = high byte 06 (then number word, then a K
value `80..` or a D value `86..`); counter step = high byte 0E. Stack/logic ops are the word FF.. : ANB F8,
ORB F9, MPS FA, MRD FB, MPP FC, INV FD, POP FF.

Applied ("FNC") instructions are a whole opcode word, operands following, from FNC_AppInstruct(): 0010 CJ,
0012 CALL, 0014 SRET, 001C FEND, 0020 FOR, 0022 NEXT, 0024 CMP, 0025 DCMP, 0026 ZCP, 0027 DZCP, 0028 MOV,
0029 DMOV, 002A SMOV, 002C CML, 002E BMOV, 0030 FMOV, 0032 XCH, 0034 BCD, 0036 BIN, 0038 ADD, 0039 DADD,
003A SUB, 003B DSUB, 003C MUL, 003E DIV, 0040 INC. A leading 1 (1028 etc.) is the pulse "P" variant.

`fx-decode --asm` and the FX Tap program dumps now disassemble captured program bytes with this table.

## Modbus map (from PLC_CONF.H, same repo)

This clone can also act as a Modbus RTU slave (or master), separate from the GX programming port. Its register and
coil numbering is useful if we build a Modbus bridge (fx2modbus) that mirrors the same layout.

Coils (FC 01 read, 05/0F write):
| Device | Modbus coil range |
|---|---|
| S0-S999 | 0-999 |
| Y (Y0-) | 1280-1463 |
| T contacts | 1536-1791 |
| M0- | 2048-3580 |
| C contacts | 3584-3839 |
| M8000- | 3840-4095 |
| M1536- | 10240-11775 |

Discrete inputs (FC 02): X -> 1024-1215.

Holding registers (FC 03 read, 06/10 write):
| Device | Register range |
|---|---|
| C0-C199 (16-bit) | 1280-1535 |
| C200-C255 (32-bit) | 1536-1646 |
| D8000- | 1792-2047 |
| T values | 2048-2304 |
| D0-D7999 | 4096-12096 |

RTU exception codes: 01 bad function, 02 bad register address, 03 bad value, 04 write failed. Timeout 200 ms.
Modbus addresses D8121/D8123 hold this/remote station numbers; HS_MOD1 defaults to master, HS_MOD2 to slave.

## Internal RAM layout (confirms earlier reads)
D8000-D8255 are `plc_16BitBuf[0x0C00 + n]` (so D8001 at 0x0C01, matching 0E02 = D8001 on the wire). Special relays
M8000-M8255 are bit addresses `0x0F00 + n` internally. This is the clone's own RAM map, not what GX sees.
