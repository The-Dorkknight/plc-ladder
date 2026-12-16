# FX3U clone PLC: programming-port research

**How a cheap "FX3U" clone really talks over its programming port, and the hidden toggle that makes every second download vanish.**

Matthew Armstrong ([The-Dorkknight](https://github.com/The-Dorkknight)) · 2026-12-16 · PLC Ladder 0.5.0-wip

> **Work in progress.** One PLC, one session, one laptop. Everything marked *confirmed* was checked on that PLC;
> everything else is labelled as a guess. Not affiliated with Mitsubishi Electric.
> Writing to a PLC can move machinery: only do it with outputs disconnected or safe.

This page is the whole paper. The same text as a PDF: [`docs/FX3U-Clone-Research.pdf`](docs/FX3U-Clone-Research.pdf).

## Contents

1. [Research notes](#part-1-research-notes): setup, serial link, identity, address maps, program memory, the alternating write-enable, RUN/STOP, instruction encodings, open questions
2. [Method](#part-2-method-working-out-an-unknown-serial-protocol): six moves for cracking an unknown serial protocol, tool sketches, a worked tap, what the real PLC added
3. [Rosetta](#part-3-rosetta-every-missing-encoding-from-one-gx-session): one test program typed into GX once, and the read-only tools that decode it on Linux
4. [Appendix: frame cheat-sheet](#appendix-frame-cheat-sheet)
5. [Files in this repo](#files-in-this-repo) and [licence](#licence)

---

## Part 1: Research notes

### Summary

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

<p align="center"><img src="docs/images/alternating-latch.svg" alt="The hidden toggle" width="100%"><br><sub>Five downloads in a row, no waits. The toggle predicted every result.</sub></p>

### Setup

All tests ran on one eBay "FX3" clone PLC with AD/DA, connected to a Linux laptop. Everything was done from Python scripts and PLC Ladder itself; GX Works2 was not running.

| Item | Detail |
| --- | --- |
| PLC | Chinese FX3U clone ("FX3" with AD/DA), RUN/STOP switch on the unit |
| Adapter | QinHeng CH340 USB-serial (1a86:7523), `/dev/ttyUSB0` |
| Host | Linux, Python 3 with pyserial 3.5 |
| Software | PLC Ladder 0.4.1-wip at the start, 0.4.2-wip at the end |
| Earlier evidence | GX Works2 connected at 38.4 kbps on 2026-12-02 and named it FX3U/FX3UC |

Safety rule kept all session: read-only until writing was asked for; a full program backup before every download; the factory program put back at the end.

### Serial link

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

<p align="center"><img src="evidence/gx-works2-connected-fx3u.jpg" alt="GX Works2 connected to the clone" width="62%"><br><sub>GX Works2 on 2026-12-02 names the clone an FX3U/FX3UC (COM5, 38.4 kbps).</sub></p>

### PLC identity and special registers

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

### Address maps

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

### Program memory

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

### Program download and the alternating write-enable

Every `E7 760E` start frame **toggles a write-enable latch** in the clone, so every second download is ignored while every frame is still ACKed. Time and the commit (`B`) do not matter. A back-to-back run of 5 brackets matched the prediction 5 out of 5: land, dud, land (no B), dud, land.

The sequence that works:

1. STOP the PLC.
2. `E7 760E` (forces M8118 on), then wait about 0.6 s.
3. `E11 805C nn <data>` per chunk of up to 32 bytes.
4. Read each chunk back with `E01` from its own address. If it differs, the bracket was a dud.
5. `E8 760E`, then `B` to commit to flash.

<p align="center"><img src="docs/images/write-bracket.svg" alt="Download sequence" width="100%"><br><sub>A working download: STOP, open the bracket, write, read back, close, commit.</sub></p>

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

### RUN/STOP and power-up

Remote RUN is a force of M8035 + M8036 (`E7 2360`, `E7 2460`); remote STOP is a force of M8037 (`E7 2560`). Both change the run byte at once (08 ↔ 09) and both work with the switch in its current position.

- A forced RUN does not survive a power cycle: the PLC came back in STOP, with M8035–M8037 clear.
- STOP via M8037 also clears M8035 and M8036.
- The switch decides at power-up. With it on RUN, the program starts by itself, so outputs can switch on with no command sent.
- Not tested: moving the switch while the PLC is in remote RUN, or remote STOP with the switch on RUN.

### Instruction encodings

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

### Changes in PLC Ladder 0.4.2-wip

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

### Open questions and next experiments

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

### Sources and files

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

---

## Part 2: Method: working out an unknown serial protocol

The six-move method and the small tools behind this research, plus what the real PLC added to it. It started as the
"FX Protocol Teardown" page (Claude artifact, *Field notes · reverse engineering*) and is kept here so it ships with the
findings. None of it needs a logic analyser or the vendor's documentation: a USB-serial adapter, the software that already
talks to the device, and the willingness to read every byte.

> The snippets are generic sketches that assume a `link` object with `read(timeout)` and `write(bytes)` (wrap pyserial, a
> socket or a file descriptor). They are not the exact code inside PLC Ladder.

### Six moves, in order

| # | Move | In one line |
|---|---|---|
| 1 | **Find the settings** | Sweep plausible baud / bits / parity / stop combinations, sending the safest "are you there?" byte, and watch for anything that isn't silence. |
| 2 | **Probe, read-only** | Send only requests that cannot change the device (identity, status). Learn the frame shape without risk. |
| 3 | **Tap the real software** | Sit between the vendor tool and the device, pass every byte through, log both directions with timestamps. One real session beats weeks of guessing. |
| 4 | **Crack the checksum** | Take captured frames you trust and search the simple schemes (sum, XOR, CRC, over which span) until one reproduces the trailer every time. |
| 5 | **Decode, then verify** | Write a decoder, then run it back over the captures. If your recomputed checksums and addresses match the wire, the model is right; if not, go back. |
| 6 | **Read the firmware, if you can find it** | Clones are often built on published microcontroller code. A firmware source for the same chip can hand you the command table and address map, turning the captures from discovery into confirmation. |

### The toolkit

**Move 1: settings search.** Try each serial setting, keep the first that answers.

```python
# CFGS = [(9600,7,'E',1),(19200,7,'E',1),(9600,8,'N',1),...]
def find_settings(open_link, cfgs, probe):
    for cfg in cfgs:
        with open_link(cfg) as link:
            link.write(probe)              # a safe 'hello'
            if link.read(0.3):             # anything but silence
                return cfg
    return None
```

*Lesson from the real PLC: this version is too trusting, see "ACK-only trap" below.*

**Move 3: frame splitter.** Cut a stream into whole units, keep partials buffered.

```python
class Splitter:
    def __init__(self): self.buf = b""
    def feed(self, data, STX=2, ETX=3):
        self.buf += data; out = []
        while self.buf:
            if self.buf[0] != STX:          # lone control byte
                out.append(self.buf[:1]); self.buf = self.buf[1:]
            else:
                j = self.buf.find(bytes([ETX]))
                if j < 0 or len(self.buf) < j+3: break
                out.append(self.buf[:j+3]); self.buf = self.buf[j+3:]
        return out
```

**Move 3: man-in-the-middle tap.** Forward every byte, record both ways, optionally refuse writes.

```python
def tap(a, b, log, block=None):
    while running:
        for src, dst, dir in ((a, b, ">"), (b, a, "<")):
            data = src.read(0.004)
            if not data: continue
            log(dir, data)
            if block and dir == ">" and block(data):
                src.write(NAK)          # answer, don't forward
            else:
                dst.write(data)
```

**Move 4: checksum hunt.** Find which span and scheme reproduce the trailer.

```python
def find_sum(frame, trailer):
    # frame: bytes before the check; trailer: the check bytes
    for lo in range(len(frame)):
        s = sum(frame[lo:]) & 0xFF
        if b"%02X" % s == trailer:   # ASCII-hex sum?
            return ("sum-ascii", lo)
        if bytes([s]) == trailer:    # raw byte sum?
            return ("sum-raw", lo)
    return None
```

**Move 5: decode and self-check.** If recomputed checks match the capture, the model holds.

```python
def verify(frames, describe, checksum):
    bad = []
    for f in frames:
        body, got = f[1:-3], f[-2:]
        if checksum(body) != got:
            bad.append((describe(body), got))
    return bad            # empty == your model reproduces the wire
```

**Move 6: opcode table from firmware.** A big `switch` on an instruction byte is the map. (Paraphrased as pseudo-code:
the clone firmware has no licence, so none of its code is copied here.)

```c
// high nibble = operation, low nibble = device type, low 12 bits = address
case 0x24: LD (word & 0x0FFF); break;   // LD X-group
case 0xC5: OUT(word & 0x0FFF); break;   // OUT Y-group
case 0x00: if (low == 0x0F) END;        // 000F = END
```

### Worked example: a tap between GX and a PLC

Move 3 and move 5 together: a tap between GX Developer and an FX PLC while a tiny program is downloaded, every line
decoded and every checksum recomputed. Writes are held back: the tap answers them itself with a NAK.

```
  0.359  GX > PLC  read 2 bytes @ 0x0E02  [D8001 = PLC type]        [sum ok]
  0.368  PLC > GX  reply 62 66  -> type word 6662 = FX1N V2.10      [sum ok]
  0.478  GX > PLC  read 1 byte  @ 0x01E0  [M8000..M8007 run bits]   [sum ok]
  0.486  PLC > GX  reply 0a     -> PLC is STOPPED                   [sum ok]
  0.596  GX > PLC  E01 read program @ 0x805C, 46 bytes              [sum ok]
  0.605  PLC > GX  reply 02 24 03 c5 0f 00 ff ff ...                [sum ok]
                 -> words 2402 C503 000F = LD X . OUT Y . END
  0.655  GX > PLC  force ON M8118                   ** BLOCKED (tap sent NAK) **
  0.709  GX > PLC  E11 WRITE program @ 0x805C, 6 bytes  ** BLOCKED **
  0.817  GX > PLC  'B' = commit download to flash      ** BLOCKED **
```

**Provenance:** these are **FX1N values at 9600 7E1** (type word `6266`, program `2402 C503 000F`), matching the public
GX Developer capture checked in `archive/frame-checks.txt`. They show the method; they are **not** from the FX3U clone,
which talks at 38400 and reports D8101 = 16241. The original page called the whole thing "never tested on real hardware";
that is no longer true for the clone, see [RESEARCH-NOTES.md](docs/RESEARCH-NOTES.md).

#### What the port turned out to say (from the sources)

| Element | Finding | How it was confirmed |
|---|---|---|
| Serial | `9600 7E1`, RS-422 on the SC-09 cable (**the FX3U clone uses 38400 7E1**) | settings search; vendor cable |
| Framing | `STX cmd data ETX sum`, ASCII-hex sum | checksum hunt reproduced every captured frame |
| Commands | `0` read, `1` write, `7`/`8` force, `E` + sub-command | tap of a real download; clone firmware study |
| D registers | `addr = n*2 + 0x1000` (**on the FX3U clone D0 is at `E00 4000`**) | example frames; firmware address map |
| Program | 16-bit words from `0x805C`; `000F` = END | firmware linker address `0x800605C` |
| Opcodes | high nibble = operation, next = device type | sample `2402 C503 000F` = LD X / OUT Y / END |

### What the real hardware added to the method

The six moves held up. Five lessons were added, and they are the reason the notes are worth more than the sources alone.

1. **The ACK-only trap (move 1).** ENQ (`05`) reads the same in 7-bit and 8-bit framing, so a wrong framing still gets
   an ACK. A setting should count only when a *read* returns a clean data frame, and it should pass 3 re-checks.
2. **Reads can lie politely (move 2).** A program read that starts below `805C` returned a stale buffer (`FFFF FFFF ...`)
   that looked like an empty PLC. When a result looks like "nothing there", check the address rule before believing it.
3. **Make a prediction, then test it (new move 7).** Downloads landed only every second time while every frame was ACKed.
   A "35 s cooldown" theory fitted three observations and was wrong. The toggle theory predicted five back-to-back
   results in advance and got 5/5. Write the prediction down before you run the experiment.
4. **ACK does not mean done.** The clone ACKs writes it ignores. Always read the result back before trusting a write.
5. **Don't let a good tool mislead you.** GX Works2 reported success on downloads that had been dropped, which is why they
   seemed to fail "at random". A tap that reads every download back (as PLC Ladder's does) shows the truth.

### Where it lives

| Tool | Role |
|---|---|
| **Who are yoUSB?** | the general USB/serial toolkit the tap and decoder grew inside |
| **PLC Probe** | standalone debugger: settings search, read-only fingerprinting, the GX-PLC tap, decoder and disassembler |
| **PLC Panel** | self-contained viewer / writer / controller on the same protocol library |
| **PLC Ladder** | the three above merged, plus the ladder / schematic / logic-gate designer (this research was run with it) |

### Sources named on the original page

- Chinese protocol write-ups (CSDN, cnblogs/jbnie, gkong, 51dz, Guangzhou Yuanfeng): command set, address tables, real GX captures
- A 2009 FX1S/FX1N program-download capture: the E-command download sequence
- An STM32 "FX3U" clone firmware (`PLC_Com.c`, `ladder.c`, `PLC_CONF.H`): sub-commands, address maps, opcode table, Modbus map

Full detail and what was confirmed versus inferred: [`archive/README.md`](docs/archive/README.md).

---

## Part 3: Rosetta: every missing encoding from one GX session

<p align="center"><img src="docs/images/rosetta-flow.svg" alt="One GX session, then never again" width="100%"><br><sub>Type it once in GX, write it, switch to RUN. Everything after that happens on the Linux laptop.</sub></p>

The open questions were all of the same kind: how does GX store a timer, a counter, a special relay, an applied
instruction, an AD/DA register? Rosetta asks all of them in one program. You type it into GX Works2 once, write it to
the PLC, and close GX for good. The decoding happens on the Linux laptop with read-only tools.

**Nothing is installed on the GX laptop and it stays offline.** The tap is not needed: the PLC itself keeps the words
GX wrote, and reading program memory back from `805C` is confirmed. A tap log still works as an input if one ever
exists (see the end of this part).

Status (2026-12-16): the program, decoder and scanner are written and tested against a pretend PLC only (14 automated
tests). **Nothing here has met GX or the clone yet.** The demo encodings in the tests are made up; they prove the
tools, not the PLC.

### What one session answers

| Section | Rows | What it settles |
| --- | --- | --- |
| 1 New device types as contacts | 12 | Device group and numbering for T (100 ms, 10 ms, retentive), C (16- and 32-bit), S, M8000/M8013, M above 255, M1536, octal X17 and Y21 |
| 2 Contact flavours | 9 | Operation codes for ANI, OR, ORI, ANDP, ANDF, ORP, INV, compare contacts AND= and ANDD= |
| 3 Timers and counters | 6 | Timer and counter coils with K presets, a D preset, a 32-bit preset above 32767 |
| 4 Set / reset / pulse | 9 | SET/RST on S, M, T, C and D; PLS and PLF |
| 5 Applied instructions | 19 | MOV, MOVP, DMOV, ADD, SUB, MUL, DIV, INC, DEC, CMP, BMOV, FMOV, and how K, H, D, T, C, KnX, KnM and Z-indexed operands are stored |
| 6 Built-in AD/DA | 4 | `MOV D8030 D130`, `MOV D8031 D131`, `MOV D132 D8033`, `MOV D133 D8034` |
| 7 Master control | 2 | MC N0 and MCR N0 |
| 8 Live signals | 8 | Things that move by themselves in RUN, so the scanner can find where T, C and S live in RAM |
| 9 Drawn rungs | 3 | MPS/MPP, ORB and ANB, which GX makes from a drawing |

### How it decodes without knowing the answers

- **Anchors.** Every row begins with `LDI M<row>`: `LDI M0`, `LDI M1`, `LDI M2` ... The decoder looks for any word
  value `B` where `B+0, B+1, B+2 ...` appear in order. That cuts the stored program into rows even if every other
  encoding is unknown. (The prediction is `3800 + n`; if LDI turns out different, the decoder still finds them.)
- **One unknown per row.** Each row also ends with a coil whose shape is known (`OUT M1xx`). The decoder checks it,
  strips it, and whatever words are left belong to the one unknown instruction.
- **Odd numbers.** Operands use values that appear nowhere else (K1234, K123456, H1F2E, K89, T201...). The decoder hunts
  for each one in the words, whole or split byte by byte, and says where it found it.
- **A failed download shows up.** If the anchors are missing, the decoder says the download probably did not land: the
  clone ignores every second download and still tells GX it worked. Write again from GX, then read back again.

The 1 Hz Y0 flasher test from before is not repeated here. Rosetta covers its timer and M8013 questions, and its rows
never drive a Y output. (The old `LD M8013` test read back as `2400`, the first word of the factory program. That may
have been a wrong encoding or a dud download. Rosetta settles it either way.)

### The session, step by step

**On the GX laptop (once):**

1. GX Works2: **Project -> New**, FXCPU, **FX3U/FX3UC**, Simple project, Ladder.
2. Type the program from [`rosetta/ROSETTA-PROGRAM.txt`](rosetta/ROSETTA-PROGRAM.txt). In the empty ladder, type
   each line and press Enter (`LDI M0`, Enter, `AND T5`, Enter, `OUT M100`, Enter ...). Draw the last three rungs as
   shown. It takes about 30 minutes. **Keep the order exactly.**
3. **Convert** (F4). It must compile without errors. Optionally save the project (it is your backup of the typing).
4. Online -> **Write to PLC** (Program + Parameter), PLC in STOP, COM5 at 38.4 kbps as before.
5. Switch the PLC to **RUN**. Close GX. That is the last time.

**On the Linux laptop (as often as you like):**

6. Open PLC Ladder's **FX Tools** tab (same buttons), or double-click **FX-Tools.sh**, or run the commands below:

| Menu | Command | Reads or writes | Result |
| --- | --- | --- | --- |
| 1 Rosetta readback | `python3 tools/rosetta.py readback` | reads program memory | Row-by-row table of GX's words, and the rules they imply |
| 2 Map scan | `python3 tools/fxscan.py map --seconds 40` | reads basic `0000-0FFF` | Where T values, C values, S bits and T/C contacts live (from T12 counting, C11 counting, S31 and T13 blinking, T10 = 123 ...) |
| 3 AD/DA live view | `python3 tools/fxscan.py adda` | reads D8000-D8079, D130-D133 | Turn a pot on each AD input: the registers that follow your hand are the AD channels |
| 4 DA sweep | `python3 tools/fxscan.py adda --sweep-da D132` | **writes D132** (confirmed `E10` frame) | D132 steps 0/250/500/750/1000 every 8 s; Rosetta copies it into D8033. Measure DA0 with a meter |

7. Send the `rosetta/results` folder (each run saves a `.md` report and a `.json`).

If readback says the anchors are missing, power-cycle the PLC, open GX once more, **Write to PLC** again, and read back.
That is the dud-download quirk, not a typing problem. It is the only reason GX might be needed a second time.

### Safety

- Rosetta never writes a Y output. The flasher, counters and clock rows only move internal relays.
- The DA outputs start at 0 (D132 = D133 = 0). Menu 4 drives DA0 up to full scale. Disconnect anything on the DA
  output that must not move.
- Every tool except menu 4 (and `--set`) is read-only.

### What it cannot answer

- **Force addresses** (what GX sends to force X, S, T or C) and **monitor read addresses** are only visible on the
  wire. Map scan finds the RAM addresses, which is usually what forces and monitor reads use. The tap would confirm
  it, if it ever runs.
- **Pointer instructions** (CJ, CALL with P labels) and **STL** are left out. They need extra GX editing steps that
  could stop the session with compile errors.
- The vendor register map for the AD/DA (D8030, D8031, D8033, D8034) comes from one similar board's manual
  ([roudon.com FX3U manual](https://www.roudon.com/file/fx3u-manual-686615437159.pdf)). Menu 3 shows which registers
  really move on this board.

### If a tap log exists

`python3 tools/rosetta.py decode ~/PLCProbe/tap_<date>/log.jsonl` rebuilds program memory from GX's `E11` writes, and
from `E01` reads with the PLC's replies, then decodes it the same way. With no file given, it picks the newest tap
folder.

---

## Appendix: frame cheat-sheet

Everything here was checked on one eBay FX3U clone (D8101 = 16241, V2.41) on 2026-12-16. Items marked *source only* come from
public write-ups or the clone-firmware study and have **not** been tried on the PLC. Full context: [RESEARCH-NOTES.md](docs/RESEARCH-NOTES.md).

### Link
- **38400 baud, 7 data bits, even parity, 1 stop (7E1).** Every other speed is silent.
- Control bytes: ENQ `05` (reply ACK `06`), STX `02`, ETX `03`, NAK `15`.
- Frame: `STX cmd body ETX sum` where `sum` = low byte of the sum of every byte after STX up to and including ETX, written as
  two ASCII hex digits. A wrong checksum gets no reply.
- A wrong framing (8N1, 8E1) still ACKs ENQ. Only accept a setting when a read returns a clean data frame.

Worked example (computed from the rule): read 4 bytes at `0E00` = body `0 0E00 04` -> bytes
`02 30 30 45 30 30 30 34 03 36 43` (`...6C`). The clone's answer on 2026-11-09 was `c8 00 b1 5e` = D8000 = 200 (watchdog, ms),
D8001 = 0x5EB1 = 24241.

### Reads (cmd `0` basic, `E00` extended)
| What | Frame body | Notes |
|---|---|---|
| X | `0 0080 nn` | |
| Y | `0 00A0 nn` | `E00 8BC0` does **not** show Y |
| M | `0 0100 nn` or `E00 8800 nn` | |
| Run byte | `0 01E0 01` | `08` = STOP, `09` = RUN |
| D8000.. | `0 0E00 nn` or `E00 8000 nn` | D8101 (real PLC type) at `0 0ECA` |
| D0.. | `E00 4000 nn` | `0 1000` answers but is **not** D0 on this clone |
| Program | `E01 805C nn` | **Must start at 805C**; a lower start returns a stale view that looks blank |

### Writes and forces
| What | Frame body | Notes |
|---|---|---|
| D0.. write | `E10 4000 02 <lo><hi>` | |
| Force M n on / off | `E7` / `E8` + (4000+n), low byte first (M0 = `0040`) | plain `7`/`8` get no reply |
| Force Y n | `E7` / `E8` + (5E00+n) (Y0 = `005E`) | in RUN the scan overwrites it |
| Remote RUN | force M8035 + M8036 (`E7 2360`, `E7 2460`) | does not survive a power cycle |
| Remote STOP | force M8037 (`E7 2560`) | clears M8035/M8036 |
| Force X, S, T, C | *source only* | untested |

### Program download (the whole trick)
1. STOP the PLC.
2. `E7 760E` (M8118 on), wait ~0.6 s. **This flips a write-enable latch.**
3. `E11 805C nn <data>` per chunk (up to 32 bytes).
4. Read each chunk back with `E01`. If it differs, the bracket was a **dud** (ACKed but ignored): `E8 760E`, reopen at once.
5. `E8 760E`, then `B` to commit to flash.
6. Optional but useful: an empty `E7 760E` / `E8 760E` pair re-arms the latch so the next download lands first time.


### Instruction words (little-endian 16-bit)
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

---

## Files in this repo

| File | What it is |
|---|---|
| [`docs/FX3U-Clone-Research.pdf`](docs/FX3U-Clone-Research.pdf) | This paper as a PDF |
| [`docs/RESEARCH-NOTES.md`](docs/RESEARCH-NOTES.md) | Part 1 on its own |
| [`docs/METHOD.md`](docs/METHOD.md) | Part 2 on its own |
| [`docs/ROSETTA.md`](docs/ROSETTA.md) | Part 3 on its own |
| [`rosetta/ROSETTA-PROGRAM.txt`](rosetta/ROSETTA-PROGRAM.txt) | The 72-row program to type into GX once |
| [`FX-Tools.sh`](FX-Tools.sh) / `.command` / `.bat` | Click-to-run menu: readback, map scan, AD/DA view, DA sweep |
| [`tools/rosetta.py`](tools/rosetta.py) | Writes the program, reads it back (read-only), decodes it; also decodes a tap log |
| [`tools/fxscan.py`](tools/fxscan.py) | Finds T, C, S and AD/DA in the running PLC |
| [`tools/fxwire.py`](tools/fxwire.py) | Minimal link using only frames confirmed on the clone, plus a pretend PLC for tests |
| [`tests/test_tools.py`](tests/test_tools.py) | 14 tests for the tools and the FX Tools tab, no hardware needed |
| [`docs/FRAME-CHEATSHEET.md`](docs/FRAME-CHEATSHEET.md) | The appendix on its own |
| [`docs/PROTOCOL.md`](docs/PROTOCOL.md) | Research log by date |
| [`docs/GX-TEST-PROGRAM.md`](docs/GX-TEST-PROGRAM.md) | The flasher test program and how to capture GX writing it |
| [`docs/archive/`](docs/archive/README.md) | Public sources, checked frames, and the STM32 clone-firmware study (in our own words) |
| [`tools/make_paper.py`](tools/make_paper.py) / [`tools/make_pdf.py`](tools/make_pdf.py) | Rebuild this page and its PDF from the four docs |

The tests were run with **PLC Ladder**, the app in this same repo (ladder / schematic / logic-gate designer, monitor,
probe and FX Tools). The app's own front page is [`README.md`](README.md).

## Licence

PolyForm Noncommercial 1.0.0, see [`LICENSE.md`](LICENSE.md).

Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
