"""plccore - a high-level client for talking to a Mitsubishi FX-style (or clone) PLC over its programming port.

Built on fxlink. Everything here is READ-ONLY until you pass allow_write=True.

Tested on real hardware 2026-12-16 (FX3U clone, D8101 = 16241, 38400 7E1, CH340 adapter):
  - reads: basic '0' for X/Y/M/M8000/D8000 (see BIT_BASE / SPECIAL_D); D registers via E00 at 0x4000 on FX3
  - forces: E7/E8 + FX3U force-bit map (M0 = 4000, Y0 = 5E00, M8000 = 6000). Plain '7'/'8' get no ACK.
  - remote RUN = force M8035 + M8036, remote STOP = force M8037: confirmed
  - program read: E01 must START at 805C (a read that starts lower returns a stale parameter-buffer view)
  - program write: E7 760E, settle, E11 at 805C, E8 760E, B. The clone's E7 760E start frame TOGGLES a write-enable
    latch: every second download is silently ignored (still ACKed), whatever the delay and whether or not B was
    sent (5/5 predictions confirmed). So every E11 is read back before B; if it did not land the bracket is closed
    and reopened at once, which lands. WriteCooldown is only the fallback if a PLC keeps ignoring writes.
Always have a backup of the PLC program before enabling writes. PolyForm Noncommercial 1.0.0.
"""
import json
import os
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


# E7/E8 force-bit bases. FX3U map confirmed on the clone for M0, Y0-Y7 and M8035-M8037; the FX2N map also forced
# M0/Y0. X/S/T/C are from the clone-firmware table (unverified).
FORCE_FX3 = {"M": 0x4000, "Y": 0x5E00, "M8": 0x6000, "X": 0x6500, "S": 0x6700, "T": 0x6300, "C": 0x6200}
FORCE_FX2 = {"M": 0x0000, "Y": 0x0C00, "M8": 0x0E00, "X": 0x1200, "S": 0x1400, "T": 0x1000, "C": 0x0F00}
D_EXT_BASE = 0x4000           # D n via E00/E10 on an FX3U(-type) PLC: 0x4000 + n*2 (0x1000 is NOT D0 there)
PROGRAM_BASE = 0x805C
WRITE_BRACKET = b"760E"       # E7 760E / E8 760E around a download (M8118 in the FX2N force map)


def force_addr_basic(kind, n):
    """Plain '7'/'8' force address from the old FX1N GX captures (read-group base*8 + n, low byte first).
    The FX3U clone does NOT answer this form; kept for reference and the decoder."""
    v = BIT_BASE[kind] * 8 + n
    return f"{v & 0xFF:02X}{v >> 8:02X}"


def force_addr(kind, n, fx3=True):
    """4-hex-digit E7/E8 force address, low byte first. n is the plain device number (X/Y octal already decoded)."""
    table = FORCE_FX3 if fx3 else FORCE_FX2
    if kind == "M" and n >= 8000:
        v = table["M8"] + (n - 8000)
    elif kind == "M" and fx3 and n >= 1536:
        v = 0x4600 + (n - 1536)
    else:
        v = table[kind] + n
    return f"{v & 0xFF:02X}{v >> 8:02X}"


class CooldownError(Exception):
    """The PLC is still committing the last download. .remaining = seconds left."""

    def __init__(self, remaining, msg=None):
        self.remaining = max(0.0, float(remaining))
        super().__init__(msg or f"the PLC ignored the last download attempts - wait {self.remaining:.0f} s before "
                                f"sending again")


class WriteCooldown:
    """Per-port hold-off before the next download, kept in a small file so a restarted app still knows.

    History: first measured as "~35 s after each commit", then found to be an alternating write-enable latch
    (see write_program). So by default there is NO wait after a successful commit (after_commit = 0). The hold is
    used when a PLC ignored every retry: then the next download waits `after_ignored` seconds (with a countdown
    prompt in the UI). Set after_commit > 0 for a clone that really does need time after B."""

    AFTER_COMMIT = 0.0
    AFTER_IGNORED = 45.0

    def __init__(self, path=None, after_commit=None, after_ignored=None):
        self.path = path or os.path.join(os.path.expanduser("~"), "PLCProbe", "write_cooldown.json")
        self.after_commit = float(self.AFTER_COMMIT if after_commit is None else after_commit)
        self.after_ignored = float(self.AFTER_IGNORED if after_ignored is None else after_ignored)
        self.seconds = self.after_ignored          # the length the UI shows for a full countdown

    def _load(self):
        try:
            with open(self.path) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def hold(self, port, seconds):
        """No downloads to this port for `seconds` from now."""
        d = self._load()
        d[port or "?"] = time.time() + max(0.0, float(seconds))
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w") as f:
                json.dump(d, f)
        except OSError:
            pass

    def mark(self, port):
        """A download was committed."""
        self.hold(port, self.after_commit)

    def remaining(self, port):
        until = self._load().get(port or "?")
        return max(0.0, float(until) - time.time()) if until else 0.0

    def clear(self, port):
        self.hold(port, 0)

    def check(self, port):
        r = self.remaining(port)
        if r > 0:
            raise CooldownError(r)


class FxClient:
    def __init__(self, link, allow_write=False, timeout=0.6, port="", cooldown=None, fx3=None):
        self.link = link
        self.allow_write = allow_write
        self.timeout = timeout
        self.port = port
        self.cooldown = cooldown if cooldown is not None else WriteCooldown()
        self.fx3 = fx3                 # None = not known yet (read_model sets it); FX3 uses E00/E10 for D and FX3 forces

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

    def read_bytes(self, addr, n, ext=False):
        """Read n bytes from a byte address ('0', or 'E00' when ext); returns bytes or raises PlcError."""
        r = self._exchange(fxlink.fx_read_request(addr, n, ext=ext))
        p = fxlink.fx_parse_reply(r)
        if p["kind"] != "data":
            raise PlcError(f"read at 0x{addr:04X} returned {p['kind']}")
        return p["data"]

    # ---- reads
    def read_d(self, n, count=1, special=False):
        if special:
            data = self.read_bytes(special_d_addr(n), count * 2)
        elif self.fx3:
            data = self.read_bytes(D_EXT_BASE + n * 2, count * 2, ext=True)
        else:
            data = self.read_bytes(d_addr(n), count * 2)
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
        """D8001 (+ D8101 on FX3) -> (raw D8001 word, description).
        An FX3U reports 24xxx (FX2N) in D8001 for compatibility and its real type (16xxx) in D8101, so a PLC that says
        FX2N may really be an FX3U - GX Works2 called our clone "FX3U/FX3UC" on 2026-12-02 while D8001 said FX2N V2.41."""
        w = self.read_d(8001, special=True)[0]
        desc = fxlink.fx_model_from_d8001(w)
        try:
            w3 = self.read_d(8101, special=True)[0]
        except Exception:                      # FX1S/FX1N/FX2N have nothing there - keep the D8001 answer
            w3 = None
        m3 = fxlink.fx_model_from_d8101(w3)
        if self.fx3 is None:
            self.fx3 = bool(m3)
        if m3:
            desc = f"{m3} (D8001 = {w} says FX2N for compatibility)"
        return w, desc

    def is_running(self):
        """M8000 byte at 0x01E0; bit 0 (M8000) set = running."""
        return bool(self.read_bytes(0x01E0, 1)[0] & 0x01)

    def read_program(self, nbytes=256, base=PROGRAM_BASE):
        """Read program memory via the extended E01 command; returns raw bytes (may be shorter).
        The first read must start AT 805C: on the FX3U clone a read starting below 805C that runs past it returns a
        stale parameter-buffer view (FFFF FFFF 0000 ...) that looks like an empty PLC."""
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
        val = f"{value & 0xFF:02X}{(value >> 8) & 0xFF:02X}"
        if self.fx3 and not special:                       # confirmed: E10 4000 02 <lo hi> writes D0
            frame = fxlink.fx_frame(b"E1", f"0{D_EXT_BASE + n * 2:04X}02{val}".encode())
        else:
            base = special_d_addr(n) if special else d_addr(n)
            frame = fxlink.fx_frame(b"1", f"{base:04X}02{val}".encode())
        r = self._exchange(frame, unsafe_ok=True)
        if not r or r[0] != fxlink.FX_ACK:
            raise PlcError(f"write D{n} not acknowledged (got {r!r})")

    def force(self, kind, n, on):
        self._require_write()
        cmd = b"E7" if on else b"E8"
        r = self._exchange(fxlink.fx_frame(cmd, force_addr(kind, n, self.fx3 is not False).encode()), unsafe_ok=True)
        if not r or r[0] != fxlink.FX_ACK:
            raise PlcError(f"force {kind}{n} {'ON' if on else 'OFF'} not acknowledged (got {r!r})")

    @staticmethod
    def _says(r):
        if not r:
            return "no reply (timed out)"
        if r[0] == fxlink.FX_NAK:
            return "NAK (the PLC refused it)"
        return f"unexpected reply {bytes(r)!r} (hex {bytes(r).hex(' ')})"

    def cooldown_remaining(self):
        return self.cooldown.remaining(self.port)

    def write_program(self, data, base=PROGRAM_BASE, chunk=32, wait=3.0, settle=0.6, retries=3, retry_gap=0.3,
                      progress=None, ignore_cooldown=False, prime_next=True):
        """Download program bytes. Sequence confirmed on the FX3U clone (2026-12-16):
            E7 760E (start)  ->  ~0.6 s settle  ->  E11 <addr><n><data> per chunk  ->  E8 760E  ->  B (commit to flash)
        The clone ACKs every frame even when it ignores the write: its E7 760E toggles a write-enable latch, so every
        second bracket is a dud. Every chunk is therefore READ BACK before going on; if one did not land the bracket
        is closed WITHOUT B and reopened after retry_gap (up to `retries` more times) - normally the second try lands.
        B is only sent once the whole program reads back correctly. If every try is ignored, a hold of
        cooldown.after_ignored seconds is set and CooldownError is raised (the UI counts down and retries).
        Raises CooldownError while a hold is active (unless ignore_cooldown), PlcError on other failures.
        Returns a list of notes. `progress(text)` gets human-readable steps."""
        self._require_write()
        if not data or len(data) % 2:
            raise PlcError("program must be a whole number of 16-bit words")
        if not ignore_cooldown:
            self.cooldown.check(self.port)
        say = progress or (lambda s: None)
        notes = []

        def send(frame, what):
            old, self.timeout = self.timeout, wait
            try:
                r = self._exchange(frame, unsafe_ok=True)
            finally:
                self.timeout = old
            if not r or r[0] != fxlink.FX_ACK:
                raise PlcError(f"{what} not acknowledged: {self._says(r)}")

        for attempt in range(retries + 1):
            if attempt:
                say(f"PLC ignored that write (its start frame toggles write-enable) - reopening, try {attempt + 1} of "
                    f"{retries + 1}")
                notes.append(f"write ignored on try {attempt}, reopened the write bracket")
                time.sleep(retry_gap)
            send(fxlink.fx_frame(b"E7", WRITE_BRACKET), "download start (E7 760E)")
            landed = True
            try:
                time.sleep(settle)
                for i in range(0, len(data), chunk):
                    part = data[i:i + chunk]
                    body = f"1{base + i:04X}{len(part):02X}".encode() + part.hex().upper().encode()
                    send(fxlink.fx_frame(b"E1", body), f"program write at 0x{base + i:04X} ({len(part)} bytes, E11)")
                    time.sleep(0.15)
                    got = self.read_program_exact(base + i, len(part))
                    if got != part:
                        landed = False
                        say(f"  chunk at 0x{base + i:04X} did not land (read back {got[:8].hex(' ')}...)")
                        break
                    say(f"  wrote and checked {i + len(part)} of {len(data)} bytes")
            finally:
                send(fxlink.fx_frame(b"E8", WRITE_BRACKET), "download finish (E8 760E)")
            if landed:
                send(fxlink.fx_frame(b"B"), "commit (B)")
                self.cooldown.mark(self.port)
                say("committed to flash (B)")
                if prime_next:
                    self.prime_write_enable()
                    say("toggled write-enable back so the next download (ours or GX's) lands first time")
                return notes
        self.cooldown.hold(self.port, self.cooldown.after_ignored)
        raise CooldownError(self.cooldown.after_ignored,
                            f"the PLC acknowledged every frame but ignored the program write {retries + 1} times. "
                            f"Nothing was committed (no B sent); the old program is still in flash. Waiting "
                            f"{self.cooldown.after_ignored:.0f} s before the next try (or power-cycle the PLC)")

    def prime_write_enable(self):
        """Send an empty E7 760E / E8 760E pair. After a download landed, the clone's next start frame would be the
        ignored half of its write-enable toggle; this spends it, so the next real download lands first time.
        Writes nothing to program memory (it only forces M8118 on and off)."""
        for f in (fxlink.fx_frame(b"E7", WRITE_BRACKET), fxlink.fx_frame(b"E8", WRITE_BRACKET)):
            try:
                self._exchange(f, unsafe_ok=True)
            except Exception:
                pass

    def read_program_exact(self, addr, n):
        """E01 read of exactly n bytes at addr (no END logic). Returns b'' on failure."""
        out = bytearray()
        while len(out) < n:
            c = min(64, n - len(out))
            p = fxlink.fx_parse_reply(self._exchange(fxlink.fx_frame(b"E", f"01{addr + len(out):04X}{c:02X}".encode())))
            if p["kind"] != "data" or not p["data"]:
                break
            out += p["data"]
        return bytes(out)

    def set_run(self, run):
        """Remote RUN (force M8035 + M8036) / STOP (force M8037). Confirmed on the FX3U clone 2026-12-16.
        A forced RUN does not survive a power cycle: the RUN/STOP switch decides at power-up."""
        self._require_write()
        if run:
            self.force("M", 8035, True)
            self.force("M", 8036, True)
        else:
            self.force("M", 8037, True)
