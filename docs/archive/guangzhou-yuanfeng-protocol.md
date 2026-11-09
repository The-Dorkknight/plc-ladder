# Guangzhou Yuanfeng Technology - "Where is the Mitsubishi FX programming-port protocol?"

- Source: text pasted by the user 2026-11-02 (a Chinese company's write-up; likely the fx-plc.com page 3622 / 1688395 that
  would not load). URL not confirmed. Same protocol text as the CSDN/gkong pages plus the address table below.
- Chinese original as pasted is kept in guangzhou-yuanfeng-raw.txt.

## Address constants (decimal as printed -> hex, read/write commands)
| Constant | Dec | Hex | Meaning |
|---|---|---|---|
| D | 4096 | 1000 | D registers (address = n*2 + 4096) |
| D special | 3584 | 0E00 | D8000+ |
| S | 0 | 0000 | state bits (group) |
| X | 128 | 0080 | inputs (group; X/Y numbers are OCTAL) |
| Y | 160 | 00A0 | outputs |
| PY (output coil image) | 672 | 02A0 | |
| T | 192 | 00C0 | timer contacts |
| OT | 704 | 02C0 | timer coils |
| RT | 1216 | 04C0 | timer reset |
| M | 256 | 0100 | M bits (group; M100 read address = 100 + 256) |
| PM | 768 | 0300 | |
| C | 448 | 01C0 | counter contacts |
| OC | 960 | 03C0 | counter coils |
| RC | 1472 | 05C0 | counter reset |
| TV | 2048 | 0800 | timer values |
| CV16 | 2560 | 0A00 | 16-bit counter values |
| CV32 | 3072 | 0C00 | 32-bit counter values |
| M single (force only) | 2048 | 0800 | = M group base * 8 |

All of these agree with the earlier base-address list.

## Read/write behaviour
- D100: address = 100*2 + 4096. M100: address = 100 + 256. Reading two bytes of D gives that D word; reading two bytes of M gives
  16 bits M100..M115 (the page says M116, probably a typo).
- Checksum example in text: SUM = 73H is sent as ASCII "73".

## FORCE ON / OFF address rule (resolves the earlier doubt)
Force address = (read-group base * 8) + device number, sent as 4 hex digits with the LOW byte first.
X and Y numbers are octal (Y20 = decimal 16: 0xA0*8 + 16 = 0x510 -> sent "1005").
M100: 0x800 + 100 = 0x864 -> "6408". M2 -> "0208" (matches the CSDN example).
Checked: all 12 force addresses in the FX0N captures (S, X, Y, T, C, M, points 0 and 1) reproduce exactly.
The other two formulas on older pages (Address/8+100h, Address*256+k) are special cases / mis-statements of this rule.
