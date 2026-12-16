#!/usr/bin/env python3
"""Build docs/PLC-Ladder-Guide.pdf (the 4-page quick guide) with the Python standard library only.

Run from the project folder:  python3 tools/make_guide.py
Uses the PDF base fonts (Helvetica / Courier, WinAnsi text) and the JPEG screenshots in docs/images/guide-*.jpg.
Edit GUIDE below to change the text. PolyForm Noncommercial 1.0.0. Required Notice: Copyright Matthew Armstrong
Built 2026-12-16 for PLC Ladder 0.5.0-wip.
"""
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import ladder_server  # noqa: E402  (version + build date shown in the guide)

VERSION, BUILD = ladder_server.__version__, ladder_server.__build_date__.split()[0]
W, H, M = 595.0, 842.0, 50.0          # A4 in points, margin
INK, SOFT, ACCENT, WARN = (0.11, 0.15, 0.19), (0.41, 0.45, 0.51), (0.12, 0.44, 0.42), (0.60, 0.42, 0.07)

# Helvetica advance widths (1/1000 em) for ASCII 32..126, from the standard AFM
_HW = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278] + [556] * 10 + \
      [278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
       667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556, 556, 500, 556, 556,
       278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334,
       260, 334, 584]


def text_w(s, size, font="F1"):
    if font == "F3":
        return 0.6 * size * len(s)
    w = sum(_HW[ord(c) - 32] if 32 <= ord(c) <= 126 else 556 for c in s) * size / 1000.0
    return w * (1.06 if font == "F2" else 1.0)


def pdf_str(s):
    b = s.encode("cp1252", "replace")
    return b"(" + b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)") + b")"


class Doc:
    def __init__(self):
        self.pages, self.images, self.ops, self.y = [], [], None, None
        self.new_page()

    def new_page(self):
        self.ops = []
        self.pages.append(self.ops)
        self.y = H - M

    def need(self, h):
        if self.y - h < M + 30:
            self.new_page()

    def text(self, x, y, s, size=10, font="F1", color=INK):
        self.ops.append(b"BT /%s %.1f Tf %.3f %.3f %.3f rg %.2f %.2f Td " % (font.encode(), size, *color, x, y)
                        + pdf_str(s) + b" Tj ET")

    def rect(self, x, y, w, h, color):
        self.ops.append(b"%.3f %.3f %.3f rg %.2f %.2f %.2f %.2f re f" % (*color, x, y, w, h))

    def wrap(self, s, size, font, width):
        lines = []
        for para in s.split("\n"):
            cur = ""
            for word in para.split(" "):
                t = (cur + " " + word) if cur else word
                if text_w(t, size, font) > width and cur:
                    lines.append(cur)
                    cur = word
                else:
                    cur = t
            lines.append(cur)
        return lines

    def para(self, s, size=10, font="F1", color=INK, indent=0.0, gap=6, lead=1.38, width=None):
        width = width or (W - 2 * M - indent)
        for ln in self.wrap(s, size, font, width):
            self.need(size * lead)
            self.y -= size * lead
            self.text(M + indent, self.y, ln, size, font, color)
        self.y -= gap

    def heading(self, s):
        self.need(40)
        self.y -= 10
        self.para(s, 13, "F2", INK, gap=4)

    def banner(self, s):
        self.need(26)
        self.y -= 22
        self.rect(M, self.y - 6, W - 2 * M, 20, WARN)
        self.text(M + 8, self.y, s, 9, "F2", (1, 1, 1))
        self.y -= 14

    def image(self, path, caption):
        data = open(path, "rb").read()
        i, size = 2, None
        while i < len(data):
            mk, ln = data[i + 1], struct.unpack(">H", data[i + 2:i + 4])[0]
            if mk in (0xC0, 0xC1, 0xC2):
                ph, pw = struct.unpack(">HH", data[i + 5:i + 9])
                size = (pw, ph)
                break
            i += 2 + ln
        self.images.append((data, size))
        name = b"Im%d" % len(self.images)
        w = W - 2 * M
        h = w * size[1] / size[0]
        self.need(h + 40)
        self.y -= h
        self.ops.append(b"q %.2f 0 0 %.2f %.2f %.2f cm /%s Do Q" % (w, h, M, self.y, name))
        self.y -= 6
        self.para(caption, 8.5, "F1", SOFT, gap=14)

    def code_cols(self, left, right, title_l, title_r):
        colw = (W - 2 * M) / 2 - 10
        self.need(20 + 14 * max(len(left), len(right)))
        top = self.y - 14
        self.text(M, top, title_l, 10, "F2")
        self.text(M + colw + 20, top, title_r, 10, "F2")
        y = top - 6
        for i, ln in enumerate(left):
            self.text(M + 12, y - 14 * (i + 1), ln, 9.5, "F3")
        ry = y
        for item in right:
            for ln in self.wrap(item, 9.5, "F3" if item.isupper() else "F1", colw - 12):
                ry -= 14
                self.text(M + colw + 32, ry, ln, 9.5, "F3" if item.isupper() else "F1")
            ry -= 4
        self.y = min(y - 14 * len(left), ry) - 14

    def table(self, rows, col1=0.6):
        w1 = (W - 2 * M) * col1 - 10
        w2 = (W - 2 * M) * (1 - col1) - 10
        for k, (a, b) in enumerate(rows):
            font = "F2" if k == 0 else "F1"
            la, lb = self.wrap(a, 9, font, w1), self.wrap(b, 9, font, w2)
            n = max(len(la), len(lb))
            self.need(n * 12.5 + 8)
            if k % 2 == 0:
                self.rect(M, self.y - n * 12.5 - 5, W - 2 * M, n * 12.5 + 5, (0.93, 0.95, 0.96))
            for i in range(n):
                yy = self.y - 12.5 * (i + 1)
                if i < len(la):
                    self.text(M + 6, yy, la[i], 9, font)
                if i < len(lb):
                    self.text(M + w1 + 16, yy, lb[i], 9, font, ACCENT if (k and "confirmed" in b) else INK)
            self.y -= n * 12.5 + 5
        self.y -= 10

    def save(self, path):
        objs = []

        def add(b):
            objs.append(b)
            return len(objs)
        fonts = {f: add(b"<< /Type /Font /Subtype /Type1 /BaseFont /%s /Encoding /WinAnsiEncoding >>" % n)
                 for f, n in (("F1", b"Helvetica"), ("F2", b"Helvetica-Bold"), ("F3", b"Courier"))}
        imgs = []
        for data, (pw, ph) in self.images:
            imgs.append(add(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB "
                            b"/BitsPerComponent 8 /Filter /DCTDecode /Length %d >>\nstream\n" % (pw, ph, len(data))
                            + data + b"\nendstream"))
        res = (b"<< /Font << " + b" ".join(b"/%s %d 0 R" % (f.encode(), n) for f, n in fonts.items())
               + b" >> /XObject << " + b" ".join(b"/Im%d %d 0 R" % (i + 1, n) for i, n in enumerate(imgs)) + b" >> >>")
        pages_id = len(objs) + 1 + 2 * len(self.pages)
        kids = []
        total = len(self.pages)
        for i, ops in enumerate(self.pages):
            foot = (b"BT /F1 8 Tf %.3f %.3f %.3f rg %.2f 28 Td " % (*SOFT, W / 2 - 60)
                    + pdf_str(f"PLC Ladder {VERSION} · page {i + 1}/{total}") + b" Tj ET")
            body = b"\n".join(ops + [foot])
            c = add(b"<< /Length %d >>\nstream\n" % len(body) + body + b"\nendstream")
            kids.append(add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %d %d] /Resources %s /Contents %d 0 R >>"
                            % (pages_id, W, H, res, c)))
        assert add(b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids)
                   + b"] /Count %d >>" % len(kids)) == pages_id
        cat = add(b"<< /Type /Catalog /Pages %d 0 R >>" % pages_id)
        info = add(b"<< /Title " + pdf_str("PLC Ladder - quick guide") + b" /Author " + pdf_str("Matthew Armstrong")
                   + b" /Creator " + pdf_str("tools/make_guide.py") + b" >>")
        out, offs = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), []
        for n, o in enumerate(objs, 1):
            offs.append(len(out))
            out += b"%d 0 obj\n" % n + o + b"\nendobj\n"
        x = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
        out += b"".join(b"%010d 00000 n \n" % o for o in offs)
        out += b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, cat, info, x)
        with open(path, "wb") as f:
            f.write(out)


def build(path):
    img = lambda n: os.path.join(ROOT, "docs", "images", f"guide-{n}.jpg")
    d = Doc()
    d.para("PLC Ladder", 24, "F2", gap=2)
    d.para("Ladder, schematic and logic-gate designer, monitor and protocol probe for FX-style clone PLCs", 11, "F1",
           SOFT, gap=2)
    d.para(f"Version {VERSION} · built {BUILD} · Matthew Armstrong (The-Dorkknight)", 9, "F1", SOFT, gap=4)
    d.banner("WORK IN PROGRESS · reverse-engineered · reads, forces, RUN/STOP and download checked on an FX3U clone")
    d.heading("What it is")
    d.para("A small web app that runs on your own computer (Linux, Mac or Windows, Python 3.6+, no internet needed) and "
           "opens in the browser. You draw a program once and see it three ways: as a ladder, as an electrical "
           "schematic and as logic gates. Edit in any view and the other two follow. Monitor talks to the PLC over the "
           "programming-port cable; Probe finds serial settings, decodes captured bytes and can sit between GX and the "
           "PLC to record, check and repair what GX sends.")
    d.image(img("ladder"), "Ladder tab: the built-in example (latch, timer, MOV, counter, XOR and NAND rungs). Each rung "
                           "shows its boolean equation; the Terminate button connects a coil, timer, counter or "
                           "instruction.")
    d.new_page()
    d.image(img("schematic"), "Schematic tab: the same program as a circuit between +24 V and 0 V, with NO/NC switches, "
                              "lamps for Y outputs, relay coils and function boxes. With Live view on, switches close "
                              "and wires turn green.")
    d.image(img("logic"), "Logic tab: series = AND, parallel = OR, NC contact = inverter. (A·¬B)+(¬A·B) is drawn as one "
                          "XOR gate and NOT around a series as NAND.")
    d.new_page()
    d.heading("Sending a program from PLC Ladder")
    for s in ["1. Monitor: pick the USB port, 38400 7E1 (FX3U clone; genuine PLCs 9600 7E1), Connect. Not sure? Probe "
              "-> Find settings.",
              "2. Put the PLC in STOP (switch, or Monitor -> Enable writing -> STOP).",
              "3. Ladder -> Send to PLC. The old program is backed up to ~/PLCProbe/backups, every chunk is read back, "
              "and the program is only committed when it matches.",
              "4. Monitor -> RUN, or flip the switch. Remote RUN is forgotten at power-up; the switch decides then."]:
        d.para(s, 10, indent=6, gap=3)
    d.para("The clone ignores every second download (its start frame toggles a write-enable latch) but answers OK "
           "either way. PLC Ladder notices, reopens and writes again in about a second, then re-arms the latch so the "
           "next download lands first time. If the PLC keeps ignoring it, a 45 s countdown appears and the send is "
           "retried automatically.", 9.5, "F1", SOFT, gap=8)
    d.new_page()
    d.heading("FX Tools: one GX session for every missing encoding")
    d.para("The Rosetta program asks every open question at once: timers, counters, S relays, special relays, M blocks, "
           "octal X/Y, edge and compare contacts, SET/RST/PLS/PLF, 19 applied instructions, the built-in AD/DA, MC/MCR "
           "and MPS/ORB/ANB. Type it into GX Works2 once (about 30 minutes), write it, switch to RUN and close GX. "
           "Nothing is installed on the GX laptop and the tap is not needed.", 10)
    d.image(img("fxtools"), "FX Tools tab: show the Rosetta program, read it back and decode it, scan memory for T, C and "
                            "S, watch the AD inputs and sweep a DA output. Demo PLC shown.")
    for s in ["1. FX Tools -> Show the Rosetta program (or rosetta/ROSETTA-PROGRAM.txt). Every row starts with LDI M0, "
              "M1, M2 ... - keep the order, the decoder counts them.",
              "2. GX: New project FX3U/FX3UC, type the rows, Convert, Write to PLC, RUN. Close GX for good.",
              "3. FX Tools -> Read back + decode (read-only). No anchors found = the download was ignored: write again.",
              "4. FX Tools -> Map scan (40 s, read-only) finds where T, C and S live from the live signals.",
              "5. FX Tools -> AD/DA live view: turn the AD inputs. DA sweep writes D132 (0-1000) for a meter check.",
              "6. Send the rosetta/results folder."]:
        d.para(s, 10, indent=6, gap=3)
    d.para("Status: tested against a pretend PLC only. The demo's encodings and addresses are made up; nothing has met "
           "GX or the clone yet.", 9.5, "F1", SOFT, indent=6, gap=8)
    d.new_page()
    d.heading("What is known and what is guessed")
    d.table([("Item", "Status"),
             ("Serial: 38400 baud, 7 data bits, even parity, 1 stop on the clone (300-230400 baud swept)",
              "confirmed on hardware"),
             ("PLC type: FX3U/FX3UC V2.41 in D8101 (D8001 says FX2N for compatibility)", "confirmed on hardware"),
             ("Reads: X, Y, M, M8000 run byte, D8000.., D0 via E00 4000", "confirmed on hardware"),
             ("Program read: E01 from 805C (a read must start at 805C)", "confirmed on hardware"),
             ("Forces (E7/E8, FX3U map) and remote RUN/STOP (M8035/36/37)", "confirmed on hardware"),
             ("Program download: E7 760E, E11 at 805C, E8 760E, B; every 2nd start frame is a dud", "confirmed on hardware"),
             ("LD / OUT / END for X, Y, M (24nn, C5nn, 28nn, 000F)", "confirmed by running programs"),
             ("Tap: read-back check and replay of an ignored GX download", "confirmed with a stand-in GX"),
             ("LD M8013 (special relays): 2F0D read back as the factory program (wrong code or a dud download)", "Rosetta session"),
             ("Timer, counter, applied-instruction and INV encodings", "best guess until Rosetta"),
             ("FX Tools: Rosetta decoder, map scan, AD/DA view", "tested on a pretend PLC only"),
             ("Windows setup scripts", "syntax-checked, never run on real Windows")])
    d.heading("Do I still need the Tap?")
    d.para("No. Downloads from PLC Ladder are checked and repaired by the app itself, and the Rosetta readback gets "
           "GX's encodings straight out of the PLC. The Tap stays for anyone who wants to watch GX's traffic live; FX "
           "Tools can decode its log.jsonl too.", 10)
    d.y -= 8
    d.para("Required Notice: Copyright Matthew Armstrong. Licensed under the PolyForm Noncommercial License 1.0.0. Not "
           "affiliated with Mitsubishi Electric. GX Developer and GX Works2 are Mitsubishi Electric products. Writing "
           "to a PLC can move machinery: only do it with outputs disconnected or safe.", 8.5, "F1", SOFT)
    d.save(path)
    return len(d.pages)


if __name__ == "__main__":
    out = os.path.join(ROOT, "docs", "PLC-Ladder-Guide.pdf")
    n = build(out)
    print(f"wrote {out} ({n} pages)")
