# GX Developer test program: the flasher

> **Superseded by Rosetta (2026-12-16).** [`ROSETTA.md`](ROSETTA.md) asks all of the flasher's questions and many more in
> one GX session, without the tap. This page stays as the record of the earlier plan.

> Method note. The Tap, Monitor and Compare steps below are tabs of PLC Ladder (this repo, from version 0.4.2-wip).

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

## Building it in GX Works2 (or GX Developer)

GX can't open a text file as a project, and its project files are a closed format we don't know, so there is no
"open and upload" file. Typing the 7 lines takes about a minute:

1. **Project -> New**. Series **FXCPU**, type **FX3U/FX3UC** (GX Works2 identified the clone as FX3U/FX3UC on 2026-12-02;
   an FX3U reports "FX2N" in D8001 for compatibility, which is why the Probe said FX2N V2.41). Project type: Simple project,
   language **Ladder**. In GX Developer pick **FX3U(C)** the same way.
2. In the empty ladder, just **start typing** the first line (`LDI T1`) and press Enter. GX opens its instruction box as you
   type and places the contact. Type the next line, Enter, and so on down the list (`OUT T0 K5` with spaces).
   GX Developer also has **View -> Instruction list** where you can type the same lines one per row.
3. **Convert** (F4). It must compile with no error.
4. **Online -> Transfer setup / Connection destination**: Serial USB, your COM port, **38.4 kbps**, Connection test.
   That is what worked on 2026-12-02 ("Successfully connected with the FX3U/FX3UCCPU"). The clone steps its speed down when it
   sees stray bytes and starts at 115200 after power-up, so if GX cannot connect: power-cycle the PLC and test again.
5. **Online -> Write to PLC**, Program (+ Parameter if it insists). The PLC must be in **STOP**. Then set it to RUN.
   Y0's light should flash once a second. **If nothing changed, write again:** the clone ignores every second download
   (its start frame toggles a write-enable latch) and still tells GX it worked. Found 2026-12-16. Through the Tap with
   *Let writes through* ticked, this is checked and repaired automatically (Method 2).

The same text is in `GX-Flasher-Program.txt` in the top folder.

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

The program lives at 0x805C on the clone (confirmed 2026-12-16; it shipped with LD X0 / OUT Y0 / END). A read must start
at 805C: one that starts lower returns a stale parameter view.

## Method 2 - tap GX while it writes (captures the download conversation itself)

The write sequence is known now (Send to PLC works, 2026-12-16). The Tap is still useful (a) to record GX writing the
Flasher, so the timer and M8013 encodings can be read from GX's own frames, and (b) whenever you download from GX:
it reads each download back, prints `TAP CHECK: LANDED / IGNORED`, replays an ignored one once and re-arms the latch.

On the GX laptop (Windows):
1. Copy the PLC Ladder folder over and double-click `Install-Windows-with-Tap.bat` (installs Python/pyserial/com0com and makes the
   virtual COM pair; one admin prompt). Full details: `docs/WINDOWS.md` in the PLC Ladder repo.
2. Start PLC Ladder -> **Probe -> Tap GX**: *GX-side port* = COM6, *GX-side settings* = **same as PLC side** (38400 7E1 on our clone), *PLC port* = the USB-serial adapter
   to the PLC, *PLC-side settings* = what Probe -> Find settings found. Tick *Let writes through* (this is GX writing to your
   PLC exactly as it normally would; read the PLC program first as a backup). Start tap.
3. In GX set the COM port to **COM5** at **38.4 kbps**, then Write to PLC as usual. The tap log shows every frame decoded; send me
   `~/PLCProbe/tap_*/` (or the decoded log text).

If GX will not connect through the tap, power-cycle the PLC first (the clone's speed stepping can desynchronise).
