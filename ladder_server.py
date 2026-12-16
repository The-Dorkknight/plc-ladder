#!/usr/bin/env python3
"""PLC Ladder - a local web app: draw ladder logic, compile it to Mitsubishi FX program bytes, watch and control a
live (clone) PLC, and debug the wire protocol. The Ladder editor is the main program; Monitor (was PLC Panel) and
Probe (was PLC Probe) are tabs inside it.

Runs a small web server on your own computer (no internet, no cloud) and opens the app in your browser.

WORK IN PROGRESS, reverse-engineered. Reads, forces, RUN/STOP and program download were checked on a real FX3U clone
(2026-12-16); compiled bytes beyond simple contacts/coils are still unverified. PolyForm Noncommercial 1.0.0 - free for non-commercial use,
with credit. No warranty.

Run:  python3 ladder_server.py        (opens http://127.0.0.1:8733 in your browser)
      python3 ladder_server.py --no-browser --port 8733
"""
import argparse
import http.server
import json
import os
import socketserver
import sys
import threading
import urllib.parse
import webbrowser

import fxlink
import fxtools_service
import ladder
import plcservice

__version__ = "0.5.0-wip"
__build_date__ = "2026-12-16 18:30"

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


SESSION = None
JOB = None


def _tap_config():
    """The virtual COM pair made by windows/Setup-FxTap.ps1 (empty dict when there is none)."""
    try:
        with open(os.path.join(os.path.expanduser("~"), "WhoAreYoUSB", "fxtap.json"), encoding="utf-8-sig") as f:
            c = json.load(f)
        return {k: c.get(k) for k in ("gx_port", "tap_port", "pair_tested")}
    except (OSError, ValueError):
        return {}


def _decode_text(text):
    """Hex bytes or a tap/probe log.jsonl -> readable lines."""
    text = (text or "").strip()
    if not text:
        return ["(nothing to decode)"]
    if text.startswith("{"):
        out = []
        for line in text.splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            blob = bytes.fromhex(r["hex"]) if r.get("hex") else b""
            out.append(f"{r.get('t', 0):8.3f}s {str(r.get('dir', '')).upper()}  {r.get('note', '')}")
            out += ["           " + d for d in (fxlink.fx_decode_stream(blob) if blob else ["(nothing)"])]
        return out
    try:
        data = fxlink.fx_load_bytes(text)
    except SystemExit:
        raise ValueError("could not read that as hex bytes, e.g.  02 30 31 30 46 36 30 34 03 37 34")
    return fxlink.fx_decode_stream(data)


def _disasm_text(text):
    try:
        data = fxlink.fx_load_bytes((text or "").strip())
    except SystemExit:
        raise ValueError("could not read that as hex bytes, e.g.  02 24 03 C5 0F 00")
    return fxlink.fx_disasm_program(data) or ["(no program bytes)"]


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=WEB, **kw)

    def log_message(self, *a):
        pass  # quiet

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _query(self):
        q = urllib.parse.urlparse(self.path)
        return q.path, {k: v[0] for k, v in urllib.parse.parse_qs(q.query).items()}

    def do_GET(self):
        path, q = self._query()
        if path in ("/", ""):
            self.path = "/index.html"
            return super().do_GET()
        if path == "/api/version":
            return self._json({"version": __version__, "build": __build_date__})
        if path == "/api/ports":
            return self._json({"ports": plcservice.list_ports(),
                               "settings": list(plcservice.SETTINGS), "posix": os.name == "posix",
                               "tapcfg": _tap_config()})
        if path == "/api/cooldown":
            return self._json({"cooldown": round(SESSION.cooldown_remaining(), 1), "total": SESSION.cooldown.seconds})
        if path == "/api/state":
            return self._json(SESSION.state(int(q.get("since", 0) or 0)))
        if path == "/api/rosetta/program":
            return self._json({"text": fxtools_service.program_text()})
        if path == "/api/job":
            return self._json(JOB.snapshot(int(q.get("since", 0) or 0)))
        return super().do_GET()

    def do_POST(self):
        path, _ = self._query()
        try:
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(n) or b"{}")
        except (ValueError, TypeError):
            return self._json({"error": "bad JSON"}, 400)
        try:
            return self._json(self._route(path, body))
        except plcservice.plccore.CooldownError as e:     # the UI turns this into a countdown prompt
            return self._json({"error": str(e), "cooldown": round(e.remaining, 1)})
        except (plcservice.plccore.PlcError, fxlink.FxLinkError, ValueError, RuntimeError, OSError) as e:
            return self._json({"error": str(e)})
        except Exception as e:                       # never crash the server on a bad request
            return self._json({"error": f"{type(e).__name__}: {e}"})

    def _route(self, path, b):
        if path == "/api/compile":
            return ladder.compile_ladder(b)
        if path == "/api/connect":
            ok = SESSION.connect(b.get("port", ""), b.get("settings", plcservice.DEFAULT_SETTINGS), bool(b.get("demo")))
            return {"ok": ok}
        if path == "/api/disconnect":
            SESSION.disconnect()
            return {"ok": True}
        if path == "/api/watch":
            SESSION.set_watch(b.get("items", []))
            return {"ok": True}
        if path == "/api/allow_write":
            SESSION.set_allow_write(b.get("on"))
            return {"ok": True}
        if path == "/api/write_d":
            SESSION.write_d(b["dev"], b["value"])
            return {"ok": True}
        if path == "/api/force":
            SESSION.force(b["dev"], b.get("on"))
            return {"ok": True}
        if path == "/api/runstop":
            SESSION.run_stop(b.get("run"))
            return {"ok": True}
        if path == "/api/sendprog":
            data = bytes.fromhex(b.get("hex", ""))
            return SESSION.send_program(data)
        if path == "/api/readprog":
            return SESSION.read_program(b.get("nbytes", 256))
        if path == "/api/job/start":
            if SESSION.client:
                SESSION.disconnect()               # the serial port can only be open once
            JOB.start(b.get("kind", "probe"), b)
            return {"ok": True}
        if path == "/api/job/stop":
            JOB.stop()
            return {"ok": True}
        if path == "/api/rosetta/decode":
            return fxtools_service.decode_text(b.get("text") or "", b.get("name") or "")
        if path == "/api/decode":
            return {"lines": _decode_text(b.get("text"))}
        if path == "/api/disasm":
            return {"lines": _disasm_text(b.get("text"))}
        return {"error": "unknown endpoint"}


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


def serve(port, open_browser=True):
    global SESSION, JOB
    SESSION, JOB = plcservice.Session(), plcservice.Job()
    for p in range(port, port + 20):
        try:
            httpd = Server(("127.0.0.1", p), Handler)
            break
        except OSError:
            continue
    else:
        sys.exit(f"Could not bind a port in {port}..{port + 20}")
    url = f"http://127.0.0.1:{p}"
    print(f"PLC Ladder v{__version__} (built {__build_date__})")
    print(f"Open {url} in your browser.  Press Ctrl+C to stop.")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
        httpd.shutdown()
    finally:
        SESSION.close()


def main():
    ap = argparse.ArgumentParser(description="PLC Ladder - draw ladder logic, compile to FX program bytes (web app)")
    ap.add_argument("--port", type=int, default=8733)
    ap.add_argument("--no-browser", action="store_true", help="don't open a browser automatically")
    ap.add_argument("--version", action="store_true")
    a = ap.parse_args()
    if a.version:
        print(f"PLC Ladder {__version__} (built {__build_date__})")
        return
    serve(a.port, open_browser=not a.no_browser)


if __name__ == "__main__":
    main()
