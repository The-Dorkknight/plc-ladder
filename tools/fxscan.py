#!/usr/bin/env python3
"""fxscan - find things in a running FX3U clone without GX. Read-only unless you pass --set / --sweep-da.

  python3 tools/fxscan.py map    [--port P] [--seconds 30] [--ext 0000-0FFF]
        Watches the PLC's memory while the Rosetta program runs and reports what moves: words that count up
        (T12 +10/s, C11 +1/s), bits that blink (M8013, S31, T13, C12) and known values (D100 = 1234,
        D106 = H1F2E, T10 = 123 ...). From those it works out where T, C and S live.
  python3 tools/fxscan.py adda   [--port P] [--seconds 120] [--set D132=500] [--sweep-da D132]
        Live view of D8000-D8079 and D130-D133 while you turn the AD inputs; --set / --sweep-da drive the DA
        outputs through the Rosetta program's D132 -> D8033 and D133 -> D8034 (measure with a multimeter).
  python3 tools/fxscan.py demo   Runs both against a pretend PLC (proves the tool, says nothing about the clone).

PolyForm Noncommercial 1.0.0. Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
"""
import argparse
import datetime
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxwire  # noqa: E402

__version__ = "0.1.0-wip"
__build_date__ = "2026-12-16 18:10"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = os.path.join(ROOT, "rosetta", "results")

# what the Rosetta program makes happen in RUN
LIVE_WORDS = [("T12", 12, 10.0, "100 ms timer counting"), ("C11", 11, 1.0, "counter counting M8013 pulses")]
LIVE_BITS = [("M8013", 8013, "1 s clock (known: byte 01E1 bit 5)"), ("M8012", 8012, "100 ms clock"),
             ("S31", 31, "follows M8013"), ("T13", 13, "flasher timer contact"), ("T14", 14, "flasher timer contact"),
             ("C12", 12, "counter contact, on 0.5 s in 2 s")]
SIGNATURES = [("D100", 1234, 2), ("D106", 0x1F2E, 2), ("D104", 123456, 4), ("T10", 123, 2), ("T201", 45, 2),
              ("D107", 0x1F2E + 7, 2), ("D108", 0x1F2E + 4, 2)]


def say(*a, **k):
    print(*a, **k, flush=True)


STOP = lambda: False          # the web app replaces this with its Stop button


class Heart:
    """One-line life indication: '.' per read, and a timestamp line every 5 s."""

    def __init__(self, clock):
        self.clock, self.last, self.n = clock, clock(), 0

    def beat(self, what=""):
        self.n += 1
        if self.clock() - self.last > 5:
            self.last = self.clock()
            say(f"  ... alive, {self.n} reads so far {what}")


def read_region(link, space, start, end, heart, bad):
    out = {}
    for a in range(start, end, 64):
        if (space, a) in bad:
            continue
        n = min(64, end - a)
        try:
            d = link.read_basic(a, n) if space == "basic" else link.read_ext(a, n)
        except fxwire.FxError:
            bad.add((space, a))
            continue
        heart.beat()
        for i, b in enumerate(d):
            out[(space, a + i)] = b
    return out


def cmd_map(link, seconds=30, ext=None, clock=time.time, sleep=time.sleep):
    regions = [("basic", 0x0000, 0x1000)]
    if ext:
        regions.append(("ext",) + ext)
    heart, bad = Heart(clock), set()
    say(f"Pass 1: snapshot {' + '.join(f'{s} {a:04X}-{b - 1:04X}' for s, a, b in regions)} a few times ...")
    snaps = []
    t_end = clock() + max(6.0, seconds / 3)
    while (clock() < t_end or len(snaps) < 3) and not STOP():
        t = clock()
        m = {}
        for s, a, b in regions:
            m.update(read_region(link, s, a, b, heart, bad))
        snaps.append((t, m))
        say(f"  snapshot {len(snaps)} ({len(m)} bytes readable)")
    changing = sorted({k for _, m in snaps for k in m if len({mm.get(k) for _, mm in snaps}) > 1})
    say(f"  {len(changing)} bytes change. Unreadable 64-byte blocks: {len(bad)}")
    # pass 2: poll just the 64-byte blocks that change, fast, to measure rates and blink periods
    blocks = sorted({(s, a - a % 64) for s, a in changing})[:24]
    say(f"Pass 2: watching {len(blocks)} moving block(s) for {seconds:.0f} s ...")
    series = {(s, a + i): [] for s, a in blocks for i in range(64)}   # whole blocks: a word's high byte may not
                                                                     # have moved yet in pass 1
    t_end = clock() + seconds
    while clock() < t_end and not STOP():
        for s, a in blocks:
            try:
                d = link.read_basic(a, 64) if s == "basic" else link.read_ext(a, 64)
            except fxwire.FxError:
                continue
            heart.beat()
            t = clock()
            for i, b in enumerate(d):
                if (s, a + i) in series:
                    series[(s, a + i)].append((t, b))
        if not blocks:
            sleep(0.2)
    if not snaps:
        raise fxwire.FxError("stopped before the first snapshot")
    return analyse(snaps, series)


def analyse(snaps, series):
    res = dict(tool=f"fxscan {__version__}", when=datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
               counting_words=[], blinking_bits=[], signatures=[], guesses=[])
    # counting words: little-endian pairs at even addresses whose value rises
    keys = sorted(series)
    seen = set()
    for (s, a) in keys:
        if len({v for _, v in series[(s, a)]}) < 2:
            continue
        a0 = a - a % 2
        if (s, a0) in seen:
            continue
        seen.add((s, a0))
        lo, hi = series.get((s, a0), []), series.get((s, a0 + 1), [])
        if not lo:
            continue
        his = dict(hi)
        pts = [(t, v | (his.get(t, 0) << 8)) for t, v in lo]
        if len(pts) < 3:
            continue
        rises = sum(1 for x, y in zip(pts, pts[1:]) if y[1] > x[1])
        falls = sum(1 for x, y in zip(pts, pts[1:]) if y[1] < x[1])
        if rises >= 2 and falls <= 1 and pts[-1][1] > pts[0][1] and len({v for _, v in pts}) >= 3:
            dt = pts[-1][0] - pts[0][0]
            rate = (pts[-1][1] - pts[0][1]) / dt if dt else 0
            res["counting_words"].append(dict(space=s, addr=f"{a0:04X}", rate=round(rate, 2),
                                              first=pts[0][1], last=pts[-1][1]))
    in_words = {(w["space"], int(w["addr"], 16) + i) for w in res["counting_words"] for i in (0, 1)}
    for (s, a), pts in series.items():
        if (s, a) in in_words or len({v for _, v in pts}) > 4:
            continue                        # part of a counting word or a busy register, not a flag byte
        for bit in range(8):
            vals = [(t, v >> bit & 1) for t, v in pts]
            edges = [t for (t0, x), (t, y) in zip(vals, vals[1:]) if x != y]
            if len(edges) >= 2:
                dt = vals[-1][0] - vals[0][0]
                hz = round(len(edges) / 2 / dt, 2) if dt else 0
                on = sum(1 for _, x in vals if x) / len(vals)
                res["blinking_bits"].append(dict(space=s, addr=f"{a:04X}", bit=bit, hz=hz, duty=round(on, 2)))
    # known values anywhere in the snapshot
    last = snaps[-1][1] if snaps else {}
    for name, value, size in SIGNATURES:
        pat = value.to_bytes(size, "little")
        for (s, a) in sorted(last):
            if a % 2 == 0 and all(last.get((s, a + i)) == pat[i] for i in range(size)):
                res["signatures"].append(dict(name=name, value=value, space=s, addr=f"{a:04X}"))
    # guesses
    for w in res["counting_words"]:
        for name, n, rate, what in LIVE_WORDS:
            if rate * 0.5 <= w["rate"] <= rate * 1.6:
                base = int(w["addr"], 16) - 2 * n
                res["guesses"].append(f"{w['space']} {w['addr']} counts {w['rate']}/s -> {name} ({what}) if "
                                      f"{name[0]} values start at {base:04X} (2 bytes each)")
    for b in res["blinking_bits"]:
        lin = int(b["addr"], 16) * 8 + b["bit"]
        for name, n, what in LIVE_BITS:
            nn = n - 8000 if n >= 8000 else n
            base = lin - nn
            if base >= 0 and base % 256 == 0:
                known = " - matches the confirmed M8000 map" if n >= 8000 and b["space"] == "basic" and \
                    base // 8 == 0x01E0 else ""
                res["guesses"].append(f"{b['space']} byte {b['addr']} bit {b['bit']} blinks {b['hz']} Hz -> {name} "
                                      f"({what}) if {name[0] if n < 8000 else 'M8000'} bits start at byte "
                                      f"{base // 8:04X}{known}")
    for sg in res["signatures"]:
        n = int(sg["name"][1:])
        base = int(sg["addr"], 16) - 2 * n
        res["guesses"].append(f"{sg['space']} {sg['addr']} holds {sg['value']} -> {sg['name']} if {sg['name'][0]} "
                              f"words start at {base:04X}")
    return res


def map_md(res):
    out = ["# fxscan map", "", f"{res['tool']} · {res['when']}", "",
           "Guesses are lined up with what the Rosetta program does in RUN. A guess that several signals agree on "
           "(same base from two different devices) is strong; a lone guess is only a lead.", "",
           "## Guesses", ""] + [f"- {g}" for g in res["guesses"] or ["(none)"]]
    out += ["", "## Counting words", "", "| Space | Address | Rate /s | First | Last |", "|---|---|---|---|---|"]
    out += [f"| {w['space']} | {w['addr']} | {w['rate']} | {w['first']} | {w['last']} |" for w in res["counting_words"]]
    out += ["", "## Blinking bits", "", "| Space | Byte | Bit | Hz | On fraction |", "|---|---|---|---|---|"]
    out += [f"| {b['space']} | {b['addr']} | {b['bit']} | {b['hz']} | {b['duty']} |" for b in res["blinking_bits"]]
    out += ["", "## Known values found", "", "| Device | Value | Space | Address |", "|---|---|---|---|"]
    out += [f"| {s['name']} | {s['value']} | {s['space']} | {s['addr']} |" for s in res["signatures"]]
    return "\n".join(out) + "\n"


def cmd_adda(link, seconds=120, set_=None, sweep=None, clock=time.time, sleep=time.sleep):
    heart = Heart(clock)
    log = []
    if set_:
        for n, v in set_:
            link.write_d(n, v)
            say(f"D{n} = {v} written (Rosetta copies D132 -> D8033 = DA0, D133 -> D8034 = DA1)")
    steps = [0, 250, 500, 750, 1000]
    cmd_adda._step = None
    base = None
    t0 = clock()
    last_print = 0
    while clock() - t0 < seconds and not STOP():
        if sweep is not None:
            step = int((clock() - t0) // 8) % len(steps)
            if getattr(cmd_adda, "_step", None) != step:
                cmd_adda._step = step
                link.write_d(sweep, steps[step])
                say(f"  >> D{sweep} = {steps[step]}  (measure the DA output now; changes every 8 s)")
        spec = link.read_basic(0x0E00, 64) + link.read_basic(0x0E40, 64) + link.read_basic(0x0E80, 32)
        heart.beat()
        mine = link.read_ext(0x4000 + 2 * 130, 8)
        regs = {8000 + i: spec[2 * i] | spec[2 * i + 1] << 8 for i in range(80)}
        regs.update({130 + i: mine[2 * i] | mine[2 * i + 1] << 8 for i in range(4)})
        if base is None:
            base = dict(regs)
        log.append((round(clock() - t0, 2), regs))
        if clock() - last_print >= 1.0:
            last_print = clock()
            moving = [k for k in regs if k >= 8000 and k not in (8010, 8011, 8012) and regs[k] != base[k]]
            show = [8030, 8031, 8032, 8033, 8034] + [k for k in moving if k not in range(8030, 8035)][:6]
            say(f"{clock() - t0:6.1f}s  " + "  ".join(f"D{k}={regs[k]}" for k in show) +
                f"   | D130={regs[130]} D131={regs[131]} D132={regs[132]} D133={regs[133]}")
    if not log:
        raise fxwire.FxError("stopped before the first reading")
    moved = sorted(k for k in log[-1][1] if any(r[k] != log[0][1][k] for _, r in log))
    ranges = {k: (min(r[k] for _, r in log), max(r[k] for _, r in log)) for k in moved}
    return dict(tool=f"fxscan {__version__}", when=datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
                samples=len(log), moved={f"D{k}": v for k, v in ranges.items()},
                note="D8010-D8012 are scan times and always move. Registers that follow your hand on the AD input "
                     "are the AD channels; D130/D131 should follow D8030/D8031 if the vendor map is right.")


def save(name, res, md=None):
    os.makedirs(RESULTS, exist_ok=True)
    base = os.path.join(RESULTS, f"{name}-{datetime.datetime.now():%Y%m%d-%H%M%S}")
    with open(base + ".json", "w") as f:
        json.dump(res, f, indent=1)
    if md:
        with open(base + ".md", "w") as f:
            f.write(md)
    return base


# ------------------------------------------------------------------ demo PLC
class VClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        self.t += 0.02            # every exchange costs ~20 ms, like the real clone
        return self.t

    def sleep(self, s):
        self.t += s


def demo_tick(fx, t):
    """Pretend clone. The addresses are invented for the demo (they follow the public FX2N map)."""
    w = lambda mem, a, v, n=2: mem.__setitem__(slice(a, a + n), int(v).to_bytes(n, "little"))
    w(fx.mem, 0x0800 + 2 * 12, int(t * 10) % 30000)           # T12
    w(fx.mem, 0x0A00 + 2 * 11, int(t) % 30000)                # C11
    w(fx.mem, 0x0800 + 2 * 10, 123)                           # T10 done
    w(fx.mem, 0x0800 + 2 * 201, 45)                           # T201 done
    clk = int(t * 2) % 2 == 0                                 # M8013
    fx.mem[0x01E1] = (fx.mem[0x01E1] & ~0x20) | (0x20 if clk else 0)
    fx.mem[0x0003] = (fx.mem[0x0003] & ~0x80) | (0x80 if clk else 0)   # S31
    fx.mem[0x00C1] = (fx.mem[0x00C1] & ~0x20) | (0x20 if int(t * 2) % 2 else 0)  # T13
    w(fx.mem, 0x0E00 + 2 * 30, 2000 + int(300 * ((t % 10) / 10)))   # D8030 "turned by hand"
    w(fx.ext, 0x4000 + 2 * 100, 1234)
    w(fx.ext, 0x4000 + 2 * 106, 0x1F2E)
    w(fx.ext, 0x4000 + 2 * 104, 123456, 4)
    fx.ext[0x4000 + 260:0x4000 + 262] = fx.mem[0x0E00 + 60:0x0E00 + 62]   # D130 <- D8030


def demo_link():
    clk = VClock()
    fx = fxwire.FakeFx(tick=demo_tick, clock=clk)
    return fxwire.FxWire("demo", ser=fx, timeout=10), clk


# ------------------------------------------------------------------ cli
def parse_set(items):
    out = []
    for it in items or []:
        k, v = it.upper().split("=")
        out.append((int(k.lstrip("D")), int(v)))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    for name in ("map", "adda"):
        p = sub.add_parser(name)
        p.add_argument("--port")
        p.add_argument("--seconds", type=float, default=30 if name == "map" else 120)
        if name == "map":
            p.add_argument("--ext", help="also scan an E00 range, e.g. 0000-0FFF")
        else:
            p.add_argument("--set", action="append", help="write a D register first, e.g. --set D132=500")
            p.add_argument("--sweep-da", help="step this D register 0/250/500/750/1000 every 8 s, e.g. D132")
    sub.add_parser("demo")
    a = ap.parse_args(argv)
    say(f"fxscan {__version__} (built {__build_date__})")
    if a.cmd == "demo":
        link, clk = demo_link()
        res = cmd_map(link, seconds=12, clock=clk, sleep=clk.sleep)
        say(map_md(res))
        res2 = cmd_adda(link, seconds=12, clock=clk, sleep=clk.sleep)
        say(json.dumps(res2["moved"]))
        return 0
    if a.cmd not in ("map", "adda"):
        ap.print_help()
        return 0
    port = a.port or first_port()
    if not port:
        sys.exit("no USB serial adapter found; give --port /dev/ttyUSB0 or --port COM3")
    link = fxwire.FxWire(port)
    say(f"PLC on {port} at 38400 7E1. Put it in RUN with the Rosetta program loaded.")
    try:
        if a.cmd == "map":
            ext = None
            if a.ext:
                s, e = a.ext.split("-")
                ext = (int(s, 16), int(e, 16) + 1)
            res = cmd_map(link, a.seconds, ext)
            md = map_md(res)
            say(md)
            say(f"Saved {save('fxscan-map', res, md)}.md / .json")
        else:
            sweep = int(a.sweep_da.upper().lstrip("D")) if a.sweep_da else None
            if (a.set or sweep is not None):
                say("Writing D registers (the only write this tool does). Ctrl+C now if the DA outputs drive "
                    "anything that must not move.")
                time.sleep(3)
            res = cmd_adda(link, a.seconds, parse_set(a.set), sweep)
            say(json.dumps(res, indent=1))
            say(f"Saved {save('fxscan-adda', res)}.json")
    except KeyboardInterrupt:
        say("stopped")
    finally:
        link.close()
    return 0


def first_port():
    try:
        from serial.tools import list_ports
    except ImportError:
        sys.exit("pyserial missing: pip install pyserial")
    ports = [p.device for p in list_ports.comports() if p.vid]
    return ports[0] if ports else None


if __name__ == "__main__":
    sys.exit(main())
