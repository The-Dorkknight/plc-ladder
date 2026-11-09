"""plccore - a high-level client for talking to a Mitsubishi FX-style (or clone) PLC over its programming port.

Built on fxlink. Uses only the basic command set (read '0', write '1', force on '7' / off '8'), which is the most
widely supported across clones. Everything here is READ-ONLY until you pass allow_write=True.

WORK IN PROGRESS, reverse-engineered, and NEVER TESTED ON REAL HARDWARE. RUN/STOP in particular is a best guess
(forcing special relays M8035/M8036/M8037) and may do nothing, or something unintended, on a given clone. Always
have a backup of the PLC program before enabling writes. PolyForm Noncommercial 1.0.0.
"""
import time

import fxlink

# basic-form read-group base addresses (byte addresses); bit devices are packed 8 per byte
BIT_BASE = {"X": 0x0080, "Y": 0x00A0, "M": 0x0100, "S": 0x0000, "T": 0x00C0, "C": 0x01C0}
WORD_D_BASE = 0x1000          # D n -> 0x1000 + n*2
WORD_T_BASE = 0x0800          # T current value
WORD_C_BASE = 0x0A00          # C current value (16-bit)
SPECIAL_D = 0x0E00            # D8000 -> 0x0E00, D8001 at 0x0E02 ...


class PlcError(Exception):
    pass


def d_addr(n):
    return WORD_D_BASE + n * 2


def special_d_addr(n):
    return SPECIAL_D + (n - 8000) * 2


def bit_addr(kind, n):
    if kind == "M" and n >= 8000:                 # special relays: M8000 run byte lives at 0x01E0
        return 0x01E0 + (n - 8000) // 8, (n - 8000) % 8
    base = BIT_BASE[kind]
    return base + n // 8, n % 8


def force_addr(kind, n):
    """4-hex-digit force address, low byte first: read-group base*8 + device number (X/Y are octal-numbered in GX,
    but here n is the plain decimal device number as the user types it)."""
    v = BIT_BASE[kind] * 8 + n
    return f"{v & 0xFF:02X}{v >> 8:02X}"


class FxClient:
    def __init__(self, link, allow_write=False, timeout=0.6):
        self.link = link
        self.allow_write = allow_write
        self.timeout = timeout

    # ---- low level
    def _exchange(self, frame, unsafe_ok=False):
        reply, _ms = fxlink.fx_exchange(self.link, frame, timeout=self.timeout, unsafe_ok=unsafe_ok)
        return reply

    def ping(self):
        """ENQ handshake. True if the PLC answers ACK."""
        self.link.flush_input()
        self.link.write(bytes([fxlink.FX_ENQ]))
        t0, buf = time.time(), b""
        while time.time() - t0 < self.timeout:
            buf += self.link.read(0.05)
            if buf and buf[0] == fxlink.FX_ACK:
                return True
            if buf and buf[0] == fxlink.FX_NAK:
                return False
        return False

    def read_bytes(self, addr, n):
        """Read n bytes from a byte address; returns bytes or raises PlcError."""
        r = self._exchange(fxlink.fx_read_request(addr, n))
        p = fxlink.fx_parse_reply(r)
        if p["kind"] != "data":
            raise PlcError(f"read at 0x{addr:04X} returned {p['kind']}")
        return p["data"]

    # ---- reads
    def read_d(self, n, count=1, special=False):
        base = special_d_addr(n) if special else d_addr(n)
        data = self.read_bytes(base, count * 2)
        return [data[i] | data[i + 1] << 8 for i in range(0, len(data), 2)]

    def read_bit(self, kind, n):
        addr, bit = bit_addr(kind, n)
        data = self.read_bytes(addr, 1)
        return bool(data[0] & (1 << bit))

    def read_bits(self, kind, start, count):
        """Read a run of bits efficiently (whole bytes)."""
        a0, _ = bit_addr(kind, start)
        a1, _ = bit_addr(kind, start + count - 1)
        data = self.read_bytes(a0, a1 - a0 + 1)
        out = {}
        for i in range(count):
            addr, bit = bit_addr(kind, start + i)
            out[start + i] = bool(data[addr - a0] & (1 << bit))
        return out

    def read_model(self):
        """D8001 -> (raw word, description)."""
        w = self.read_d(8001, special=True)[0]
        return w, fxlink.fx_model_from_d8001(w)

    def is_running(self):
        """M8000 byte at 0x01E0; bit 0 (M8000) set = running."""
        return bool(self.read_bytes(0x01E0, 1)[0] & 0x01)

    def read_program(self, nbytes=256, base=0x805C):
        """Read program memory via the extended E01 command; returns raw bytes (may be shorter)."""
        out = bytearray()
        addr = base
        while len(out) < nbytes:
            chunk = min(64, nbytes - len(out))
            frame = fxlink.fx_frame(b"E", f"01{addr:04X}{chunk:02X}".encode())
            r = self._exchange(frame)
            p = fxlink.fx_parse_reply(r)
            if p["kind"] != "data":
                break
            out += p["data"]
            addr += chunk
            d = bytes(p["data"])
            if any(d[k:k + 2] == b"\x0f\x00" for k in range(0, len(d) - 1, 2)):   # END seen (word aligned)
                break
        return bytes(out)

    # ---- writes (guarded)
    def _require_write(self):
        if not self.allow_write:
            raise PlcError("writing is disabled (construct FxClient with allow_write=True and confirm first)")

    def write_d(self, n, value, special=False):
        self._require_write()
        base = special_d_addr(n) if special else d_addr(n)
        body = f"{base:04X}02{value & 0xFF:02X}{(value >> 8) & 0xFF:02X}".encode()
        r = self._exchange(fxlink.fx_frame(b"1", body), unsafe_ok=True)
        if not r or r[0] != fxlink.FX_ACK:
            raise PlcError(f"write D{n} not acknowledged (got {r!r})")

    def force(self, kind, n, on):
        self._require_write()
        cmd = b"7" if on else b"8"
        r = self._exchange(fxlink.fx_frame(cmd, force_addr(kind, n).encode()), unsafe_ok=True)
        if not r or r[0] != fxlink.FX_ACK:
            raise PlcError(f"force {kind}{n} {'ON' if on else 'OFF'} not acknowledged (got {r!r})")

    @staticmethod
    def _says(r):
        if not r:
            return "no reply (timed out)"
        if r[0] == fxlink.FX_NAK:
            return "NAK (the PLC refused it)"
        return f"unexpected reply {bytes(r)!r} (hex {bytes(r).hex(' ')})"

    def write_program(self, data, base=0x805C, chunk=32, bracket=True, wait=3.0):
        """Download program bytes the way GX Developer did in the captures: E77 760E, E11 <addr><n><data> in chunks,
        E87 760E, then B (end of download). UNVERIFIED on a real PLC. Caller does backup + verify.
        Flash writes can be slow, so each frame waits up to `wait` seconds. If the unexplained E77 start frame is not
        accepted it is skipped (and noted). Returns a list of notes."""
        self._require_write()
        if not data or len(data) % 2:
            raise PlcError("program must be a whole number of 16-bit words")
        notes = []

        def send(frame, what):
            old, self.timeout = self.timeout, wait
            try:
                r = self._exchange(frame, unsafe_ok=True)
            finally:
                self.timeout = old
            if not r or r[0] != fxlink.FX_ACK:
                raise PlcError(f"{what} not acknowledged: {self._says(r)}")

        started = False
        if bracket:
            try:
                send(fxlink.fx_frame(b"E7", b"760E"), "download start (E77)")
                started = True
            except PlcError as e:
                notes.append(f"{e} - continuing without the E77/E87 bracket")
        try:
            for i in range(0, len(data), chunk):
                part = data[i:i + chunk]
                body = f"1{base + i:04X}{len(part):02X}".encode() + part.hex().upper().encode()
                send(fxlink.fx_frame(b"E1", body), f"program write at 0x{base + i:04X} ({len(part)} bytes, E11)")
            if started:
                send(fxlink.fx_frame(b"E8", b"760E"), "download finish (E87)")
                started = False
            send(fxlink.fx_frame(b"B"), "end of download (B)")
        finally:
            if started:                      # failed part-way: release whatever E77 set, best effort
                try:
                    self._exchange(fxlink.fx_frame(b"E8", b"760E"), unsafe_ok=True)
                except Exception:
                    pass
        return notes

    def set_run(self, run):
        """EXPERIMENTAL remote RUN/STOP by forcing special relays. May not work on your clone."""
        self._require_write()
        if run:
            self.force("M", 8035, True)
            self.force("M", 8036, True)
        else:
            self.force("M", 8037, True)
