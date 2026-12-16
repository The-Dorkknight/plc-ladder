"""Tests for PLC Probe's CLI, run against the fxlink simulator. Internal-consistency only; no real PLC involved.

Run:  python3 -m unittest discover -s tests
"""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPT = os.path.join(ROOT, "plcprobe.py")
sys.path.insert(0, ROOT)
import fxlink
POSIX = os.name == "posix"


def run(*args, timeout=60):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, timeout=timeout)


class TestCli(unittest.TestCase):
    def test_version(self):
        r = run("--version")
        self.assertEqual(r.returncode, 0)
        self.assertIn("PLC Probe", r.stdout)

    def test_disasm(self):
        r = run("disasm", "--hex", "02 24 03 C5 0F 00")
        self.assertIn("LD X-group", r.stdout)
        self.assertIn("OUT Y-group", r.stdout)
        self.assertTrue(r.stdout.strip().endswith("END"))

    def test_decode(self):
        r = run("decode", "--hex", "02 30 30 31 45 30 30 31 03 36 41")
        self.assertIn("read 1 byte", r.stdout)
        self.assertIn("checksum ok", r.stdout)

    @unittest.skipUnless(POSIX, "needs pseudo-terminals")
    def test_probe_demo(self):
        out = tempfile.mkdtemp()
        r = run("probe", "--demo", "--out", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("FX1N", r.stdout)
        self.assertTrue(os.path.exists(os.path.join(out, "report.txt")))

    @unittest.skipUnless(POSIX, "needs pseudo-terminals")
    def test_tap_demo_blocks_writes(self):
        out = tempfile.mkdtemp()
        r = run("tap", "--demo", "--seconds", "3", "--out", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("BLOCKED", r.stdout)
        self.assertFalse(os.path.exists(os.path.join(out, "program_written.hex")))
        asm = os.path.join(out, "program_read.asm.txt")
        if os.path.exists(asm):
            with open(asm) as f:
                self.assertIn("LD", f.read())

    @unittest.skipUnless(POSIX, "needs pseudo-terminals")
    def test_tap_pass_writes_records_program(self):
        out = tempfile.mkdtemp()
        r = run("tap", "--demo", "--pass-writes", "--seconds", "3", "--out", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.exists(os.path.join(out, "program_written.hex")))
        self.assertIn("TAP CHECK: program download LANDED", r.stdout)     # the tap reads the download back itself


if __name__ == "__main__":
    unittest.main()
