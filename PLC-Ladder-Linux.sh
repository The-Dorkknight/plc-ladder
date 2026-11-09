#!/bin/sh
# Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight)
# Licensed under the PolyForm Noncommercial License 1.0.0. No warranty.
# Double-click launcher for Linux. Starts the local web app and opens your browser.
cd "$(dirname "$0")" || exit 1
PY=""; for c in python3 python; do command -v "$c" >/dev/null 2>&1 && { PY="$c"; break; }; done
if [ -z "$PY" ]; then echo "Python 3 not found. Fix: sudo apt install python3"; printf 'Press Enter. '; read -r _; exit 1; fi
exec "$PY" ladder_server.py "$@"
