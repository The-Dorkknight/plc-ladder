"""Tests for tools/fxwire.py, tools/rosetta.py and tools/fxscan.py (no hardware). Run: python3 -m pytest tests"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import fxscan  # noqa: E402
import fxwire  # noqa: E402
import rosetta  # noqa: E402


def test_frame_matches_cheatsheet_example():
    # docs/FRAME-CHEATSHEET.md: read 4 bytes at 0E00 = 02 30 30 45 30 30 30 34 03 36 43
    assert fxwire.frame("00E0004").hex(" ") == "02 30 30 45 30 30 30 34 03 36 43"


def test_parse_reply_kinds():
    assert fxwire.parse_reply(bytes([6]))[0] == "ack"
    good = fxwire.frame("D204")
    kind, data, used = fxwire.parse_reply(good)
    assert kind == "data" and data == bytes([0xD2, 0x04]) and used == len(good)
    assert fxwire.parse_reply(good[:-1] + b"0")[0] == "bad"


def test_program_rows_and_anchors():
    rs = rosetta.rows()
    assert [r["anchor"] for r in rs] == [f"LDI M{k}" for k in range(len(rs))]
    assert len(rs) < 100                       # anchors stay inside M0-M99 (same M block)
    text = rosetta.program_text()
    for r in rs:
        assert f"LDI M{r['row']}" in text or f"M{r['row']}" in text


def test_predict_known_words():
    assert rosetta.predict("LD X0") == 0x2400
    assert rosetta.predict("OUT Y7") == 0xC507
    assert rosetta.predict("LD M7") == 0x2807
    assert rosetta.predict("LDI M0") == 0x3800
    assert rosetta.predict("AND X17") == 0x440F       # octal
    assert rosetta.predict("AND T5") is None
    assert rosetta.predict("AND M300") is None         # other M block: unknown on purpose


def test_decode_demo_learns_groups():
    res = rosetta.decode(rosetta.demo_program())
    assert res["anchors_found"] == res["anchors_expected"] == len(rosetta.ROWS)
    learned = "\n".join(res["learned"])
    assert "AND T5 = 4605" in learned and "T base 600" in learned
    assert "AND C6 = 4E06" in learned and "C base E00" in learned
    mov = [r for r in res["rows"] if r["lines"] == ["MOV K1234 D100"]][0]
    assert "K1234" in mov["operands_found"]      # bytes D2 04 spotted in the low bytes


def test_decode_reports_failed_download():
    res = rosetta.decode(bytes.fromhex("002403c50f00") + b"\xff" * 40)   # factory LD X0 / OUT Y0 / END
    assert res["anchors_found"] < 3 and "did not land" in res["warnings"][0]


def test_tap_log_rebuilds_program(tmp_path):
    prog = rosetta.demo_program()
    recs, t = [], 0.0
    for off in range(0, len(prog), 32):
        chunk = prog[off:off + 32]
        fr = fxwire.frame(f"E11{0x805C + off:04X}{len(chunk):02X}{chunk.hex().upper()}")
        for piece in (fr[:7], fr[7:]):              # split frames across records like a real serial read
            recs.append(dict(t=t, dir="gx>plc", hex=piece.hex(" "), note=""))
        recs.append(dict(t=t, dir="plc>gx", hex="06", note=""))
        t += 0.05
    p = tmp_path / "log.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in recs))
    data, note = rosetta.load_capture(str(p))
    assert data[:len(prog)] == prog
    assert rosetta.decode(data)["anchors_found"] == len(rosetta.ROWS)


def test_readback_through_fake_plc():
    prog = rosetta.demo_program()
    link = fxwire.FxWire("demo", ser=fxwire.FakeFx(program=prog))
    assert link.hello()
    data = rosetta.readback(link, say=lambda *a, **k: None)
    assert data[:len(prog)] == prog


def test_program_read_must_start_at_805c():
    link = fxwire.FxWire("demo", ser=fxwire.FakeFx())
    try:
        link.read_program(0x8000, 16)
        assert False
    except fxwire.FxError:
        pass


def test_write_d_reads_back():
    fx = fxwire.FakeFx()
    link = fxwire.FxWire("demo", ser=fx)
    link.write_d(132, 500)
    assert fx.writes == [(0x4000 + 264, bytes([0xF4, 0x01]))]


def test_fxscan_demo_finds_maps():
    link, clk = fxscan.demo_link()
    res = fxscan.cmd_map(link, seconds=10, clock=clk, sleep=clk.sleep)
    g = "\n".join(res["guesses"])
    assert "T12" in g and "T values start at 0800" in g
    assert "C11" in g and "C values start at 0A00" in g
    assert "S31" in g and "S bits start at byte 0000" in g
    assert "matches the confirmed M8000 map" in g


def test_fxscan_adda_sees_ad_channel():
    link, clk = fxscan.demo_link()
    res = fxscan.cmd_adda(link, seconds=8, clock=clk, sleep=clk.sleep)
    assert "D8030" in res["moved"] and "D130" in res["moved"]


def test_web_app_jobs_run_in_demo():
    import threading
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import fxtools_service
    for kind in fxtools_service.KINDS:
        lines = []
        fxtools_service.run(kind, {"demo": True, "seconds": 10}, lines.append, threading.Event())
        text = "\n".join(lines)
        assert "Saved" in text, kind
        if kind == "fxsweep":
            assert "set back to 0" in text


def test_web_app_decode_upload():
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import fxtools_service
    r = fxtools_service.decode_text(rosetta.demo_program().hex(" "), "dump.txt")
    assert "anchors found 72 of 72" in r["report"]


# --- also runnable with the standard library: python3 -m unittest discover -s tests
import inspect  # noqa: E402
import pathlib  # noqa: E402
import tempfile  # noqa: E402
import unittest  # noqa: E402


class ToolTests(unittest.TestCase):
    pass


def _wrap(f):
    def method(self):
        if "tmp_path" in inspect.signature(f).parameters:
            with tempfile.TemporaryDirectory() as d:
                f(pathlib.Path(d))
        else:
            f()
    return method


for _name, _fn in list(globals().items()):
    if _name.startswith("test_") and inspect.isfunction(_fn):
        setattr(ToolTests, _name, _wrap(_fn))
