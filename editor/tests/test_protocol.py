"""Comprehensive verification suite for the Ampero Mini catalog, codec, simulator, and client."""

from __future__ import annotations

import io
import math
import struct
import wave
from pathlib import Path

import pytest

from ampero_editor.catalog import FirmwareCatalog, Preset, preset_code
from ampero_editor.protocol import codec
from ampero_editor.protocol import constants as C
from ampero_editor.protocol.client import AmperoClient
from ampero_editor.protocol.simulator import AmperoMiniSimulator

REPO_ROOT = Path(__file__).resolve().parents[2]
SYSBANK_PATH = REPO_ROOT / "Tools" / "Bin" / "SysBank.bin"


@pytest.fixture(scope="module")
def catalog() -> FirmwareCatalog:
    return FirmwareCatalog.load()


def test_catalog_integrity(catalog: FirmwareCatalog) -> None:
    assert len(catalog.modules) == 9
    expected_counts = [60, 60, 60, 2, 70, 7, 30, 17, 11]
    assert [len(m.effects) for m in catalog.modules] == expected_counts
    assert len(catalog.drum_styles) == 100

    # Check factory IR names extracted from SysWavIR.bin
    cab = catalog.get_module(4)
    assert cab.effects[0].name == "Super Zep 1x6"
    assert cab.effects[60].user_ir_slot == 0
    assert cab.effects[69].user_ir_slot == 9

    # Check SyncTab extraction on Delay Sweetie (Time idx=2, Sync idx=3)
    dly = catalog.get_module(7)
    sweetie = dly.effects[0]
    assert sweetie.name == "Sweetie"
    assert sweetie.params[3].is_sync_toggle
    assert sweetie.params[3].sync_target == 2
    assert sweetie.params[2].sync_switch == 3
    assert sweetie.params[2].sync_wire_max == 3980
    assert sweetie.params[2].format_value(430, synced=False) == "450ms"
    assert sweetie.params[2].format_value(4, synced=True) == "1/4"

    # Check AMP Bright / Midrange inline enums
    amp = catalog.get_module(2)
    ampage = next(e for e in amp.effects if e.name == "Ampage Classic")
    assert ampage.params[3].format_value(2) == "800Hz"

    # Check preset code formatting
    assert preset_code(1, 0) == "P01-1"
    assert preset_code(1, 2) == "P01-3"
    assert preset_code(1, 98) == "P33-3"
    assert preset_code(0, 0) == "F01-1"
    assert preset_code(0, 98) == "F33-3"


def test_sysbank_and_preset_wire_roundtrip(catalog: FirmwareCatalog) -> None:
    assert SYSBANK_PATH.exists(), "SysBank.bin should be present in firmware repo"
    presets = codec.load_sysbank_presets(SYSBANK_PATH, catalog, bank=0)
    assert len(presets) == 99
    assert presets[0].name.startswith("WelcomeToAmpero")
    assert presets[98].name == "Deluxe Organ"

    # Round-trip all 99 factory presets through the 920-byte SysEx wire codec!
    for p in presets:
        blob = codec.encode_preset_wire(p, catalog)
        assert len(blob) == C.PRESET_WIRE_TOTAL_SIZE
        assert codec.verify_nibble_crc(blob, C.PRESET_WIRE_DATA_LEN)
        decoded = codec.decode_preset_wire(blob, catalog, check_crc=True)
        assert decoded.name == p.name
        assert decoded.volume == p.volume
        assert decoded.tempo == p.tempo
        assert decoded.signal_chain == p.signal_chain
        for m in range(9):
            assert decoded.modules[m].enabled == p.modules[m].enabled
            assert decoded.modules[m].pc_encode == p.modules[m].pc_encode
            eff = catalog.get_effect_by_pc(m, p.modules[m].pc_encode)
            assert decoded.modules[m].params[: eff.param_count()] == p.modules[m].params[: eff.param_count()]


def test_wav_to_q23_ir_conversion() -> None:
    # Build a synthetic 48 kHz 16-bit mono WAV impulse
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(48000)
        samples = [int(32767 * math.exp(-i / 100.0)) for i in range(1200)]
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))

    q23 = codec.wav_bytes_to_ir_samples(buf.getvalue())
    assert len(q23) == 1024
    assert max(q23) > 8_000_000
    assert min(q23) >= -8_388_608
    raw = codec.pack_ir_raw("TestIR", q23)
    assert len(raw) == C.IR_RAW_SIZE


def test_end_to_end_client_and_simulator(catalog: FirmwareCatalog) -> None:
    sim = AmperoMiniSimulator(catalog)
    client = AmperoClient(catalog, sim)
    machine_type, bank, patch = client.connect()
    assert machine_type == C.MACHINE_TYPE_AMPERO_MINI
    assert bank == 1 and patch == 0

    # 1. Fetch global settings + overlap fix (BPM Sync & Looper FS4)
    sim.globals.bpm_sync = True
    sim.globals.looper_fs[3] = 3
    sim.globals.global_eq_on = True
    sim.globals.global_eq_params = [150, 16, 1000, 10, 8, 1040, 14, 65]
    g = client.fetch_globals()
    assert g.firmware_version == "V2.2"
    assert g.bpm_sync is True
    assert g.looper_fs[3] == 3
    assert g.global_eq_on is True
    assert g.global_eq_params == [150, 16, 1000, 10, 8, 1040, 14, 65]

    # 2. Read running preset & saved factory preset
    running = client.read_running_preset()
    factory0 = client.read_preset(0, 0)
    assert running.name == factory0.name

    # 3. Realtime edits (CC module toggle, effect change, synced param, tempo, chain, volume)
    client.set_module_enabled(7, True)  # DLY ON via CC 55
    assert sim.running_preset.modules[7].enabled is True

    dly_sweetie = catalog.get_module(7).effects[0]
    client.set_module_effect(7, dly_sweetie.pc_encode)
    # Turn Sync ON (param 3 = 1) and set Time (param 2) to subdivision 6 ("1/4T")
    client.set_module_param(7, dly_sweetie.pc_encode, 3, 1)
    client.set_module_param(7, dly_sweetie.pc_encode, 2, 6, synced=True, sync_wire_max=3980)
    assert sim.running_preset.modules[7].params[3] == 1
    assert sim.running_preset.modules[7].params[2] == 6

    client.set_patch_volume(77)
    assert sim.running_preset.volume == 77
    client.set_patch_tempo(142)
    assert sim.running_preset.tempo == 142

    new_chain = [3, 0, 1, 2, 4, 5, 6, 7, 8]
    client.set_signal_chain(new_chain)
    assert sim.running_preset.signal_chain == new_chain

    # 4. Write full preset to User slot 5 (P02-3) & read back
    edited = client.read_running_preset()
    edited.name = "Linux Rock"
    client.write_preset(edited, target_patch=5)
    saved = client.read_preset(1, 5)
    assert saved.name == "Linux Rock"
    assert saved.tempo == 142
    assert saved.volume == 77
    assert saved.signal_chain == new_chain
    assert saved.modules[7].params[2] == 6

    # 5. JSON export / import round-trip
    reimported = Preset.from_dict(saved.to_dict())
    assert reimported.name == "Linux Rock"
    assert reimported.modules[7].params[2] == 6

    # 6. User IR upload (295 packets), query, rename, delete
    progress_calls = []
    client.upload_user_ir(2, "Greenback 412", [0] * 1024, progress_cb=lambda cur, tot: progress_calls.append((cur, tot)))
    assert progress_calls[-1] == (295, 295)
    info = client.query_user_ir(2)
    assert not info.empty and info.name == "Greenback 412"
    client.rename_user_ir(2, "GB412Renamed")
    assert client.query_user_ir(2).name == "GB412Renamed"
    client.delete_user_ir(2)
    assert client.query_user_ir(2).empty

    # 7. Sound Clone upload (588 packets), query, rename, delete
    clone_progress = []
    client.upload_user_clone(
        6, "Plexi 1959", b"VTSI" + bytes(4096), progress_cb=lambda cur, tot: clone_progress.append((cur, tot))
    )
    assert clone_progress[-1] == (588, 588)
    cinfo = client.query_user_clone(6)
    assert not cinfo.empty and cinfo.name == "Plexi 1959"
    client.delete_user_clone(6)
    assert client.query_user_clone(6).empty

    # 8. Global EQ, Drum, Tuner, Looper
    client.set_global_eq_param(1, 18)  # +6 dB
    assert sim.globals.global_eq_params[1] == 18
    client.set_tuner_on(True)
    client.set_tuner_ref_pitch(442)
    assert sim.globals.tuner_on is True
    assert sim.globals.tuner_ref_pitch == 442
    client.set_drum_style(25)
    client.set_drum_volume(80)
    client.set_drum_tempo(130)
    client.set_drum_play(True)
    assert sim.globals.drum_style == 25
    assert sim.globals.drum_volume == 80
    assert sim.globals.drum_playing is True
    client.looper_half_speed(True)
    client.looper_reverse(True)
    assert sim.looper_half_speed is True
    assert sim.looper_reverse is True
    client.disconnect()
