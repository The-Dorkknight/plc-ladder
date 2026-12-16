#!/usr/bin/env python3
"""Rosetta - one test program to type into GX once, and the decoder that turns it into an encoding table.

Every row of the program starts with an anchor contact `LDI M<row>` and holds ONE thing we do not know yet
(a timer, a counter, a special relay, an applied instruction, an AD/DA register...). Because the anchors count up
0, 1, 2 ..., the decoder can cut the stored program into rows without knowing any of the unknown encodings, and
every operand uses a value that appears nowhere else (K1234, K123456, H1F2E ...) so it can be spotted in the words.

  python3 tools/rosetta.py program              write rosetta/ROSETTA-PROGRAM.txt + rosetta/rosetta-rows.json
  python3 tools/rosetta.py readback [--port P]  read the program back out of the PLC (no GX), save + decode it
  python3 tools/rosetta.py decode FILE          decode a saved dump: program hex, or a tap log.jsonl
  python3 tools/rosetta.py demo                 decode a made-up PLC (proves the decoder, says nothing about GX)

Read-only. PolyForm Noncommercial 1.0.0. Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
"""
import argparse
import datetime
import glob
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxwire  # noqa: E402

__version__ = "0.1.0-wip"
__build_date__ = "2026-12-16 18:10"

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUTDIR = os.path.join(ROOT, "rosetta")
STOP = lambda: False          # the web app replaces this with its Stop button

# ----------------------------------------------------------------------------------------------- the program
# (section, [instruction lines after the anchor], what it teaches, live behaviour in RUN)
# The last line of most rows is OUT M1xx: a known-shape coil (OUT = C, M group = 8) so the decoder can strip it.
# Rows marked draw=True contain ANB / ORB / MPS, which GX's ladder editor makes from a drawn branch, not typed text.
ROWS = [
    # 1 - new device types as contacts (AND <device>): device group and number for each type
    ("contacts", ["AND T5", "OUT M100"], "T contact group (100 ms timer)"),
    ("contacts", ["AND T200", "OUT M101"], "T contact, 10 ms timer range"),
    ("contacts", ["AND T250", "OUT M102"], "T contact, retentive timer range"),
    ("contacts", ["AND C6", "OUT M103"], "C contact group (16-bit counter)"),
    ("contacts", ["AND C200", "OUT M104"], "C contact, 32-bit counter range"),
    ("contacts", ["AND S7", "OUT M105"], "S (state relay) group"),
    ("contacts", ["AND M8013", "OUT M106"], "special relay M8013 (1 s clock)"),
    ("contacts", ["AND M8000", "OUT M107"], "special relay M8000 (always on in RUN)"),
    ("contacts", ["AND M300", "OUT M108"], "M above 255 (second M block)"),
    ("contacts", ["AND M1536", "OUT M109"], "M1536 (higher M block)"),
    ("contacts", ["AND X17", "OUT M110"], "X numbering is octal: X17 is the 16th input"),
    ("contacts", ["AND Y21", "OUT M111"], "Y numbering is octal: Y21 is the 18th output"),
    # 2 - contact flavours: the operation nibble for each kind
    ("flavours", ["ANI X1", "OUT M112"], "ANI operation code"),
    ("flavours", ["OR X2", "OUT M113"], "OR operation code"),
    ("flavours", ["ORI X3", "OUT M114"], "ORI operation code"),
    ("flavours", ["ANDP X4", "OUT M115"], "rising-edge contact ANDP"),
    ("flavours", ["ANDF X5", "OUT M116"], "falling-edge contact ANDF"),
    ("flavours", ["ORP X6", "OUT M117"], "rising-edge OR contact ORP"),
    ("flavours", ["INV", "OUT M118"], "INV (invert)"),
    ("flavours", ["AND= D100 K1234", "OUT M119"], "compare contact AND= with a D and a K operand"),
    ("flavours", ["ANDD= D104 K123456", "OUT M120"], "32-bit compare contact ANDD="),
    # 3 - timers and counters (coil + preset)
    ("timers", ["OUT T10 K123"], "100 ms timer coil and a K preset"),
    ("timers", ["OUT T201 K45"], "10 ms timer coil"),
    ("timers", ["OUT T250 K67"], "retentive timer coil"),
    ("timers", ["OUT T11 D10"], "timer preset taken from a D register"),
    ("timers", ["OUT C10 K89"], "16-bit counter coil and preset"),
    ("timers", ["OUT C200 K100000"], "32-bit counter, preset above 32767"),
    # 4 - set / reset / pulse
    ("setreset", ["SET S20"], "SET on an S relay"),
    ("setreset", ["RST S20"], "RST on an S relay"),
    ("setreset", ["SET M301"], "SET on M above 255"),
    ("setreset", ["RST T250"], "RST of a timer"),
    ("setreset", ["RST C10"], "RST of a 16-bit counter"),
    ("setreset", ["RST C200"], "RST of a 32-bit counter"),
    ("setreset", ["RST D101"], "RST of a word device"),
    ("setreset", ["PLS M180"], "PLS (one-scan pulse on rising edge)"),
    ("setreset", ["PLF M181"], "PLF (one-scan pulse on falling edge)"),
    # 5 - applied instructions: opcode word and how K, H, D, T, C, KnX, KnM and Z-indexed operands are stored
    ("applied", ["MOV K1234 D100"], "MOV (FNC 12) with K and D operands"),
    ("applied", ["MOV D101 D102"], "MOV D to D"),
    ("applied", ["MOVP K5 D103"], "pulse variant MOVP"),
    ("applied", ["DMOV K123456 D104"], "32-bit DMOV and a 32-bit K"),
    ("applied", ["MOV H1F2E D106"], "hex constant H"),
    ("applied", ["ADD D106 K7 D107"], "ADD (FNC 20), three operands"),
    ("applied", ["SUB D107 K3 D108"], "SUB (FNC 21)"),
    ("applied", ["MUL D106 K3 D110"], "MUL (FNC 22), 32-bit result D110-D111"),
    ("applied", ["DIV D106 K7 D112"], "DIV (FNC 23), quotient D112, remainder D113"),
    ("applied", ["INC D114"], "INC (FNC 24)"),
    ("applied", ["DEC D115"], "DEC (FNC 25)"),
    ("applied", ["CMP K50 D100 M140"], "CMP (FNC 10) with a bit-device result M140-M142"),
    ("applied", ["BMOV D100 D116 K4"], "BMOV (FNC 15) block move"),
    ("applied", ["FMOV K0 D120 K5"], "FMOV (FNC 16) fill"),
    ("applied", ["MOV K4X0 D125"], "digit-grouped bit source K4X0"),
    ("applied", ["MOV D100 K2M150"], "digit-grouped bit destination K2M150"),
    ("applied", ["MOV T10 D126"], "timer current value as a word operand"),
    ("applied", ["MOV C10 D127"], "counter current value as a word operand"),
    ("applied", ["MOV D0Z0 D128"], "index register Z0 on an operand"),
    # 6 - the clone's built-in AD/DA (vendor docs for similar boards: AD0 D8030, AD1 D8031, DA0 D8033, DA1 D8034)
    ("adda", ["MOV D8030 D130"], "AD channel 0 copied to D130 every scan"),
    ("adda", ["MOV D8031 D131"], "AD channel 1 copied to D131"),
    ("adda", ["MOV D132 D8033"], "D132 drives DA channel 0 (0-1000 on similar boards)"),
    ("adda", ["MOV D133 D8034"], "D133 drives DA channel 1"),
    # 7 - master control
    ("mc", ["MC N0 M160"], "MC (master control) with nesting N0"),
    ("mc", ["OUT M161", "MCR N0"], "MCR (end of master control)"),
    # 8 - live signals so fxscan can find where T, C and S live in RAM (all run by themselves in RUN)
    ("live", ["OUT T12 K30000"], "T12 counts up 10 per second for 50 minutes"),
    ("live", ["AND M8013", "OUT C11 K30000"], "C11 counts up 1 per second"),
    ("live", ["ANI T14", "OUT T13 K5"], "T13 / T14 flasher: T13 contact toggles at 1 Hz"),
    ("live", ["AND T13", "OUT T14 K5"], "flasher, second half"),
    ("live", ["AND M8013", "SET S31"], "S31 follows the 1 s clock (on)"),
    ("live", ["ANI M8013", "RST S31"], "S31 follows the 1 s clock (off)"),
    ("live", ["AND M8013", "OUT C12 K2"], "C12 counts clock pulses to 2"),
    ("live", ["AND C12", "ANI M8013", "RST C12"], "C12 resets half a second after it fills: contact on 0.5 s in 2 s"),
    # 9 - drawn rungs (stack instructions). GX makes MPS/MPP, ORB and ANB from these drawings.
    ("drawn", ["MPS", "AND X10", "OUT M170", "MPP", "AND X11", "OUT M171"], "MPS / MPP (two coils off one contact)"),
    ("drawn", ["AND X12", "LD X13", "AND X14", "ORB", "OUT M172"], "ORB (two series branches in parallel)"),
    ("drawn", ["LD X15", "OR X16", "ANB", "OUT M173"], "ANB (a parallel block in series)"),
]

DRAWINGS = {
    "MPS": [
        "|--|/|------+--| |------( M170 )",
        "|   M{k}     |  X10",
        "|           +--| |------( M171 )",
        "|              X11",
    ],
    "ORB": [
        "|--|/|------| |----+----( M172 )",
        "|   M{k}     X12    |",
        "|--| |------| |----+",
        "|   X13      X14",
    ],
    "ANB": [
        "|--|/|------+--| |--+---( M173 )",
        "|   M{k}     |  X15  |",
        "|           +--| |--+",
        "|              X16",
    ],
}

# The anchor row 'mc' second line ('OUT M161', 'MCR N0'): GX puts MCR on its own rung with no contact; that is fine,
# the decoder only needs the anchors to count up.

OCTAL = {"X", "Y"}


def rows():
    out = []
    for k, (section, lines, teaches) in enumerate(ROWS):
        out.append(dict(row=k, anchor=f"LDI M{k}", section=section, lines=lines, teaches=teaches,
                        draw=section == "drawn"))
    return out


# ----------------------------------------------------------------------------------------------- predictions
OPS = {"LD": 2, "LDI": 3, "AND": 4, "ANI": 5, "OR": 6, "ORI": 7, "OUT": 0xC, "SET": 0xD, "RST": 0xE}


def predict(line):
    """The word we already know for a simple LD/OUT-type line on X, Y or M0-M255 (the confirmed / near-certain
    shapes), else None. LD X0 = 2400, OUT Y0-7 = C500-C507, LD M0-7 = 2800-2807 are confirmed on the clone;
    other numbers inside the same group are the obvious extension and the decoder checks them."""
    m = re.fullmatch(r"(LD|LDI|AND|ANI|OR|ORI|OUT|SET|RST) ([XYM])(\d+)", line)
    if not m:
        return None
    op, dev, num = m.group(1), m.group(2), m.group(3)
    n = int(num, 8) if dev in OCTAL else int(num)
    group = {"X": 4, "Y": 5, "M": 8}[dev]
    if dev == "M" and n > 255:
        return None
    if dev in "XY" and n > 255:
        return None
    return (OPS[op] << 12) | (group << 8) | n


def device_number(token):
    m = re.fullmatch(r"([XYMSTCD])(\d+)", token)
    if not m:
        return None
    dev, num = m.group(1), m.group(2)
    return dev, (int(num, 8) if dev in OCTAL else int(num))


def operand_values(line):
    """Numbers worth hunting for inside the words of a row: K/H constants and device numbers."""
    vals = []
    for tok in line.split()[1:]:
        if tok[:1] == "K" and tok[1:].isdigit() and int(tok[1:]) > 1 and not re.fullmatch(r"K\d[XYMS]\d+", tok):
            vals.append((tok, int(tok[1:])))
        elif tok[:1] == "H":
            vals.append((tok, int(tok[1:], 16)))
        else:
            d = device_number(tok.replace("Z0", ""))
            if d and d[1] > 1:
                vals.append((tok, d[1]))
    return vals


def find_value(words, value):
    """Where `value` shows up: as a whole word, as 0x8000|value, or split byte-wise over low bytes of words."""
    hits = []
    for i, w in enumerate(words):
        if w == value:
            hits.append(f"w{i}={w:04X} (whole word)")
        elif value < 0x100 and (w & 0xFF) == value:
            hits.append(f"w{i}={w:04X} (low byte, high byte {w >> 8:02X})")
        elif value < 0x1000 and (w & 0x0FFF) == value and w >> 12:
            hits.append(f"w{i}={w:04X} (low 12 bits)")
    bs = value.to_bytes(4, "little")
    nb = 1 if value < 0x100 else 2 if value < 0x10000 else 4
    if nb > 1:
        lows = [w & 0xFF for w in words]
        for i in range(len(words) - nb + 1):
            if lows[i:i + nb] == list(bs[:nb]):
                hits.append(f"w{i}..w{i + nb - 1}={' '.join(f'{w:04X}' for w in words[i:i + nb])} "
                            f"(bytes {bs[:nb].hex(' ')} in the low bytes, high bytes "
                            f"{' '.join(f'{w >> 8:02X}' for w in words[i:i + nb])})")
    return hits


# ----------------------------------------------------------------------------------------------- input
def words_from_bytes(data):
    return [data[i] | data[i + 1] << 8 for i in range(0, len(data) - 1, 2)]


def load_capture(path):
    """Program bytes from 805C, from: a program hex dump (.txt/.hex), a rosetta readback json, or a tap log.jsonl.
    Returns (bytes, note)."""
    text = open(path, encoding="utf-8", errors="replace").read()
    if path.endswith(".jsonl"):
        return program_from_tap(text)
    if path.endswith(".json"):
        j = json.loads(text)
        return bytes.fromhex(j["program_hex"]), "rosetta readback file"
    hexchars = re.sub(r"0x|[^0-9A-Fa-f]", "", text)
    return bytes.fromhex(hexchars[: len(hexchars) // 2 * 2]), "hex dump (assumed to start at 805C)"


def _frames(stream):
    """Complete frames in a GX-side byte stream: yields (end index, body or None, raw)."""
    i = 0
    while i < len(stream):
        if stream[i] == fxwire.STX:
            j = stream.find(bytes([fxwire.ETX]), i + 1)
            if j < 0 or j + 3 > len(stream):
                return                       # incomplete: the caller keeps the tail
            yield j + 3, stream[i + 1:j].decode("ascii", "replace"), stream[i:j + 3]
            i = j + 3
        else:
            yield i + 1, None, stream[i:i + 1]
            i += 1


def program_from_tap(text):
    """Rebuild program memory from a PLC Ladder / PLC Probe tap log.jsonl: GX's E11 writes (download), and
    GX's E01 reads with the PLC's replies (upload or verify). Later data wins."""
    mem, pending = {}, None
    gx_buf = plc_buf = b""
    for line in text.splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        data = bytes.fromhex(rec.get("hex", ""))
        if rec.get("dir") == "gx>plc":
            gx_buf += data
            used = 0
            for used, body, raw in _frames(gx_buf):
                if not body:
                    continue
                if body.startswith("E11") and len(body) >= 9:
                    a, n = int(body[3:7], 16), int(body[7:9], 16)
                    for i, b in enumerate(bytes.fromhex(body[9:9 + 2 * n])):
                        mem[a + i] = b
                elif body.startswith("E01") and len(body) == 9:
                    pending = (int(body[3:7], 16), int(body[7:9], 16))
                else:
                    pending = None
            gx_buf = gx_buf[used:]
        elif rec.get("dir") == "plc>gx":
            plc_buf += data
            kind, payload, used = fxwire.parse_reply(plc_buf)
            while kind:
                plc_buf = plc_buf[used:]
                if kind == "data" and pending:
                    for i, b in enumerate(payload):
                        mem[pending[0] + i] = b
                    pending = None
                kind, payload, used = fxwire.parse_reply(plc_buf)
    if not mem:
        return b"", "tap log had no program writes or reads"
    top = max(mem)
    data = bytes(mem.get(a, 0xFF) for a in range(fxwire.PROGRAM_START, top + 1))
    return data, f"tap log: {len(mem)} program bytes seen"


# ----------------------------------------------------------------------------------------------- decoding
def find_anchors(words, count):
    """Find the anchor word base B so that B+0, B+1, ... B+count-1 occur in order. Returns (base, positions)."""
    best = (None, [])
    for i, w in enumerate(words):
        if (w & 0xFF) != 0:
            continue
        base = w
        pos, j = [], i
        for k in range(count):
            target = base + k
            while j < len(words) and words[j] != target:
                j += 1
            if j == len(words):
                break
            pos.append(j)
            j += 1
        if len(pos) > len(best[1]):
            best = (base, pos)
        if len(pos) == count:
            break
    return best


def decode(data):
    words = words_from_bytes(data)
    rs = rows()
    base, pos = find_anchors(words, len(rs))
    result = dict(tool=f"rosetta {__version__}", decoded=datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                  program_words=len(words), anchor_base=None if base is None else f"{base:04X}",
                  anchors_found=len(pos), anchors_expected=len(rs), rows=[], learned=[], warnings=[])
    if len(pos) < 3:
        result["warnings"].append(
            "Rosetta anchors not found. Either this is not the Rosetta program, or the GX download did not land "
            "(the clone ignores every second download and still tells GX it worked): write it again from GX, "
            "then read back again.")
        return result
    if base != 0x3800:
        result["warnings"].append(f"anchor LDI M0 is {base:04X}, not the predicted 3800: LDI or the M group differ "
                                  "from the firmware notes; predictions below are adjusted for it.")
    else:
        result["learned"].append("LDI M0-M{} = 3800+n (confirms LDI = 3 and M group = 8)".format(len(pos) - 1))
    end_idx = None
    for i in range(pos[-1], len(words)):
        if words[i] == 0x000F:
            end_idx = i
            break
    if end_idx is None:
        result["warnings"].append("no END (000F) after the last row; the read may be too short")
        end_idx = len(words)
    groups = {}
    for r, p in zip(rs, pos + [None] * (len(rs) - len(pos))):
        k = r["row"]
        if p is None:
            r.update(words=[], note="anchor missing")
            result["rows"].append(r)
            continue
        nxt = pos[k + 1] if k + 1 < len(pos) else end_idx
        block = words[p + 1:nxt]
        r["anchor_word"] = f"{words[p]:04X}"
        r["words"] = [f"{w:04X}" for w in block]
        # strip predicted words (front and back), so what is left belongs to the unknown line(s)
        lines = list(r["lines"])
        pre = [predict(x) for x in lines]
        b, lo, hi, li, lj = list(block), 0, len(block), 0, len(lines)
        checks = []
        while li < lj and lo < hi and pre[li] is not None:
            checks.append((lines[li], pre[li], b[lo]))
            if b[lo] != pre[li]:
                break
            lo, li = lo + 1, li + 1
        while lj > li and hi > lo and pre[lj - 1] is not None:
            checks.append((lines[lj - 1], pre[lj - 1], b[hi - 1]))
            if b[hi - 1] != pre[lj - 1]:
                break
            hi, lj = hi - 1, lj - 1
        r["checked"] = [f"{t}: predicted {p_:04X}, stored {g:04X} " + ("OK" if p_ == g else "DIFFERENT")
                        for t, p_, g in checks]
        unknown_lines, unknown_words = lines[li:lj], b[lo:hi]
        r["unknown"] = unknown_lines
        r["unknown_words"] = [f"{w:04X}" for w in unknown_words]
        hunts = {}
        for ul in unknown_lines:
            for tok, v in operand_values(ul):
                h = find_value(unknown_words, v)
                if h:
                    hunts[tok] = h
        r["operands_found"] = hunts
        # one unknown line and one word: a plain bit instruction, so learn its group/number rule
        if len(unknown_lines) == 1 and len(unknown_words) == 1:
            w = unknown_words[0]
            m = re.fullmatch(r"(LD|LDI|AND|ANI|OR|ORI|OUT|SET|RST|ANDP|ANDF|ORP|PLS|PLF) ([XYMSTC])(\d+)",
                             unknown_lines[0])
            if m:
                dev, n = device_number(m.group(2) + m.group(3))
                code = w & 0x0FFF
                rule = f"{unknown_lines[0]} = {w:04X}: operation nibble {w >> 12:X}, device field {code:03X}"
                if m.group(1) in OPS and code >= n:
                    rule += f" -> {dev}{'' if dev not in OCTAL else ' (octal)'} base {code - n:03X} + n"
                    groups.setdefault(dev, set()).add(code - n)
                result["learned"].append(rule)
            else:
                result["learned"].append(f"{unknown_lines[0]} = {w:04X} (single word)")
        elif unknown_lines:
            result["learned"].append(f"{' / '.join(unknown_lines)} = {' '.join(r['unknown_words'])}"
                                     f" ({len(unknown_words)} words)")
        result["rows"].append(r)
    result["end_at_word"] = end_idx
    for dev, bases in groups.items():
        if len(bases) > 1:
            result["warnings"].append(f"{dev}: different bases in different number ranges: "
                                      + ", ".join(f"{x:03X}" for x in sorted(bases)) + " (ranges are separate blocks)")
    return result


def report_md(res, source=""):
    out = [f"# Rosetta decode", "", f"{res['tool']} · decoded {res['decoded']} · source: {source}", "",
           f"Program words: {res['program_words']} · anchors found {res['anchors_found']} of "
           f"{res['anchors_expected']} (anchor base {res['anchor_base']})", ""]
    if res["warnings"]:
        out += ["## Warnings", ""] + [f"- {w}" for w in res["warnings"]] + [""]
    if res["learned"]:
        out += ["## What it teaches (one line per unknown)", ""] + [f"- `{x}`" for x in res["learned"]] + [""]
    out += ["## Row by row", "", "| Row | Program (after `LDI M<row>`) | Unknown | Stored words | Operands found |",
            "|---|---|---|---|---|"]
    for r in res["rows"]:
        ops = "<br>".join(f"{k}: {'; '.join(v)}" for k, v in r.get("operands_found", {}).items())
        chk = [c for c in r.get("checked", []) if "DIFFERENT" in c]
        out.append(f"| {r['row']} | {' / '.join(r['lines'])} | {' / '.join(r.get('unknown', []))} | "
                   f"{' '.join(r.get('unknown_words', []))} | {ops}{'<br>**' + '; '.join(chk) + '**' if chk else ''} |")
    return "\n".join(out) + "\n"


# ----------------------------------------------------------------------------------------------- program text
def program_text():
    rs = rows()
    out = [
        f"ROSETTA TEST PROGRAM  (rosetta.py {__version__}, built {__build_date__})",
        "=" * 78,
        "PLC: the FX3U clone. GX Works2: new project, FXCPU, FX3U/FX3UC, Simple project, Ladder.",
        "Type every line into the empty ladder and press Enter after each one. Each row starts with its anchor",
        "LDI M<row> (a normally-closed M contact). Keep the order exactly: the decoder counts the anchors.",
        "Rows marked DRAW are drawn with the mouse (GX turns the drawing into MPS / ORB / ANB itself).",
        f"{len(rs)} rows. Allow about 30 minutes. Then: Convert (F4), Write to PLC, RUN, close GX. Done with GX.",
        "",
    ]
    section = None
    names = {"contacts": "1  NEW DEVICE TYPES AS CONTACTS", "flavours": "2  CONTACT FLAVOURS",
             "timers": "3  TIMERS AND COUNTERS", "setreset": "4  SET / RESET / PULSE",
             "applied": "5  APPLIED INSTRUCTIONS", "adda": "6  BUILT-IN AD / DA",
             "mc": "7  MASTER CONTROL", "live": "8  LIVE SIGNALS (they run by themselves in RUN)",
             "drawn": "9  DRAW THESE THREE RUNGS"}
    for r in rs:
        if r["section"] != section:
            section = r["section"]
            out += ["", f"--- {names[section]} " + "-" * max(0, 70 - len(names[section])), ""]
        if r["draw"]:
            key = "MPS" if "MPS" in r["lines"] else "ORB" if "ORB" in r["lines"] else "ANB"
            out.append(f"row {r['row']:2d}  DRAW  ({r['teaches']})")
            out += ["         " + ln.format(k=r["row"]) for ln in DRAWINGS[key]]
            out.append("         (GX stores it as: " + " / ".join([r["anchor"]] + r["lines"]) + ")")
            out.append("")
            continue
        first = True
        for ln in [r["anchor"]] + r["lines"]:
            tag = f"row {r['row']:2d}" if first else ""
            out.append(f"{tag:8s}  {ln:<22s}" + (f"; {r['teaches']}" if first else ""))
            first = False
    out += ["", "END   (already there in a new project)", "",
            "AFTERWARDS (Linux laptop, GX not needed again):",
            "  1. Leave the PLC in RUN for a minute.",
            "  2. python3 tools/rosetta.py readback     (or double-click Rosetta-Readback)",
            "  3. python3 tools/fxscan.py map           (or double-click FX-Scan)  - finds T, C, S in memory",
            "  4. python3 tools/fxscan.py adda          - turn the AD inputs / watch the DA outputs",
            "  Send me the rosetta/results folder."]
    return "\n".join(out) + "\n"


# ----------------------------------------------------------------------------------------------- demo PLC
def demo_program():
    """A made-up encoding, roughly following the clone-firmware notes, used ONLY to exercise the decoder."""
    def enc(line):
        p = predict(line)
        if p is not None:
            return [p]
        t = line.split()
        dev = {"T": 0x600, "C": 0xE00, "S": 0x000}
        if t[0] in OPS and len(t) == 2 and t[1][0] in dev:
            n = int(t[1][1:])
            return [(OPS[t[0]] << 12) | dev[t[1][0]] + n]
        if t[0] in OPS and len(t) == 2 and t[1].startswith("M"):
            n = int(t[1][1:])
            return [(OPS[t[0]] << 12) | (0xF00 + n - 8000 if n >= 8000 else 0x800 + n)]
        if t[0] == "OUT" and len(t) == 3:
            n, k = int(t[1][1:]), t[2]
            v = int(k[1:]) if k[0] == "K" else int(k[1:])
            return [0x0600 if t[1][0] == "T" else 0x0E00, n, 0x8000 | (v & 0xFF), 0x8100 | (v >> 8 & 0xFF)]
        stack = {"MPS": 0xFFFA, "MPP": 0xFFFC, "ORB": 0xFFF9, "ANB": 0xFFF8, "INV": 0xFFFD}
        if t[0] in stack:
            return [stack[t[0]]]
        if t[0] == "MOV" and t[1] == "K1234":
            return [0x0028, 0x80D2, 0x8104, 0x8664, 0x8100]
        return [0x00A0 + len(t), 0x8000 + len(line)]
    words = []
    for r in rows():
        words.append(predict(r["anchor"]))
        for ln in r["lines"]:
            words += enc(ln)
    words.append(0x000F)
    return b"".join(w.to_bytes(2, "little") for w in words)


# ----------------------------------------------------------------------------------------------- commands
def readback(link, say=print, limit=16000):
    data, addr = b"", fxwire.PROGRAM_START
    n_rows = len(ROWS)
    while addr < fxwire.PROGRAM_START + limit and not STOP():
        chunk = link.read_program(addr, 64)
        data += chunk
        addr += 64
        say(f"  read {len(data):5d} bytes  {'.' * (len(data) // 256 % 20 + 1)}", end="\r")
        w = words_from_bytes(data)
        base, pos = find_anchors(w, n_rows)
        if pos and len(pos) == n_rows and 0x000F in w[pos[-1]:]:
            break
        if len(data) >= 512 and len(pos) < 3:
            break                            # not the Rosetta program: stop early, decode will explain
        if chunk == b"\xff" * 64:
            break
    say("")
    return data


def save_results(res, data, source):
    rd = os.path.join(OUTDIR, "results")
    os.makedirs(rd, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    base = os.path.join(rd, f"rosetta-{stamp}")
    with open(base + ".json", "w") as f:
        json.dump(dict(res, program_hex=data.hex(), source=source), f, indent=1)
    with open(base + ".md", "w") as f:
        f.write(report_md(res, source))
    return base


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("program", help="write the program text and rows json")
    p = sub.add_parser("readback", help="read the program back from the PLC (read-only) and decode it")
    p.add_argument("--port", help="serial port; default: the first USB serial adapter")
    p = sub.add_parser("decode", help="decode a saved dump (hex text, rosetta json, or tap log.jsonl)")
    p.add_argument("file", nargs="?", help="default: newest ~/PLCProbe/tap_*/log.jsonl")
    sub.add_parser("demo", help="decode a made-up PLC to show the output format")
    a = ap.parse_args(argv)
    print(f"Rosetta {__version__} (built {__build_date__})")
    if a.cmd == "program":
        os.makedirs(OUTDIR, exist_ok=True)
        with open(os.path.join(OUTDIR, "ROSETTA-PROGRAM.txt"), "w") as f:
            f.write(program_text())
        with open(os.path.join(OUTDIR, "rosetta-rows.json"), "w") as f:
            json.dump(rows(), f, indent=1)
        print(f"wrote rosetta/ROSETTA-PROGRAM.txt ({len(ROWS)} rows) and rosetta/rosetta-rows.json")
        return 0
    if a.cmd == "readback":
        port = a.port or first_port()
        if not port:
            sys.exit("no USB serial adapter found; give --port /dev/ttyUSB0 (Linux) or --port COM3 (Windows)")
        print(f"Reading program memory from {port} at 38400 7E1 (read-only) ...")
        link = fxwire.FxWire(port)
        try:
            if not link.hello():
                print("  no ACK to ENQ; trying anyway (power-cycle the PLC if this fails)")
            data = readback(link, say=lambda s, end="\n": print(s, end=end, flush=True))
        finally:
            link.close()
        source = f"readback from {port}"
    elif a.cmd == "decode":
        f = a.file or newest_tap()
        if not f:
            sys.exit("give a file to decode")
        data, note = load_capture(f)
        source = f"{f} ({note})"
    elif a.cmd == "demo":
        data, source = demo_program(), "DEMO: made-up encodings, not from GX"
    else:
        ap.print_help()
        return 0
    res = decode(data)
    base = save_results(res, data, source)
    print(report_md(res, source))
    print(f"Saved {base}.md and .json - send the rosetta/results folder.")
    return 0


def first_port():
    try:
        from serial.tools import list_ports
    except ImportError:
        sys.exit("pyserial missing: pip install pyserial")
    ports = [p.device for p in list_ports.comports() if p.vid]
    return ports[0] if ports else None


def newest_tap():
    c = sorted(glob.glob(os.path.join(os.path.expanduser("~"), "PLCProbe", "tap_*", "log.jsonl")))
    return c[-1] if c else None


if __name__ == "__main__":
    sys.exit(main())
