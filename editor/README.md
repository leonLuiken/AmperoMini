# Ampero Mini Editor (Linux Native)

Een volledig Linux-native desktop editor voor de **Hotone Ampero Mini (firmware V2.2)**, gebouwd in **Python + PySide6 (Qt6) + `python-rtmidi`** en rechtstreeks gebaseerd op de exacte USB-MIDI/SysEx-implementatie en effectcatalogus uit de firmware-broncode.

## Functionaliteit

- **Volledige Effectcatalogus (automatisch uit firmware geëxtraheerd):** alle 9 modules (`FX1`, `FX2`, `AMP`, `NR`, `CAB`, `EQ`, `FX3`, `DLY`, `RVB`), 317 effecten, 1.619 parameters, 60 fabrieks-IR namen, alle LCD-displayformatters (`ValToStr1..24`, enums, Mic Types, Subdivisions) en `SyncTab` tempo-sync schaling.
- **Interactieve Signaalketen:** alle 9 modules met kleurcodering, bypass-LED toggles en **drag-and-drop** (plus `◀`/`▶`) herordening.
- **Preset Browser & Backup:** User (`P01-1`..`P33-3`) en Factory (`F01-1`..`F33-3`), bank-sync, Save / Save As naar het apparaat en lokaal Export/Import als `.json`.
- **CTRL & EXP:** CTRL 1/2/3 module-matrix, EXP1/EXP2 4 doelparameters met min/max/curve, Volume-pedaal Pre/Post + bereik, Quick Access Knobs 1–3.
- **Global Settings & Global EQ:** live 3-bands frequentierespons-grafiek, alle I/O- en USB-audio-instellingen, No-CAB L/R, Footswitches (FS1/FS2/Ext L/R/Looper FS), Display, Skin, Taal en MIDI-kanaal.
- **User IR & Sound Clones:**
  - Laad `.wav`-bestanden (16/24/32-bit PCM of float32) → automatische conversie naar 44.1 kHz / 1024-sample signed 24-bit Q23 + 295-pakket SysEx-upload met voortgangsbalk.
  - Laad `.clo` (VTSI) Sound Clones in slot 1–5 (FX1/FX2) of 6–10 (AMP) met 588-pakket upload.
- **Drum Machine, Looper & Tuner:** 100 drum styles met zoekfilter, BPM/volume/sync, Looper-transport & levels, en Chromatic Tuner (Aan/Uit + Ref Pitch 435–447 Hz).
- **Ingebouwde Firmware Simulator:** draait direct zonder aangesloten hardware met alle 99 echte fabrieks-presets uit `Tools/Bin/SysBank.bin` en exact hetzelfde byte-level SysEx/CC-protocol.

## Starten

Vanuit de hoofdmap van de repository:

```bash
./editor/run.sh
```

Of via het geïnstalleerde CLI-commando in `.venv`:

```bash
.venv/bin/ampero-mini-editor
```

Wil je opnieuw editable installeren in een verse venv:

```bash
.venv/bin/pip install -e editor
```

## USB-MIDI op Linux

De Ampero Mini is **USB-MIDI Class Compliant** (`VID 0x84EF`, `PID 0x0080`, poortnaam `Ampero Mini`). Onder Linux werkt dit direct via ALSA MIDI zonder extra drivers of root-rechten. Sluit het pedaal aan via USB, klik op **Scan MIDI** en **Connect**.

## Catalogus opnieuw genereren uit firmware

```bash
.venv/bin/python editor/ampero_editor/catalog/extract_firmware.py
```

## Tests draaien

```bash
PYTHONPATH=editor .venv/bin/pytest editor/tests -v
```

## Standalone Linux-pakketten bouwen

Om een losse executable, draagbare `.tar.gz` en Debian/Ubuntu `.deb` te bouwen (inclusief Python, Qt6, `rtmidi`, `libxcb-cursor.so.0`, `catalog.json` en `SysBank.bin`):

```bash
.venv/bin/python editor/packaging/build_linux.py
```

De gegenereerde bestanden verschijnen in `editor/dist/`:
- `ampero-mini-editor` — losse single-file Linux binary (x86_64)
- `ampero-mini-editor-0.1.0-linux-x86_64.tar.gz` — draagbaar archief met `install-user.sh`, icoon en `.desktop`
- `ampero-mini-editor_0.1.0_amd64.deb` — direct te installeren met `sudo apt install ./editor/dist/ampero-mini-editor_0.1.0_amd64.deb`
