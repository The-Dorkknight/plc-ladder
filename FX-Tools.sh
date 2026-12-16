#!/bin/sh
# FX Tools - Rosetta readback, memory map scan and AD/DA live view for the FX3U clone (Linux / macOS).
# Double-click (or run ./FX-Tools.sh). Needs Python 3 and pyserial (installed for you if missing).
cd "$(dirname "$0")" || exit 1
PY=python3
command -v $PY >/dev/null 2>&1 || { echo "Python 3 is missing. Linux Mint: sudo apt install python3"; read -r _; exit 1; }
$PY -c "import serial" 2>/dev/null || $PY -m pip install --user pyserial 2>/dev/null || $PY -m pip install --user --break-system-packages pyserial
while true; do
  echo ""
  echo "FX Tools - FX3U clone (read-only unless you pick 4)"
  echo "  1  Rosetta readback: read the program GX wrote, decode it"
  echo "  2  Map scan: find where T, C and S live (PLC in RUN, 1 minute)"
  echo "  3  AD/DA live view (turn the AD inputs, 2 minutes)"
  echo "  4  DA sweep: step D132 0-1000 every 8 s (measure DA0 with a meter)"
  echo "  5  Run the tests (no PLC needed)"
  echo "  q  Quit"
  printf "Choose: "; read -r c
  case "$c" in
    1) $PY tools/rosetta.py readback ;;
    2) $PY tools/fxscan.py map --seconds 40 ;;
    3) $PY tools/fxscan.py adda --seconds 120 ;;
    4) $PY tools/fxscan.py adda --seconds 48 --sweep-da D132 ;;
    5) $PY -m pytest -q tests 2>/dev/null || { $PY tools/rosetta.py demo; $PY tools/fxscan.py demo; } ;;
    q|Q) exit 0 ;;
  esac
  echo ""; echo "Results are in rosetta/results. Press Enter for the menu."; read -r _
done
