# Archive of FX/GX programming-port protocol sources

Retrieved 2026-11-02 so the knowledge survives if the original servers disappear.

**Read this first - what this archive is and is not**

- These are *structured extractions* (tables, formulas, hex frames, commands, examples), not full copies of the pages.
  The research tool that fetched them summarises pages; it does not give raw HTML. Prose is paraphrased or omitted
  (copyright), and transcription errors are possible.
- Every hex frame with a checksum was re-checked by a script (`frame-checks.txt`). Frames marked MISMATCH are errors in
  the source or in the extraction.
- The sources themselves are unverified. What was checked on a real FX3U clone (2026-12-16) is in
  `hardware-test-2026-12-16.md` and `../docs/PROTOCOL.md`.
- For a true copy, submit each URL to the Internet Archive ("Save Page Now": https://web.archive.org/save) or save the
  page from your browser (Ctrl+S / print to PDF).

| File | Source |
|---|---|
| 51dz-program-download.md | https://www.51dz.com/0/n---13545--.htm - FX1S / FX1N download sequences, E00/E01/E10/E11 |
| gkong-34257-dedicated-protocol.md | https://m.gkong.com/bbs/34257.ashx - computer-link "dedicated protocol" BR/WR/BW/WW |
| raw-captures/csdn-protocol-overview-raw.txt | User-captured text of the CSDN overview page |
| raw-captures/gkong-105040-raw.txt | User-captured text of the gkong post with 60 real GX Developer frames (FX0N/FX1N) |
| raw-captures/csdn-protocol-overview-en.txt | Machine translation of the CSDN page (user capture) |
| guangzhou-yuanfeng-protocol.md | Address constant table + the unified FORCE address rule |
| raw-captures/jbnie-dedicated-protocol-raw.txt | Full jbnie dedicated-protocol text (user capture) |
| clone-firmware-fx3u.md | Facts from an STM32 FX3U clone firmware: E sub-commands, address maps, RUN/STOP, program layout |
| other-sources.md | alibabacloud, cnblogs (jbnie, young525), gkong 105040, FX2N-485-BD manual: what was captured |
| frame-checks.txt | Checksum verification of every frame above |
| fx-protocol-data.json | Machine-readable constants and frames |
| hardware-test-2026-12-16.md | Our own real-hardware results: serial sweep, address maps, forces, RUN/STOP, the alternating write-enable |

## About `raw-captures/`

Those files are verbatim copies of other people's web pages (and one machine translation), captured by hand for
safekeeping. They are **kept out of the public GitHub repo** by `.gitignore` because they are not ours to redistribute.
They stay in the zip you downloaded so nothing is lost; the structured extractions above are what the repo publishes.

## Not obtained (the server refused or the tool failed)

- CSDN liubing8609 page: fetch failed, but the user captured it (csdn-protocol-overview-raw.txt)
- https://blog.csdn.net/wzk456 article (failed)
- http://www.fx-plc.com/news/3622.html and /news/1688395.html (302 redirect loop between http and https)
- https://www.360doc.com/content/14/0906/09/17350204_407382463.shtml, titanwolf and oreateai pages (robots-blocked;
  deliberately not bypassed)
- a VB6 example page (outside the tool's allowlist)
