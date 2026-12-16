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

    def test_force_addr_basic_matches_captures(self):
        # from the old FX1N GX captures (plain '7' form): force Y0 = "0005", Y1 = "0105", M2 = "0208"
        self.assertEqual(plccore.force_addr_basic("Y", 0), "0005")
        self.assertEqual(plccore.force_addr_basic("Y", 1), "0105")
        self.assertEqual(plccore.force_addr_basic("M", 2), "0208")
        self.assertEqual(plccore.force_addr_basic("X", 0), "0004")

    def test_force_addr_fx3_confirmed_on_hardware(self):
        # E7/E8 addresses that worked on the real FX3U clone 2026-12-16
        self.assertEqual(plccore.force_addr("M", 0), "0040")
        self.assertEqual(plccore.force_addr("Y", 0), "005E")
        self.assertEqual(plccore.force_addr("Y", 7), "075E")
        self.assertEqual(plccore.force_addr("M", 8035), "2360")     # remote RUN
        self.assertEqual(plccore.force_addr("M", 8036), "2460")
        self.assertEqual(plccore.force_addr("M", 8037), "2560")     # remote STOP
        self.assertEqual(plccore.force_addr("Y", 0, fx3=False), "000C")
        self.assertEqual(plccore.force_addr("M", 8118, fx3=False), "760E")   # the download bracket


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


class FakeClient(plccore.FxClient):
    """Scripted PLC: E11 writes land in .mem unless ignore(frame) says so; E01 reads come from .mem."""
    def __init__(self, ignore=lambda n: False, reply=None, tmp=None):
        import tempfile
        tmp = tmp or tempfile.mkdtemp()
        super().__init__(None, allow_write=True, port="fake",
                         cooldown=plccore.WriteCooldown(os.path.join(tmp, "cd.json")))
        self.sent, self.mem, self.ignore, self.reply, self.n_e11 = [], {}, ignore, reply, 0

    def _exchange(self, frame, unsafe_ok=False):
        self.sent.append(frame)
        if self.reply:
            r = self.reply(frame)
            if r is not None:
                return r
        s = frame[1:frame.index(b"\x03")].decode()
        if s.startswith("E11"):
            self.n_e11 += 1
            if not self.ignore(self.n_e11):
                a, n = int(s[3:7], 16), int(s[7:9], 16)
                for i, b in enumerate(bytes.fromhex(s[9:9 + 2 * n])):
                    self.mem[a + i] = b
        if s.startswith("E01"):
            a, n = int(s[3:7], 16), int(s[7:9], 16)
            return fxlink.fx_reply_frame(bytes(self.mem.get(a + i, 0xFF) for i in range(n)))
        return bytes([fxlink.FX_ACK])


PROG = bytes.fromhex("022403c50f00")


class TestWriteProgram(unittest.TestCase):
    ACK, NAK = bytes([fxlink.FX_ACK]), bytes([fxlink.FX_NAK])

    def test_sequence_confirmed_on_hardware(self):
        c = FakeClient()
        self.assertEqual(c.write_program(PROG, settle=0), [])
        self.assertEqual(c.sent, [fxlink.fx_frame(b"E7", b"760E"), fxlink.fx_frame(b"E1", b"1805C06022403C50F00"),
                                  fxlink.fx_frame(b"E", b"01805C06"),       # read-back check before the commit
                                  fxlink.fx_frame(b"E8", b"760E"), fxlink.fx_frame(b"B"),
                                  fxlink.fx_frame(b"E7", b"760E"), fxlink.fx_frame(b"E8", b"760E")])   # re-arm
        self.assertEqual(c.cooldown_remaining(), 0)                        # no wait needed after a good commit

    def test_cooldown_after_commit_when_configured(self):
        c = FakeClient()
        c.cooldown.after_commit = 30
        c.write_program(PROG, settle=0)
        with self.assertRaises(plccore.CooldownError) as cm:
            c.write_program(PROG, settle=0)
        self.assertGreater(cm.exception.remaining, 25)
        c.cooldown.clear("fake")
        c.write_program(PROG, settle=0)

    def test_alternating_write_enable_lands_on_second_bracket(self):
        # the real clone: every second E7 760E bracket ignores E11 (confirmed 5/5 on hardware)
        state = {"brackets": 0}
        c = FakeClient(ignore=lambda n: state["brackets"] % 2 == 1)
        orig = c._exchange
        def ex(frame, unsafe_ok=False):
            if frame == fxlink.fx_frame(b"E7", b"760E"):
                state["brackets"] += 1
            return orig(frame, unsafe_ok)
        c._exchange = ex
        notes = c.write_program(PROG, settle=0)                       # bracket 1 = dud, bracket 2 lands
        self.assertEqual(len(notes), 1)
        self.assertEqual(bytes(c.mem[0x805C + i] for i in range(len(PROG))), PROG)

    def test_ignored_write_is_retried_and_never_committed_early(self):
        c = FakeClient(ignore=lambda n: n <= 2)                            # PLC ignores the first two E11
        notes = c.write_program(PROG, settle=0, retry_gap=0)
        self.assertEqual(len(notes), 2)
        self.assertEqual(sum(f == fxlink.fx_frame(b"B") for f in c.sent), 1)
        self.assertEqual(c.sent[-3], fxlink.fx_frame(b"B"))                # B, then the re-arm pair

    def test_always_ignored_sets_hold_without_commit(self):
        c = FakeClient(ignore=lambda n: True)
        with self.assertRaises(plccore.CooldownError) as cm:
            c.write_program(PROG, settle=0, retries=2, retry_gap=0)
        self.assertIn("ignored", str(cm.exception))
        self.assertNotIn(fxlink.fx_frame(b"B"), c.sent)
        self.assertEqual(c.sent[-1], fxlink.fx_frame(b"E8", b"760E"))
        self.assertGreater(c.cooldown_remaining(), 40)                     # fallback hold -> UI countdown
        with self.assertRaises(plccore.CooldownError):
            c.write_program(PROG, settle=0)

    def test_failed_write_names_step_and_releases(self):
        c = FakeClient(reply=lambda f: self.NAK if f[1:4] == b"E11" else None)
        with self.assertRaises(plccore.PlcError) as cm:
            c.write_program(PROG, settle=0)
        self.assertIn("0x805C", str(cm.exception))
        self.assertIn("NAK", str(cm.exception))
        self.assertEqual(c.sent[-1], fxlink.fx_frame(b"E8", b"760E"))   # released the bracket

    def test_silent_write_says_timeout(self):
        c = FakeClient(reply=lambda f: b"" if f[1:4] == b"E11" else None)
        with self.assertRaises(plccore.PlcError) as cm:
            c.write_program(PROG, settle=0)
        self.assertIn("timed out", str(cm.exception))

    def test_multi_chunk_program(self):
        data = bytes(range(70)) + b"\x0f\x00"
        c = FakeClient()
        c.write_program(data, settle=0)
        self.assertEqual(bytes(c.mem[0x805C + i] for i in range(len(data))), data)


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


class TestFx3Model(unittest.TestCase):
    def test_d8101_fx3u(self):
        import fxlink
        self.assertTrue(fxlink.fx_model_from_d8101(16232).startswith("FX3U/FX3UC V2.32"))
        self.assertIsNone(fxlink.fx_model_from_d8101(0))
        self.assertIsNone(fxlink.fx_model_from_d8101(24241))

