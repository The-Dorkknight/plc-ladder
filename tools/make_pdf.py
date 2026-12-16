#!/usr/bin/env python3
"""Build docs/FX3U-Clone-Research.pdf from PAPER.md (the research paper). Needs pandoc and Python playwright with Chromium.

  python3 tools/make_paper.py && python3 tools/make_pdf.py
"""
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "FX3U-Clone-Research.pdf"

CSS = """
@page{size:A4;margin:14mm 14mm 16mm}
body{font:10pt/1.5 "DejaVu Sans",Arial,sans-serif;color:#1d2530;margin:0}
.cover{background:linear-gradient(135deg,#d9efed,#fdf3dc);border-radius:10pt;padding:22pt 20pt;margin-bottom:12pt}
.cover h1{font-size:25pt;margin:0 0 6pt;color:#12514d;border:0} .cover p{margin:4pt 0;color:#3d5560}
.tag{display:inline-block;background:#9a6b12;color:#fff;font-size:8.5pt;padding:2pt 8pt;border-radius:9pt;margin-top:6pt}
h1,h2{color:#12514d} h2{font-size:17pt;margin:0 0 8pt;padding-bottom:3pt;border-bottom:3px solid #d9efed}
h3{font-size:13pt;color:#1f6f6a;margin:14pt 0 5pt;border-bottom:2px solid #d9efed;padding-bottom:2pt;break-after:avoid}
h4{font-size:11pt;color:#1f6f6a;margin:10pt 0 4pt;break-after:avoid}
table{border-collapse:collapse;width:100%;font-size:8.6pt;margin:5pt 0 9pt;break-inside:avoid}
td,th{border:1px solid #d3dae3;padding:3pt 6pt;text-align:left;vertical-align:top} th{background:#eef1f4}
code{font-family:"DejaVu Sans Mono",monospace;font-size:8.4pt;background:#eef1f4;padding:0 3pt;border-radius:3pt}
pre{background:#11151a;color:#e7ecf2;font:8.3pt/1.4 "DejaVu Sans Mono",monospace;padding:7pt 10pt;border-radius:6pt;
    break-inside:avoid;white-space:pre-wrap} pre code{background:none;color:inherit;padding:0}
blockquote{margin:6pt 0;padding:6pt 10pt;background:#fdf3dc;border-left:4px solid #9a6b12;border-radius:4pt}
ul,ol{margin:3pt 0 6pt 16pt;padding:0} li{margin:2pt 0}
p[align=center]{text-align:center;break-inside:avoid} p[align=center] img{max-width:100%;border-radius:6pt}
sub{font-size:8.5pt;color:#687283;vertical-align:baseline}
hr{display:none} .pb{break-before:page}
a{color:#1f6f6a;text-decoration:none}
"""


def main():
    md = (ROOT / "PAPER.md").read_text()
    head, rest = md.split("## Contents", 1)
    title = re.search(r"^# (.+)$", head, re.M).group(1)
    hook = re.search(r"^\*\*(.+)\*\*$", head, re.M).group(1)
    byline = re.search(r"^Matthew Armstrong.*$", head, re.M).group(0)
    byline = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", byline)
    version = re.search(r"PLC Ladder (\S+)", byline).group(1)
    banner = " ".join(l[1:].strip() for l in head.splitlines() if l.startswith(">"))
    banner = re.sub(r"\*\*?", "", banner)
    body = subprocess.run(["pandoc", "-f", "gfm", "-t", "html"], input="## Contents" + rest, text=True,
                          capture_output=True, check=True).stdout
    body = re.sub(r"<h2([^>]*)>(Part\s|Appendix|Files\sin\sthis\srepo)", r'<h2 class="pb"\1>\2', body)
    html = f"""<!doctype html><html><head><meta charset="utf-8"><base href="{ROOT.as_uri()}/">
<title>{title}</title><style>{CSS}</style></head><body>
<div class="cover"><h1>{title}</h1><p>{hook}</p><p>{byline}</p><span class="tag">WORK IN PROGRESS</span>
<p style="font-size:8.8pt">{banner}</p></div>{body}</body></html>"""
    from playwright.sync_api import sync_playwright
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False) as f:
        f.write(html)
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.goto(Path(f.name).as_uri())
        pg.wait_for_timeout(500)
        pg.pdf(path=str(OUT), format="A4", print_background=True, display_header_footer=True,
               header_template="<span></span>",
               footer_template='<div style="font-size:7pt;width:100%;text-align:center;color:#888">'
                               f'FX3U clone PLC research {version} · page <span class="pageNumber"></span>/'
                               '<span class="totalPages"></span></div>',
               margin=dict(top="14mm", bottom="16mm", left="14mm", right="14mm"))
        b.close()
    print("wrote", OUT.relative_to(ROOT))


if __name__ == "__main__":
    main()
