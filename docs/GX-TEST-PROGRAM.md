# GX Developer test program: the flasher

A tiny program to build once in GX Developer and write to the PLC. It gives you a visible 1 Hz flash on **Y0** and a pulse
for PLC Ladder's Monitor to watch, and it contains the things we have only guessed so far (timers, a special relay). Then PLC
Ladder reads it back out of the PLC and tells us, word by word, whether its compiler agrees with GX.

PLC Ladder has the same programs built in: Ladder tab -> **Flasher test** and **1 s clock test**.

## Program A - flasher (two timers, 0.5 s on / 0.5 s off)

```
LDI  T1
OUT  T0  K5
LD   T0
OUT  T1  K5
LD   T0
OUT  Y0
END
```

Ladder form: rung 1 `—|/|— T1` into timer T0 (K5 = 0.5 s); rung 2 `—| |— T0` into timer T1 (K5); rung 3 `—| |— T0` into coil Y0.
T0 counts 0.5 s, then T1 counts 0.5 s and trips T0 off, so the cycle is 1 s.

## Program B - clock (one rung, no timers)

```
LD   M8013
OUT  Y0
END
```

M8013 is the PLC's built-in 1 s clock. If B flashes but A does not, the clone's timers are the odd part; if neither flashes
the problem is outputs or RUN state, not the program.

## Building it in GX Developer

1. Project -> New. Series **FXCPU**, type **FX2N(C)** (your clone reports FX2N V2.41), language **Ladder**.
2. Easiest: **View -> Instruction list**, then type the lines above one per row (Enter after each). GX converts to ladder.
   (Or draw them: F5 contact, Shift+F5 NC contact, F7 coil; type `T0 K5` in the coil box for a timer.)
3. **Convert** (F4). It must compile with no error.
4. **Online -> Transfer setup**: choose the serial port; use the speed you normally do (9600). The clone steps its serial speed
   down when it sees stray bytes and starts at 115200 after power-up, so if GX cannot connect: power-cycle the PLC and try
   Test again (GX retries until the speeds agree).
5. **Online -> Write to PLC**, program (and parameters if it insists). The PLC must be in **STOP**. Then set it to RUN.
   Y0's light should flash once a second.

## Using PLC Ladder to see it

- Close GX (it holds the COM port). Open PLC Ladder -> **Monitor** -> Connect (settings the Probe found, e.g. 38400 7E1).
- **Add** `Y0 T0 T1 M8013` to the watch list (or tick *Live view* on the Ladder tab with the Flasher test loaded:
  contacts turn green as the PLC runs it).

## Method 1 - read back (no interception needed; do this first)

1. Build Program A or B in GX and write it to the PLC (above).
2. In PLC Ladder: **Monitor** -> Connect, then **Ladder** -> **Flasher test** (or **1 s clock test**) -> **Compare with PLC** tab
   -> **Read PLC program and compare**.
3. The table shows each instruction, the bytes this app would produce, and the bytes GX really stored. A row that differs
   *is* the answer to how that instruction is encoded. **Copy report** and paste it to me; I will fix the compiler.

This also settles whether the program lives at 0x805C on your clone. If the table is empty or all `----`, tell me: the address
is wrong for FX2N and Monitor -> Read program output will show where to look.

## Method 2 - tap GX while it writes (captures the download conversation itself)

Needed only to learn the write sequence (the failed Send to PLC). Method 1 does not show that.

On the GX laptop (Windows):
1. Copy the PLC Ladder folder over and double-click `Install-Windows-with-Tap.bat` (installs Python/pyserial/com0com and makes the
   virtual COM pair; one admin prompt). Full details: `docs/WINDOWS.md`.
2. Start PLC Ladder -> **Probe -> Tap GX**: *GX-side port* = COM6, *GX-side settings* 9600 7E1, *PLC port* = the USB-serial adapter
   to the PLC, *PLC-side settings* = what Probe -> Find settings found. Tick *Let writes through* (this is GX writing to your
   PLC exactly as it normally would; read the PLC program first as a backup). Start tap.
3. In GX set the COM port to **COM5**, then Write to PLC as usual. The tap log shows every frame decoded; send me
   `~/PLCProbe/tap_*/` (or the decoded log text).

If GX will not connect through the tap, power-cycle the PLC first (the clone's speed stepping can desynchronise).
