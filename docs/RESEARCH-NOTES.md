# PLC Ladder – FX3U clone research notes

2026-12-16 · Matthew Armstrong · PLC Ladder 0.4.2-wip

## Summary

The FX3U clone can now be read, forced, started, stopped and programmed reliably from PLC Ladder 0.4.2-wip. The last big blocker was a hidden quirk: every second program download is silently ignored. The one open item for the compiler is how GX encodes timers and special relays such as M8013.

| Area | Status (2026-12-16) |
| --- | --- |
| Serial link | Confirmed: 38400 7E1 only |
| Identity | Confirmed: FX3U/FX3UC V2.41 (D8101 = 16241) |
| Device reads (X, Y, M, D, special D) | Confirmed |
| Forces, remote RUN/STOP | Confirmed |
| Program read | Confirmed; must start at 805C |
| Program download | Confirmed; every second start frame is a dud, handled automatically |
| LD/OUT/END for X, Y, M | Confirmed by running programs |
| Special relays (M8013), timers, counters, applied instructions | Open: needs a GX capture |

## Setup

All tests ran on one eBay "FX3" clone PLC with AD/DA, connected to a Linux laptop. Everything was done from Python scripts and PLC Ladder itself; GX Works2 was not running.

| Item | Detail |
| --- | --- |
| PLC | Chinese FX3U clone ("FX3" with AD/DA), RUN/STOP switch on the unit |
| Adapter | QinHeng CH340 USB-serial (1a86:7523), `/dev/ttyUSB0` |
| Host | Linux, Python 3 with pyserial 3.5 |
| Software | PLC Ladder 0.4.1-wip at the start, 0.4.2-wip at the end |
| Earlier evidence | GX Works2 connected at 38.4 kbps on 2026-12-02 and named it FX3U/FX3UC |

Safety rule kept all session: read-only until writing was asked for; a full program backup before every download; the factory program put back at the end.

## Serial link

The clone answers only at **38400 baud**, and 7E1 is the correct framing. A sweep tried 14 speeds (300 to 230400) × 8 framings × DTR/RTS on and off, sending ENQ, a D8001 read and a Modbus RTU read at each.

| Framing at 38400 | ENQ | Read reply | Meaning |
| --- | --- | --- | --- |
| 7E1 | ACK | clean frame, good checksum | correct |
| 7E2, 7O1 | ACK | clean frame | tolerated by the adapter |
| 8N1, 8N2 | ACK | high bit set on every byte | wrong framing |
| 8E1, 8O1 | ACK | garbled bytes | wrong framing |
| 7N1 | ACK | nothing | wrong framing |

- **The ACK-only trap:** ENQ (0x05) reads the same in 7- and 8-bit framings, so a wrong framing still gets an ACK. A setting only counts when a read comes back as a clean data frame.
- Every other speed was silent or returned line noise. The stray bytes at 57600 and 230400 were not a second protocol.
- DTR and RTS make no difference.
- Reply delay is 6 ms for ENQ and 18–27 ms for reads.
- A wrong checksum gets no reply at all. A zero-length read gets an empty data frame.

## PLC identity and special registers

The PLC is an FX3U/FX3UC V2.41 that reports itself as an FX2N in D8001, as a real FX3U does for compatibility. Read the real type from D8101.

| Register | Value | Meaning |
| --- | --- | --- |
| D8000 | 200 | Watchdog, ms |
| D8001 | 24241 | FX2N V2.41 (compatibility code) |
| D8002 | 8 | 8K steps of program memory |
| D8003 | 16 (0x10) | Built-in memory |
| D8004, D8061–D8069 | 0 | No error flags |
| D8006 | 30 | Battery detect level, 3.0 V |
| D8010–D8012 | 0 / 10 / 10 | Scan time, 0.1 ms units (about 1 ms) |
| D8013–D8019 | 00:00:00 1970-01-01, weekday 4 | Clock never set |
| D8101 | 16241 | FX3U/FX3UC V2.41 (the real type) |
| D8102 | 8 | 8K steps |

Special relays seen: M8012 and M8013 (100 ms and 1 s clocks) toggle in STOP too; M8018 is on (clock fitted).

## Address maps

The clone mixes two maps: basic `0` reads use the old FX2N byte addresses for bit devices, while D registers and forces use the FX3U-style addresses. Frames are `STX cmd body ETX sum`, checksum = low byte of the sum after STX through ETX, as 2 hex digits.

| Device | Frame that works | Does not work |
| --- | --- | --- |
| X0– | `0 0080 nn` | — |
| Y0– | `0 00A0 nn` | `E00 8BC0` (always 0) |
| M0– | `0 0100 nn` or `E00 8800 nn` | `0 0000` |
| M8000– (run byte) | `0 01E0 01`: 08 = STOP, 09 = RUN | — |
| D8000– | `0 0E00 nn` or `E00 8000 nn`; D8101 at `0 0ECA` | — |
| D0– read | `E00 4000 nn` | `0 1000` answers but is not D0 |
| D0– write | `E10 4000 02 <lo><hi>` | — |
| Force M n | `E7`/`E8` + 4000+n, low byte first (M0 = `0040`) | plain `7`/`8` (no reply) |
| Force Y n | `E7`/`E8` + 5E00+n (Y0 = `005E`); FX2N map 0C00+n also works | plain `7 0005` |
| Force M8000+n | `E7`/`E8` + 6000+n (M8035 = `2360`) | — |

- All forces get an ACK. Y0–Y7 were walked on and off one by one in STOP.
- In RUN, a forced Y is overwritten by the scan when the program drives that output.
- X, S, T and C force addresses come from the clone-firmware table and are not yet tested.

## Program memory

The program is read with `E01 805C nn`, and **the read must start at 805C**. A read that starts lower and runs past 805C returns a stale parameter buffer (`FFFF FFFF 0000 …`). That made the PLC look empty for most of the morning.

| Range | Contents |
| --- | --- |
| 8000–8001 | 0008: memory size, 8K steps |
| 8008–802F | 40 spaces (comment area) |
| 8030–8043 | latch ranges and similar parameters (F409 FF0B F401 E703 …) |
| 805C– | Program as 16-bit little-endian words, ends at END = `000F`; erased flash = `FFFF` after it |

- **Factory program:** `2400 C500 000F` = LD X0 / OUT Y0 / END.
- A 16.6 KB dump made in 64-byte chunks from 8000 showed only the stale view, so it was not a real backup. Backups must read from 805C.
- Programs stay in flash through a power cycle.

## Program download and the alternating write-enable

Every `E7 760E` start frame **toggles a write-enable latch** in the clone, so every second download is ignored while every frame is still ACKed. Time and the commit (`B`) do not matter. A back-to-back run of 5 brackets matched the prediction 5 out of 5: land, dud, land (no B), dud, land.

The sequence that works:

1. STOP the PLC.
2. `E7 760E` (forces M8118 on), then wait about 0.6 s.
3. `E11 805C nn <data>` per chunk of up to 32 bytes.
4. Read each chunk back with `E01` from its own address. If it differs, the bracket was a dud.
5. `E8 760E`, then `B` to commit to flash.

How PLC Ladder 0.4.2 handles it:

```
 Open: E7 760E ──> Write chunk: E11 ──> Reads back? ──yes──> Close + commit B ──> Re-arm: empty E7/E8
      ^                                     │ no (dud bracket)                       (next download lands
      │                                     v                                         first time)
      └──── retry at once (latch flipped) ── Close, no commit
```

A dud bracket is noticed on the read-back and retried straight away, because the next start frame flips the latch back. Only a full match is committed.

Without the `E7 760E` bracket, `E11` is ACKed and ignored. This explains why GX Works2 downloads seemed to fail at random: GX gets an OK either way.

| Step | Hypothesis or test | Result |
| --- | --- | --- |
| 7 | 5 brackets back to back, no waits, predicted from the toggle | 5/5 matched: **toggle confirmed** |
| 6 | Second write straight after a successful one | Ignored, retry landed: no time rule |
| 5 | App: retry after a 36 s wait | First try ignored, retry 12 s later landed |
| 4 | Write right after B vs 35 s later | Immediate ignored, 35 s landed: looked like a **35 s cooldown** (wrong) |
| 3 | Write straight after a power cycle | Ignored: ruled out "once per power cycle" |
| 2 | Writes with and without the E77 bracket, with different waits | Some landed, some not: no pattern yet |
| 1 | E11 without bracket, plain `1` write | ACKed, nothing stored |

The 35 s cooldown was a false lead: each retry happened to open a fresh bracket, which flipped the latch. The cooldown timer stays in PLC Ladder only as a fallback.

## RUN/STOP and power-up

Remote RUN is a force of M8035 + M8036 (`E7 2360`, `E7 2460`); remote STOP is a force of M8037 (`E7 2560`). Both change the run byte at once (08 ↔ 09) and both work with the switch in its current position.

- A forced RUN does not survive a power cycle: the PLC came back in STOP, with M8035–M8037 clear.
- STOP via M8037 also clears M8035 and M8036.
- The switch decides at power-up. With it on RUN, the program starts by itself, so outputs can switch on with no command sent.
- Not tested: moving the switch while the PLC is in remote RUN, or remote STOP with the switch on RUN.

## Instruction encodings

Basic contacts and coils on X, Y and M are confirmed by downloading programs and watching them run. Special relays are known to be wrong, and everything bigger is still a guess.

A step word is `(operation << 12) | (device group << 8) | number`. Operations: 2 LD, 3 LDI, 4 AND, 5 ANI, 6 OR, 7 ORI, C OUT, D SET, E RST.

| Instruction | Word | Status | Evidence |
| --- | --- | --- | --- |
| LD X0 | `2400` | confirmed | factory program; Y0 followed X0 off |
| OUT Y0–Y7 | `C500`–`C507` | confirmed | 8-rung program ran |
| LD M0–M7 | `2800`–`2807` | confirmed | forcing M0/M3/M5/M7 drove Y0/Y3/Y5/Y7 |
| END | `000F` | confirmed | every test program |
| LD M8013 | `2F0D` | **wrong** | stored back as `2400`; program did not flash |
| Timers, counters (preset `8000+K`) | — | best guess | clone-firmware notes only |
| Applied instructions (`2 × FNC + 16`) | — | best guess | clone-firmware table |
| ANB / ORB / INV | `FFF8` / `FFF9` / `FFFD` | best guess | clone-firmware table |

## Changes in PLC Ladder 0.4.2-wip

Each finding above became a code change, and each change was checked on the PLC. 60 automated tests pass.

| Finding | Change | Checked on the PLC |
| --- | --- | --- |
| Every second download is a dud | Read back each chunk; on a dud, reopen the bracket at once; commit only on a full match | 4 downloads in a row, 1 retry (2.8 s), then 1.6 s each |
| The next start frame after a good download is a dud | Send an empty `E7`/`E8 760E` pair after each commit (re-arm) | Next downloads landed first time, from the app and through the Tap |
| A PLC might keep ignoring writes | Fallback: 45 s hold with a countdown prompt and automatic send | Prompt, countdown and auto-send tested in the browser |
| GX downloads fail silently | Tap reads every GX download back; replays an ignored one once | 2 downloads from a stand-in GX: both landed |
| Reads must start at 805C | Program read starts at 805C | Probe now shows the program |
| ACK-only trap in the baud search | Probe needs a clean data frame + 3/3 re-checks; 7E1 first | Found 38400 7E1 starting from 9600 |
| Plain `7`/`8` forces get no reply | E7/E8 with the FX3U map | Y0–Y7, M0–M7, M8035–M8037 |
| D0 is at `E00 4000` on FX3 | D read/write chosen from D8101 | D0 = 4321 written and read back, then reset |

## Open questions and next experiments

The next experiment that matters most is the Rosetta session (Part 3): one GX download of a 72-row test program, read back and scanned from Linux, which answers the encoding questions below without the tap.

- [ ] Capture GX writing the Flasher (Tap, writes let through): the real encoding of M8013 and other special relays
- [ ] Same capture: timer and counter words with their K presets (`OUT T0 K5`)
- [ ] Same capture: does GX write the parameter block (8000–805B), and does it send anything besides E7/E11/E8/B?
- [ ] Is there a readable flag that shows the write-enable state, so the dud bracket can be skipped instead of detected?
- [ ] What does the switch do while the PLC is in remote RUN, and does remote STOP work with the switch on RUN?
- [ ] Force addresses for X, S, T and C (from the firmware table, untested)
- [ ] Downloads bigger than 2 chunks (largest tested: 34 bytes)
- [ ] Set the clock (D8013–D8019 via `E10`), which GX Works2 does this way per the clone firmware
- [ ] Windows setup scripts for the Tap, never run on real Windows

## Sources and files

First-hand results come from the hardware session on 2026-12-16; earlier facts come from public write-ups and one STM32 clone firmware, all archived in this repo.

| File | What it holds |
| --- | --- |
| `docs/RESEARCH-NOTES.md` | This document |
| `docs/FRAME-CHEATSHEET.md` | One-page list of the frames confirmed on the clone |
| `docs/PROTOCOL.md` | Protocol notes, research log by date |
| `docs/GX-TEST-PROGRAM.md` | The flasher test program and how to capture GX writing it |
| `archive/hardware-test-2026-12-16.md` | Raw results of this session |
| `archive/clone-firmware-fx3u.md` | STM32 FX3U clone firmware study (E sub-commands, address tables), in our own words |
| `archive/README.md` | Index of the archived Chinese protocol write-ups |
| `evidence/` | GX Works2 connecting to the clone (2026-12-02) |

Software that produced these results: PLC Ladder 0.4.2-wip (this repo). Clone firmware studied: [gitee Timnothy-li/fx3u_plc-for-STM32](https://gitee.com/Timnothy-li/fx3u_plc-for-STM32) (no licence in that repo, so nothing was copied from it).
