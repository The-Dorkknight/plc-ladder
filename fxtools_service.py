"""FX Tools tab: Rosetta readback/decode, memory map scan, AD/DA live view and DA sweep, run as PLC Ladder jobs.

The tools themselves live in tools/ (fxwire.py, rosetta.py, fxscan.py) and also run from the command line or the
FX-Tools launchers. This module only connects them to the web app's job runner (one job at a time, its own serial
link, Stop button, lines streamed to the browser).
"""
import os
import sys
import tempfile

TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools")
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import fxscan  # noqa: E402
import fxwire  # noqa: E402
import rosetta  # noqa: E402

KINDS = ("rosetta", "fxmap", "fxadda", "fxsweep")
TITLES = {"rosetta": "Rosetta readback", "fxmap": "Map scan", "fxadda": "AD/DA live view", "fxsweep": "DA sweep"}


def program_text():
    return rosetta.program_text()


def decode_text(text, name=""):
    """Decode an uploaded file: tap log.jsonl, rosetta .json, or program hex."""
    ext = ".jsonl" if (name.endswith(".jsonl") or text.lstrip().startswith('{"t"')) else \
        ".json" if name.endswith(".json") else ".txt"
    with tempfile.NamedTemporaryFile("w", suffix=ext, delete=False, encoding="utf-8") as f:
        f.write(text)
    try:
        data, note = rosetta.load_capture(f.name)
    finally:
        os.unlink(f.name)
    if not data:
        return {"report": f"Nothing to decode ({note})."}
    res = rosetta.decode(data)
    source = f"{name or 'pasted text'} ({note})"
    base = rosetta.save_results(res, data, source)
    return {"report": rosetta.report_md(res, source), "saved": base + ".md"}


def run(kind, a, say, stop_event):
    """Run one FX Tools job. `say(text)` streams a line to the browser."""
    out = lambda *x, **k: say(" ".join(str(i) for i in x).rstrip("\r"))
    fxscan.say = out
    fxscan.STOP = rosetta.STOP = stop_event.is_set
    demo = bool(a.get("demo"))
    port = a.get("port") or ""
    say(f"{TITLES[kind]}  (rosetta {rosetta.__version__}, fxscan {fxscan.__version__})")
    if demo:
        say("DEMO: a pretend PLC with made-up addresses and encodings. It shows the tool working, nothing about the clone.")
    elif not port:
        raise SystemExit("choose the PLC's serial port first")
    clock_kw = {}
    if kind == "rosetta":
        link = fxwire.FxWire("demo", ser=fxwire.FakeFx(program=rosetta.demo_program())) if demo else fxwire.FxWire(port)
    else:
        if demo:
            link, clk = fxscan.demo_link()
            clock_kw = dict(clock=clk, sleep=clk.sleep)
        else:
            link = fxwire.FxWire(port)
    try:
        if not demo:
            say(f"{port} at 38400 7E1" + ("" if link.hello() else "  (no ACK to ENQ yet; trying anyway)"))
        if kind == "rosetta":
            say("Reading program memory from 805C (read-only) ...")
            n = [0]

            def progress(text, end="\n"):
                n[0] += 1
                if n[0] % 4 == 1:
                    out(text.strip())
            data = rosetta.readback(link, say=progress)
            say(f"Read {len(data)} bytes.")
            res = rosetta.decode(data)
            source = "DEMO" if demo else f"readback from {port}"
            base = rosetta.save_results(res, data, source)
            say(rosetta.report_md(res, source))
            say(f"Saved {base}.md and .json")
        elif kind == "fxmap":
            seconds = float(a.get("seconds") or 40)
            res = fxscan.cmd_map(link, seconds=seconds, **clock_kw)
            md = fxscan.map_md(res)
            say(md)
            say(f"Saved {fxscan.save('fxscan-map', res, md)}.md / .json")
        elif kind in ("fxadda", "fxsweep"):
            seconds = float(a.get("seconds") or (48 if kind == "fxsweep" else 120))
            sweep = None
            if kind == "fxsweep":
                sweep = int(str(a.get("register") or "D132").upper().lstrip("D"))
                say(f"Writing D{sweep} (the only write FX Tools does): 0, 250, 500, 750, 1000, every 8 s.")
            try:
                res = fxscan.cmd_adda(link, seconds=seconds, sweep=sweep, **clock_kw)
            finally:
                if sweep is not None:
                    link.write_d(sweep, 0)
                    say(f"D{sweep} set back to 0 (DA output to zero).")
            say("Registers that moved: " + (", ".join(f"{k} {v[0]}-{v[1]}" for k, v in res["moved"].items()) or "none"))
            say(res["note"])
            say(f"Saved {fxscan.save('fxscan-adda', res)}.json")
        if stop_event.is_set():
            say("Stopped.")
    finally:
        link.close()
