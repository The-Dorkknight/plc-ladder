# 51dz.com - Mitsubishi FX series programming-port protocol overview (with download examples)

- URL: https://www.51dz.com/0/n---13545--.htm
- Title (translated): "Overview of the Mitsubishi FX series PLC programming-port communication protocol"
- Retrieved 2026-11-02. Examples are 2009-era captures; the page is partly garbled (noted below).
- Extraction caveat: reproduced from a summarising fetch. Repeated 8-byte data blocks are not reproduced.

## Overview facts
- RS232C side, 9600 bps, 7 data bits, even parity, 1 stop bit.
- Control codes: ENQ 05, ACK 06, NAK 15, STX 02, ETX 03.
- Checksum: add bytes from CMD through ETX, keep low byte, send as two ASCII hex digits (upper nibble first).
- Commands: "0" device read, "1" device write, "7" force on, "8" force off (force: X Y M S T C only).
- Extended: E00 read config/status, E10 write config, E01 read program/parameters, E11 write program.
- Retry rule: no reply to ENQ -> wait 1.28 x 10 ms and resend; three failures = no connection.
- Model codes at 0E02: "C256" = FX1S, "6266" = FX1N (the page's own text confuses these once). No FX2N code given.
- Run status: FX1S at 01E0, FX1N at 01C0; "09" = running, "0A" = stopped/paused.
- Meaning of 0E06 (reply "1000") unknown on the page.

## Example 1 - FX1S download (frames as ASCII between STX and ETX, then 2-digit sum)
| # | Dir | Frame | Meaning |
|---|---|---|---|
| 1 | PC>PLC | ENQ | |
| 1c | PLC>PC | ACK | |
| 2 | PC>PLC | STX `0` `01E0` `01` ETX `6A` | read run status |
| 3 | PLC>PC | STX `0A` ETX `74` | stopped |
| 4 | PC>PLC | STX `0` `0E02` `02` ETX `6C` | read model |
| 5 | PLC>PC | STX `C256` ETX `E3` | FX1S |
| 6 | PC>PLC | STX `0` `8000` `2E` ETX `72` | read parameters (46 bytes) |
| 7 | PLC>PC | 46 bytes data, last frame ends `...02020` ETX `B6` (first `020065A`) | |
| 8 | PC>PLC | STX `0` `802E` `2E` ETX `89` | read parameters |
| 9 | PLC>PC | data, last ends `...00000` ETX `E5` | |
| 10 | PC>PLC | STX `0` `0E06` `02` ETX `70` | unknown |
| 11 | PLC>PC | STX `1000` ETX `C4` | |
| 12 | PC>PLC | STX `0` `805C` `3E` ETX `8B` | read program area |
| 13 | PLC>PC | 62-byte reply (printed as 128 chars), starts `062407C50F0005C`, ends `FFFF...` ETX `AA` | |
| 14 | PC>PLC | STX `1` `805C` `16` + data (starts `022400C50F00FF`, ends `FFFFFFFF`) ETX `B1` | write 22 bytes (11-step program) |
| 15 | PLC>PC | ACK | |
| 16 | PC>PLC | STX `B` ETX `45` | end of download |
| 17 | PLC>PC | ACK | |
| 18 | PC>PLC | STX `0` `805C` `16` ETX `7A` | verify read |
| 19 | PLC>PC | data starts `022400C50F00FFF`, ends ETX `39` | |

## Example 2 - FX1N download (E-forms)
| # | Dir | Frame | Meaning |
|---|---|---|---|
| 1-2 | | ENQ / ACK | |
| 3 | PC>PLC | STX `0` `0E02` `02` ETX `6C` | model |
| 4 | PLC>PC | STX `6266` ETX `D7` | FX1N |
| 7 | PC>PLC | STX `E00` `01C0` `01` ETX `DD` | run status |
| 8 | PLC>PC | STX `0A` ETX `74` | |
| 15 | PC>PLC | page prints `STX RTC 8000 2E ETX E8` | page garbled; checksum shows the command is really `E01` (see frame-checks.txt) |
| 17 | PC>PLC | STX `E01` `802E` `2E` ETX `FF` | |
| 21 | PC>PLC | STX `E00` `0E06` `02` ETX `E5` | |
| 22 | PLC>PC | STX `1000` ETX `C4` | |
| 23 | PC>PLC | STX `E01` `805C` `2E` ETX `00` | read program |
| 27 | PC>PLC | STX `E77` `60E` ETX `61` | unexplained (likely a force/mode command) |
| 28 | PLC>PC | ACK | |
| 29 | PC>PLC | STX `E11` `805C` `06` `022403C50F00` ETX `69` | write 6 bytes (3-step program) |
| 30 | PLC>PC | ACK | |
| 33 | PC>PLC | STX `E87` `60E` ETX `62` | unexplained (pairs with E77) |
| 36 | PC>PLC | STX `B` ETX `45` | end of download |
| 37 | PLC>PC | ACK | |
| 40 | PC>PLC | STX `E01` `805C` `06` ETX `EF` | verify |
| 41 | PLC>PC | STX `022403C50F00` ETX `7C` | program bytes read back |

ENQ/ACK handshake precedes most steps (steps 5-6, 9-10, 13-14, 19-20, 25-26, 31-32, 34-35, 38-39).

## Reading of the sequence (my interpretation, unverified)
Handshake -> read model (0E02) -> read run status -> read parameter blocks 8000/802E -> read 0E06 -> read program area 805C
-> (E77 ... E87 appear to bracket the write) -> write program at 805C -> `STX B ETX 45` ends the download -> read back to verify.
The program bytes `0224 03C5 0F00` in the 3-step example look like little-endian 16-bit opcodes; not decoded.

## Safety
No write (1, E10, E11, E77, E87, B) command has ever been sent to a real board by this toolkit. The probe refuses them
unless `--allow-write` and the safety gate permit it. Take a backup read first.
