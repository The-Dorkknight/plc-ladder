"""fxlink - Mitsubishi FX programming-port protocol: framing, links, probe, tap, decoder, disassembler.

Pure logic, no argparse and no GUI, so it can be imported by PLC Panel, PLC Probe and Who are yoUSB.
Reverse-engineered from public write-ups and an STM32 clone firmware; UNVERIFIED on real hardware.
Part of Matthew Armstrong's clone-PLC tools. PolyForm Noncommercial 1.0.0.

WORK IN PROGRESS - the protocol details are best-effort. Probe, reads, forces and the download sequence were checked
on a real FX3U clone on 2026-12-16 (see docs/PROTOCOL.md).
"""
import collections
import datetime
import json
import os
import select
import sys
import time

__version__ = "0.5.0-wip"
__build_date__ = "2026-12-16 18:30"

FX_ENQ, FX_ACK, FX_NAK, FX_STX, FX_ETX = 0x05, 0x06, 0x15, 0x02, 0x03

# ===== BEGIN FX/GX PLC probe =====
# --------------------------------------------------------------------------- FX/GX PLC probe
# Talks to a Mitsubishi FX-style PLC (or a clone) on its programming port, READ-ONLY.
# Protocol facts come from public write-ups of the FX "programming port" protocol (Chinese-language blog posts
# that reproduce Mitsubishi's manual; see docs/FXPROBE.md). They have NOT been checked against Mitsubishi's own
# manual or a real board. The probe exists to find out how your board really behaves.
FX_ENQ, FX_ACK, FX_NAK, FX_STX, FX_ETX = 0x05, 0x06, 0x15, 0x02, 0x03
FX_SAFE_CMDS = (b"0", b"E00", b"E01")  # device / program READ only. Writes/forces are never sent by the probe itself.
# (baud, data bits, parity, stop bits). 7E1 at every speed first: the FX protocol is 7E1, the FX3U clone answers
# ONLY at 38400 7E1 (real-hardware sweep 2026-12-16 over 300..230400 baud x 8 framings), and genuine units use
# 9600 7E1. The 8-bit framings come last because at the right speed they get an ACK to ENQ but garbled data, which
# used to be mistaken for success.
FX_CANDIDATE_CFGS = [(38400, 7, "E", 1), (9600, 7, "E", 1), (19200, 7, "E", 1), (115200, 7, "E", 1),
                     (57600, 7, "E", 1), (4800, 7, "E", 1), (2400, 7, "E", 1), (1200, 7, "E", 1),
                     (9600, 8, "E", 1), (9600, 8, "N", 1), (9600, 7, "N", 1), (19200, 8, "N", 1), (19200, 8, "E", 1),
                     (38400, 8, "N", 1), (57600, 8, "N", 1), (115200, 8, "N", 1)]
# The FX3U clone's "E7 760E" download-start frame TOGGLES a write-enable latch: every second download is silently
# ignored (still ACKed), whatever the delay and whether or not B was sent (confirmed 5/5 on 2026-12-16). GX Works2
# therefore "succeeds" every other time. The tap reads each download back and, when writes are passed, replays an
# ignored one once (the replay lands on the other half of the toggle).
# Byte addresses used by the basic read command ("0"), as listed in the public write-ups.
# (name, base, bytes per device, bit device?)  -- bit devices pack 8 per byte
FX_BASIC_MAP = [("S", 0x0000, 8, True), ("X", 0x0080, 8, True), ("Y", 0x00A0, 8, True), ("T-contact", 0x00C0, 8, True),
                ("M", 0x0100, 8, True), ("C-contact", 0x01C0, 8, True),
                ("M8000-special", 0x01E0, 8, True),       # inferred: run-status reads at 01E0 return M8000-M8007
                ("Y-coil image", 0x02A0, 8, True), ("T-coil", 0x02C0, 8, True), ("M-coil image", 0x0300, 8, True),
                ("C-coil", 0x03C0, 8, True), ("T-reset", 0x04C0, 8, True), ("C-reset", 0x05C0, 8, True),
                ("T-value", 0x0800, 2, False), ("C-value", 0x0A00, 2, False), ("C32-value", 0x0C00, 4, False),
                ("D-special", 0x0E00, 2, False), ("D", 0x1000, 2, False), ("program memory", 0x8000, 1, False)]
# Extended "E" commands: E + 2-hex-digit sub-command + 4-digit byte address + 2-digit count (+ data).
#   E00 read devices/parameters, E10 write them, E01 read program memory, E11 write it, E77 / E87 start / finish a
#   program write, E41 find the END instruction, E60 clear program, E62 clear bit devices, E63 clear data registers.
# Short 6-character frames "E7aaaa" / "E8aaaa" are bit forces instead (address low byte first).
# Device byte map below: FX2N/FX1N-style addresses (under 4000h) and FX3U-style (8000h and up) taken from the
# comments and address tables of an STM32 "FX3U" clone firmware (gitee Timnothy-li/fx3u_plc-for-STM32, PLC_Com.c),
# cross-checked against the archived GX captures. Internally a 5-digit value is kept: sub-command 01/11 -> 1xxxx.
FX_EXT_MAP = [("M", 0x0000, 8, True, 0), ("M", 0x00C0, 8, True, 1536), ("Y", 0x0180, 8, True, 0),
              ("M8000-special", 0x01C0, 8, True, 0), ("C-contact", 0x01E0, 8, True, 0),
              ("T-contact", 0x0200, 8, True, 0), ("X", 0x0240, 8, True, 0), ("S", 0x0280, 8, True, 0),
              ("unmapped", 0x0300, 1, False, 0), ("T-coil", 0x0500, 8, True, 0), ("unmapped", 0x0520, 1, False, 0),
              ("C-value", 0x0A00, 2, False, 0), ("D-special", 0x0E00, 2, False, 0), ("T-value", 0x1000, 2, False, 0),
              ("unmapped", 0x1200, 1, False, 0), ("monitor buffer", 0x1790, 1, False, 0),
              ("unmapped", 0x1800, 1, False, 0), ("D", 0x4000, 2, False, 0),
              ("unmapped", 0x7E80, 1, False, 0), ("D-special", 0x8000, 2, False, 0), ("unmapped", 0x8300, 1, False, 0),
              ("M", 0x8800, 8, True, 0), ("M", 0x88C0, 8, True, 1536), ("Y", 0x8BC0, 8, True, 0),
              ("M8000-special", 0x8C00, 8, True, 0), ("unmapped", 0x8C40, 1, False, 0), ("X", 0x8CA0, 8, True, 0),
              ("S", 0x8CE0, 8, True, 0), ("S", 0x8D60, 8, True, 1024), ("unmapped", 0x8EE0, 1, False, 0),
              ("program memory", 0x18000, 1, False, 0)]
# E7/E8 force bit addresses (after undoing the low-byte-first order): (name, first, end, first device number)
FX_EXT_FORCE = [("M", 0x0000, 0x0600, 0), ("M", 0x0600, 0x0C00, 1536), ("Y", 0x0C00, 0x0D00, 0),
                ("M8000-special", 0x0E00, 0x0F00, 0), ("C", 0x0F00, 0x1000, 0), ("T", 0x1000, 0x1100, 0),
                ("X", 0x1200, 0x1300, 0), ("S", 0x1400, 0x17E8, 0), ("T-coil", 0x2800, 0x2900, 0),
                ("M", 0x4000, 0x4600, 0), ("M", 0x4600, 0x5E00, 1536), ("Y", 0x5E00, 0x5F00, 0),
                ("M8000-special", 0x6000, 0x6200, 0), ("C", 0x6200, 0x6300, 0), ("T", 0x6300, 0x6500, 0),
                ("X", 0x6500, 0x6600, 0), ("S", 0x6700, 0x6B00, 0), ("S", 0x6B00, 0x7700, 1024),
                ("C-coil", 0x9700, 0x9800, 0), ("T-coil", 0x9800, 0x9A00, 0)]
FX_SPECIAL_M = {8000: "RUN monitor", 8001: "not-RUN monitor", 8002: "initial pulse", 8035: "forced RUN mode",
                8036: "forced RUN signal (remote RUN)", 8037: "forced STOP signal (remote STOP)"}
FX_E_SUBCMDS = {"00": "read devices/parameters", "10": "WRITE devices/parameters", "01": "read program memory",
                "11": "WRITE program memory", "77": "start of program write", "87": "end of program write",
                "41": "find END instruction", "60": "CLEAR program memory", "61": "clear (unlock)",
                "62": "CLEAR bit devices", "63": "CLEAR data registers"}
FX_D_SPECIAL = {8000: "watchdog time", 8001: "PLC type and version", 8002: "memory size (K steps)",
                8003: "memory type (0010h = built-in)", 8101: "PLC type and version (FX3 series)", 8102: "memory size"}
# D8001 = type*1000 + version. 22 FX1S and 26 FX1N from captures (51dz.com); 24 FX2N/FX2NC and 16 (in D8101) FX3U
# from the clone firmware above, which reports itself as an FX2N in D8001 and FX3U in D8101 like a real FX3U.
FX_MODEL_CODES = {22: "FX1S", 26: "FX1N", 24: "FX2N/FX2NC (or an FX3 in compatibility mode)", 16: "FX3U (D8101)"}
# D8101 type codes on FX3 PLCs. 16 = FX3U/FX3UC is from the clone firmware and matches GX Works2 calling our clone an
# FX3U/FX3UC; the others are from memory of Mitsubishi manuals and are NOT verified.
FX3_CODES = {16: "FX3U/FX3UC", 28: "FX3G/FX3GC (unverified code)", 29: "FX3S (unverified code)"}


def fx_sum(inner):
    return b"%02X" % (sum(inner) & 0xFF)


def fx_frame(cmd, body=b""):
    """STX cmd body ETX sum(2 ASCII hex). The sum covers everything after STX up to and including ETX."""
    inner = cmd + body + b"\x03"
    return b"\x02" + inner + fx_sum(inner)


def fx_reply_frame(data):
    inner = data.hex().upper().encode() + b"\x03"
    return b"\x02" + inner + fx_sum(inner)


def fx_read_request(addr, nbytes, ext=False):
    """Device read. Basic form: '0' + 4 hex address + 2 hex count. Extended ('E0', FX1N-style) form: a 5-digit
    address, inferred from captured write frames (unverified)."""
    if not 1 <= nbytes <= 64:
        raise ValueError("a read is 1 to 64 bytes")
    if ext:
        return fx_frame(b"E0", b"%05X%02X" % (addr, nbytes))
    return fx_frame(b"0", b"%04X%02X" % (addr, nbytes))


def fx_parse_reply(buf):
    """Classify what the PLC sent back. kind: silent, ack, nak, data, badsum, partial, junk."""
    if not buf:
        return dict(kind="silent", data=b"", note="no reply")
    if buf[0] == FX_ACK:
        return dict(kind="ack", data=b"", note="ACK" + (f" + {len(buf) - 1} extra byte(s)" if len(buf) > 1 else ""))
    if buf[0] == FX_NAK:
        return dict(kind="nak", data=b"", note="NAK" + (f" + {len(buf) - 1} extra byte(s)" if len(buf) > 1 else ""))
    i = buf.find(b"\x02")
    if i < 0:
        return dict(kind="junk", data=b"", note="bytes without a frame start: " + buf[:24].hex(" "))
    j = buf.find(b"\x03", i + 1)
    if j < 0 or len(buf) < j + 3:
        return dict(kind="partial", data=b"", note="frame cut short: " + buf[:24].hex(" "))
    inner, got, payload = buf[i + 1:j + 1], buf[j + 1:j + 3], buf[i + 1:j]
    want = fx_sum(inner)
    try:
        data = bytes.fromhex(payload.decode("ascii"))
        note = ""
    except (ValueError, UnicodeDecodeError):
        data, note = b"", "payload is not ASCII hex; "
    if got != want:
        return dict(kind="badsum", data=data, note=note + f"checksum {got!r} but computed {want!r}")
    return dict(kind="data", data=data, note=note + f"{len(data)} data byte(s)")


def fx_reply_complete(buf):
    if not buf:
        return False
    if buf[0] in (FX_ACK, FX_NAK):
        return True
    i = buf.find(b"\x02")
    if i < 0:
        return False
    j = buf.find(b"\x03", i + 1)
    return j >= 0 and len(buf) >= j + 3


def _fx_name(addr, table):
    for entry in reversed(table):
        name, base, width, bits = entry[:4]
        first = entry[4] if len(entry) > 4 else 0
        if addr >= base:
            off = addr - base
            if name == "unmapped":
                return "unmapped address"
            if name == "program memory":
                return ("parameters" if off < 0x5C else "program") + f" (program memory +0x{off:X})"
            if name == "monitor buffer":
                return f"GX monitor buffer +0x{off:X}"
            if name == "M8000-special":
                n = 8000 + off * 8
                return f"M{n}..M{n + 7}" + (" (M8000 RUN, M8001 not-RUN, ...)" if off == 0 else "")
            if bits:
                n = first + off * 8
                if name in ("X", "Y"):
                    return f"{name}{oct(n)[2:]}..{name}{oct(n + 7)[2:]} (octal)"
                return f"{name} byte {off} (devices {n}..{n + 7})"
            if name == "D-special":
                n = 8000 + off // 2
                return f"D{n}" + (f" ({FX_D_SPECIAL[n]})" if n in FX_D_SPECIAL else "")
            short = {"T-value": "T", "C-value": "C", "C32-value": "C(32-bit) ", "D": "D"}.get(name, name)
            return f"{short}{off // width}" + (" value" if name in ("T-value", "C-value", "C32-value") else "")
    return "?"


def fx_name_for_addr(addr):
    """Best-effort device name for a basic-form byte address (from the public address list; unverified)."""
    return _fx_name(addr, FX_BASIC_MAP)


def fx_name_for_ext(addr):
    """Same for an extended (E0/E1) 5-digit address; partly inferred from captures."""
    return _fx_name(addr, FX_EXT_MAP)


# Program-memory disassembler. Opcode scheme from the clone's ladder.c (gitee Timnothy-li/fx3u_plc-for-STM32):
# each step is a 16-bit little-endian word; the high byte picks the operation (high nibble) and device group
# (low nibble), the low 12 bits are the clone-internal bit address. Verified: our captured program
# 02 24 03 C5 0F 00 = LD X-group / OUT Y-group / END. Device NUMBERS are not decoded (they need the clone's
# PLC_IO.h address map, which we don't have); only the operation and device type are shown.
FX_OP_NIBBLE = {0x2: "LD", 0x3: "LDI", 0x4: "AND", 0x5: "ANI", 0x6: "OR", 0x7: "ORI",
                0xC: "OUT", 0xD: "SET", 0xE: "RST"}
FX_DEV_NIBBLE = {0: "S", 1: "S", 2: "S", 3: "S", 4: "X", 5: "Y", 6: "T", 7: "T/C",
                 8: "M", 9: "M", 0xA: "M", 0xB: "M", 0xC: "M", 0xD: "M", 0xE: "C", 0xF: "M8xxx"}
# Applied ("FNC") instructions: the whole word is the opcode (next words are operands). From ladder.c's
# FNC_AppInstruct() switch. A leading 1 (e.g. 0x1028) is the pulse "P" variant.
FX_FNC = {0x0010: "CJ", 0x0012: "CALL", 0x0014: "SRET", 0x001C: "FEND", 0x0020: "FOR", 0x0022: "NEXT",
          0x0024: "CMP", 0x0025: "DCMP", 0x0026: "ZCP", 0x0027: "DZCP", 0x0028: "MOV", 0x0029: "DMOV",
          0x002A: "SMOV", 0x002C: "CML", 0x002E: "BMOV", 0x0030: "FMOV", 0x0032: "XCH", 0x0034: "BCD",
          0x0036: "BIN", 0x0038: "ADD", 0x0039: "DADD", 0x003A: "SUB", 0x003B: "DSUB", 0x003C: "MUL",
          0x003E: "DIV", 0x0040: "INC"}
FX_OTHER_BYTE = {0xF8: "ANB", 0xF9: "ORB", 0xFA: "MPS", 0xFB: "MRD", 0xFC: "MPP", 0xFD: "INV", 0xFF: "POP"}


def fx_disasm_program(data, base=0x805C):
    """Disassemble FX program-memory bytes (little-endian 16-bit words) into readable step lines.
    Clone-specific (see FX_OP_NIBBLE); device numbers are not resolved. Stops at END (000F)."""
    out, i = [], 0
    while i + 1 < len(data):
        w = data[i] | data[i + 1] << 8
        addr = base + i
        if w in (0x000F, 0x001C):
            out.append(f"{addr:04X}: {'END' if w == 0x000F else 'FEND'}")
            if w == 0x000F:
                break
            i += 2
            continue
        hi, operand = w >> 8, w & 0x0FFF
        op, dev = FX_OP_NIBBLE.get(hi >> 4), FX_DEV_NIBBLE.get(hi & 0x0F)
        if op and dev:
            out.append(f"{addr:04X}: {op} {dev}-group (addr 0x{operand:03X})")
        elif (hi & 0xF0) in (0x00, 0x10) and (w & 0x0FFF) in FX_FNC:
            p = "P" if hi & 0x10 else ""
            out.append(f"{addr:04X}: {FX_FNC[w & 0x0FFF]}{p} (applied instruction; operands follow)")
        elif hi == 0xFF and (w & 0xFF) in FX_OTHER_BYTE:
            out.append(f"{addr:04X}: {FX_OTHER_BYTE[w & 0xFF]}")
        elif hi == 0x06:
            out.append(f"{addr:04X}: timer op (T number/preset follow)")
        elif hi == 0x0E:
            out.append(f"{addr:04X}: counter op (C number/preset follow)")
        elif hi == 0xB0:
            out.append(f"{addr:04X}: P{operand} label")
        else:
            out.append(f"{addr:04X}: word 0x{w:04X} (opcode not decoded)")
        i += 2
    return out


def fx_model_from_d8101(word):
    """D8101 on an FX3 = type*1000 + version (16xxx = FX3U/FX3UC). Returns None for anything that is not an FX3 code."""
    if not word or word // 1000 not in FX3_CODES:
        return None
    fam, ver = divmod(word, 1000)
    return f"{FX3_CODES[fam]} V{ver // 100}.{ver % 100:02d}  [D8101 = {word}]"


def fx_model_from_d8001(word):
    """D8001 holds type*1000 + version, e.g. 26210 = FX1N V2.10 (confirmed only for FX1S/FX1N)."""
    fam, ver = divmod(word, 1000)
    name = FX_MODEL_CODES.get(fam)
    return (f"{name} V{ver // 100}.{ver % 100:02d}" if name else f"type code {fam} (unknown), version {ver}") + f"  [D8001 = {word}]"


def fx_force_name_ext(addr4):
    """Name the bit device in an E7/E8 force address (FX1N-style), 4 hex digits low byte first."""
    try:
        if len(addr4) != 4:
            return "?"
        v = int(addr4[2:4] + addr4[0:2], 16)
    except ValueError:
        return "?"
    for name, lo, hi, first in FX_EXT_FORCE:
        if lo <= v < hi:
            n = first + v - lo
            if name.startswith("M8000"):
                m = 8000 + n
                return f"M{m}" + (f" {FX_SPECIAL_M[m]}" if m in FX_SPECIAL_M else "")
            return f"{name}{oct(n)[2:] if name in ('X', 'Y') else n}"
    return "?"


def fx_force_name(addr4):
    """Name the bit device in a basic-form FORCE address (4 hex digits, low byte first).
    Rule (matches 60 captured GX frames): bit address = read-group base * 8 + device number, sent low byte first."""
    try:
        v = int(addr4[2:4] + addr4[0:2], 16)
    except (ValueError, IndexError):
        return "?"
    if len(addr4) != 4:
        return "?"
    for name, base in (("C", 0x1C0), ("T", 0xC0), ("M", 0x100), ("Y", 0xA0), ("X", 0x80), ("S", 0)):
        lo, hi = base * 8, (base + {"C": 0x40, "T": 0x40, "M": 0x80, "Y": 0x20, "X": 0x20, "S": 0x80}[name]) * 8
        if lo <= v < hi:
            n = v - lo
            return f"{name}{oct(n)[2:] if name in 'XY' else n}"
    return "?"


class FxLinkError(Exception):
    pass


def fx_cflag(termios, bits, parity, stop):
    """termios control flags for a data-bits / parity / stop-bits choice."""
    cflag = termios.CREAD | termios.CLOCAL | (termios.CS7 if bits == 7 else termios.CS8)
    if parity in ("E", "O"):
        cflag |= termios.PARENB | (termios.PARODD if parity == "O" else 0)
    if stop == 2:
        cflag |= termios.CSTOPB
    return cflag


class _TermiosLink:
    """Serial port through termios (Linux/macOS, no dependencies)."""

    def __init__(self, port, baud, bits, parity, stop, lenient=False):
        import termios
        self.termios = termios
        speed = getattr(termios, f"B{baud}", None)
        if speed is None:
            raise FxLinkError(f"this system has no {baud} baud setting")
        self.fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            attrs = termios.tcgetattr(self.fd)
            attrs[0], attrs[1], attrs[2], attrs[3] = 0, 0, fx_cflag(termios, bits, parity, stop), 0
            attrs[4] = attrs[5] = speed
            attrs[6][termios.VMIN], attrs[6][termios.VTIME] = 0, 0
            try:
                termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
            except termios.error:
                if not lenient:
                    raise
                # simulated (pty) ports cannot hold 7-bit/parity settings; the demo only needs the baud rate
                attrs[2] = fx_cflag(termios, 8, "N", 1)
                termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
            termios.tcflush(self.fd, termios.TCIOFLUSH)
        except termios.error as e:
            os.close(self.fd)
            raise FxLinkError(f"the port or adapter refused {baud} baud {bits}{parity}{stop} ({e})")
        except Exception:
            os.close(self.fd)
            raise

    def write(self, data):
        import select
        sent = 0
        while sent < len(data):
            _, w, _ = select.select([], [self.fd], [], 1.0)
            if not w:
                raise FxLinkError("port is not accepting data")
            sent += os.write(self.fd, data[sent:])
        try:
            self.termios.tcdrain(self.fd)
        except self.termios.error:
            pass

    def read(self, wait):
        import select
        r, _, _ = select.select([self.fd], [], [], wait)
        if not r:
            return b""
        try:
            return os.read(self.fd, 4096)
        except (BlockingIOError, InterruptedError):
            return b""
        except OSError:
            return b""

    def flush_input(self):
        self.termios.tcflush(self.fd, self.termios.TCIFLUSH)

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


class _PySerialLink:
    """Same interface through pyserial, used where termios does not exist (Windows)."""

    def __init__(self, port, baud, bits, parity, stop):
        try:
            import serial
        except ImportError:
            raise FxLinkError("pyserial is needed on this system:  pip install pyserial")
        self.s = serial.Serial(port, baud, bytesize=bits, parity=parity, stopbits=stop, timeout=0, write_timeout=1)

    def write(self, data):
        self.s.write(data)
        self.s.flush()

    def read(self, wait):
        end = time.time() + wait
        while time.time() < end:
            d = self.s.read(4096)
            if d:
                return d
            time.sleep(0.002)
        return b""

    def flush_input(self):
        self.s.reset_input_buffer()

    def close(self):
        self.s.close()


def fx_open(port, cfg):
    baud, bits, parity, stop = cfg
    if os.name == "posix":
        return _TermiosLink(port, baud, bits, parity, stop)
    return _PySerialLink(port, baud, bits, parity, stop)


def fx_cfg_text(cfg):
    return f"{cfg[0]} baud {cfg[1]}{cfg[2]}{cfg[3]}"


def fx_exchange(link, frame, timeout=0.6, log=None, note="", unsafe_ok=False):
    """Send one frame, collect the reply. Returns (reply bytes, milliseconds to first byte or None).
    Refuses anything but ENQ and device reads unless unsafe_ok (only the confirmed raw-send path sets it)."""
    if not unsafe_ok and not fx_safe_frame(frame):
        raise FxLinkError("refusing to send a frame that is not a plain ENQ or device read")
    link.flush_input()
    if log is not None:
        log("tx", frame, note)
    link.write(frame)
    t0 = time.time()
    buf, first = b"", None
    while time.time() - t0 < timeout:
        chunk = link.read(0.01)
        if chunk:
            if first is None:
                first = (time.time() - t0) * 1000
            buf += chunk
            if fx_reply_complete(buf):
                # a lone ACK/NAK may be followed by more bytes: give them a moment
                extra = link.read(0.02)
                buf += extra
                break
    if log is not None:
        log("rx", buf, "" if buf else "silence")
    return buf, first


class FxLog:
    """Everything sent and received, with timestamps, as JSON lines + a readable text copy."""

    def __init__(self, folder):
        os.makedirs(folder, exist_ok=True)
        self.folder = folder
        self.t0 = time.time()
        self.jl = open(os.path.join(folder, "log.jsonl"), "w")

    def __call__(self, direction, data, note=""):
        rec = dict(t=round(time.time() - self.t0, 4), dir=direction, hex=data.hex(" "), note=note)
        self.jl.write(json.dumps(rec) + "\n")
        self.jl.flush()

    def close(self):
        self.jl.close()


def fx_safe_frame(frame):
    """True only for a lone ENQ or a device-read frame. Anything else could change the PLC."""
    if frame == bytes([FX_ENQ]):
        return True
    return len(frame) > 4 and frame[0] == FX_STX and any(frame[1:].startswith(c) for c in FX_SAFE_CMDS)


def fx_probe_tests(sweep_base=None):
    """The fixed fingerprint tests (all read-only). name -> frame."""
    bad = bytearray(fx_read_request(0x1000, 2))
    bad[-1] = ord("0") if bad[-1] != ord("0") else ord("1")  # deliberately wrong checksum
    return [("ENQ (are you there?)", bytes([FX_ENQ])),
            ("read D0 (2 bytes), basic form", fx_read_request(0x1000, 2)),
            ("read D0 (2 bytes), extended E0 form", fx_read_request(0x04000, 2, ext=True)),
            ("read X inputs (4 bytes), basic", fx_read_request(0x0080, 4)),
            ("read Y outputs (4 bytes), basic", fx_read_request(0x00A0, 4)),
            ("read M relays (8 bytes), basic", fx_read_request(0x0100, 8)),
            ("read special D8000.. (4 bytes), basic", fx_read_request(0x0E00, 4)),
            ("read special D8101 (2 bytes, FX3 type), basic", fx_read_request(0x0ECA, 2)),
            ("read run state M8000-M8007, basic", fx_read_request(0x01E0, 1)),
            ("read program start (E01 at 805C, 16 bytes)", fx_frame(b"E", b"01805C10")),
            ("read 64 bytes of D, basic (the documented maximum)", fx_read_request(0x1000, 64)),
            ("read 0 bytes (should be refused)", fx_frame(b"0", b"100000")),
            ("read with a deliberately WRONG checksum (should be refused)", bytes(bad))]


def fx_find_settings(port, cfgs, say, log, open_fn=fx_open, passes=2):
    """Try each serial setting with read-only requests. A setting only counts as FOUND when a read comes back as a
    proper data frame with a good checksum (an ACK to ENQ alone is not enough: at the right baud but the wrong
    framing the clone still ACKs ENQ and returns garbled data). The winner is re-checked three times so a flaky
    link is not mistaken for success. Some clones step their speed when they receive junk while idle, so a second
    pass is made if the first finds nothing. Returns (cfg or None, rows)."""
    rows, maybe = [], None
    for pas in range(passes):
        if pas:
            say(f"  nothing found - second pass (some clones change speed after receiving junk)")
        for cfg in cfgs:
            try:
                link = open_fn(port, cfg)
            except (OSError, FxLinkError) as e:
                say(f"  {fx_cfg_text(cfg):22s} could not open: {e}")
                rows.append((cfg, "error", str(e)))
                continue
            try:
                seen = []
                for label, frame in (("ENQ", bytes([FX_ENQ])), ("read D8001", fx_read_request(0x0E02, 2)),
                                     ("read D0", fx_read_request(0x1000, 2)),
                                     ("read D0 (E0)", fx_read_request(0x04000, 2, ext=True))):
                    reply, ms = fx_exchange(link, frame, timeout=0.35, log=log, note=f"{fx_cfg_text(cfg)}: {label}")
                    p = fx_parse_reply(reply)
                    seen.append((label, p, ms))
                good = any(p["kind"] == "data" for _l, p, _ms in seen)
                stable = 0
                if good:
                    for _ in range(3):
                        reply, _ms = fx_exchange(link, fx_read_request(0x0E02, 2), timeout=0.35, log=log,
                                                 note=f"{fx_cfg_text(cfg)}: confirm")
                        stable += fx_parse_reply(reply)["kind"] == "data"
            finally:
                link.close()
            summary = ", ".join(f"{l}: {p['kind']}" for l, p, _ in seen)
            alive = any(p["kind"] in ("ack", "nak", "data", "badsum") for _l, p, _ms in seen)
            if good:
                summary += f", confirm {stable}/3"
            say(f"  {fx_cfg_text(cfg):22s} {summary}")
            rows.append((cfg, "found" if good and stable >= 2 else "alive" if alive else "silent", summary))
            if good and stable >= 2:
                return cfg, rows
            if alive and maybe is None:
                maybe = cfg
    if maybe:
        say(f"  only partial answers (ACK/NAK, no clean data). Best guess: {fx_cfg_text(maybe)}")
    return maybe, rows


def fx_run_probe(port, cfg, search, sweep, say, outdir, sweep_range=(0x0000, 0x2000), sweep_bytes=32,
                 open_fn=fx_open):
    """Whole probe. Read-only. Returns a dict summary and writes report.txt, log.jsonl and (optionally) sweep.csv."""
    log = FxLog(outdir)
    result = dict(cfg=None, tests={}, notes=[], outdir=outdir)
    try:
        say(f"Port {port}.  Results folder: {outdir}")
        if search:
            say("\n1. Looking for the serial settings the PLC answers at (read-only requests)")
            found, _ = fx_find_settings(port, [cfg] + [c for c in FX_CANDIDATE_CFGS if c != cfg], say, log, open_fn)
        else:
            say(f"\n1. Checking whether the PLC answers at {fx_cfg_text(cfg)} (no other settings tried)")
            found, _ = fx_find_settings(port, [cfg], say, log, open_fn)
        if not found:
            result["notes"] += [
                "No answer at any setting tried.",
                "Check: the PLC is powered; this is the programming port (genuine units: 8-pin mini-DIN RS-422 via an "
                "SC-09 cable; clones: often a DB9); RS-422 needs 4 wires (TX+/TX-/RX+/RX-) plus ground and a "
                "USB-RS-422 adapter, with A/B (+/-) possibly swapped; RX/TX crossover; the port may be disabled by "
                "the board's firmware."]
            say("\n" + "\n".join(result["notes"]))
            return result
        result["cfg"] = found
        say(f"\n   -> the PLC answers at {fx_cfg_text(found)}")
        say("\n2. Fingerprint tests (all read-only)")
        link = open_fn(port, found)
        try:
            lat = []
            for name, frame in fx_probe_tests():
                reply, ms = fx_exchange(link, frame, timeout=0.8, log=log, note=name)
                p = fx_parse_reply(reply)
                if ms is not None:
                    lat.append(ms)
                extra = ""
                if p["kind"] == "data" and p["data"]:
                    extra = "  data " + p["data"][:8].hex(" ") + (" ..." if len(p["data"]) > 8 else "")
                say(f"   {name:58s} {p['kind'].upper():7s} {p['note']}{extra}"
                    + (f"  ({ms:.0f} ms)" if ms is not None else ""))
                result["tests"][name] = dict(kind=p["kind"], data=p["data"].hex(), ms=ms)
        finally:
            link.close()
        t = result["tests"]
        basic = t.get("read D0 (2 bytes), basic form", {}).get("kind") == "data"
        ext = t.get("read D0 (2 bytes), extended E0 form", {}).get("kind") == "data"
        result["basic"], result["ext"] = basic, ext
        enq = t.get("ENQ (are you there?)", {}).get("kind")
        refuses_bad = t.get("read with a deliberately WRONG checksum (should be refused)", {}).get("kind") in ("nak", "silent")
        refuses_zero = t.get("read 0 bytes (should be refused)", {}).get("kind") in ("nak", "silent")
        long_ok = t.get("read 64 bytes of D, basic (the documented maximum)", {}).get("kind") == "data"
        n = result["notes"]
        n.append(f"Serial settings that work: {fx_cfg_text(found)}"
                 + ("   (the standard GX / SC-09 setting)" if found == (9600, 7, "E", 1) else
                    "   (typical of FX3U clones: set GX Works2 Transfer Setup to 38.4 kbps)" if found == (38400, 7, "E", 1)
                    else "   (NOT the standard setting)"))
        n.append("ENQ handshake: " + {"ack": "ACK as expected", "nak": "NAK", "silent": "no reply (GX may still connect "
                 "without it)", None: "not tested"}.get(enq, str(enq)))
        n.append("Basic read ('0'): " + ("answers" if basic else "no data back"))
        n.append("Extended read ('E0', FX1N-style): " + ("answers" if ext else "no data back"))
        n.append("64-byte read: " + ("answers" if long_ok else "no data back"))
        sp = bytes.fromhex(t.get("read special D8000.. (4 bytes), basic", {}).get("data", "") or "")
        if len(sp) >= 4:
            n.append("PLC type (D8001): " + fx_model_from_d8001(sp[2] | sp[3] << 8))
        s3 = bytes.fromhex(t.get("read special D8101 (2 bytes, FX3 type), basic", {}).get("data", "") or "")
        m3 = fx_model_from_d8101(s3[0] | s3[1] << 8) if len(s3) >= 2 else None
        if m3:
            n.append("FX3 type (D8101): " + m3 + " - an FX3U reports FX2N in D8001 for compatibility, so this is the real type")
        n.append("Bad checksum is " + ("refused (like a real PLC should)" if refuses_bad else "ACCEPTED or answered - "
                 "the clone does not check sums"))
        n.append("Zero-length read is " + ("refused" if refuses_zero else "answered"))
        rs = bytes.fromhex(t.get("read run state M8000-M8007, basic", {}).get("data", "") or "")
        if rs:
            n.append("PLC is " + ("RUNNING" if rs[0] & 1 else "STOPPED") + f" (M8000 byte {rs[0]:02X})")
        pg = bytes.fromhex(t.get("read program start (E01 at 805C, 16 bytes)", {}).get("data", "") or "")
        if pg:
            words = " ".join(f"{pg[i] | pg[i + 1] << 8:04X}" for i in range(0, len(pg) - 1, 2))
            n.append(f"Program read (E01 805C) works: {words}" + ("   (has END)" if "000F" in words.split() else
                     "   (no END in the first 16 bytes)"))
            try:
                n.append("Program starts: " + "; ".join(fx_disasm_program(pg)[:4]))
            except Exception:
                pass
        if lat:
            n.append(f"Reply delay: {min(lat):.0f}-{max(lat):.0f} ms")
        if basic and ext:
            n.append("Both forms answer: the board accepts old and FX1N-style frames.")
        elif ext and not basic:
            n.append("Only the extended form answers: the board behaves like an FX1N-class unit.")
        elif basic and not ext:
            n.append("Only the basic form answers: the board behaves like an FX0N/FX2N-class unit, or the clone "
                     "implements just the basic command.")
        if sweep and (basic or ext):
            say("\n3. Memory sweep (read-only). Press Stop to end early; results so far are kept.")
            fx_sweep(port, found, ext and not basic, sweep_range, sweep_bytes, say, log, outdir, open_fn)
        say("\nSummary")
        for line in n:
            say("  - " + line)
        return result
    finally:
        log.close()
        try:
            with open(os.path.join(outdir, "report.txt"), "w") as f:
                f.write(f"Who are yoUSB?  FX/GX probe  v{__version__}  {datetime.datetime.now():%Y-%m-%d %H:%M}\n")
                f.write(f"port {port}\nserial settings: {fx_cfg_text(result['cfg']) if result['cfg'] else 'none answered'}\n\n")
                for line in result["notes"]:
                    f.write("- " + line + "\n")
                for name, r in result["tests"].items():
                    f.write(f"{name}: {r['kind']} {r['data']}\n")
        except OSError:
            pass


def fx_sweep(port, cfg, ext, rng, nbytes, say, log, outdir, open_fn=fx_open):
    """Read memory in blocks and record which addresses answer. Read-only."""
    start, end = rng
    csv_path = os.path.join(outdir, "sweep.csv")
    link = open_fn(port, cfg)
    runs, last = [], None
    try:
        with open(csv_path, "w") as f:
            f.write("address,form,kind,data_hex\n")
            addr = start
            total = max(1, (end - start) // nbytes)
            say(f"   {total} requests of {nbytes} bytes, about {total * 0.12:.0f} s at 9600 baud")
            try:
                while addr < end:
                    reply, ms = fx_exchange(link, fx_read_request(addr, nbytes, ext), timeout=0.8, log=log,
                                            note=f"sweep 0x{addr:04X}")
                    p = fx_parse_reply(reply)
                    f.write(f"0x{addr:05X},{'E0' if ext else '0'},{p['kind']},{p['data'].hex()}\n")
                    f.flush()
                    kind = p["kind"]
                    if last and last[2] == kind and p["data"].hex() == last[3]:
                        last[1] = addr + nbytes - 1
                    else:
                        last = [addr, addr + nbytes - 1, kind, p["data"].hex()]
                        runs.append(last)
                    addr += nbytes
            except KeyboardInterrupt:
                say("   stopped early")
    finally:
        link.close()
    shown = 0
    for a, b, kind, data in runs:
        if shown >= 60:
            say("   ... (see sweep.csv for the rest)")
            break
        what = ("starts at " + fx_name_for_addr(a)) if not ext else ""
        say(f"   0x{a:04X}-0x{b:04X}  {kind.upper():7s} {('all ' + data[:2] + ' ...') if (data and len(set(bytes.fromhex(data))) == 1 and len(data) > 8) else data[:32]}  {what}")
        shown += 1
    return runs


def fx_describe_frame(inner, got_sum=None):
    """Plain-English description of one STX..ETX frame body (without STX/ETX/sum)."""
    s = inner.decode("ascii", "replace")
    hexch = "0123456789ABCDEFabcdef"
    if s[:1] in ("0", "1") and len(s) >= 7 and len(s) % 2 == 1 and all(c in hexch for c in s[1:7]):
        addr, n = int(s[1:5], 16), int(s[5:7], 16)
        if s[0] == "0":
            return f"REQUEST read {n} byte(s) at 0x{addr:04X}  [{fx_name_for_addr(addr)}]"
        return f"REQUEST WRITE {n} byte(s) at 0x{addr:04X}  [{fx_name_for_addr(addr)}]  data {s[7:]}  ** changes the PLC **"
    if s[:2] in ("E7", "E8") and len(s) == 6:
        return (f"REQUEST (extended) force {'ON' if s[1] == '7' else 'OFF'} address {s[2:]} [{fx_force_name_ext(s[2:])}]"
                "  ** changes the PLC **")
    if s[:1] == "E" and len(s) >= 3 and s[1:3] in FX_E_SUBCMDS:
        sub, what = s[1:3], FX_E_SUBCMDS[s[1:3]]
        changes = sub in ("10", "11", "77", "87", "60", "61", "62", "63")
        tail = "  ** changes the PLC **" if changes else ""
        if len(s) >= 9 and all(c in hexch for c in s[3:9]):
            addr, n = int(s[3:7], 16), int(s[7:9], 16)
            full = addr + (0x10000 if sub in ("01", "11") else 0)
            data = f"  data {s[9:]}" if len(s) > 9 else ""
            return f"REQUEST E{sub} {what}: {n} byte(s) at 0x{addr:04X}  [{fx_name_for_ext(full)}]{data}{tail}"
        return f"REQUEST E{sub} {what}" + (f" ({s[3:]})" if len(s) > 3 else "") + tail
    if s[:1] in ("7", "8"):
        return f"REQUEST force {'ON' if s[0] == '7' else 'OFF'} address {s[1:]} [{fx_force_name(s[1:])}]  ** changes the PLC **"
    if s == "B":
        return "REQUEST 'B' = end of program download: PLC commits the program to flash  ** changes the PLC **"
    if s[:1] == "4" and len(s) <= 7:
        return "REQUEST '4' = is there an END instruction? (PLC answers ACK)"
    if s[:2] in ("F5", "F8"):
        return ("REQUEST F8 = where does the program end? (reply 1 + address of END)" if s[1] == "8"
                else "REQUEST F5 = download status / program header read")
    if s and all(c in "0123456789ABCDEFabcdef" for c in s) and len(s) % 2 == 0:
        b = bytes.fromhex(s)
        shown = b[:32]
        words = " ".join(f"{shown[i] | (shown[i + 1] << 8):04X}" for i in range(0, len(shown) - 1, 2))
        more = " ..." if len(b) > 32 else ""
        return (f"REPLY {len(b)} byte(s): {shown.hex(' ')}{more}"
                + (f"   as little-endian words: {words}{more}" if len(b) > 1 else ""))
    return f"frame of unknown kind: {s!r}"


def fx_decode_stream(data):
    """Decode a byte stream of programming-port traffic into readable lines."""
    out, i = [], 0
    while i < len(data):
        b = data[i]
        if b == FX_ENQ:
            out.append("ENQ  (PC asks: are you there?)")
            i += 1
        elif b == FX_ACK:
            out.append("ACK  (PLC: OK)")
            i += 1
        elif b == FX_NAK:
            out.append("NAK  (PLC: error / refused)")
            i += 1
        elif b == FX_STX:
            j = data.find(b"\x03", i + 1)
            if j < 0 or len(data) < j + 3:
                out.append(f"incomplete frame: {data[i:].hex(' ')}")
                break
            inner = data[i + 1:j + 1]
            got, want = data[j + 1:j + 3], fx_sum(inner)
            ok = "checksum ok" if got == want else f"CHECKSUM WRONG (frame says {got!r}, computed {want!r})"
            out.append(f"{fx_describe_frame(data[i + 1:j])}   [{ok}]")
            i = j + 3
        else:
            k = i
            while k < len(data) and data[k] not in (FX_ENQ, FX_ACK, FX_NAK, FX_STX):
                k += 1
            out.append(f"other bytes: {data[i:k].hex(' ')}")
            i = k
    return out


def fx_load_bytes(text):
    """Accepts 'hex hex hex' text, 0x-prefixed or comma separated."""
    cleaned = text.replace("0x", " ").replace("0X", " ").replace(",", " ").replace("h", " ").replace("H", " ")
    toks = [t for t in cleaned.split() if t]
    try:
        return bytes(int(t, 16) for t in toks)
    except ValueError:
        raise SystemExit("could not read that as hex bytes, e.g.  02 30 31 30 46 36 30 34 03 37 34")


class SimFxPlc:
    """Behaves like an FX-style programming port on a pseudo-terminal. A wrong BAUD RATE = silence. (Linux ptys
    always report 8 data bits, no parity, so data bits and parity cannot be simulated; only baud is checked.)
    cls: 'basic', 'ext' or 'both' (which read forms it answers). quirks for testing the probe."""

    def __init__(self, cls="both", expect=(9600, 7, "E", 1), answer_enq=True, check_sum=True, delay=0.004,
                 accept_writes=False):
        import pty
        self.cls, self.expect, self.answer_enq, self.check_sum, self.delay = cls, expect, answer_enq, check_sum, delay
        self.accept_writes, self.writes = accept_writes, []   # pretend-PLC only: ACK writes/forces (for fx-tap demos)
        self.master, self.slave = pty.openpty()
        self.path = os.ttyname(self.slave)
        self.mem = bytearray(1 << 20)
        self.mem[0x1000:0x1002] = bytes([0x34, 0x12])      # D0 = 0x1234
        self.mem[0x1002:0x1004] = bytes([0x78, 0x56])      # D1
        self.mem[0x0080] = 0b00000101                      # X0, X2 on
        self.mem[0x00A0] = 0b00000011                      # Y0, Y1 on
        self.mem[0x0100] = 0xA0                            # some M relays
        self.mem[0x0E00:0x0E04] = bytes([0xC8, 0x00, 0x62, 0x66])   # D8000 = 200 ms, D8001 = 26210 (FX1N V2.10)
        self.mem[0x0E06:0x0E08] = bytes([0x10, 0x00])                # D8003
        self.mem[0x01E0] = 0x0A                                      # M8001 + M8003: stopped
        prog = bytes.fromhex("022403C50F00") + b"\xff" * 40         # a tiny 3-step program, rest empty
        self.mem[0x1805C:0x1805C + len(prog)] = prog
        self.mem[0x0805C:0x0805C + len(prog)] = prog
        self.mem[0x04000:0x04002] = bytes([0x34, 0x12])    # D0 in the extended-form map
        self.rx_log, self.stop_flag, self.thread = [], False, None

    def settings_ok(self):
        import termios
        try:
            a = termios.tcgetattr(self.master)
        except termios.error:
            return True
        return a[4] == getattr(termios, f"B{self.expect[0]}")

    def open(self, port, cfg):
        """Opener to pass as open_fn: like fx_open but tolerant of the pty's fixed 8N1."""
        return _TermiosLink(port, *cfg, lenient=True)

    def start(self):
        import threading
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        return self

    def close(self):
        self.stop_flag = True
        if self.thread:
            self.thread.join(1.0)
        for fd in (self.master, self.slave):
            try:
                os.close(fd)
            except OSError:
                pass

    def _reply(self, data):
        time.sleep(self.delay)
        try:
            os.write(self.master, data)
        except OSError:
            pass

    def _run(self):
        import select
        buf = b""
        while not self.stop_flag:
            r, _, _ = select.select([self.master], [], [], 0.02)
            if not r:
                continue
            try:
                chunk = os.read(self.master, 4096)
            except OSError:
                time.sleep(0.01)
                continue
            if not self.settings_ok():
                buf = b""
                continue
            buf += chunk
            while buf:
                if buf[0] == FX_ENQ:
                    buf = buf[1:]
                    self.rx_log.append("ENQ")
                    if self.answer_enq:
                        self._reply(bytes([FX_ACK]))
                elif buf[0] == FX_STX:
                    j = buf.find(b"\x03")
                    if j < 0 or len(buf) < j + 3:
                        break
                    frame, buf = buf[:j + 3], buf[j + 3:]
                    self._handle(frame)
                else:
                    buf = buf[1:]

    def _handle(self, frame):
        inner, got = frame[1:-2], frame[-2:]
        self.rx_log.append(frame)
        if self.check_sum and got != fx_sum(inner):
            return self._reply(bytes([FX_NAK]))
        s = inner[:-1].decode("ascii", "replace")
        if self.accept_writes and s[:1] in ("1", "7", "8", "B") or self.accept_writes and s[:2] in ("E1", "E7", "E8"):
            self.writes.append(s)
            try:
                if s[0] == "1":
                    addr, n = int(s[1:5], 16), int(s[5:7], 16)
                    self.mem[addr:addr + n] = bytes.fromhex(s[7:7 + 2 * n])
                elif s[:2] == "E1":
                    addr, n = int(s[2:7], 16), int(s[7:9], 16)
                    self.mem[addr:addr + n] = bytes.fromhex(s[9:9 + 2 * n])
            except ValueError:
                return self._reply(bytes([FX_NAK]))
            return self._reply(bytes([FX_ACK]))
        try:
            if s[0] == "0" and self.cls in ("basic", "both") and len(s) == 7:
                addr, n = int(s[1:5], 16), int(s[5:7], 16)
            elif s[:2] == "E0" and self.cls in ("ext", "both") and len(s) == 9:
                addr, n = int(s[2:7], 16), int(s[7:9], 16)
            else:
                return self._reply(bytes([FX_NAK]))
        except ValueError:
            return self._reply(bytes([FX_NAK]))
        if not 1 <= n <= 64 or addr + n > len(self.mem):
            return self._reply(bytes([FX_NAK]))
        self._reply(fx_reply_frame(bytes(self.mem[addr:addr + n])))


def fx_list_serial_ports():
    """[(port, description)] on any system: pyserial when present (Windows/macOS), else the Linux sysfs scan."""
    try:
        from serial.tools import list_ports
        return [(p.device, p.description or "") for p in sorted(list_ports.comports(), key=lambda p: p.device)]
    except ImportError:
        pass
    if os.name == "posix":
        import glob
        return [(p, "") for p in sorted(glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*")
                                        + glob.glob("/dev/ttyS*") + glob.glob("/dev/tty.*") + glob.glob("/dev/cu.*"))]
    return []


class _PtyGxLink:
    """GX side on Linux/macOS: a pseudo-terminal that a virtual machine (VirtualBox 'Host Device', QEMU/virt-manager
    'pty' / 'dev') or Wine can open as its COM port. A stable link name is made in ~/WhoAreYoUSB."""

    def __init__(self, alias=None):
        import pty, tty
        self.master, self.slave = pty.openpty()
        try:
            tty.setraw(self.slave)
        except Exception:
            pass
        self.path, self.alias = os.ttyname(self.slave), None
        if alias:
            try:
                if os.path.islink(alias):
                    os.unlink(alias)
                os.makedirs(os.path.dirname(alias), exist_ok=True)
                os.symlink(self.path, alias)
                self.alias = alias
            except OSError:
                pass

    def read(self, wait):
        import select
        r, _, _ = select.select([self.master], [], [], wait)
        if not r:
            return b""
        try:
            return os.read(self.master, 4096)
        except OSError:
            return b""

    def write(self, data):
        try:
            os.write(self.master, data)
        except OSError:
            pass

    def flush_input(self):
        pass

    def close(self):
        for fd in (self.master, self.slave):
            try:
                os.close(fd)
            except OSError:
                pass
        if self.alias:
            try:
                os.unlink(self.alias)
            except OSError:
                pass


class FxUnitSplitter:
    """Cuts a byte stream into protocol units: one control byte (ENQ/ACK/NAK), one STX..ETX+sum frame, or a run
    of other bytes. Incomplete pieces stay buffered until more arrives (or flush() after a quiet spell)."""

    def __init__(self):
        self.buf = b""

    def feed(self, data):
        self.buf += data
        out = []
        while self.buf:
            b = self.buf[0]
            if b in (FX_ENQ, FX_ACK, FX_NAK):
                out.append(self.buf[:1])
                self.buf = self.buf[1:]
            elif b == FX_STX:
                j = self.buf.find(b"\x03", 1)
                if j < 0 or len(self.buf) < j + 3:
                    break
                out.append(self.buf[:j + 3])
                self.buf = self.buf[j + 3:]
            else:
                k = 0
                while k < len(self.buf) and self.buf[k] not in (FX_ENQ, FX_ACK, FX_NAK, FX_STX):
                    k += 1
                if k == len(self.buf):
                    break  # may be the start of something; wait
                out.append(self.buf[:k])
                self.buf = self.buf[k:]
        return out

    def flush(self):
        rest, self.buf = self.buf, b""
        return [rest] if rest else []


def fx_unit_kind(u):
    """What one unit from the PC side asks for. Kinds that change the PLC end in '!'."""
    if len(u) == 1 and u[0] in (FX_ENQ, FX_ACK, FX_NAK):
        return {FX_ENQ: "enq", FX_ACK: "ack", FX_NAK: "nak"}[u[0]]
    if u[:1] != b"\x02" or b"\x03" not in u:
        return "other!"
    s = u[1:u.index(b"\x03")].decode("ascii", "replace")
    if s[:1] == "0":
        return "program-read" if len(s) >= 5 and s[1:5].upper() >= "8000" else "read"
    if s[:1] == "1":
        return "program-write!" if s[1:5].upper() >= "8000" else "write!"
    if s[:1] in ("7", "8") or (s[:2] in ("E7", "E8") and len(s) == 6):
        return "force!"
    if s[:1] == "E":
        sub = s[1:3]
        return {"00": "read", "01": "program-read", "41": "read", "10": "write!", "11": "program-write!",
                "77": "program-write!", "87": "program-write!", "60": "clear!", "61": "clear!", "62": "clear!",
                "63": "clear!"}.get(sub, "other!")
    if s == "B":
        return "end-download!"
    if s[:1] == "4" or s[:2] in ("F5", "F8"):
        return "read"
    return "other!"


def fx_read_target(u):
    """(space, address, count) of a read request unit, or None. space 'basic' or 'ext'."""
    if u[:1] != b"\x02" or b"\x03" not in u:
        return None
    s = u[1:u.index(b"\x03")].decode("ascii", "replace")
    try:
        if s[:1] == "0" and len(s) == 7:
            return "basic", int(s[1:5], 16), int(s[5:7], 16)
        if s[:2] == "E0" and len(s) == 9:
            return "ext", int(s[2:7], 16), int(s[7:9], 16)
    except ValueError:
        pass
    return None


def fx_write_target(u):
    """(space, address, data) of a write request unit, or None."""
    if u[:1] != b"\x02" or b"\x03" not in u:
        return None
    s = u[1:u.index(b"\x03")].decode("ascii", "replace")
    try:
        if s[:1] == "1" and len(s) >= 7:
            n = int(s[5:7], 16)
            return "basic", int(s[1:5], 16), bytes.fromhex(s[7:7 + 2 * n])
        if s[:2] == "E1" and len(s) >= 9:
            n = int(s[7:9], 16)
            return "ext", int(s[2:7], 16), bytes.fromhex(s[9:9 + 2 * n])
    except ValueError:
        pass
    return None


def fx_annotate_read(space, addr, data):
    """Extra meaning for a read reply: PLC type (D8001), run state (M8000 byte), program bytes."""
    notes = []
    for reg_addr, reg in ((0x0E02, "D8001"), (0x0ECA, "D8101")):
        if space == "basic" and addr <= reg_addr and addr + len(data) >= reg_addr + 2:
            o = reg_addr - addr
            notes.append(f"PLC type ({reg}): " + fx_model_from_d8001(data[o] | data[o + 1] << 8))
    mbyte = 0x01E0 if space == "basic" else 0x001C0
    if addr <= mbyte < addr + len(data):
        v = data[mbyte - addr]
        notes.append("PLC is " + ("RUNNING" if v & 1 else "STOPPED") + f" (M8000-M8007 = {v:08b}, bit 0 first from the right)")
    if (space == "basic" and addr >= 0x8000) or (space == "ext" and addr >= 0x18000):
        notes.append(f"program memory bytes: {data[:16].hex(' ')}" + (" ..." if len(data) > 16 else ""))
    return notes


class FxTap:
    """Relay between the PC-software side ('gx') and the PLC side ('plc'), recording everything."""

    def __init__(self, gx, plc, outdir, say=print, block_writes=True, info=""):
        import threading
        os.makedirs(outdir, exist_ok=True)
        self.gx, self.plc, self.outdir, self.say, self.block = gx, plc, outdir, say, block_writes
        self.info = info
        self.log = FxLog(outdir)
        self.tr = open(os.path.join(outdir, "transcript.txt"), "w", encoding="utf-8")
        self.split = dict(gx=FxUnitSplitter(), plc=FxUnitSplitter())
        self.stats, self.names = collections.Counter(), collections.Counter()
        self.pending_read = self.pending_write = None
        self.mem_read, self.mem_written = {}, {}
        self.model = self.run_state = None
        self.junk_run, self.warned = 0, False
        self.stop_event = threading.Event()
        self.t0 = time.time()
        self.last = {"gx": 0.0, "plc": 0.0}
        # download tracking: what GX wrote to program memory since its last start frame, when the PLC last
        # acknowledged a commit (B), and a read-back check the tap runs itself once GX goes quiet after a commit
        self.dl_written, self.b_sent, self.last_commit, self.verify_due = {}, False, None, None
        self.dl_frames = []          # GX's E11 frames of the current download, for a replay
        self.checks = []
        self._line(f"Who are yoUSB? fx-tap v{__version__}  started {datetime.datetime.now():%Y-%m-%d %H:%M:%S}")
        self._line(info)
        self._line("Blocking anything that changes the PLC (GX gets NAK)" if block_writes else
                   "PASSING everything, including writes and program downloads")

    def _line(self, text):
        self.tr.write(text + "\n")
        self.tr.flush()
        self.say(text)

    def _show(self, side, unit, extra=""):
        t = time.time() - self.t0
        arrow = "GX  -> PLC" if side == "gx" else "PLC -> GX "
        desc = fx_decode_stream(unit)
        self._line(f"{t:9.3f}  {arrow}  {'; '.join(desc) if desc else unit.hex(' ')}{extra}")

    def run(self, seconds=None):
        end = time.time() + seconds if seconds else None
        try:
            while not self.stop_event.is_set() and (end is None or time.time() < end):
                d = self.gx.read(0.004)
                if d:
                    self._from_gx(d)
                d = self.plc.read(0.004)
                if d:
                    self._from_plc(d)
                now = time.time()
                for side in ("gx", "plc"):
                    if self.split[side].buf and now - self.last[side] > 0.3:
                        for u in self.split[side].flush():
                            self._unit(side, u, forwarded=True)
                if self.verify_due and now >= self.verify_due and now - self.last["gx"] > 0.25:
                    self.verify_due = None
                    self._verify_download()
        finally:
            self.close()

    def stop(self):
        self.stop_event.set()

    def _from_gx(self, data):
        self.last["gx"] = time.time()
        self.log("gx>plc", data)
        if not self.block:
            self.plc.write(data)                     # byte-exact and at once
            for u in self.split["gx"].feed(data):
                self._unit("gx", u, forwarded=True)
            return
        for u in self.split["gx"].feed(data):    # unit by unit, so a write can be held back whole
            self._unit("gx", u, forwarded=False)

    def _from_plc(self, data):
        self.last["plc"] = time.time()
        self.log("plc>gx", data)
        self.gx.write(data)
        for u in self.split["plc"].feed(data):
            self._unit("plc", u, forwarded=True)

    def _unit(self, side, u, forwarded):
        if side == "gx":
            kind = fx_unit_kind(u)
            self.stats["gx " + kind] += 1
            if not forwarded:
                if kind.endswith("!"):
                    self.log("blocked", u, kind)
                    self.gx.write(bytes([FX_NAK]))
                    self.stats["blocked"] += 1
                    self._show("gx", u, "   ** BLOCKED (tap answered NAK; untick 'Block' or use --pass-writes to allow)")
                    return
                self.plc.write(u)
            self.pending_read = fx_read_target(u)
            self.pending_write = fx_write_target(u)
            if self.pending_write:
                sp, addr, data = self.pending_write
                for i, b in enumerate(data):
                    self.mem_written[(sp, addr + i)] = b
                    if sp == "ext" and addr >= 0x18000:
                        self.dl_written[addr - 0x10000 + i] = b
            body = u[1:u.index(b"\x03")] if u[:1] == b"\x02" and b"\x03" in u else b""
            if body == b"E7760E":
                self.dl_written, self.dl_frames = {}, []
            elif body[:3] == b"E11":
                self.dl_frames.append(bytes(u))
            elif body == b"B":
                self.b_sent = True
            for line in fx_decode_stream(u):
                for part in line.split("[")[1:]:
                    name = part.split("]", 1)[0]
                    if not name.startswith("checksum") and not name.startswith("CHECKSUM"):
                        self.names[name] += 1
            self._show("gx", u)
            return
        # PLC side
        extra = ""
        is_frame = u[:1] == b"\x02"
        if not is_frame and not (len(u) == 1 and u[0] in (FX_ACK, FX_NAK, FX_ENQ)):
            self.junk_run += 1
            if self.junk_run >= 3 and not self.warned:
                self.warned = True
                self._line("!  The PLC side keeps sending bytes that are not protocol frames. The speed or format may "
                           "have changed (GX Works can switch an FX3U to a faster speed), or the wiring is noisy. "
                           "Restart the tap with --plc-baud set to the new speed.")
        else:
            self.junk_run = 0
        if self.b_sent and u[:1] in (bytes([FX_ACK]), bytes([FX_NAK])):
            self.b_sent = False
            if u[0] == FX_ACK:
                self.last_commit = time.time()
                if self.dl_written and not self.block:
                    self.verify_due = time.time() + 0.4
        self.stats["plc " + ("data" if is_frame else fx_unit_kind(u).rstrip("!"))] += 1
        if is_frame and self.pending_read:
            p = fx_parse_reply(u)
            if p["kind"] == "data":
                sp, addr, n = self.pending_read
                for i, b in enumerate(p["data"]):
                    self.mem_read[(sp, addr + i)] = b
                notes = fx_annotate_read(sp, addr, p["data"])
                for note in notes:
                    if note.startswith("PLC type"):
                        self.model = note
                    if note.startswith("PLC is"):
                        self.run_state = note
                if notes:
                    extra = "   -> " + "; ".join(notes)
            self.pending_read = None
        self._show("plc", u, extra)

    def _readback_mismatch(self, written):
        """(bytes differing, bytes checked) reading program memory back from the PLC. Reads start at 805C or above
        (a read that starts lower returns a stale parameter view on the clone)."""
        addrs = sorted(a for a in written if a >= 0x805C)
        runs, start, prev = [], None, None
        for a in addrs:
            if start is None or a != prev + 1:
                if start is not None:
                    runs.append((start, prev))
                start = a
            prev = a
        if start is not None:
            runs.append((start, prev))
        bad = total = 0
        for a0, a1 in runs:
            a = a0
            while a <= a1:
                n = min(64, a1 - a + 1)
                reply, _ms = fx_exchange(self.plc, fx_frame(b"E", f"01{a:04X}{n:02X}".encode()), timeout=0.8,
                                         log=self.log, note="tap check: read back download")
                p = fx_parse_reply(reply)
                want = bytes(written[a + i] for i in range(n))
                total += n
                if p["kind"] != "data" or p["data"] != want:
                    bad += n
                a += n
        return bad, total

    def _replay_download(self):
        """Send GX's download again ourselves (only when writes are passed). Same frames, same order."""
        for fr in [fx_frame(b"E7", b"760E")] + list(self.dl_frames) + [fx_frame(b"E8", b"760E"), fx_frame(b"B")]:
            reply, _ms = fx_exchange(self.plc, fr, timeout=3.0, log=self.log, note="tap replay", unsafe_ok=True)
            if fr == fx_frame(b"E7", b"760E"):
                time.sleep(0.6)

    def _verify_download(self):
        """Read back what GX just downloaded, straight from the PLC, while GX is quiet. The clone ACKs program writes
        even when it ignores them, so GX alone cannot tell. When writes are passed and the download was ignored, the
        tap replays it once (the clone's start frame toggles write-enable, so the replay lands) and checks again."""
        written = dict(self.dl_written)
        self.dl_written = {}
        if not any(a >= 0x805C for a in written):
            return
        bad, total = self._readback_mismatch(written)
        if bad and not self.block and self.dl_frames:
            self._line(f"TAP CHECK: the PLC ignored GX's download ({bad} of {total} bytes differ). This clone ignores "
                       f"every second download - replaying it once...")
            self._replay_download()
            bad, total = self._readback_mismatch(written)
            msg = (f"TAP CHECK: replayed download LANDED - {total} bytes read back identical. (GX will not know; its "
                   f"own verify, if it ran before this, may have said 'mismatch'.)" if not bad else
                   f"!! TAP CHECK: the replay was ignored too ({bad} of {total} bytes differ). Write again from GX, or "
                   f"power-cycle the PLC first.")
        elif bad:
            msg = (f"!! TAP CHECK: the PLC IGNORED the program download ({bad} of {total} bytes differ on read-back). "
                   f"GX may still report success. This clone ignores every second download: write again from GX.")
        else:
            msg = f"TAP CHECK: program download LANDED - {total} bytes read back identical."
        if not bad and not self.block:
            # the clone's next start frame would now be the ignored half of its toggle: spend it, so GX's next
            # download lands first time (an empty E7/E8 760E pair writes no program memory)
            for fr in (fx_frame(b"E7", b"760E"), fx_frame(b"E8", b"760E")):
                fx_exchange(self.plc, fr, timeout=1.0, log=self.log, note="tap: prime write-enable", unsafe_ok=True)
            msg += "  (write-enable re-armed: the next download from GX should land first time)"
        self.checks.append(msg)
        self._line(msg)

    def close(self):
        if self.tr.closed:
            return
        for side in ("gx", "plc"):
            for u in self.split[side].flush():
                self._unit(side, u, forwarded=True)
        self.log.close()
        self._write_files()
        self._line(f"\nStopped after {time.time() - self.t0:.1f} s. Files in {self.outdir}:")
        self._line("  report.txt (summary), transcript.txt (every frame in plain English), log.jsonl (every byte)")
        self.tr.close()

    def _write_files(self):
        def dump(mem, name):
            if not mem:
                return
            with open(os.path.join(self.outdir, name), "w") as f:
                f.write("space,address,byte\n")
                for (sp, a), b in sorted(mem.items()):
                    f.write(f"{sp},{a:05X},{b:02X}\n")
        dump(self.mem_read, "memory_read.csv")
        dump(self.mem_written, "memory_written.csv")
        for mem, name in ((self.mem_read, "program_read.hex"), (self.mem_written, "program_written.hex")):
            prog = sorted((a, b) for (sp, a), b in mem.items() if (sp == "basic" and a >= 0x8000) or (sp == "ext" and a >= 0x18000))
            if prog:
                with open(os.path.join(self.outdir, name), "w") as f:
                    f.write("# address  bytes (program/parameter memory as seen on the wire)\n")
                    row, start = [], None
                    for a, b in prog:
                        if start is None or a != start + len(row) or len(row) == 16:
                            if row:
                                f.write(f"{start:05X}  {bytes(row).hex(' ')}\n")
                            row, start = [], a
                        row.append(b)
                    if row:
                        f.write(f"{start:05X}  {bytes(row).hex(' ')}\n")
            prog_bytes = bytes(b for a, b in prog)
            try:
                lines = fx_disasm_program(prog_bytes)
            except Exception:
                lines = []
            if lines:
                with open(os.path.join(self.outdir, name.replace(".hex", ".asm.txt")), "w") as f:
                    f.write("# Disassembly (clone opcode scheme from ladder.c; operation + device type only,\n"
                            "# device numbers not resolved; see docs/archive/clone-firmware-fx3u.md).\n")
                    f.write("\n".join(lines) + "\n")
        with open(os.path.join(self.outdir, "report.txt"), "w", encoding="utf-8") as f:
            f.write(f"Who are yoUSB?  fx-tap  v{__version__} (built {__build_date__})\n{self.info}\n")
            f.write(f"recorded {datetime.datetime.now():%Y-%m-%d %H:%M}, {time.time() - self.t0:.1f} s, "
                    + ("writes BLOCKED" if self.block else "writes PASSED") + "\n\n")
            if self.model:
                f.write(self.model + "\n")
            if self.run_state:
                f.write(self.run_state + "\n")
            f.write("\nWhat the PC side sent / what the PLC sent:\n")
            for k, v in sorted(self.stats.items()):
                f.write(f"  {k:24s} {v}\n")
            f.write("\nDevices and areas touched (from the decoder; partly inferred):\n")
            for k, v in self.names.most_common():
                f.write(f"  {v:5d} x  {k}\n")
            f.write(f"\nbytes read back: {len(self.mem_read)}   bytes written: {len(self.mem_written)}\n")
            for c in self.checks:
                f.write(c + "\n")
            f.write("\nUnknown frames are the interesting ones: look for 'unknown kind' and 'other bytes' in "
                    "transcript.txt and send them over for decoding.\n")


# a pretend GX session for the demo (based on the 2009 FX1N download capture, archived in docs/archive)
def fx_demo_gx_frames():
    prog = b"022403C50F00"
    return [bytes([FX_ENQ]), fx_read_request(0x0E02, 2), bytes([FX_ENQ]), fx_read_request(0x01E0, 1),
            fx_read_request(0x18000, 0x2E, ext=True), fx_read_request(0x1805C, 0x2E, ext=True),
            fx_frame(b"E7", b"760E"), fx_frame(b"E1", b"1805C06" + prog), fx_frame(b"E8", b"760E"),
            fx_frame(b"B"), fx_read_request(0x1805C, 6, ext=True)]


def fx_demo_gx(path, cfg, stop_event):
    """Plays a pretend GX on the far end of the pty (demo only)."""
    try:
        link = _TermiosLink(path, *cfg, lenient=True)
    except Exception:
        return
    try:
        time.sleep(0.3)
        for fr in fx_demo_gx_frames():
            if stop_event.is_set():
                break
            link.write(fr)
            t0, buf = time.time(), b""
            while time.time() - t0 < 0.6 and not fx_reply_complete(buf):
                buf += link.read(0.02)
            time.sleep(0.05)
    finally:
        link.close()


