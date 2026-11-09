"""Tests for the PLC client (plccore) and the live session (plcservice), run against the fxlink simulated PLC.

These prove the code is internally consistent with the reverse-engineered protocol. They do NOT prove a real PLC
behaves this way. Run:  python3 -m unittest discover -s tests
"""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import fxlink
import plccore
import plcservice

POSIX = os.name == "posix"


class TestAddressing(unittest.TestCase):
    def test_d_addr(self):
        self.assertEqual(plccore.d_addr(0), 0x1000)
        self.assertEqual(plccore.d_addr(123), 0x1000 + 246)

    def test_special_d(self):
        self.assertEqual(plccore.special_d_addr(8001), 0x0E02)

    def test_force_addr_matches_captures(self):
        # from the GX captures: force Y0 = "0005", Y1 = "0105", M2 = "0208"
        self.assertEqual(plccore.force_addr("Y", 0), "0005")
        self.assertEqual(plccore.force_addr("Y", 1), "0105")
        self.assertEqual(plccore.force_addr("M", 2), "0208")
        self.assertEqual(plccore.force_addr("X", 0), "0004")


@unittest.skipUnless(POSIX, "needs pseudo-terminals")
class TestClientAgainstSim(unittest.TestCase):
    def setUp(self):
        self.sim = fxlink.SimFxPlc(cls="both", accept_writes=True).start()
        self.link = self.sim.open(self.sim.path, (9600, 7, "E", 1))
        self.c = plccore.FxClient(self.link, allow_write=True)

    def tearDown(self):
        self.link.close()
        self.sim.close()

    def test_ping_and_model(self):
        self.assertTrue(self.c.ping())
        word, desc = self.c.read_model()
        self.assertEqual(word, 0x6662)
        self.assertIn("FX1N", desc)

    def test_read_bits_and_d(self):
        self.assertTrue(self.c.read_bit("X", 0))       # sim sets X0, X2
        self.assertFalse(self.c.read_bit("X", 1))
        self.assertEqual(self.c.read_d(0)[0], 0x1234)

    def test_write_d_roundtrips(self):
        self.c.write_d(5, 0xABCD)
        self.assertEqual(self.c.read_d(5)[0], 0xABCD)

    def test_read_only_guard(self):
        ro = plccore.FxClient(self.link, allow_write=False)
        with self.assertRaises(plccore.PlcError):
            ro.write_d(0, 1)
        with self.assertRaises(plccore.PlcError):
            ro.force("Y", 0, True)

    def test_read_program_disassembles(self):
        prog = self.c.read_program(16)
        self.assertTrue(prog.startswith(bytes.fromhex("022403C50F00")))
        lines = fxlink.fx_disasm_program(prog)
        self.assertIn("LD X-group", lines[0])
        self.assertTrue(lines[2].endswith("END"))


@unittest.skipUnless(POSIX, "needs pseudo-terminals")
class FakeClient(plccore.FxClient):
    """Scripted replies: records frames, replies per a function."""
    def __init__(self, reply):
        super().__init__(None, allow_write=True)
        self.sent, self.reply = [], reply

    def _exchange(self, frame, unsafe_ok=False):
        self.sent.append(frame)
        return self.reply(frame)


class TestWriteProgram(unittest.TestCase):
    ACK, NAK = bytes([fxlink.FX_ACK]), bytes([fxlink.FX_NAK])

    def test_sequence_matches_gx_capture(self):
        c = FakeClient(lambda f: self.ACK)
        self.assertEqual(c.write_program(bytes.fromhex("022403c50f00")), [])
        self.assertEqual(c.sent, [fxlink.fx_frame(b"E7", b"760E"), fxlink.fx_frame(b"E1", b"1805C06022403C50F00"),
                                  fxlink.fx_frame(b"E8", b"760E"), fxlink.fx_frame(b"B")])

    def test_unsupported_bracket_is_skipped_with_note(self):
        c = FakeClient(lambda f: b"" if b"E7" in f[:4] else self.ACK)
        notes = c.write_program(bytes.fromhex("022403c50f00"))
        self.assertEqual(len(notes), 1)
        self.assertIn("E77", notes[0])
        self.assertFalse(any(f[1:3] == b"E8" for f in c.sent))          # no E87 without E77

    def test_failed_write_names_step_and_releases(self):
        c = FakeClient(lambda f: self.NAK if f[1:3] == b"E1" else self.ACK)
        with self.assertRaises(plccore.PlcError) as cm:
            c.write_program(bytes.fromhex("022403c50f00"))
        self.assertIn("0x805C", str(cm.exception))
        self.assertIn("NAK", str(cm.exception))
        self.assertEqual(c.sent[-1], fxlink.fx_frame(b"E8", b"760E"))   # released the E77 state

    def test_silent_write_says_timeout(self):
        c = FakeClient(lambda f: b"" if f[1:3] == b"E1" else self.ACK)
        with self.assertRaises(plccore.PlcError) as cm:
            c.write_program(bytes.fromhex("022403c50f00"))
        self.assertIn("timed out", str(cm.exception))


class TestSession(unittest.TestCase):
    def test_session_demo_flow(self):
        s = plcservice.Session()
        try:
            self.assertTrue(s.connect("", "9600 7E1", demo=True))
            s.set_watch(["X0", "D0", "Y0"])
            time.sleep(1.3)
            st = s.state()
            self.assertTrue(st["connected"])
            self.assertIn("FX1N", st["status"])
            self.assertEqual(st["values"]["X0"], "ON")
            with self.assertRaises(plccore.PlcError):          # read-only until enabled
                s.force("Y0", True)
            s.set_allow_write(True)
            s.write_d("D0", 0x1234)
            prog = s.read_program(16)
            self.assertIn("LD X-group", prog["lines"][0])
        finally:
            s.close()

    def test_parse_item(self):
        self.assertEqual(plcservice.parse_item("X10"), ("X", 8))        # octal like GX
        self.assertEqual(plcservice.parse_item("M100"), ("M", 100))
        self.assertEqual(plcservice.parse_item("D8001"), ("D8", 8001))
        with self.assertRaises(ValueError):
            plcservice.parse_item("X8")


if __name__ == "__main__":
    unittest.main()
