# gkong.com forum 34257 - Mitsubishi computer-link "dedicated protocol" (FX-485PC-IF style)

- URL: https://m.gkong.com/bbs/34257.ashx
- Retrieved 2026-11-02. Extraction by a summarising tool; the page itself is inconsistent (listed below).
- Applies to PLCs fitted with a communication board (FX2N-485-BD etc.), NOT the plain programming port.

## Frame
- PC sends: ENQ (05), station number (2 ASCII hex), PLC number (default "FF"), command (2 chars), message wait (1 hex digit:
  0..F = 0..150 ms, 10 ms units), head address and number of points, ETX, sum check (2 ASCII hex).
- PLC replies STX data ETX sum, or ACK / NAK (NAK carries station number, PLC number, checksum; no numeric error-code list on the page).
- Checksum: sum of ASCII codes from station number through ETX, low two hex digits.

## Commands
BR bit read (one point each), WR word read (or 16-point blocks of bits), BW bit write, WW word write (or 16-bit blocks),
BT / WT random bit/word set-reset, RR run, RS stop, PC read PLC type, TT loop-back test. Only BR/WR/BW/WW have frame details.

## Examples as printed
- BR request: `05 30 30 46 46 42 52 41 58 30 30 30 30 30 35 34 32` (hex bytes as printed; they decode to
  ENQ `00FFBRAX00005` + `42`?), while the page's text string reads `00FFBRAX00000942`; head address and count do not agree
  with the field breakdown, so treat this example as unreliable).
- WW: write value `0001` to M0100: `01FFWWAM01000100010C` (the page lists ENQ 05H on the PLC side, wrongly).

## Page inconsistencies
STX/ETX/EXT spelling; BR example does not match its own field breakdown; BR/WR response tables list ACK as header while the
worked reply starts with STX; head addresses mix decimal and hex-style notation; message-wait unit not stated.

## Re-check with the full jbnie text (user capture, jbnie-dedicated-protocol-raw.txt)
Request checksum = sum of ASCII from station number to the end of the count/data (no ETX in Format 1).
- BR request `00FFBRAX000009` -> 42, printed 42: OK. Fields: station 00, PLC FF, BR, wait A (100 ms), X0000, 09 points.
  The page's hex row has 35 where it should be 39 ("9") - typo in the hex row only.
- WW `01FFWWAM0100010001` -> 0C, printed 0C: OK. Station 01, FF, WW, wait A, M0100, 01 word, data 0001.
- BR reply `STX 00FF 001101101 ETX` -> computed A4, printed 05: MISMATCH (example reply probably made up).
- Modes table: N:N network (RS485, 8 stations, 38400), parallel link (1:1, 19200), dedicated protocol (1:N, N<=16, 300-19200,
  format 1/4, checksum optional), no-protocol (1:1). 7 or 8 data bits, none/odd/even, 1 or 2 stop bits.
