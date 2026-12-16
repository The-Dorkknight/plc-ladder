# Method: how to work out what an unknown serial device is saying

The six-move method and the small tools behind this research, plus what the real PLC added to it. It started as the
"FX Protocol Teardown" page (Claude artifact, *Field notes · reverse engineering*) and is kept here so it ships with the
findings. None of it needs a logic analyser or the vendor's documentation: a USB-serial adapter, the software that already
talks to the device, and the willingness to read every byte.

> The snippets are generic sketches that assume a `link` object with `read(timeout)` and `write(bytes)` (wrap pyserial, a
> socket or a file descriptor). They are not the exact code inside PLC Ladder.

## Six moves, in order

| # | Move | In one line |
|---|---|---|
| 1 | **Find the settings** | Sweep plausible baud / bits / parity / stop combinations, sending the safest "are you there?" byte, and watch for anything that isn't silence. |
| 2 | **Probe, read-only** | Send only requests that cannot change the device (identity, status). Learn the frame shape without risk. |
| 3 | **Tap the real software** | Sit between the vendor tool and the device, pass every byte through, log both directions with timestamps. One real session beats weeks of guessing. |
| 4 | **Crack the checksum** | Take captured frames you trust and search the simple schemes (sum, XOR, CRC, over which span) until one reproduces the trailer every time. |
| 5 | **Decode, then verify** | Write a decoder, then run it back over the captures. If your recomputed checksums and addresses match the wire, the model is right; if not, go back. |
| 6 | **Read the firmware, if you can find it** | Clones are often built on published microcontroller code. A firmware source for the same chip can hand you the command table and address map, turning the captures from discovery into confirmation. |

## The toolkit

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

## Worked example: a tap between GX and a PLC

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
that is no longer true for the clone, see [RESEARCH-NOTES.md](RESEARCH-NOTES.md).

### What the port turned out to say (from the sources)

| Element | Finding | How it was confirmed |
|---|---|---|
| Serial | `9600 7E1`, RS-422 on the SC-09 cable (**the FX3U clone uses 38400 7E1**) | settings search; vendor cable |
| Framing | `STX cmd data ETX sum`, ASCII-hex sum | checksum hunt reproduced every captured frame |
| Commands | `0` read, `1` write, `7`/`8` force, `E` + sub-command | tap of a real download; clone firmware study |
| D registers | `addr = n*2 + 0x1000` (**on the FX3U clone D0 is at `E00 4000`**) | example frames; firmware address map |
| Program | 16-bit words from `0x805C`; `000F` = END | firmware linker address `0x800605C` |
| Opcodes | high nibble = operation, next = device type | sample `2402 C503 000F` = LD X / OUT Y / END |

## What the real hardware added to the method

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

## Where it lives

| Tool | Role |
|---|---|
| **Who are yoUSB?** | the general USB/serial toolkit the tap and decoder grew inside |
| **PLC Probe** | standalone debugger: settings search, read-only fingerprinting, the GX-PLC tap, decoder and disassembler |
| **PLC Panel** | self-contained viewer / writer / controller on the same protocol library |
| **PLC Ladder** | the three above merged, plus the ladder / schematic / logic-gate designer (this research was run with it) |

## Sources named on the original page

- Chinese protocol write-ups (CSDN, cnblogs/jbnie, gkong, 51dz, Guangzhou Yuanfeng): command set, address tables, real GX captures
- A 2009 FX1S/FX1N program-download capture: the E-command download sequence
- An STM32 "FX3U" clone firmware (`PLC_Com.c`, `ladder.c`, `PLC_CONF.H`): sub-commands, address maps, opcode table, Modbus map

Full detail and what was confirmed versus inferred: [`archive/README.md`](archive/README.md).
