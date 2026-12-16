#!/usr/bin/env python3
"""PLC Probe - a small standalone debugging tool for the Mitsubishi FX programming-port protocol.

Split out of Who are yoUSB? and PLC Panel for when you need to dig into the wire protocol itself:

  probe   - find the serial settings a PLC answers at, run read-only fingerprint tests, optionally sweep memory
  decode  - turn captured programming-port bytes (hex, or a tap/probe log.jsonl) into plain English
  disasm  - disassemble program-memory bytes into LD/OUT/END... steps (clone opcode scheme; device type only)
  tap     - sit between GX Developer and the PLC, pass the bytes through and record + decode both directions

Everything the probe sends is read-only. The tap blocks anything that would change the PLC unless you pass
--pass-writes. All of it is reverse-engineered; the probe and the download sequence were checked on a real FX3U
clone on 2026-12-16 (38400 7E1). The tap reads a download back after GX commits it and says whether it landed.

PolyForm Noncommercial 1.0.0 - free for non-commercial use, with credit. No warranty.

Run with no arguments for a small window, or use a subcommand above.
"""
import argparse
import datetime
import os
import sys
import threading

import fxlink

__version__ = "0.5.0-wip"
__build_date__ = "2026-12-16 18:30"

SETTINGS = {"38400 7E1": (38400, 7, "E", 1), "9600 7E1": (9600, 7, "E", 1), "19200 7E1": (19200, 7, "E", 1),
            "57600 7E1": (57600, 7, "E", 1), "115200 7E1": (115200, 7, "E", 1), "9600 8N1": (9600, 8, "N", 1),
            "19200 8N1": (19200, 8, "N", 1)}   # 38400 7E1 first: the FX3U clone answers only there


def _out_dir(given, prefix):
    if given:
        return given
    base = os.path.join(os.path.expanduser("~"), "PLCProbe")
    return os.path.join(base, prefix + "_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))


# ---------------------------------------------------------------- probe
def cmd_probe(a):
    cfg = SETTINGS.get(a.settings, (9600, 7, "E", 1))
    out = _out_dir(a.out, "probe")
    sim = None
    open_fn = fxlink.fx_open
    if a.demo:
        if os.name != "posix":
            sys.exit("--demo needs Linux or macOS (pseudo-terminals).")
        sim = fxlink.SimFxPlc(cls="both").start()
        open_fn = lambda port, c: sim.open(sim.path, c)
        print("DEMO: probing a simulated PLC (no hardware).\n")
    elif not a.port:
        sys.exit("give --port (e.g. --port COM3 or --port /dev/ttyUSB0), or --demo")
    try:
        fxlink.fx_run_probe(a.port or "demo", cfg, search=not a.no_search, sweep=a.sweep, say=print, outdir=out,
                            sweep_range=(a.sweep_start, a.sweep_end), sweep_bytes=a.sweep_bytes, open_fn=open_fn)
    finally:
        if sim:
            sim.close()
    print(f"\nResults in {out}")


# ---------------------------------------------------------------- decode / disasm
def _load(a):
    if a.hex:
        return fxlink.fx_load_bytes(a.hex)
    if not a.file:
        sys.exit("give a file or --hex \"02 30 ...\"")
    raw = open(a.file, "rb").read()
    if raw.lstrip().startswith(b"{"):
        return raw  # a json log; handled by caller
    try:
        return fxlink.fx_load_bytes(raw.decode("ascii"))
    except (UnicodeDecodeError, ValueError):
        return raw


def cmd_decode(a):
    import json
    data = _load(a)
    if isinstance(data, (bytes, bytearray)) and data[:1] == b"{":
        for line in data.decode("utf-8", "replace").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            blob = bytes.fromhex(r["hex"]) if r.get("hex") else b""
            print(f"{r.get('t', 0):8.3f}s {r.get('dir', '').upper()}  {r.get('note', '')}")
            for d in (fxlink.fx_decode_stream(blob) if blob else ["(nothing)"]):
                print("           " + d)
        return
    print("\n".join(fxlink.fx_decode_stream(data)))


def cmd_disasm(a):
    data = _load(a)
    if isinstance(data, (bytes, bytearray)) and data[:1] == b"{":
        sys.exit("disasm needs raw program bytes (hex), not a json log")
    print("\n".join(fxlink.fx_disasm_program(data)) or "(no program bytes)")


# ---------------------------------------------------------------- tap
def cmd_tap(a):
    cfg = SETTINGS.get(a.settings, (9600, 7, "E", 1))
    out = _out_dir(a.out, "tap")
    sim = gx = plc = demo_ev = None
    try:
        if a.demo:
            if os.name != "posix":
                sys.exit("--demo needs Linux or macOS.")
            sim = fxlink.SimFxPlc(accept_writes=True, expect=cfg).start()
            plc = sim.open(sim.path, cfg)
            gx = fxlink._PtyGxLink()
            demo_ev = threading.Event()
            threading.Thread(target=fxlink.fx_demo_gx, args=(gx.path, cfg, demo_ev), daemon=True).start()
            print("DEMO: a pretend GX talks to a simulated PLC through the tap.\n")
            info = "DEMO tap"
        else:
            if not a.plc:
                sys.exit("give the PLC port (--plc COM3 / --plc /dev/ttyUSB0), or --demo")
            if not a.gx:
                if os.name == "posix":
                    gx = fxlink._PtyGxLink(os.path.join(os.path.expanduser("~"), "PLCProbe", "tap-gx"))
                    print(f"GX side = pseudo-terminal {gx.path} (point a VM / Wine serial port at it)")
                else:
                    sys.exit("give --gx COMxx (the PC-side port GX uses; make a com0com pair first)")
            else:
                gx = fxlink.fx_open(a.gx, cfg)
            plc = fxlink.fx_open(a.plc, cfg)
            info = f"GX {a.gx or gx.path}  PLC {a.plc} at {fxlink.fx_cfg_text(cfg)}"
        tap = fxlink.FxTap(gx, plc, out, print, block_writes=not a.pass_writes, info=info)
        print("Press Ctrl+C to stop.\n")
        try:
            tap.run(a.seconds or (6 if a.demo else None))
        except KeyboardInterrupt:
            tap.close()
    finally:
        if demo_ev:
            demo_ev.set()
        for x in (gx, plc):
            if x:
                x.close()
        if sim:
            sim.close()
    print(f"\nResults in {out}")


# ---------------------------------------------------------------- window
def run_gui():
    try:
        import tkinter as tk
        from tkinter import ttk, scrolledtext
    except ImportError:
        sys.exit("The window needs tkinter. Windows: Python from python.org. Linux: sudo apt install python3-tk")
    import queue
    root = tk.Tk()
    root.title(f"PLC Probe v{__version__} (built {__build_date__})")
    root.geometry("820x560")
    tk.Label(root, text="WORK IN PROGRESS - read-only probe + protocol decoder. Reverse-engineered, untested on "
             "real hardware.", bg="#33406a", fg="white", anchor="w", padx=8).pack(fill="x")
    bar = ttk.Frame(root, padding=6)
    bar.pack(fill="x")
    ttk.Label(bar, text="Port").pack(side="left")
    port_var = tk.StringVar()
    ports = [p for p, _ in fxlink.fx_list_serial_ports()]
    ttk.Combobox(bar, textvariable=port_var, values=ports, width=16).pack(side="left", padx=4)
    if ports:
        port_var.set(ports[0])
    set_var = tk.StringVar(value="38400 7E1")
    ttk.Combobox(bar, textvariable=set_var, values=list(SETTINGS), width=10).pack(side="left", padx=4)
    demo_var = tk.BooleanVar(value=False)
    if os.name == "posix":
        ttk.Checkbutton(bar, text="Demo", variable=demo_var).pack(side="left", padx=4)
    txt = scrolledtext.ScrolledText(root, font=("Consolas" if os.name == "nt" else "DejaVu Sans Mono", 9))
    txt.pack(fill="both", expand=True, padx=8, pady=8)
    q = queue.Queue()

    def say(line):
        q.put(line)

    def drain():
        try:
            while True:
                txt.insert("end", q.get_nowait() + "\n")
                txt.see("end")
        except queue.Empty:
            pass
        root.after(120, drain)

    def do_probe():
        def work():
            sim = None
            open_fn = fxlink.fx_open
            try:
                if demo_var.get():
                    sim = fxlink.SimFxPlc(cls="both").start()
                    open_fn = lambda p, c: sim.open(sim.path, c)
                elif not port_var.get():
                    say("! pick a port or tick Demo")
                    return
                out = _out_dir(None, "probe")
                fxlink.fx_run_probe(port_var.get() or "demo", SETTINGS[set_var.get()], search=True, sweep=False,
                                    say=say, outdir=out, open_fn=open_fn)
                say(f"\nResults in {out}")
            except Exception as e:
                say(f"! {type(e).__name__}: {e}")
            finally:
                if sim:
                    sim.close()
        threading.Thread(target=work, daemon=True).start()

    ttk.Button(bar, text="Probe", command=do_probe).pack(side="left", padx=6)
    say("PLC Probe. Pick a port (or tick Demo on Linux) and press Probe for a read-only scan.")
    say("For the GX<->PLC tap, run:  python3 plcprobe.py tap --plc <port>   (or --demo)\n")
    root.after(120, drain)
    root.mainloop()


def main():
    ap = argparse.ArgumentParser(description="PLC Probe - FX programming-port debugging (probe/decode/disasm/tap)")
    ap.add_argument("--version", action="store_true")
    sp = ap.add_subparsers(dest="cmd")

    p = sp.add_parser("probe", help="find settings + read-only fingerprint tests (+ optional memory sweep)")
    p.add_argument("--port")
    p.add_argument("--settings", default="38400 7E1", choices=list(SETTINGS))
    p.add_argument("--no-search", action="store_true", help="only try --settings, don't search")
    p.add_argument("--sweep", action="store_true", help="read across a memory range and log what answers")
    p.add_argument("--sweep-start", type=lambda x: int(x, 0), default=0x0000)
    p.add_argument("--sweep-end", type=lambda x: int(x, 0), default=0x2000)
    p.add_argument("--sweep-bytes", type=int, default=32)
    p.add_argument("--out")
    p.add_argument("--demo", action="store_true", help="probe a simulated PLC (no hardware; Linux/macOS)")
    p.set_defaults(fn=cmd_probe)

    p = sp.add_parser("decode", help="decode programming-port bytes (hex text or a log.jsonl)")
    p.add_argument("file", nargs="?")
    p.add_argument("--hex")
    p.set_defaults(fn=cmd_decode)

    p = sp.add_parser("disasm", help="disassemble program-memory bytes (LD/OUT/END...)")
    p.add_argument("file", nargs="?")
    p.add_argument("--hex")
    p.set_defaults(fn=cmd_disasm)

    p = sp.add_parser("tap", help="sit between GX Developer and the PLC and record + decode traffic")
    p.add_argument("--plc", help="the real PLC port")
    p.add_argument("--gx", help="the port GX uses (com0com pair end on Windows; default: a pty on Linux/macOS)")
    p.add_argument("--settings", default="38400 7E1", choices=list(SETTINGS))
    p.add_argument("--pass-writes", action="store_true", help="forward writes/forces/downloads too (default: block)")
    p.add_argument("--seconds", type=float)
    p.add_argument("--out")
    p.add_argument("--demo", action="store_true", help="pretend GX + simulated PLC (Linux/macOS)")
    p.set_defaults(fn=cmd_tap)

    a = ap.parse_args()
    if a.version:
        print(f"PLC Probe {__version__} (built {__build_date__})")
        return
    if not a.cmd:
        run_gui()
        return
    a.fn(a)


if __name__ == "__main__":
    main()
