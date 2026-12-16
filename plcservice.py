"""plcservice - the live-PLC half of PLC Ladder: one serial session (monitor / force / write / read program) and one
background job (probe or tap). The web server calls into this; nothing here draws anything.

Every read is safe. Anything that changes the PLC (force, write D, RUN/STOP) is refused unless writing has been
enabled for the session. WORK IN PROGRESS, reverse-engineered; reads, forces, RUN/STOP and program download were
checked on a real FX3U clone on 2026-12-16 (see docs/PROTOCOL.md).
PolyForm Noncommercial 1.0.0. Required Notice: Copyright Matthew Armstrong
"""
import datetime
import os
import re
import threading
import time

import fxlink
import fxtools_service
import ladder
import plccore

# 38400 7E1 first: the FX3U clone answers there only (and GX Works2 connects to it at 38.4k). 9600 7E1 is the genuine
# Mitsubishi / SC-09 default.
SETTINGS = {"38400 7E1": (38400, 7, "E", 1), "9600 7E1": (9600, 7, "E", 1), "19200 7E1": (19200, 7, "E", 1),
            "57600 7E1": (57600, 7, "E", 1), "115200 7E1": (115200, 7, "E", 1), "9600 8N1": (9600, 8, "N", 1),
            "19200 8N1": (19200, 8, "N", 1)}
DEFAULT_SETTINGS = "38400 7E1"
BIT_KINDS = ("X", "Y", "M", "S", "T", "C")


def list_ports():
    """Serial ports, USB adapters first. 'active' is False for phantom legacy ports (ttyS with no real hardware,
    macOS bluetooth/debug ports) so the UI can hide them."""
    out = []
    for port, desc in fxlink.fx_list_serial_ports():
        name, active = os.path.basename(port), True
        if os.name == "posix":
            if name.startswith("ttyS"):
                try:
                    with open(f"/sys/class/tty/{name}/type") as f:
                        real = int(f.read().strip() or 0) != 0
                    active = real and os.path.exists(f"/sys/class/tty/{name}/device")
                except (OSError, ValueError):
                    active = False
            elif name.startswith("tty.") or any(x in name.lower() for x in ("bluetooth", "debug-console", "wlan")):
                active = False
        usb = name.startswith(("ttyUSB", "ttyACM")) or "usb" in (name + desc).lower()
        out.append(dict(port=port, desc=desc, active=active, usb=usb))
    out.sort(key=lambda p: (not p["usb"], not p["active"], p["port"]))
    return out


def parse_item(text):
    """'X10' -> ('X', 8)  (X/Y octal like GX);  'M100' -> ('M', 100);  'D5' -> ('D', 5);  'D8001' -> ('D8', 8001).
    Raises ValueError on rubbish."""
    t = (text or "").strip().upper()
    if len(t) < 2 or not t[1:].isdigit():
        raise ValueError(f"bad device {text!r}")
    k = t[0]
    if k == "D":
        n = int(t[1:])
        if n >= 8000:
            return ("D8", n)
        if n > 7999:
            raise ValueError("D out of range")
        return ("D", n)
    if k in BIT_KINDS:
        try:
            _kind, n = ladder.parse_device(t)
        except ladder.LadderError as e:
            raise ValueError(str(e))
        return (k, n)
    raise ValueError(f"bad device {text!r}")


class Session:
    """Owns the serial link. All link access is under one lock so the poller and API calls never interleave."""

    def __init__(self):
        self.lock = threading.RLock()
        self.client = None
        self._link = None
        self._sim = None
        self.allow_write = False
        self.watch = {}                 # label -> (kind, n)
        self.values = {}                # label -> "ON"/"off"/"123"/"?"
        self.status = "Not connected"
        self.running = None
        self.port = ""
        self.demo = False
        self.log_lines = []
        self.program = None             # {"lines": [...], "raw": "hex"}
        self.cooldown = plccore.WriteCooldown()
        self.sending = ""               # progress text while a download runs
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._thread.start()

    # -- logging (cursor based so the browser can ask "anything new since n?")
    def log(self, text):
        stamp = datetime.datetime.now().strftime("%H:%M:%S")
        self.log_lines.append(f"{stamp}  {text}")
        del self.log_lines[:-400]

    def state(self, since=0):
        if not self.lock.acquire(timeout=0.25):          # a download is holding the link: answer from what we have
            return dict(connected=self.client is not None, status=self.status, running=self.running, port=self.port,
                        demo=self.demo, allow_write=self.allow_write, values=dict(self.values),
                        log=self.log_lines[-200:], program=self.program, busy=True, sending=self.sending,
                        cooldown=round(self.cooldown_remaining(), 1), cooldown_total=self.cooldown.seconds)
        self.lock.release()
        with self.lock:
            return dict(connected=self.client is not None, status=self.status, running=self.running,
                        port=self.port, demo=self.demo, allow_write=self.allow_write,
                        values=dict(self.values), log=self.log_lines[-200:], program=self.program,
                        cooldown=round(self.cooldown.remaining(self.port), 1) if self.port and not self.demo else 0,
                        cooldown_total=self.cooldown.seconds, sending=self.sending)

    # -- connection
    def connect(self, port, settings, demo=False):
        cfg = SETTINGS.get(settings, SETTINGS[DEFAULT_SETTINGS])
        with self.lock:
            self._close()
            try:
                if demo:
                    if os.name != "posix":
                        raise fxlink.FxLinkError("demo mode needs Linux or macOS")
                    self._sim = fxlink.SimFxPlc(cls="both", accept_writes=True, expect=cfg).start()
                    self._link = self._sim.open(self._sim.path, cfg)
                    self.log("DEMO: connected to a simulated PLC (no hardware).")
                else:
                    if not port:
                        raise fxlink.FxLinkError("choose a serial port first")
                    self._link = fxlink.fx_open(port, cfg)
                    self.log(f"Opened {port} at {fxlink.fx_cfg_text(cfg)}")
                self.client = plccore.FxClient(self._link, allow_write=self.allow_write,
                                               port="demo" if demo else port, cooldown=self.cooldown)
                self.port, self.demo = ("demo" if demo else port), demo
                if not self.client.ping():
                    self.log("! No ACK to ENQ. Wrong port or settings? (Still connected - try again or use the Probe.)")
                try:
                    _w, desc = self.client.read_model()
                    self.running = self.client.is_running()
                    self.status = desc
                    self.log(f"Model: {desc};  PLC is {'RUNNING' if self.running else 'STOPPED'}")
                except Exception as e:
                    self.status = "connected (model unknown)"
                    self.running = None
                    self.log(f"! could not read model: {e}")
                return True
            except (fxlink.FxLinkError, OSError) as e:
                self.log(f"! could not connect: {e}")
                self._close()
                return False

    def disconnect(self):
        with self.lock:
            self._close()
            self.log("Disconnected.")

    def _close(self):
        self.client = None
        self.values = {}
        self.running = None
        self.status = "Not connected"
        self.port, self.demo = "", False
        for obj in (self._link, self._sim):
            if obj:
                try:
                    obj.close()
                except Exception:
                    pass
        self._link = self._sim = None

    # -- watching
    def set_watch(self, labels):
        with self.lock:
            new = {}
            for lab in labels:
                try:
                    new[lab.strip().upper()] = parse_item(lab)
                except ValueError as e:
                    self.log(f"! {e}")
            self.watch = new
            self.values = {k: v for k, v in self.values.items() if k in new}

    def _poll_loop(self):
        while not self._stop.is_set():
            time.sleep(0.4)
            with self.lock:
                if not self.client:
                    continue
                try:
                    self.running = self.client.is_running()
                except Exception:
                    self.running = None
                vals = {}
                for lab, (kind, n) in list(self.watch.items()):
                    try:
                        if kind == "D":
                            vals[lab] = str(self.client.read_d(n)[0])
                        elif kind == "D8":
                            vals[lab] = str(self.client.read_d(n, special=True)[0])
                        else:
                            vals[lab] = "ON" if self.client.read_bit(kind, n) else "off"
                    except Exception:
                        vals[lab] = "?"
                self.values = vals

    # -- writes (guarded)
    def set_allow_write(self, on):
        with self.lock:
            self.allow_write = bool(on)
            if self.client:
                self.client.allow_write = self.allow_write
            self.log("Writing ENABLED - be careful." if on else "Writing disabled (read-only).")

    def _need(self):
        if not self.client:
            raise plccore.PlcError("not connected")
        return self.client

    def write_d(self, label, value):
        with self.lock:
            kind, n = parse_item(label)
            if kind not in ("D", "D8"):
                raise plccore.PlcError("only D registers can be written")
            self._need().write_d(n, int(value), special=(kind == "D8"))
            self.log(f"Wrote {label.upper()} = {int(value)}")

    def force(self, label, on):
        with self.lock:
            kind, n = parse_item(label)
            if kind not in BIT_KINDS:
                raise plccore.PlcError("only bit devices (X Y M S T C) can be forced")
            self._need().force(kind, n, bool(on))
            self.log(f"Forced {label.upper()} {'ON' if on else 'OFF'}")

    def run_stop(self, run):
        with self.lock:
            self._need().set_run(bool(run))
            self.log("Sent RUN (forced M8035 + M8036)" if run else "Sent STOP (forced M8037)")

    def read_program(self, nbytes=256):
        with self.lock:
            prog = self._need().read_program(int(nbytes))
            self.program = dict(lines=fxlink.fx_disasm_program(prog), raw=prog.hex(" "))
            self.log(f"Read {len(prog)} program bytes.")
            return self.program

    def cooldown_remaining(self):
        return self.cooldown.remaining(self.port) if self.port and not self.demo else 0.0

    def send_program(self, data, base=plccore.PROGRAM_BASE):
        """Download compiled program bytes to the PLC, safely:
        - refuses (CooldownError, with seconds left) while a hold is active (set when the PLC ignored every retry);
        - the PLC must be STOPPED; the current program is backed up to a file first;
        - every chunk is read back before the commit (B) is sent, and ignored writes are retried after a pause, so a
          failed download never commits anything and the old program stays in flash. The FX3U clone ignores every
          second write bracket (its start frame toggles write-enable), so one quick retry is normal."""
        with self.lock:
            c = self._need()
            if not self.allow_write:
                raise plccore.PlcError("writing is disabled - enable it first")
            if not data or len(data) % 2 or data[-2:] != b"\x0f\x00":
                raise plccore.PlcError("program must be whole words and end with END (0F 00)")
            if len(data) > 0x2000:
                raise plccore.PlcError("program too large for this version")
            if not self.demo:
                self.cooldown.check(self.port)
            if c.is_running():
                raise plccore.PlcError("the PLC is RUNNING - put it in STOP first (switch on the unit, or Monitor > STOP)")
            old = c.read_program(max(len(data), 256), base)
            if not old:
                raise plccore.PlcError(f"could not read the existing program at 0x{base:04X} - refusing to overwrite blind")
            bdir = os.path.join(os.path.expanduser("~"), "PLCProbe", "backups")
            os.makedirs(bdir, exist_ok=True)
            bpath = os.path.join(bdir, "program_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S") + ".bin")
            with open(bpath, "wb") as f:
                f.write(old)
            self.log(f"Backed up existing program ({len(old)} bytes) to {bpath}")
            self.log(f"Writing {len(data)} bytes at 0x{base:04X}...")

            def progress(text):
                self.sending = text
                self.log(text)
            try:
                for n in c.write_program(data, base, progress=progress, ignore_cooldown=self.demo):
                    self.log("! " + n)
            except plccore.CooldownError as e:
                self.log(f"! {e}")
                raise
            except plccore.PlcError as e:
                self.log(f"! {e}")
                raise plccore.PlcError(f"{e}.  Backup of the old program: {bpath}")
            finally:
                self.sending = ""
            back = c.read_program(len(data), base)
            if back[:len(data)] == data:
                self.log("Program written, committed and verified by read-back.")
                self.program = dict(lines=fxlink.fx_disasm_program(back), raw=back.hex(" "))
                return dict(ok=True, backup=bpath, bytes=len(data), verified=True,
                            cooldown=self.cooldown.remaining(self.port))
            self.log("! Final read-back did NOT match although every chunk checked out. The backup is at "
                     f"{bpath}; send it back after the cooldown if needed.")
            raise plccore.PlcError(f"final read-back mismatch (backup kept at {bpath})")

    def close(self):
        self._stop.set()
        with self.lock:
            self._close()


class Job:
    """One background probe or tap. Lines are appended to .lines; the browser reads them with a cursor."""

    def __init__(self):
        self.kind = ""
        self.lines = []
        self.running = False
        self.outdir = ""
        self._tap = None
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def say(self, text=""):
        for ln in str(text).splitlines() or [""]:
            self.lines.append(ln)
        del self.lines[:-3000]

    def snapshot(self, since=0):
        found = None
        m = re.search(r"answers at (\d+) baud (\d)([ENO])(\d)", "\n".join(self.lines))
        if m:
            key = f"{m.group(1)} {m.group(2)}{m.group(3)}{m.group(4)}"
            found = key if key in SETTINGS else None
        return dict(kind=self.kind, running=self.running, outdir=self.outdir, found=found,
                    lines=self.lines[-600:], count=len(self.lines))

    def start(self, kind, a):
        with self._lock:
            if self.running:
                raise RuntimeError("a job is already running - stop it first")
            self.kind, self.lines, self.running = kind, [], True
        base = os.path.join(os.path.expanduser("~"), "PLCProbe")
        self.outdir = os.path.join(base, f"{kind}_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        self._stop.clear()
        if kind in fxtools_service.KINDS:
            self.outdir = os.path.join(fxtools_service.rosetta.OUTDIR, "results")
            target = lambda a: fxtools_service.run(kind, a, self.say, self._stop)
        else:
            target = self._run_probe if kind == "probe" else self._run_tap
        threading.Thread(target=self._guard, args=(target, a), daemon=True).start()

    def _guard(self, fn, a):
        try:
            fn(a)
        except SystemExit as e:
            self.say(f"! {e}")
        except Exception as e:
            self.say(f"! {type(e).__name__}: {e}")
        finally:
            self.running = False
            self.say("— finished —")

    def _run_probe(self, a):
        cfg = SETTINGS.get(a.get("settings"), SETTINGS[DEFAULT_SETTINGS])
        sim, open_fn, port = None, fxlink.fx_open, a.get("port") or ""
        if a.get("demo"):
            if os.name != "posix":
                raise SystemExit("demo needs Linux or macOS")
            sim = fxlink.SimFxPlc(cls="both").start()
            open_fn = lambda p, c: sim.open(sim.path, c)
            port = "demo"
            self.say("DEMO: probing a simulated PLC (no hardware).\n")
        elif not port:
            raise SystemExit("choose a serial port first")
        try:
            fxlink.fx_run_probe(port, cfg, search=bool(a.get("search", True)), sweep=bool(a.get("sweep", False)),
                                say=self.say, outdir=self.outdir, sweep_range=(0x0000, 0x2000), sweep_bytes=32,
                                open_fn=open_fn)
        finally:
            if sim:
                sim.close()
        self.say(f"\nResults saved in {self.outdir}")

    def _run_tap(self, a):
        cfg = SETTINGS.get(a.get("settings"), SETTINGS[DEFAULT_SETTINGS])
        gxcfg = SETTINGS.get(a.get("gx_settings") or "", cfg)   # blank = same as the PLC side (GX Works2 used 38.4k on the FX3U clone)
        sim = gx = plc = ev = None
        try:
            if a.get("demo"):
                if os.name != "posix":
                    raise SystemExit("demo needs Linux or macOS")
                sim = fxlink.SimFxPlc(accept_writes=True, expect=cfg).start()
                plc = sim.open(sim.path, cfg)
                gx = fxlink._PtyGxLink()
                ev = threading.Event()
                threading.Thread(target=fxlink.fx_demo_gx, args=(gx.path, cfg, ev), daemon=True).start()
                info, seconds = "DEMO tap", 6
                self.say("DEMO: a pretend GX talks to a simulated PLC through the tap.\n")
            else:
                if not a.get("plc"):
                    raise SystemExit("choose the PLC serial port first")
                if a.get("gx"):
                    gx = fxlink.fx_open(a["gx"], gxcfg)
                elif os.name == "posix":
                    gx = fxlink._PtyGxLink(os.path.join(os.path.expanduser("~"), "PLCProbe", "tap-gx"))
                    self.say(f"GX side = pseudo-terminal {gx.path} (point a VM / Wine serial port at it)")
                else:
                    raise SystemExit("give the GX-side COM port (make a com0com pair first)")
                plc = fxlink.fx_open(a["plc"], cfg)
                info, seconds = (f"GX {a.get('gx') or gx.path} at {fxlink.fx_cfg_text(gxcfg)}  PLC {a['plc']} at "
                                 f"{fxlink.fx_cfg_text(cfg)}"), None
            self._tap = fxlink.FxTap(gx, plc, self.outdir, self.say, block_writes=not a.get("pass_writes"), info=info)
            self._tap.run(seconds)
        finally:
            self._tap = None
            if ev:
                ev.set()
            for x in (gx, plc):
                if x:
                    try:
                        x.close()
                    except Exception:
                        pass
            if sim:
                sim.close()
        self.say(f"\nResults saved in {self.outdir}")

    def stop(self):
        self._stop.set()
        if self._tap:
            self._tap.stop()
