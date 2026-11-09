# Other sources captured (extracted data only)

## alibabacloud topic mirror of "Example of Mitsubishi FX-series PLC programming-port communication protocol"
URL: https://topic.alibabacloud.com/a/example-of-mitsubishi-fx-series-plc-programming-port-communication-protocol_8_8_31826306.html
- 9600 baud, 7 data, even parity, 1 stop. Frame `STX cmd data ETX sum`.
- Read "0": `STX 0 addr(4 hex) nbytes(2 hex) ETX sum`, max 64 bytes. Write "1": addr, nbytes, data (ASCII hex, low byte first).
- Force "7" on / "8" off with a 4-digit address. D address = n*2 + 0x1000. Worked example: D123 read -> checksum 74
  (sum 0x174), write checksum 49; force ON Y0 -> checksum FF.
- Base addresses: S 0000, X 0080, Y 00A0, T 00C0, M 0100, C 01C0, T-coil 02C0, T-value 0800, C-value 0A00, C32 0C00,
  D-special 0E00, D 1000. (Force-address formula differs between pages.)

## cnblogs jbnie articles/2725023.html
URL: https://www.cnblogs.com/jbnie/articles/2725023.html - condensed capture only (command set and checksum rule as above;
full BR/WR/BW/WW examples not recaptured). Blog's example reply checksum is off by one (my sum D7, page D6).

## cnblogs young525 p/5873796.html
URL: https://www.cnblogs.com/young525/p/5873796.html
- SC-09 cable, 7E1. FX-0N and FX-1N captured frames; FX1N uses E0/E1/E7/E8 with 5-digit addresses (D0 = 04000);
  FX1N writes with checksums B8 and A5; full base address list (see above).

## gkong 105040 (https://m.gkong.com/bbs/105040.ashx)
Captured frames of programming-port reads (details are in fx-protocol-data.json where the tool returned them).

## FX2N-485-BD manual (Mitsubishi)
D8120 bit layout for the communication format, special relays M8126-M8129, registers D8121, D8127-D8129, wiring and
termination values. No frame layouts in it.

## CSDN overview (captured by the user, full text in csdn-protocol-overview-raw.txt)
Same document as the widely copied "FX series PLC programming-port protocol overview" (also applies to the FX-232AW module).
Adds: force-address formula Address*256+k (C 14, M 8, T 6, Y 5, X 4, S 0; M2 -> 0208) alongside Address/8+100h; read replies
max 64 bytes; data written as 4 hex digits per word, low byte first; VB checksum function (sum of chars, Right(Hex,2)).

## gkong 105040 - real GX Developer captures (user capture; full text in gkong-105040-raw.txt)
Author's method: serial monitor on GX Developer "online > debug > device test"; posted 2007-03-26 (PLCs: FX0N, FX1N).
All 60 captured frames (force on/off and writes) pass the checksum rule - see frame-checks.txt.
Force frames: `STX cmd addr ETX sum`, addr = 4 hex digits = point(2 digits) then type code.
| Type | FX0N code | FX1N code (cmd prefix E) |
|---|---|---|
| S | 00 | 14 |
| X | 04 | 12 |
| Y | 05 | 0C |
| T | 06 | 10 |
| C | 0E | 0F |
| M | 08 | 00 |
Examples: FX0N force ON Y0 = `7 0005` sum FF; Y1 = `7 0105`; FX1N force ON Y0 = `E7 000C` sum 52.
Write frames: FX0N `1 <addr4> <bytes2> <data>`: D0 = 1000, T0 = 0800, C0 = 0A00 (D1 = 1002 ...).
FX1N `E1 <addr5> <bytes2> <data>`: D0 = 04000, T0 = 01000, C0 = 00A00. Data = hex, low byte first (0x15AB -> "AB15").
Conclusions on the page: FX1N also accepts the FX0N-style (no E) commands and addresses, but only reaches the old, smaller
device range with them. FX2N addresses were requested by a commenter in 2008; none given. A 2014 comment says the protocol
"could not be cracked" and they use a serial monitor.

### Note on the CSDN VB sample (csdn-protocol-overview-en.txt)
The word-to-hex loop uses `Mod &HFF` and `\ &HFF` (255). A 16-bit word must be split with 256 (&H100); with 255 the low/high
bytes come out wrong for most values (e.g. 0x15AB -> AB 15 needs 256). Do not copy that code; the probe uses divmod(v, 256).
