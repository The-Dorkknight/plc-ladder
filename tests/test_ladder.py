"""Tests for the ladder compiler and the local server. Internal consistency only — no real PLC involved.

Run:  python3 -m unittest discover -s tests
"""
import json
import os
import sys
import threading
import unittest
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ladder
import ladder_server


def rung(groups, outputs):
    return {"groups": groups, "outputs": outputs}


def no(dev):
    return {"t": "no", "dev": dev}


class TestCompile(unittest.TestCase):
    def test_captured_sample(self):
        # the one real program we have: LD X2 / OUT Y3 / END  == 02 24 03 C5 0F 00
        m = {"rungs": [rung([{"parallel": [no("X2")]}], [{"t": "out", "dev": "Y3"}])]}
        r = ladder.compile_ladder(m)
        self.assertEqual(r["il"], ["LD X2", "OUT Y3", "END"])
        self.assertEqual(r["words"], ["2402", "C503", "000F"])
        self.assertEqual(r["bytes"].replace(" ", ""), "022403c50f00")
        self.assertEqual(r["errors"], [])

    def test_series_and_parallel(self):
        # (X0 OR X1) AND /X2 -> OUT Y0
        m = {"rungs": [rung([{"parallel": [no("X0"), no("X1")]},
                             {"parallel": [{"t": "nc", "dev": "X2"}]}], [{"t": "out", "dev": "Y0"}])]}
        r = ladder.compile_ladder(m)
        self.assertEqual(r["il"], ["LD X0", "OR X1", "ANI X2", "OUT Y0", "END"])

    def test_two_parallel_blocks_use_anb(self):
        m = {"rungs": [rung([{"parallel": [no("X0"), no("X1")]},
                             {"parallel": [no("X2"), no("X3")]}], [{"t": "out", "dev": "Y0"}])]}
        r = ladder.compile_ladder(m)
        self.assertIn("ANB", r["il"])

    def test_set_rst(self):
        m = {"rungs": [rung([{"parallel": [no("X0")]}],
                            [{"t": "set", "dev": "M5"}, {"t": "rst", "dev": "M6"}])]}
        r = ladder.compile_ladder(m)
        self.assertEqual(r["il"], ["LD X0", "SET M5", "RST M6", "END"])
        self.assertEqual(r["words"][1], "D805")   # SET M5: op D, M nibble 8, number 05

    def test_octal_xy(self):
        self.assertEqual(ladder.device_word("LD", "X10"), 0x2408)   # X10 octal = 8
        self.assertEqual(ladder.device_word("OUT", "Y17"), 0xC50F)  # Y17 octal = 15

    def test_m_block_nibble_steps(self):
        self.assertEqual(ladder.device_word("OUT", "M0"), 0xC800)
        self.assertEqual(ladder.device_word("OUT", "M256"), 0xC900)   # next block -> nibble 9

    def test_errors_do_not_raise(self):
        m = {"rungs": [rung([{"parallel": [no("Q9")]}], [{"t": "out", "dev": "Y0"}]),
                       rung([{"parallel": [no("X0")]}], [])]}
        r = ladder.compile_ladder(m)
        self.assertEqual(len(r["errors"]), 2)
        self.assertTrue(r["il"][-1] == "END")      # still produces a program for the good parts

    def test_empty(self):
        r = ladder.compile_ladder({"rungs": []})
        self.assertEqual(r["il"], ["END"])
        self.assertEqual(r["bytes"].replace(" ", ""), "0f00")


class TestNewElements(unittest.TestCase):
    def test_timer_and_counter(self):
        m = {"rungs": [rung([{"parallel": [no("X0")]}], [{"t": "timer", "dev": "T0", "preset": "K50"}]),
                       rung([{"parallel": [no("X1")]}], [{"t": "counter", "dev": "C0", "preset": "K5"}])]}
        r = ladder.compile_ladder(m)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["il"], ["LD X0", "OUT T0 K50", "LD X1", "OUT C0 K5", "END"])
        self.assertEqual(r["words"], ["2400", "C600", "8032", "2401", "CE00", "8005", "000F"])
        self.assertTrue(r["warnings"])                      # flagged as a best guess

    def test_timer_needs_t_device(self):
        m = {"rungs": [rung([{"parallel": [no("X0")]}], [{"t": "timer", "dev": "M0", "preset": "K5"}])]}
        self.assertTrue(ladder.compile_ladder(m)["errors"])

    def test_fnc_opcode_formula(self):
        # 2*FNC+16 reproduces the clone firmware's table
        for name, word in (("CMP", 0x24), ("MOV", 0x28), ("ADD", 0x38), ("SUB", 0x3A), ("MUL", 0x3C),
                           ("DIV", 0x3E), ("INC", 0x40), ("BMOV", 0x2E), ("FMOV", 0x30), ("XCH", 0x32)):
            self.assertEqual(2 * ladder.FNC[name][0] + 16, word, name)

    def test_mov_compiles(self):
        m = {"rungs": [rung([{"parallel": [no("X0")]}], [{"t": "fnc", "op": "MOV", "args": ["K10", "D0"]}])]}
        r = ladder.compile_ladder(m)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["il"][:2], ["LD X0", "MOV K10 D0"])
        self.assertEqual(r["words"][1:4], ["0028", "800A", "8600"])

    def test_fnc_operand_count(self):
        m = {"rungs": [rung([{"parallel": [no("X0")]}], [{"t": "fnc", "op": "ADD", "args": ["K1"]}])]}
        self.assertTrue(ladder.compile_ladder(m)["errors"])

    def test_unterminated_rung_is_reported(self):
        r = ladder.compile_ladder({"rungs": [rung([{"parallel": [no("X0")]}], [])]})
        self.assertTrue(any("not terminated" in e for e in r["errors"]))

    def test_mixed_program_keeps_sample_prefix(self):
        m = {"rungs": [rung([{"parallel": [no("X2")]}], [{"t": "out", "dev": "Y3"}]),
                       rung([{"parallel": [no("X0")]}], [{"t": "timer", "dev": "T0", "preset": "K1"}])]}
        self.assertTrue(ladder.compile_ladder(m)["bytes"].replace(" ", "").startswith("022403c5"))


class TestFlasher(unittest.TestCase):
    def test_flasher_words_and_spans(self):
        m = {"rungs": [rung([{"parallel": [{"t": "nc", "dev": "T1"}]}], [{"t": "timer", "dev": "T0", "preset": "K5"}]),
                       rung([{"parallel": [no("T0")]}], [{"t": "timer", "dev": "T1", "preset": "K5"}]),
                       rung([{"parallel": [no("T0")]}], [{"t": "out", "dev": "Y0"}])]}
        r = ladder.compile_ladder(m)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["il"], ["LDI T1", "OUT T0 K5", "LD T0", "OUT T1 K5", "LD T0", "OUT Y0", "END"])
        self.assertEqual(r["words"], ["3601", "C600", "8005", "2600", "C601", "8005", "2600", "C500", "000F"])
        self.assertEqual(sum(r["spans"]), len(r["words"]))
        self.assertEqual(len(r["spans"]), len(r["il"]))

    def test_special_relay_m8013(self):
        r = ladder.compile_ladder({"rungs": [rung([{"parallel": [no("M8013")]}], [{"t": "out", "dev": "Y0"}])]})
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["words"], ["2F0D", "C500", "000F"])


class TestServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import socketserver
        socketserver.TCPServer.allow_reuse_address = True
        ladder_server.SESSION, ladder_server.JOB = None, None
        cls.httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), ladder_server.Handler)
        cls.port = cls.httpd.server_address[1]
        cls.t = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.t.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def _post(self, model):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/compile",
                                     data=json.dumps(model).encode(),
                                     headers={"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req, timeout=5).read())

    def test_version_endpoint(self):
        r = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/version", timeout=5).read())
        self.assertIn("version", r)

    def test_index_served(self):
        html = urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=5).read().decode()
        self.assertIn("PLC Ladder", html)

    def test_compile_endpoint(self):
        r = self._post({"rungs": [rung([{"parallel": [no("X2")]}], [{"t": "out", "dev": "Y3"}])]})
        self.assertEqual(r["bytes"].replace(" ", ""), "022403c50f00")


class TestTreeModel(unittest.TestCase):
    """The expression-tree model shared by the Ladder, Schematic and Logic views (children under "c")."""
    def il(self, expr, out=None):
        r = ladder.compile_ladder({"rungs": [{"expr": expr, "outputs": [out or {"t": "out", "dev": "Y0"}]}]})
        self.assertEqual(r["errors"], [])
        return r["il"]

    @staticmethod
    def c(t, d):
        return {"k": "c", "t": t, "dev": d}

    def test_parallel_of_series(self):
        c = self.c
        e = {"k": "p", "c": [{"k": "s", "c": [c("no", "X0"), c("no", "X1")]}, {"k": "s", "c": [c("no", "X2"), c("no", "X3")]}]}
        self.assertEqual(self.il(e), ["LD X0", "AND X1", "LD X2", "AND X3", "ORB", "OUT Y0", "END"])

    def test_not_group_is_inv(self):
        c = self.c
        e = {"k": "n", "c": [{"k": "s", "c": [c("no", "X4"), c("no", "X5")]}]}
        self.assertEqual(self.il(e), ["LD X4", "AND X5", "INV", "OUT Y0", "END"])

    def test_double_not_cancels(self):
        e = {"k": "n", "c": [{"k": "n", "c": [self.c("no", "X0")]}]}
        self.assertEqual(self.il(e), ["LD X0", "OUT Y0", "END"])

    def test_xor_shape(self):
        c = self.c
        e = {"k": "p", "c": [{"k": "s", "c": [c("no", "X4"), c("nc", "X5")]}, {"k": "s", "c": [c("nc", "X4"), c("no", "X5")]}]}
        self.assertEqual(self.il(e), ["LD X4", "ANI X5", "LDI X4", "AND X5", "ORB", "OUT Y0", "END"])

    def test_series_with_parallel(self):
        c = self.c
        e = {"k": "s", "c": [{"k": "p", "c": [c("no", "X0"), c("no", "Y0")]}, c("nc", "X1")]}
        self.assertEqual(self.il(e), ["LD X0", "OR Y0", "ANI X1", "OUT Y0", "END"])

    def test_legacy_groups_still_compile(self):
        r = ladder.compile_ladder({"rungs": [{"groups": [{"parallel": [{"t": "no", "dev": "X2"}]}], "outputs": [{"t": "out", "dev": "Y3"}]}]})
        self.assertEqual(r["bytes"].replace(" ", ""), "022403c50f00")


if __name__ == "__main__":
    unittest.main()
