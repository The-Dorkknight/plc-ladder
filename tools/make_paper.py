#!/usr/bin/env python3
"""Build PAPER.md as the full research paper (same content and pictures as the PDF).

Sources: docs/RESEARCH-NOTES.md, docs/METHOD.md, docs/FRAME-CHEATSHEET.md.
Edit those, then run:  python3 tools/make_paper.py
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION = "0.5.0-wip"
DATE = "2026-12-16"


def fix_links(md):
    """Rewrite links that are relative to docs/ so they work from the repo root."""
    def sub(m):
        text, target = m.group(1), m.group(2)
        if re.match(r"^(https?:|mailto:|#)", target):
            return m.group(0)
        target = target[3:] if target.startswith("../") else "docs/" + target
        return f"{text}({target})"
    md = re.sub(r"(!?\[[^\]]*\])\(([^)\s]+)\)", sub, md)
    return re.sub(r'src="(?!https?:|docs/|evidence/)([^"]+)"', lambda m: 'src="' + (m.group(1)[3:] if m.group(1).startswith("../") else "docs/" + m.group(1)) + '"', md)


def body(name, demote=True):
    """Drop the file's own title and byline; demote headings one level outside code."""
    lines = (ROOT / "docs" / name).read_text().splitlines()
    lines = lines[1:]  # title
    out, fence = [], False
    for ln in lines:
        if ln.startswith("```"):
            fence = not fence
        if demote and not fence and re.match(r"^#{1,5} ", ln):
            ln = "#" + ln
        out.append(ln)
    return fix_links("\n".join(out).strip("\n"))


def fig(src, alt, caption, width="100%"):
    return (f'<p align="center"><img src="{src}" alt="{alt}" width="{width}"><br>'
            f"<sub>{caption}</sub></p>")


notes = body("RESEARCH-NOTES.md")
# byline line of the notes is replaced by the paper byline
notes = re.sub(r"^\d{4}-\d\d-\d\d · Matthew Armstrong · PLC Ladder [^\n]*\n+", "", notes)

anchor1 = "| Special relays (M8013), timers, counters, applied instructions | Open: needs a GX capture |"
notes = notes.replace(anchor1, anchor1 + "\n\n" + fig(
    "docs/images/alternating-latch.svg", "The hidden toggle",
    "Five downloads in a row, no waits. The toggle predicted every result."), 1)

anchor2 = "- A wrong checksum gets no reply at all. A zero-length read gets an empty data frame."
notes = notes.replace(anchor2, anchor2 + "\n\n" + fig(
    "evidence/gx-works2-connected-fx3u.jpg", "GX Works2 connected to the clone",
    "GX Works2 on 2026-12-02 names the clone an FX3U/FX3UC (COM5, 38.4 kbps).", "62%"), 1)

anchor3 = "How PLC Ladder 0.4.2 handles it:"
notes = notes.replace(anchor3, fig(
    "docs/images/write-bracket.svg", "Download sequence",
    "A working download: STOP, open the bracket, write, read back, close, commit.") + "\n\n" + anchor3, 1)

for a in (anchor1, anchor2, anchor3):
    assert a in notes, a

method = body("METHOD.md")
cheat = body("FRAME-CHEATSHEET.md")
rosetta = body("ROSETTA.md")
# the cheat-sheet's own copy of the bracket picture is already shown in part 1
cheat = re.sub(r"!\[write bracket\]\([^)]+\)\n?", "", cheat)

readme = f"""# FX3U clone PLC: programming-port research

**How a cheap "FX3U" clone really talks over its programming port, and the hidden toggle that makes every second download vanish.**

Matthew Armstrong ([The-Dorkknight](https://github.com/The-Dorkknight)) · {DATE} · PLC Ladder {VERSION}

> **Work in progress.** One PLC, one session, one laptop. Everything marked *confirmed* was checked on that PLC;
> everything else is labelled as a guess. Not affiliated with Mitsubishi Electric.
> Writing to a PLC can move machinery: only do it with outputs disconnected or safe.

This page is the whole paper. The same text as a PDF: [`docs/FX3U-Clone-Research.pdf`](docs/FX3U-Clone-Research.pdf).

## Contents

1. [Research notes](#part-1-research-notes): setup, serial link, identity, address maps, program memory, the alternating write-enable, RUN/STOP, instruction encodings, open questions
2. [Method](#part-2-method-working-out-an-unknown-serial-protocol): six moves for cracking an unknown serial protocol, tool sketches, a worked tap, what the real PLC added
3. [Rosetta](#part-3-rosetta-every-missing-encoding-from-one-gx-session): one test program typed into GX once, and the read-only tools that decode it on Linux
4. [Appendix: frame cheat-sheet](#appendix-frame-cheat-sheet)
5. [Files in this repo](#files-in-this-repo) and [licence](#licence)

---

## Part 1: Research notes

{notes}

---

## Part 2: Method: working out an unknown serial protocol

{method}

---

## Part 3: Rosetta: every missing encoding from one GX session

{rosetta}

---

## Appendix: frame cheat-sheet

{cheat}

---

## Files in this repo

| File | What it is |
|---|---|
| [`docs/FX3U-Clone-Research.pdf`](docs/FX3U-Clone-Research.pdf) | This paper as a PDF |
| [`docs/RESEARCH-NOTES.md`](docs/RESEARCH-NOTES.md) | Part 1 on its own |
| [`docs/METHOD.md`](docs/METHOD.md) | Part 2 on its own |
| [`docs/ROSETTA.md`](docs/ROSETTA.md) | Part 3 on its own |
| [`rosetta/ROSETTA-PROGRAM.txt`](rosetta/ROSETTA-PROGRAM.txt) | The 72-row program to type into GX once |
| [`FX-Tools.sh`](FX-Tools.sh) / `.command` / `.bat` | Click-to-run menu: readback, map scan, AD/DA view, DA sweep |
| [`tools/rosetta.py`](tools/rosetta.py) | Writes the program, reads it back (read-only), decodes it; also decodes a tap log |
| [`tools/fxscan.py`](tools/fxscan.py) | Finds T, C, S and AD/DA in the running PLC |
| [`tools/fxwire.py`](tools/fxwire.py) | Minimal link using only frames confirmed on the clone, plus a pretend PLC for tests |
| [`tests/test_tools.py`](tests/test_tools.py) | 14 tests for the tools and the FX Tools tab, no hardware needed |
| [`docs/FRAME-CHEATSHEET.md`](docs/FRAME-CHEATSHEET.md) | The appendix on its own |
| [`docs/PROTOCOL.md`](docs/PROTOCOL.md) | Research log by date |
| [`docs/GX-TEST-PROGRAM.md`](docs/GX-TEST-PROGRAM.md) | The flasher test program and how to capture GX writing it |
| [`docs/archive/`](docs/archive/README.md) | Public sources, checked frames, and the STM32 clone-firmware study (in our own words) |
| [`tools/make_paper.py`](tools/make_paper.py) / [`tools/make_pdf.py`](tools/make_pdf.py) | Rebuild this page and its PDF from the four docs |

The tests were run with **PLC Ladder**, the app in this same repo (ladder / schematic / logic-gate designer, monitor,
probe and FX Tools). The app's own front page is [`README.md`](README.md).

## Licence

PolyForm Noncommercial 1.0.0, see [`LICENSE.md`](LICENSE.md).

Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
"""

(ROOT / "PAPER.md").write_text(readme)
print("PAPER.md:", len(readme.splitlines()), "lines,", len(readme.split()), "words")
