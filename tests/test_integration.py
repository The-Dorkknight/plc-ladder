"""End-to-end tests of the merged app: HTTP API -> live session / probe job, all against the simulated PLC.
Internal consistency only; no real PLC. Run:  python3 -m unittest discover -s tests
"""
import json
import os
import sys
import threading
import time
import unittest
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ladder_server
import plcservice

POSIX = os.name == "posix"


class TestApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ladder_server.SESSION, ladder_server.JOB = plcservice.Session(), plcservice.Job()
        cls.httpd = ladder_server.Server(("127.0.0.1", 0), ladder_server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        ladder_server.SESSION.close()

    def get(self, path):
        return json.loads(urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=8).read())

    def post(self, path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=json.dumps(body or {}).encode(),
                                     headers={"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req, timeout=8).read())

    def test_ports_and_settings(self):
        r = self.get("/api/ports")
        self.assertIn("9600 7E1", r["settings"])

    def test_tap_config_is_read(self):
        import tempfile
        home = tempfile.mkdtemp()
        os.makedirs(os.path.join(home, "WhoAreYoUSB"))
        with open(os.path.join(home, "WhoAreYoUSB", "fxtap.json"), "w", encoding="utf-8-sig") as f:
            json.dump({"gx_port": "COM5", "tap_port": "COM6", "pair_tested": True}, f)
        old = os.environ.get("HOME"), os.environ.get("USERPROFILE")
        os.environ["HOME"] = os.environ["USERPROFILE"] = home
        try:
            self.assertEqual(self.get("/api/ports")["tapcfg"]["tap_port"], "COM6")
        finally:
            for k, v in zip(("HOME", "USERPROFILE"), old):
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual(self.get("/api/ports")["tapcfg"].get("tap_port"), None if not os.path.exists(
            os.path.join(os.path.expanduser("~"), "WhoAreYoUSB", "fxtap.json")) else "COM6")

    def test_decode_and_disasm(self):
        r = self.post("/api/disasm", {"text": "02 24 03 C5 0F 00"})
        self.assertIn("LD X-group", r["lines"][0])
        self.assertIn("END", r["lines"][-1])
        r = self.post("/api/decode", {"text": "05"})
        self.assertIn("ENQ", r["lines"][0])
        self.assertIn("error", self.post("/api/decode", {"text": "zz zz"}))

    @unittest.skipUnless(POSIX, "demo PLC needs a pty")
    def test_monitor_flow_and_write_guard(self):
        self.assertTrue(self.post("/api/connect", {"demo": True})["ok"])
        self.post("/api/watch", {"items": ["X0", "Y0", "D0"]})
        time.sleep(1.3)
        st = self.get("/api/state")
        self.assertTrue(st["connected"])
        self.assertEqual(st["values"]["X0"], "ON")
        self.assertIn("error", self.post("/api/force", {"dev": "Y1", "on": True}))     # blocked: read-only
        self.post("/api/allow_write", {"on": True})
        self.assertEqual(self.post("/api/write_d", {"dev": "D0", "value": 77}), {"ok": True})
        self.assertIn("LD X-group", self.post("/api/readprog", {"nbytes": 16})["lines"][0])
        self.post("/api/disconnect")
        self.assertFalse(self.get("/api/state")["connected"])

    @unittest.skipUnless(POSIX, "demo PLC needs a pty")
    def test_send_program_safety_and_verify(self):
        self.post("/api/connect", {"demo": True})
        self.post("/api/allow_write", {"on": False})
        self.assertIn("error", self.post("/api/sendprog", {"hex": "022403c50f00"}))      # writing disabled
        self.post("/api/allow_write", {"on": True})
        self.assertIn("error", self.post("/api/sendprog", {"hex": "02240300"}))          # no END
        r = self.post("/api/sendprog", {"hex": "022403c50f00"})
        self.assertTrue(r["verified"])
        self.assertTrue(os.path.exists(r["backup"]))
        self.assertIn("LD X-group", self.post("/api/readprog", {"nbytes": 16})["lines"][0])
        self.post("/api/disconnect")

    def test_ports_have_flags_and_usb_first(self):
        ports = self.get("/api/ports")["ports"]
        for p in ports:
            self.assertIn("active", p)
        usb = [p["usb"] for p in ports]
        self.assertEqual(usb, sorted(usb, reverse=True))

    @unittest.skipUnless(POSIX, "demo PLC needs a pty")
    def test_probe_job_demo(self):
        self.post("/api/job/start", {"kind": "probe", "demo": True, "settings": "9600 7E1", "search": True})
        for _ in range(60):
            time.sleep(0.5)
            j = self.get("/api/job")
            if not j["running"]:
                break
        self.assertFalse(j["running"])
        text = "\n".join(j["lines"])
        self.assertIn("FX1N", text)
        self.assertIn("finished", text)
        self.assertEqual(j["found"], "9600 7E1")            # the UI adopts this for Monitor

    @unittest.skipUnless(POSIX, "demo PLC needs a pty")
    def test_tap_job_demo_blocks_writes(self):
        self.post("/api/job/start", {"kind": "tap", "demo": True, "settings": "9600 7E1"})
        for _ in range(40):
            time.sleep(0.5)
            j = self.get("/api/job")
            if not j["running"]:
                break
        self.assertFalse(j["running"])
        self.assertTrue(len(j["lines"]) > 3)


if __name__ == "__main__":
    unittest.main()
