"""ladder - compile a simple ladder diagram to a Mitsubishi FX instruction list and program-memory words.

Rung model (plain dicts / JSON):
    {"rungs": [ {"groups": [ {"parallel": [ {"t":"no","dev":"X0"}, {"t":"nc","dev":"X1"} ]},
                             {"parallel": [ {"t":"no","dev":"X2"} ]} ],
                 "outputs": [ {"t":"out","dev":"Y0"}, {"t":"set","dev":"M0"} ] } ] }

A rung is a series of GROUPS evaluated left to right; each group is one or more contacts in PARALLEL (OR together);
then one or more OUTPUTS. Compiles to an instruction list and to 16-bit little-endian program words.

The opcode word is  (operation << 12) | (device-type nibble << 8) | (device number & 0xFF), which reproduces the one
captured real program (02 24 03 C5 0F 00 = LD X2 / OUT Y3 / END). It is UNVERIFIED for addresses beyond that sample,
and device numbers above 255 (large M/S ranges) use a best-effort block scheme. PolyForm Noncommercial 1.0.0.
"""

# Applied ("FNC") instructions: opcode word = 2*FNC + 16 (matches every word in the clone firmware table: CMP FNC10 =
# 0x24, MOV FNC12 = 0x28, ADD FNC20 = 0x38, INC FNC24 = 0x40). name -> (FNC number, operand count, 32-bit-capable)
FNC = {"CMP": (10, 3), "ZCP": (11, 4), "MOV": (12, 2), "BMOV": (15, 3), "FMOV": (16, 3), "XCH": (17, 2),
       "ADD": (20, 3), "SUB": (21, 3), "MUL": (22, 3), "DIV": (23, 3), "INC": (24, 1), "DEC": (25, 1),
       "WAND": (26, 3), "WOR": (27, 3), "WXOR": (28, 3), "ZRST": (40, 2)}
FNC_HELP = {"CMP": "CMP s1 s2 d : compare, sets d, d+1, d+2", "ZCP": "ZCP s1 s2 s d : zone compare",
            "MOV": "MOV s d : copy s into d", "BMOV": "BMOV s d n : copy n words", "FMOV": "FMOV s d n : fill n words",
            "XCH": "XCH d1 d2 : swap", "ADD": "ADD s1 s2 d : d = s1 + s2", "SUB": "SUB s1 s2 d : d = s1 - s2",
            "MUL": "MUL s1 s2 d : d = s1 x s2 (32-bit result)", "DIV": "DIV s1 s2 d : d = s1 / s2",
            "INC": "INC d : d + 1", "DEC": "DEC d : d - 1", "WAND": "WAND s1 s2 d : bitwise AND",
            "WOR": "WOR s1 s2 d : bitwise OR", "WXOR": "WXOR s1 s2 d : bitwise XOR", "ZRST": "ZRST d1 d2 : clear range"}
TIMER_NOTE = ("timer/counter presets use a BEST-GUESS encoding (OUT word, then 0x8000|K or 0x8600|D) taken from the "
              "clone firmware notes - confirm with a captured GX download")
FNC_NOTE = ("applied instructions use a BEST-GUESS operand encoding (word 2*FNC+16 is solid; operands K=0x8000|K, "
            "D=0x8600|n are not) - confirm with a captured GX download")

OP = {"LD": 0x2, "LDI": 0x3, "AND": 0x4, "ANI": 0x5, "OR": 0x6, "ORI": 0x7, "OUT": 0xC, "SET": 0xD, "RST": 0xE}
ANB, ORB, END = 0xFFF8, 0xFFF9, 0x000F

# device type -> (base low-nibble, block size for the nibble to step, max number). X/Y are octal-numbered in GX.
DEV = {
    "X": dict(nibble=0x4, octal=True, blocks=1),
    "Y": dict(nibble=0x5, octal=True, blocks=1),
    "T": dict(nibble=0x6, octal=False, blocks=1),
    "C": dict(nibble=0xE, octal=False, blocks=1),
    "M": dict(nibble=0x8, octal=False, blocks=6),   # M0-255 nibble 8, M256-511 nibble 9, ...
    "S": dict(nibble=0x0, octal=False, blocks=4),   # S0-255 nibble 0 .. S768-1023 nibble 3
}
CONTACT_OP = {"no": {"first": "LD", "series": "AND", "parallel": "OR"},
              "nc": {"first": "LDI", "series": "ANI", "parallel": "ORI"}}
OUTPUT_OP = {"out": "OUT", "set": "SET", "rst": "RST"}


class LadderError(Exception):
    pass


def operand_word(text, what="operand"):
    """Encode one applied-instruction / preset operand: K123 (constant), D5 (data register), or a bit/word device."""
    t = (text or "").strip().upper()
    if not t:
        raise LadderError(f"{what} is empty")
    if t.isdigit():
        t = "K" + t
    if t[0] == "K":
        if not t[1:].isdigit() or int(t[1:]) > 0x7FFF:
            raise LadderError(f"{what} {t!r}: constants are K0..K32767")
        return 0x8000 | int(t[1:])
    if t[0] == "D":
        if not t[1:].isdigit() or int(t[1:]) > 255:
            raise LadderError(f"{what} {t!r}: data registers D0..D255 only in this version")
        return 0x8600 | int(t[1:])
    nibble, low = dev_parts(t)
    return nibble << 8 | low


def parse_device(dev):
    """'X10' -> ('X', 8) (octal for X/Y), 'M100' -> ('M', 100). Returns (type, number)."""
    dev = (dev or "").strip().upper()
    if len(dev) < 2 or dev[0] not in DEV:
        raise LadderError(f"bad device {dev!r} (use e.g. X0, Y1, M100, T5, C3, S20)")
    kind = dev[0]
    digits = dev[1:]
    if not digits.isdigit():
        raise LadderError(f"bad device number in {dev!r}")
    base = 8 if DEV[kind]["octal"] else 10
    try:
        n = int(digits, base)
    except ValueError:
        raise LadderError(f"{dev!r}: {kind} numbers are octal (digits 0-7)" if base == 8 else f"bad number {dev!r}")
    maxn = DEV[kind]["blocks"] * 256 - 1
    if kind == "M" and 8000 <= n <= 8255:          # special relays (M8000-M8255): device group F in the clone table
        return kind, n
    if n > maxn:
        raise LadderError(f"{dev}: number too high (max {kind}{maxn})")
    return kind, n


def dev_parts(dev):
    """(group nibble, low byte) for a device. Big M/S ranges step the nibble; M8000+ is group F."""
    kind, n = parse_device(dev)
    if kind == "M" and n >= 8000:
        return 0xF, n - 8000
    return DEV[kind]["nibble"] + n // 256, n & 0xFF


def device_word(op_name, dev):
    nibble, low = dev_parts(dev)
    return (OP[op_name] << 12) | (nibble << 8) | low


def compile_output(o, rung_no, notes):
    """One output element -> (il_line, [words]). o['t'] in out/set/rst/timer/counter/fnc."""
    t = o.get("t", "out")
    if t in OUTPUT_OP:
        opn = OUTPUT_OP[t]
        return f"{opn} {o['dev'].upper()}", [device_word(opn, o["dev"])]
    if t in ("timer", "counter"):
        want = "T" if t == "timer" else "C"
        dev = o["dev"].upper()
        if not dev.startswith(want):
            raise LadderError(f"rung {rung_no}: a {t} needs a {want} device (got {dev})")
        preset = (o.get("preset") or "K10").upper()
        notes.add(TIMER_NOTE)
        return f"OUT {dev} {preset if not preset.isdigit() else 'K' + preset}", \
               [device_word("OUT", dev), operand_word(preset, "preset")]
    if t == "fnc":
        name = (o.get("op") or "").upper()
        if name not in FNC:
            raise LadderError(f"rung {rung_no}: unknown instruction {name!r}")
        fnc, arity = FNC[name]
        args = list(o.get("args") or [])[:arity]
        if len(args) < arity:
            raise LadderError(f"rung {rung_no}: {name} needs {arity} operands ({FNC_HELP[name]})")
        notes.add(FNC_NOTE)
        words = [2 * fnc + 16] + [operand_word(a, f"{name} operand") for a in args]
        shown = " ".join(("K" + a if a.strip().isdigit() else a.strip().upper()) for a in args)
        return f"{name} {shown}", words
    raise LadderError(f"rung {rung_no}: unknown output {t}")


INV = 0xFFFD


# ------------------------------------------------------------------------------------------------ expression trees
# A rung's condition is a boolean tree shared by the Ladder, Schematic and Logic-gate views:
#   {"k":"c","t":"no"|"nc","dev":"X0"}   contact (NO = the input, NC = its inverse)
#   {"k":"s","a":[...]}                  series   = AND
#   {"k":"p","a":[...]}                  parallel = OR
#   {"k":"n","a":[node]}                 NOT of a whole block (compiled with INV)
# Older models used rung["groups"] (series of parallel contacts); expr_from_groups converts them.

def expr_from_groups(groups):
    blocks = []
    for g in groups or []:
        cs = [{"k": "c", "t": c.get("t", "no"), "dev": c["dev"]} for c in g.get("parallel", [])]
        if cs:
            blocks.append(cs[0] if len(cs) == 1 else {"k": "p", "a": cs})
    return normalize(None if not blocks else blocks[0] if len(blocks) == 1 else {"k": "s", "a": blocks})


def normalize(n):
    """Flatten nested series/parallel, collapse single-child blocks, drop empty ones. Returns the node or None."""
    if not n:
        return None
    k = n.get("k")
    if k == "c":
        return n
    kids = []
    for ch in n.get("a", n.get("c", [])):
        ch = normalize(ch)
        if ch is None:
            continue
        if k in ("s", "p") and ch["k"] == k:
            kids += ch["a"]
        else:
            kids.append(ch)
    if not kids:
        return None
    if k == "n":
        return kids[0]["a"][0] if kids[0]["k"] == "n" else {"k": "n", "a": [kids[0]]}   # NOT NOT x = x
    return kids[0] if len(kids) == 1 else {"k": k, "a": kids}


def rung_expr(rung):
    if "expr" in rung:
        return normalize(rung["expr"])
    return expr_from_groups(rung.get("groups", []))


def _contact_il(c, op_pair):
    opn = op_pair[0] if c.get("t", "no") == "no" else op_pair[1]
    return opn, f"{opn} {c['dev'].upper()}", device_word(opn, c["dev"])


def emit_expr(n, out):
    """Append (il_line, [words]) for node n, leaving its value in the accumulator, as a fresh block (LD...)."""
    k = n["k"]
    if k == "c":
        _o, line, w = _contact_il(n, ("LD", "LDI"))
        out.append((line, [w]))
        return
    if k == "n":
        emit_expr(n["a"][0], out)
        out.append(("INV", [INV]))
        return
    join_leaf, join_block = (("AND", "ANI"), "ANB") if k == "s" else (("OR", "ORI"), "ORB")
    kids = n["a"]
    emit_expr(kids[0], out)
    for ch in kids[1:]:
        if ch["k"] == "c":
            _o, line, w = _contact_il(ch, join_leaf)
            out.append((line, [w]))
        else:
            emit_expr(ch, out)
            out.append((join_block, [ANB if k == "s" else ORB]))


def compile_ladder(model):
    """Returns dict(il=[...], words=[...], bytes='..', errors=[...], warnings=[...], spans=[...]). Never raises."""
    il, words, errors, notes, spans = [], [], [], set(), []
    for ri, rung in enumerate(model.get("rungs", [])):
        outputs = rung.get("outputs", [])
        try:
            expr = rung_expr(rung)
        except (KeyError, TypeError, AttributeError) as e:
            errors.append(f"rung {ri + 1}: bad contact data ({e})")
            continue
        if not outputs:
            errors.append(f"rung {ri + 1}: not terminated - press the arrow on the right rail to connect a coil")
        if expr is None and outputs:
            errors.append(f"rung {ri + 1}: has an output but no contacts")
        steps = []
        try:
            if expr is not None:
                emit_expr(expr, steps)
            for o in outputs:
                steps.append(compile_output(o, ri + 1, notes))
        except LadderError as e:
            errors.append(str(e))
            continue
        except KeyError as e:
            errors.append(f"rung {ri + 1}: missing {e}")
            continue
        for line, ws in steps:
            il.append(line)
            words += ws
            spans.append(len(ws))
    il.append("END")
    words.append(END)
    spans.append(1)
    raw = b"".join(w.to_bytes(2, "little") for w in words)
    return dict(il=il, words=[f"{w:04X}" for w in words], bytes=raw.hex(" "), errors=errors,
                warnings=sorted(notes), spans=spans)
