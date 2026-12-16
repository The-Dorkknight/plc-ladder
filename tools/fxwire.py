#!/usr/bin/env python3
"""fxwire - the smallest possible FX programming-port link, using only frames confirmed on the FX3U clone (2026-12-16).

Read-only by default. The one write it offers (D registers, `E10`) is confirmed and is only used when you ask for it.

  link = FxWire("/dev/ttyUSB0")          # 38400 7E1, the only setting the clone answers
  link.read_basic(0x0E00, 4)              # cmd 0   : X 0080, Y 00A0, M 0100, M8000 01E0, D8000 0E00
  link.read_ext(0x4000, 2)                # cmd E00 : D0 = 4000 (+2 per register)
  link.read_program(0x805C, 64)           # cmd E01 : program memory, reads must start at 805C or above
  link.write_d(132, 500)                  # cmd E10 : D132 = 500

FakeFx is an in-process pretend PLC for tests and --demo runs (no hardware, no pty).

PolyForm Noncommercial 1.0.0. Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
"""
import time

__version__ = "0.1.0-wip"
__build_date__ = "2026-12-16 18:10"

ENQ, ACK, NAK, STX, ETX = 0x05, 0x06, 0x15, 0x02, 0x03
PROGRAM_START = 0x805C


def checksum(inner: bytes) -> bytes:
    """Low byte of the sum of the bytes after STX up to and including ETX, as two ASCII hex digits."""
    return b"%02X" % (sum(inner) & 0xFF)


def frame(body: str) -> bytes:
    inner = body.encode("ascii") + bytes([ETX])
    return bytes([STX]) + inner + checksum(inner)


def parse_reply(buf: bytes):
    """('ack'|'nak'|'data'|None, data bytes, bytes consumed)."""
    if not buf:
        return None, b"", 0
    if buf[0] == ACK:
        return "ack", b"", 1
    if buf[0] == NAK:
        return "nak", b"", 1
    if buf[0] == STX:
        j = buf.find(bytes([ETX]), 1)
        if j < 0 or len(buf) < j + 3:
            return None, b"", 0
        inner = buf[1:j + 1]
        if buf[j + 1:j + 3] != checksum(inner):
            return "bad", b"", j + 3
        return "data", bytes.fromhex(inner[:-1].decode("ascii")), j + 3
    return "junk", b"", 1


class FxError(Exception):
    pass


class FxWire:
    def __init__(self, port, baud=38400, timeout=0.6, ser=None):
        if ser is None:
            import serial  # pyserial
            ser = serial.Serial(port, baud, bytesize=7, parity="E", stopbits=1, timeout=0.05)
        self.ser, self.timeout = ser, timeout
        self.port = port

    def close(self):
        try:
            self.ser.close()
        except Exception:
            pass

    def _exchange(self, out: bytes, want="data"):
        self.ser.reset_input_buffer() if hasattr(self.ser, "reset_input_buffer") else None
        self.ser.write(out)
        buf, end = b"", time.time() + self.timeout
        while time.time() < end:
            buf += self.ser.read(256)
            kind, data, used = parse_reply(buf)
            while kind == "junk":
                buf = buf[used:]
                kind, data, used = parse_reply(buf)
            if kind is None:
                continue
            if kind == want or (want == "data" and kind in ("nak", "bad", "ack")) or want == "ack":
                return kind, data
        return "timeout", b""

    def hello(self):
        kind, _ = self._exchange(bytes([ENQ]), want="ack")
        return kind == "ack"

    def _read(self, body, n):
        for _ in range(3):
            kind, data = self._exchange(frame(body))
            if kind == "data" and len(data) == n:
                return data
        raise FxError(f"no clean data frame for {body!r} (last reply: {kind})")

    def read_basic(self, addr, n):
        return self._read(f"0{addr:04X}{n:02X}", n)

    def read_ext(self, addr, n):
        return self._read(f"E00{addr:04X}{n:02X}", n)

    def read_program(self, addr, n):
        if addr < PROGRAM_START:
            raise FxError("program reads must start at 805C or above (a lower start returns a stale buffer)")
        return self._read(f"E01{addr:04X}{n:02X}", n)

    def write_d(self, number, value):
        if not 0 <= number < 8000:
            raise FxError("D0-D7999 only")
        v = value & 0xFFFF
        body = f"E10{0x4000 + 2 * number:04X}02{v & 0xFF:02X}{v >> 8:02X}"
        kind, _ = self._exchange(frame(body), want="ack")
        if kind != "ack":
            raise FxError(f"D{number} write got {kind}")
        if int.from_bytes(self.read_ext(0x4000 + 2 * number, 2), "little") != v:
            raise FxError(f"D{number} write was ACKed but did not read back")


# ------------------------------------------------------------------ pretend PLC
class FakeFx:
    """Pretend serial port + PLC. `program` = bytes stored from 805C. `tick(mem, t)` updates live memory."""

    def __init__(self, program=b"\x0f\x00", tick=None, clock=time.time):
        self.mem = bytearray(0x10000)      # basic space
        self.ext = bytearray(0x20000)      # E00/E01 space (program mirrored at 0x1805C)
        self.ext[0x1805C:0x1805C + len(program)] = program
        self.ext[0x1805C + len(program):0x1805C + len(program) + 2048] = b"\xff" * 2048
        self.tick, self.clock, self.t0 = tick, clock, clock()
        self.out = b""
        self.writes = []

    def reset_input_buffer(self):
        self.out = b""

    def close(self):
        pass

    def read(self, n):
        d, self.out = self.out[:n], self.out[n:]
        return d

    def _reply(self, data):
        self.out += frame(data.hex().upper())

    def write(self, data: bytes):
        if self.tick:
            self.tick(self, self.clock() - self.t0)
        if data == bytes([ENQ]):
            self.out += bytes([ACK])
            return
        kind, _, _ = (None, None, None)
        if data[:1] != bytes([STX]) or bytes([ETX]) not in data:
            self.out += bytes([NAK])
            return
        j = data.index(bytes([ETX]))
        if data[j + 1:j + 3] != checksum(data[1:j + 1]):
            return                                   # the clone stays silent on a wrong checksum
        s = data[1:j].decode()
        if s[0] == "0":
            a, n = int(s[1:5], 16), int(s[5:7], 16)
            self._reply(self.mem[a:a + n])
        elif s[:3] == "E00":
            a, n = int(s[3:7], 16), int(s[7:9], 16)
            self._reply(self.ext[a:a + n])
        elif s[:3] == "E01":
            a, n = 0x10000 + int(s[3:7], 16), int(s[7:9], 16)
            self._reply(self.ext[a:a + n])
        elif s[:3] == "E10":
            a, n = int(s[3:7], 16), int(s[7:9], 16)
            self.ext[a:a + n] = bytes.fromhex(s[9:9 + 2 * n])
            self.writes.append((a, bytes.fromhex(s[9:9 + 2 * n])))
            self.out += bytes([ACK])
        else:
            self.out += bytes([NAK])
