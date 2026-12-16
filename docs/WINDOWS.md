# PLC Ladder on Windows, with the GX tap on one machine

Goal: run GX Developer **and** PLC Ladder on the same Windows laptop, with PLC Ladder sitting invisibly between GX and the PLC
so it can record and decode everything GX says. No second machine.

```
GX Developer --COM5)(COM6--> PLC Ladder (Tap) --real USB-serial / SC-09--> PLC
                 virtual pair (com0com)
```

## One-step setup

1. Copy the PLC Ladder folder to the laptop (e.g. `C:\PLC-Ladder`, not OneDrive or a network drive).
2. Double-click **`Install-Windows-with-Tap.bat`** and answer **Yes** to the one admin prompt. It:
   - installs Python 3.12 with winget if there is no Python (otherwise it opens python.org and stops: install it with
     "Add python.exe to PATH" ticked, then run the setup again),
   - installs `pyserial` for your user,
   - downloads and installs the signed **com0com 3.0.0.0** virtual serial driver from SourceForge (or uses a
     `com0com*.zip` you place next to the script, if the laptop has no internet),
   - creates one virtual pair (default COM5 <-> COM6; GX Developer only lists COM1-COM10 in old versions),
   - loop-tests the pair, saves it in `%USERPROFILE%\WhoAreYoUSB\fxtap.json` and puts a **PLC Ladder** shortcut on the desktop.
3. Say Yes to "Start PLC Ladder now".

## Each time

1. Plug in the USB-serial adapter / SC-09 cable to the PLC.
2. PLC Ladder -> **Probe -> Find settings** once (finds the PLC's speed, e.g. 38400 7E1).
3. **Probe -> Tap GX**: the blue/green banner tells you which COM port to pick in GX; the tap's GX-side box is already filled in.
   Choose your real PLC port, PLC-side settings (from step 2), GX-side settings **same as PLC side** (38400 7E1 on the FX3U clone). Tick **Let writes through** only
   when you want GX to write to the PLC for real (read the PLC program first as a backup). **Start tap**.
4. In GX Developer: Online -> Transfer setup -> serial -> **COM5**, **38.4 kbps** (worked on 2026-12-02). Use GX as normal. Every frame appears decoded in the
   tap log and is saved under `%USERPROFILE%\PLCProbe\tap_...`.
5. Stop the tap before using Monitor (one program can hold a COM port at a time).

## If something goes wrong

- **"Problem code 52" / driver will not load:** Windows (usually Secure Boot) refused com0com's signature. Options: turn off
  Secure Boot in the BIOS, or use a different virtual-serial-pair tool and type its port names into the Tap tab.
- **GX will not connect through the tap:** power-cycle the PLC first. The clone drops its serial speed each time it sees stray bytes
  and restarts at 115200, so it can drift out of step with GX.
- **Remove everything:** `windows\Remove-FxTap.bat` removes the virtual pair and shortcut (com0com itself stays; uninstall it
  from Settings -> Apps).

Status: the scripts were written and syntax-checked but **never run on a real Windows machine**. If a step fails, the window
shows which; paste it to me.
