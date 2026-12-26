"""Byte-exact Ampero Mini SysEx framing, preset/global serialization, SysBank.bin parser, and IR/Clone packers."""

from __future__ import annotations

import math
import struct
import wave
from io import BytesIO
from pathlib import Path
from typing import Iterable, Sequence

from ..catalog.models import (
    ExpSlot,
    FirmwareCatalog,
    GlobalSettings,
    ModuleState,
    Preset,
    QuickKnob,
)
from . import constants as C


# ---- SysEx Framing ----

def build_sysex(cmd: int, addr: int, data: Sequence[int] = ()) -> bytes:
    """Build a standard Ampero Mini SysEx frame."""
    header = bytes([
        C.SYSEX_START,
        C.SYSEX_MANUF[0],
        C.SYSEX_MANUF[1],
        C.SYSEX_DEVID,
        *C.SYSEX_PRODUCT_ID,
        cmd & 0x7F,
        (addr >> 24) & 0x7F,
        (addr >> 16) & 0x7F,
        (addr >> 8) & 0x7F,
        addr & 0x7F,
    ])
    payload = bytes(b & 0xFF for b in data)
    return header + payload + bytes([C.SYSEX_END])


def parse_sysex(msg: Sequence[int]) -> tuple[int, int, bytes] | None:
    """Parse an Ampero Mini SysEx frame into (cmd, addr, payload), or None if invalid."""
    if len(msg) < 14:
        return None
    if msg[0] != C.SYSEX_START or msg[-1] != C.SYSEX_END:
        return None
    if msg[1] != C.SYSEX_MANUF[0] or msg[2] != C.SYSEX_MANUF[1]:
        return None
    cmd = msg[8]
    addr = (msg[9] << 24) | (msg[10] << 16) | (msg[11] << 8) | msg[12]
    payload = bytes(msg[13:-1])
    return cmd, addr, payload


def build_cc(cc: int, value: int, channel: int = 0) -> bytes:
    return bytes([0xB0 | (channel & 0x0F), cc & 0x7F, max(0, min(127, int(value)))])


def build_pc(program: int, channel: int = 0) -> bytes:
    return bytes([0xC0 | (channel & 0x0F), max(0, min(127, int(program)))])


# ---- Nibble Pack / Merge Helpers (MidiDeal.c:158-243) ----

def pack8(buf: bytearray, byte_off: int, val: int) -> None:
    n = byte_off * 2
    v = int(val) & 0xFF
    buf[n] = (v >> 4) & 0x0F
    buf[n + 1] = v & 0x0F


def merge8(buf: Sequence[int], byte_off: int) -> int:
    n = byte_off * 2
    return ((buf[n] << 4) & 0xF0) | (buf[n + 1] & 0x0F)


def pack16(buf: bytearray, byte_off: int, val: int) -> None:
    n = byte_off * 2
    v = int(val) & 0xFFFF
    buf[n] = (v >> 12) & 0x0F
    buf[n + 1] = (v >> 8) & 0x0F
    buf[n + 2] = (v >> 4) & 0x0F
    buf[n + 3] = v & 0x0F


def merge16(buf: Sequence[int], byte_off: int) -> int:
    n = byte_off * 2
    return (
        ((buf[n] & 0x0F) << 12)
        | ((buf[n + 1] & 0x0F) << 8)
        | ((buf[n + 2] & 0x0F) << 4)
        | (buf[n + 3] & 0x0F)
    )


def pack32(buf: bytearray, byte_off: int, val: int) -> None:
    n = byte_off * 2
    v = int(val) & 0xFFFFFFFF
    for i in range(8):
        buf[n + i] = (v >> (28 - 4 * i)) & 0x0F


def merge32(buf: Sequence[int], byte_off: int) -> int:
    n = byte_off * 2
    out = 0
    for i in range(8):
        out = (out << 4) | (buf[n + i] & 0x0F)
    return out


def pack128(buf: bytearray, byte_off: int, val: int) -> None:
    """Base-128 split + nibble pack (`ArrayPack128`)."""
    n = byte_off * 2
    v = max(0, int(val))
    hi = (v // 128) & 0xFF
    lo = (v % 128) & 0xFF
    buf[n] = (hi >> 4) & 0x0F
    buf[n + 1] = hi & 0x0F
    buf[n + 2] = (lo >> 4) & 0x0F
    buf[n + 3] = lo & 0x0F


def merge128(buf: Sequence[int], byte_off: int) -> int:
    """Inverse of `ArrayPack128` (`ArrayMerge128`)."""
    n = byte_off * 2
    hi = ((buf[n] & 0x0F) << 4) | (buf[n + 1] & 0x0F)
    lo = ((buf[n + 2] & 0x0F) << 4) | (buf[n + 3] & 0x0F)
    return hi * 128 + lo


def nibbles_encode(raw: bytes) -> bytes:
    out = bytearray(len(raw) * 2)
    for i, b in enumerate(raw):
        out[2 * i] = (b >> 4) & 0x0F
        out[2 * i + 1] = b & 0x0F
    return bytes(out)


def nibbles_decode(nibbles: Sequence[int]) -> bytes:
    out = bytearray(len(nibbles) // 2)
    for i in range(len(out)):
        out[i] = ((nibbles[2 * i] & 0x0F) << 4) | (nibbles[2 * i + 1] & 0x0F)
    return bytes(out)


def calc_nibble_crc(data: Sequence[int]) -> int:
    return sum(data) & 0xFF


def verify_nibble_crc(blob: Sequence[int], data_len: int) -> bool:
    if len(blob) < data_len + 2:
        return False
    expected = calc_nibble_crc(blob[:data_len])
    actual = ((blob[data_len] & 0x0F) << 4) | (blob[data_len + 1] & 0x0F)
    return expected == actual


# ---- SyncTab Wire Scaling (MidiDeal.c:655-691, 1191-1221) ----

def mcu_param_to_wire(val: int, wire_max: int) -> int:
    """Scale synced subdivision index (0..10) to wire value so `(wire * 10) // wire_max == val`."""
    v = max(0, min(10, int(val)))
    if wire_max <= 0:
        return v
    # Ceiling ensures integer division back on MCU recovers exact subdivision `v`.
    return (v * wire_max + 9) // 10


def wire_param_to_mcu(wire_val: int, wire_max: int) -> int:
    """Convert wire value back to synced subdivision index (0..10)."""
    if wire_max <= 0:
        return max(0, min(10, int(wire_val)))
    return max(0, min(10, (int(wire_val) * 10) // wire_max))


# ---- Preset SysEx Wire Codec (920 bytes = 459*2 nibbles + 2-nibble CRC) ----

def encode_preset_wire(preset: Preset, catalog: FirmwareCatalog, force_user_bank: bool = False) -> bytes:
    """Serialize Preset into the 920-byte Ampero Mini SysEx wire blob (with CRC)."""
    buf = bytearray(C.PRESET_WIRE_TOTAL_SIZE)

    bank = 1 if force_user_bank else (preset.bank & 1)
    pack8(buf, 0, bank)
    pack8(buf, 1, max(0, min(98, preset.patch)))
    pack8(buf, 2, preset.delete_state & 1)
    pack8(buf, 3, max(0, min(99, preset.volume)))

    # Name: bytes 4..22 (19 bytes), null-padded
    name_bytes = preset.name.encode("ascii", errors="replace")[:18] + b"\x00"
    for i in range(19):
        pack8(buf, 4 + i, name_bytes[i] if i < len(name_bytes) else 0)
    pack8(buf, 23, 0)

    pack8(buf, 24, 0)  # CtrlState
    pack8(buf, 25, 0)  # Exp1State
    for i in range(9):
        pack8(buf, 26 + i, preset.ctrl_assign[i] & 0x07)
    pack8(buf, 35, preset.ctrl_fun & 0xFF)
    pack8(buf, 36, max(0, min(100, preset.exp1_vol_min)))
    pack8(buf, 37, max(0, min(100, preset.exp1_vol_max)))
    pack8(buf, 38, max(0, min(2, preset.exp1_vol_curve)))

    # 8 EXP slots: byte offsets 39..94 (7 bytes each)
    for k in range(8):
        slot = preset.exp_slots[k]
        base = 39 + k * 7
        pack8(buf, base + 0, slot.module_pc)
        pack16(buf, base + 1, slot.effect_pc)
        pack8(buf, base + 3, slot.param_idx)
        pack8(buf, base + 4, max(0, min(100, slot.min_val)))
        pack8(buf, base + 5, max(0, min(100, slot.max_val)))
        pack8(buf, base + 6, max(0, min(2, slot.curve)))

    # 9 Modules: byte offsets 95..391 (33 bytes each)
    for m_idx in range(9):
        mstate = preset.modules[m_idx]
        eff = catalog.get_effect_by_pc(m_idx, mstate.pc_encode)
        base = 95 + m_idx * 33
        pack8(buf, base + 0, 1 if mstate.enabled else 0)
        pack16(buf, base + 1, eff.pc_encode)
        for p_idx in range(15):
            raw_val = mstate.params[p_idx] if p_idx < len(mstate.params) else 0
            if p_idx < len(eff.params):
                pspec = eff.params[p_idx]
                if eff.is_param_synced(p_idx, mstate.params) and pspec.sync_wire_max:
                    wire_val = mcu_param_to_wire(raw_val, pspec.sync_wire_max)
                else:
                    wire_val = raw_val
            else:
                wire_val = 0
            pack128(buf, base + 3 + p_idx * 2, wire_val)

    pack32(buf, 392, max(40, min(250, preset.tempo)))

    # 3 Quick Access Knobs: byte offsets 396..407 (4 bytes each)
    for i in range(3):
        knob = preset.knobs[i]
        base = 396 + i * 4
        pack8(buf, base + 0, knob.module_pc)
        pack16(buf, base + 1, knob.effect_pc if knob.module_pc >= 3 else 0)
        pack8(buf, base + 3, knob.param_idx)

    pack8(buf, 408, preset.ctrl_tap_flag & 1)

    # Signal chain order: 9 x uint16 at 409..426
    chain = preset.signal_chain if sorted(preset.signal_chain) == list(range(9)) else list(range(9))
    for i in range(9):
        pack16(buf, 409 + i * 2, chain[i])

    pack8(buf, 427, preset.ctrl_led & 1)
    pack8(buf, 428, preset.exp_targets[0] & 1)
    pack8(buf, 429, preset.exp_targets[1] & 1)
    pack8(buf, 430, preset.vol_position & 1)

    # Reserved 431..458 remain 0
    crc = calc_nibble_crc(buf[: C.PRESET_WIRE_DATA_LEN])
    buf[C.PRESET_WIRE_DATA_LEN] = (crc >> 4) & 0x0F
    buf[C.PRESET_WIRE_DATA_LEN + 1] = crc & 0x0F
    return bytes(buf)


def decode_preset_wire(blob: Sequence[int], catalog: FirmwareCatalog, check_crc: bool = True) -> Preset:
    """Deserialize 920-byte Ampero Mini SysEx preset blob into Preset."""
    if len(blob) < C.PRESET_WIRE_TOTAL_SIZE:
        raise ValueError(f"Preset blob too short: {len(blob)} < {C.PRESET_WIRE_TOTAL_SIZE}")
    if check_crc and not verify_nibble_crc(blob, C.PRESET_WIRE_DATA_LEN):
        raise ValueError("Preset wire checksum mismatch")

    bank = merge8(blob, 0) & 1
    patch = merge8(blob, 1)
    delete_state = merge8(blob, 2)
    volume = min(99, merge8(blob, 3))

    raw_name = bytes(merge8(blob, 4 + i) for i in range(19))
    name = raw_name.split(b"\x00", 1)[0].replace(b"\xff", b"").decode("ascii", errors="replace").strip()

    ctrl_assign = [merge8(blob, 26 + i) & 0x07 for i in range(9)]
    ctrl_fun = merge8(blob, 35)
    exp1_vol_min = min(100, merge8(blob, 36))
    exp1_vol_max = min(100, merge8(blob, 37))
    exp1_vol_curve = min(2, merge8(blob, 38))

    exp_slots: list[ExpSlot] = []
    for k in range(8):
        base = 39 + k * 7
        exp_slots.append(
            ExpSlot(
                module_pc=merge8(blob, base + 0),
                effect_pc=merge16(blob, base + 1),
                param_idx=merge8(blob, base + 3),
                min_val=min(100, merge8(blob, base + 4)),
                max_val=min(100, merge8(blob, base + 5)),
                curve=min(2, merge8(blob, base + 6)),
            )
        )

    modules: list[ModuleState] = []
    for m_idx in range(9):
        base = 95 + m_idx * 33
        enabled = merge8(blob, base + 0) != 0
        pc_encode = merge16(blob, base + 1)
        eff = catalog.get_effect_by_pc(m_idx, pc_encode)
        wire_params = [merge128(blob, base + 3 + p_idx * 2) for p_idx in range(15)]
        params = list(wire_params)
        # Convert synced params from scaled wire value back to subdivision 0..10
        for p_idx, pspec in enumerate(eff.params):
            if pspec.sync_switch is not None and pspec.sync_wire_max:
                if wire_params[pspec.sync_switch] != 0:
                    params[p_idx] = wire_param_to_mcu(wire_params[p_idx], pspec.sync_wire_max)
        modules.append(ModuleState(enabled=enabled, pc_encode=eff.pc_encode, params=params))

    tempo = max(40, min(250, merge32(blob, 392) or 120))

    knobs: list[QuickKnob] = []
    for i in range(3):
        base = 396 + i * 4
        knobs.append(
            QuickKnob(
                module_pc=merge8(blob, base + 0),
                effect_pc=merge16(blob, base + 1),
                param_idx=merge8(blob, base + 3),
            )
        )

    ctrl_tap_flag = merge8(blob, 408)
    signal_chain = [merge16(blob, 409 + i * 2) for i in range(9)]
    if sorted(signal_chain) != list(range(9)):
        signal_chain = list(range(9))
    ctrl_led = merge8(blob, 427)
    exp_targets = [merge8(blob, 428) & 1, merge8(blob, 429) & 1]
    vol_position = merge8(blob, 430) & 1

    return Preset(
        bank=bank,
        patch=patch,
        delete_state=delete_state,
        name=name,
        volume=volume,
        tempo=tempo,
        vol_position=vol_position,
        ctrl_assign=ctrl_assign,
        ctrl_fun=ctrl_fun,
        ctrl_tap_flag=ctrl_tap_flag,
        ctrl_led=ctrl_led,
        exp1_vol_min=exp1_vol_min,
        exp1_vol_max=exp1_vol_max,
        exp1_vol_curve=exp1_vol_curve,
        exp_targets=exp_targets,
        exp_slots=exp_slots,
        modules=modules,
        signal_chain=signal_chain,
        knobs=knobs,
    )


# ---- Global Dump Codec (202 bytes = 100*2 nibbles + 2-nibble CRC) ----

def encode_global_wire(g: GlobalSettings) -> bytes:
    """Serialize GlobalSettings into the 202-byte MIDI_GLOBAL_DATA payload (matching firmware layout)."""
    buf = bytearray(C.GLOBAL_WIRE_TOTAL_SIZE)

    pack8(buf, 0, max(0, g.tuner_ref_pitch - 435))
    pack8(buf, 1, 1 if g.tuner_on else 0)
    pack8(buf, 2, 1 if g.drum_playing else 0)
    pack8(buf, 3, max(0, min(99, g.drum_style)))
    pack8(buf, 4, max(0, min(99, g.drum_volume)))

    # Firmware version: e.g. "V2.2" -> [0, 2, 2, 0]
    maj, min_v = 2, 2
    ver_clean = g.firmware_version.lstrip("vV")
    parts = ver_clean.split(".")
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        maj, min_v = int(parts[0]), int(parts[1])
    pack8(buf, 5, 0)
    pack8(buf, 6, maj)
    pack8(buf, 7, min_v)
    pack8(buf, 8, 0)

    pack8(buf, 9, g.input_gain)
    pack8(buf, 10, g.unbal_output)
    pack8(buf, 11, g.bal_output)
    pack8(buf, 12, g.unbal_out_mode)
    pack16(buf, 13, max(40, min(250, g.drum_tempo)))

    for i in range(11):
        pack8(buf, 15 + i, g.fs_funcs[i] if i < len(g.fs_funcs) else 0)

    pack8(buf, 26, 0)  # BufferSize
    pack8(buf, 27, g.brightness)
    pack8(buf, 28, g.contrast)
    pack8(buf, 29, g.midi_channel)
    pack8(buf, 30, 0)  # CabState
    pack8(buf, 31, 0)
    pack8(buf, 32, g.usb_audio_l)
    pack8(buf, 33, g.usb_audio_r)
    pack8(buf, 34, 0)  # Nocab
    pack16(buf, 35, ((1 if g.nocab_l else 0) << 8) | (1 if g.nocab_r else 0))
    pack8(buf, 37, 1 if g.bank_preselect else 0)
    pack8(buf, 38, g.exp2_connect_type)

    for i in range(5):
        pack8(buf, 39 + i, g.ext_fs_funcs[i] if i < len(g.ext_fs_funcs) else 0)

    pack8(buf, 44, g.usb_input_gain)
    pack8(buf, 45, 1 if g.drum_looper_sync else 0)
    pack8(buf, 46, g.name_num_sel)
    pack8(buf, 47, g.usb_out_gain)
    pack8(buf, 48, g.skin_type)
    pack8(buf, 49, g.language_type)
    pack8(buf, 50, g.looper_fs[0] if len(g.looper_fs) > 0 else 0)
    pack8(buf, 51, g.looper_fs[1] if len(g.looper_fs) > 1 else 0)
    pack8(buf, 52, g.looper_fs[2] if len(g.looper_fs) > 2 else 0)

    # Firmware overlap: byte 53 = GlobalEqOnoff, bytes 54..69 = GlobalEqPara1..8 (+100 offset)
    pack8(buf, 53, 1 if g.global_eq_on else 0)
    for i in range(8):
        pack16(buf, 54 + i * 2, g.global_eq_params[i] + 100)

    crc = calc_nibble_crc(buf[:200])
    buf[200] = (crc >> 4) & 0x0F
    buf[201] = crc & 0x0F
    return bytes(buf)


def decode_global_wire(blob: Sequence[int], base: GlobalSettings | None = None, check_crc: bool = True) -> GlobalSettings:
    """Decode the 202-byte MIDI_GLOBAL_DATA response into GlobalSettings."""
    if len(blob) < C.GLOBAL_WIRE_TOTAL_SIZE:
        raise ValueError(f"Global blob too short: {len(blob)}")
    if check_crc and not verify_nibble_crc(blob, 200):
        raise ValueError("Global wire checksum mismatch")

    g = GlobalSettings() if base is None else base

    ref_raw = merge8(blob, 0)
    g.tuner_ref_pitch = max(432, min(447, 435 + ref_raw))
    g.tuner_on = merge8(blob, 1) != 0
    g.drum_playing = merge8(blob, 2) != 0
    g.drum_style = min(99, merge8(blob, 3))
    g.drum_volume = min(99, merge8(blob, 4))

    maj = merge8(blob, 6)
    min_v = merge8(blob, 7)
    g.firmware_version = f"V{maj}.{min_v}"

    g.input_gain = min(40, merge8(blob, 9))
    g.unbal_output = merge8(blob, 10) & 1
    g.bal_output = merge8(blob, 11) & 1
    g.unbal_out_mode = merge8(blob, 12) & 1
    g.drum_tempo = max(40, min(250, merge16(blob, 13) or 120))

    g.fs_funcs = [merge8(blob, 15 + i) for i in range(11)]
    g.brightness = merge8(blob, 27) & 1
    g.contrast = min(100, merge8(blob, 28))
    g.midi_channel = min(16, merge8(blob, 29))
    g.usb_audio_l = merge8(blob, 32) & 1
    g.usb_audio_r = merge8(blob, 33) & 1

    cab_iso = merge16(blob, 35)
    g.nocab_l = ((cab_iso >> 8) & 0xFF) != 0
    g.nocab_r = (cab_iso & 0xFF) != 0
    g.bank_preselect = merge8(blob, 37) != 0
    g.exp2_connect_type = min(2, merge8(blob, 38))
    g.ext_fs_funcs = [merge8(blob, 39 + i) for i in range(5)]
    g.usb_input_gain = min(40, merge8(blob, 44))
    g.drum_looper_sync = merge8(blob, 45) != 0
    g.name_num_sel = merge8(blob, 46) & 1
    g.usb_out_gain = min(26, merge8(blob, 47))
    g.skin_type = min(6, merge8(blob, 48))
    g.language_type = min(8, merge8(blob, 49))
    g.looper_fs[0] = min(3, merge8(blob, 50))
    g.looper_fs[1] = min(3, merge8(blob, 51))
    g.looper_fs[2] = min(3, merge8(blob, 52))

    # Firmware overlap: bytes 53..69 contain Global EQ (looper_fs[3] and bpm_sync must be queried separately)
    g.global_eq_on = merge8(blob, 53) != 0
    eq_vals: list[int] = []
    for i, (_lbl, lo, hi, default, _fmt) in enumerate(C.GLOBAL_EQ_SPECS):
        raw = merge16(blob, 54 + i * 2)
        unbiased = raw - 100
        if lo <= unbiased <= hi:
            eq_vals.append(unbiased)
        else:
            eq_vals.append(default)
    g.global_eq_params = eq_vals
    return g


# ---- SysBank.bin & SysWavIR.bin Parsers ----

PRESET_FLASH_STRUCT = struct.Struct("<19sBH12H12H180H12B2H8B8B8B2B2B2B8B8B8BHHH12HI3H3H3HHH")
assert PRESET_FLASH_STRUCT.size == 556


def parse_flash_preset(raw: bytes, bank: int, patch: int, catalog: FirmwareCatalog) -> Preset:
    """Parse a 556-byte flash `PresetPara_t` record from SysBank.bin."""
    if len(raw) != 556:
        raise ValueError(f"Expected 556 bytes, got {len(raw)}")
    fields = PRESET_FLASH_STRUCT.unpack(raw)
    crc_expected = sum(raw[:554]) & 0xFFFF
    crc_actual = fields[-1]
    if crc_expected != crc_actual:
        raise ValueError(f"Flash preset CRC mismatch at patch {patch}: {crc_actual:#x} != {crc_expected:#x}")

    idx = 0
    name_raw: bytes = fields[idx]; idx += 1
    vol_position: int = fields[idx]; idx += 1
    patch_vol_raw: int = fields[idx]; idx += 1
    algor_seq = list(fields[idx : idx + 12]); idx += 12
    load_algor = list(fields[idx : idx + 12]); idx += 12
    algor_para_flat = list(fields[idx : idx + 180]); idx += 180
    algor_onoff = list(fields[idx : idx + 12]); idx += 12
    exp_target = list(fields[idx : idx + 2]); idx += 2
    exp_mode = list(fields[idx : idx + 8]); idx += 8
    exp_effect = list(fields[idx : idx + 8]); idx += 8
    exp_para = list(fields[idx : idx + 8]); idx += 8
    exp_vol_min = list(fields[idx : idx + 2]); idx += 2
    exp_vol_max = list(fields[idx : idx + 2]); idx += 2
    exp_vol_curve = list(fields[idx : idx + 2]); idx += 2
    exp_alg_min = list(fields[idx : idx + 8]); idx += 8
    exp_alg_max = list(fields[idx : idx + 8]); idx += 8
    exp_alg_curve = list(fields[idx : idx + 8]); idx += 8
    ctrl_tap_flag: int = fields[idx]; idx += 1
    ctrl_fun: int = fields[idx]; idx += 1
    ctrl_led: int = fields[idx]; idx += 1
    ctrl_fun_model = list(fields[idx : idx + 12]); idx += 12
    tap_tempo_ms: int = fields[idx]; idx += 1
    knob_mode = list(fields[idx : idx + 3]); idx += 3
    knob_effect = list(fields[idx : idx + 3]); idx += 3
    knob_para = list(fields[idx : idx + 3]); idx += 3

    name = name_raw.split(b"\x00", 1)[0].replace(b"\xff", b"").decode("ascii", errors="replace").strip()
    volume = max(0, min(99, int(patch_vol_raw * 99 / 255 + 0.5)))
    tempo = max(40, min(250, int(round(60000.0 / tap_tempo_ms)))) if tap_tempo_ms > 0 else 120

    modules: list[ModuleState] = []
    for m in range(9):
        pc_encode = load_algor[m]  # Flash stores PC-encoded IDs!
        eff = catalog.get_effect_by_pc(m, pc_encode)
        raw_params = algor_para_flat[m * 15 : (m + 1) * 15]
        clean_params = [
            0 if (p_i >= len(eff.params) or v == 0xFFFF) else v
            for p_i, v in enumerate(raw_params)
        ]
        modules.append(ModuleState(enabled=algor_onoff[m] != 0, pc_encode=eff.pc_encode, params=clean_params))

    exp_slots: list[ExpSlot] = []
    for k in range(8):
        mcu_mod = exp_mode[k]
        mod_pc = C.EXP_MCU_TO_PC.get(mcu_mod, 0)
        eff_pc = catalog.mcu_to_pc(mcu_mod, exp_effect[k]) if 0 <= mcu_mod <= 8 else 0
        exp_slots.append(
            ExpSlot(
                module_pc=mod_pc,
                effect_pc=eff_pc,
                param_idx=0 if exp_para[k] == 0xFF else exp_para[k],
                min_val=min(100, exp_alg_min[k]),
                max_val=min(100, exp_alg_max[k]),
                curve=min(2, exp_alg_curve[k]),
            )
        )

    knobs: list[QuickKnob] = []
    for i in range(3):
        mcu_mod = knob_mode[i]
        mod_pc = C.KNOB_MCU_TO_PC.get(mcu_mod, 0)
        eff_pc = catalog.mcu_to_pc(mcu_mod, knob_effect[i]) if 0 <= mcu_mod <= 8 else 0
        knobs.append(QuickKnob(module_pc=mod_pc, effect_pc=eff_pc, param_idx=0 if knob_para[i] == 0xFF else knob_para[i]))

    chain = algor_seq[:9]
    if sorted(chain) != list(range(9)):
        chain = list(range(9))

    return Preset(
        bank=bank,
        patch=patch,
        delete_state=0,
        name=name,
        volume=volume,
        tempo=tempo,
        vol_position=vol_position & 1,
        ctrl_assign=[ctrl_fun_model[m] & 0x07 for m in range(9)],
        ctrl_fun=ctrl_fun,
        ctrl_tap_flag=ctrl_tap_flag & 1,
        ctrl_led=ctrl_led & 1,
        exp1_vol_min=min(100, exp_vol_min[0]),
        exp1_vol_max=min(100, exp_vol_max[0]),
        exp1_vol_curve=min(2, exp_vol_curve[0]),
        exp_targets=[exp_target[0] & 1, exp_target[1] & 1],
        exp_slots=exp_slots,
        modules=modules,
        signal_chain=chain,
        knobs=knobs,
    )


def load_sysbank_presets(sysbank_path: Path, catalog: FirmwareCatalog, bank: int = 0) -> list[Preset]:
    """Load all 99 factory presets from Tools/Bin/SysBank.bin."""
    data = sysbank_path.read_bytes()
    presets: list[Preset] = []
    for idx in range(99):
        chunk = data[idx * 556 : (idx + 1) * 556]
        presets.append(parse_flash_preset(chunk, bank=bank, patch=idx, catalog=catalog))
    return presets


# ---- User IR (.wav -> 44.1 kHz 1024-sample Q23 int32) & Clone (.clo) Packers ----

def wav_bytes_to_ir_samples(wav_bytes: bytes, target_rate: int = 44100, target_samples: int = 1024) -> list[int]:
    """Decode a WAV file (PCM 8/16/24/32-bit or IEEE float32) and convert to 1024 Q23 int32 samples at 44.1 kHz."""
    # Check RIFF header to support IEEE float (format tag 3) in addition to standard PCM (tag 1)
    if len(wav_bytes) < 44 or wav_bytes[:4] != b"RIFF" or wav_bytes[8:12] != b"WAVE":
        raise ValueError("Invalid WAV file header")

    fmt_tag = 1
    channels = 1
    sample_rate = 44100
    bits_per_sample = 16
    raw_data = b""

    pos = 12
    while pos + 8 <= len(wav_bytes):
        chunk_id = wav_bytes[pos : pos + 4]
        chunk_size = struct.unpack_from("<I", wav_bytes, pos + 4)[0]
        body = wav_bytes[pos + 8 : pos + 8 + chunk_size]
        if chunk_id == b"fmt " and len(body) >= 16:
            fmt_tag, channels, sample_rate, _br, _ba, bits_per_sample = struct.unpack_from("<HHIIHH", body, 0)
            if fmt_tag == 0xFFFE and len(body) >= 40:  # WAVE_FORMAT_EXTENSIBLE
                sub_tag = struct.unpack_from("<H", body, 24)[0]
                fmt_tag = sub_tag
        elif chunk_id == b"data":
            raw_data = body
        pos += 8 + chunk_size + (chunk_size & 1)

    if not raw_data:
        raise ValueError("WAV file contains no audio data chunk")

    # Decode into normalized float samples [-1.0, +1.0] (mono: take channel 0 or average)
    bytes_per_sample = bits_per_sample // 8
    frame_size = bytes_per_sample * channels
    n_frames = len(raw_data) // frame_size
    floats: list[float] = []

    if fmt_tag == 3 and bits_per_sample == 32:
        for i in range(n_frames):
            s = struct.unpack_from("<f", raw_data, i * frame_size)[0]
            floats.append(max(-1.0, min(1.0, float(s))))
    elif fmt_tag == 1 and bits_per_sample == 16:
        for i in range(n_frames):
            s = struct.unpack_from("<h", raw_data, i * frame_size)[0]
            floats.append(s / 32768.0)
    elif fmt_tag == 1 and bits_per_sample == 24:
        for i in range(n_frames):
            off = i * frame_size
            b0, b1, b2 = raw_data[off], raw_data[off + 1], raw_data[off + 2]
            val = b0 | (b1 << 8) | (b2 << 16)
            if val & 0x800000:
                val -= 0x1000000
            floats.append(val / 8388608.0)
    elif fmt_tag == 1 and bits_per_sample == 32:
        for i in range(n_frames):
            s = struct.unpack_from("<i", raw_data, i * frame_size)[0]
            floats.append(s / 2147483648.0)
    elif fmt_tag == 1 and bits_per_sample == 8:
        for i in range(n_frames):
            floats.append((raw_data[i * frame_size] - 128) / 128.0)
    else:
        raise ValueError(f"Unsupported WAV format: tag={fmt_tag}, bits={bits_per_sample}")

    if not floats:
        return [0] * target_samples

    # Resample to 44.1 kHz if needed (linear interpolation is clean & fast for short IRs)
    if sample_rate != target_rate and sample_rate > 0:
        ratio = sample_rate / float(target_rate)
        out_len = min(target_samples, max(1, int(math.ceil(len(floats) / ratio))))
        resampled: list[float] = []
        for i in range(out_len):
            src_pos = i * ratio
            idx0 = int(src_pos)
            frac = src_pos - idx0
            if idx0 + 1 < len(floats):
                val = floats[idx0] * (1.0 - frac) + floats[idx0 + 1] * frac
            elif idx0 < len(floats):
                val = floats[idx0]
            else:
                val = 0.0
            resampled.append(val)
        floats = resampled

    # Truncate or zero-pad to 1024 samples and convert to signed 24-bit Q23 int32
    q23_scale = 8388608.0
    samples: list[int] = []
    for i in range(target_samples):
        s = floats[i] if i < len(floats) else 0.0
        q = int(round(s * q23_scale))
        samples.append(max(-8388608, min(8388607, q)))
    return samples


def pack_ir_raw(name: str, samples_q23: Sequence[int]) -> bytes:
    """Build the 4128-byte `IRWav_t` binary payload (32B name + 1024 x int32 Q23)."""
    if len(samples_q23) != 1024:
        raise ValueError(f"IR must have 1024 samples, got {len(samples_q23)}")
    clean = name.encode("ascii", errors="replace")[:15] + b"\x00"
    name_block = clean.ljust(16, b"\x00") + b"\xff" * 16
    wav_block = struct.pack("<1024i", *(int(s) for s in samples_q23))
    return name_block + wav_block


def pack_clone_raw(name: str, clo_bytes: bytes) -> bytes:
    """Build the 8224-byte `CloneNam_t` binary payload (32B name + 8192B VTSI data)."""
    if len(clo_bytes) > 8192:
        raise ValueError(f"Clone data too large ({len(clo_bytes)} bytes, max 8192)")
    clean = name.encode("ascii", errors="replace")[:15] + b"\x00"
    name_block = clean.ljust(32, b"\x00")
    data_block = clo_bytes.ljust(8192, b"\x00")
    return name_block + data_block


def build_bulk_packets(raw: bytes, slot: int, data_size: int = 14) -> list[tuple[int, bytes]]:
    """Split raw IR (4128B) or Clone (8224B) bytes into indexed 33-byte SysEx packet payloads."""
    total_packs = len(raw) // data_size  # 294 for IR (0..294 = 295 pkts), 587 for Clone (0..587 = 588 pkts)
    padded = raw.ljust((total_packs + 1) * data_size, b"\x00")
    packets: list[tuple[int, bytes]] = []
    for pack_num in range(total_packs + 1):
        chunk = padded[pack_num * data_size : (pack_num + 1) * data_size]
        nibbles = nibbles_encode(chunk)
        crc = calc_nibble_crc(nibbles)
        payload = bytes([
            slot & 0x7F,
            (pack_num >> 7) & 0x7F,
            pack_num & 0x7F,
            *nibbles,
            (crc >> 4) & 0x0F,
            crc & 0x0F,
        ])
        packets.append((pack_num, payload))
    return packets


def calc_waveform_nibble_checksum(raw_data: bytes) -> int:
    """Checksum returned by UploadIRData / UploadCloneData for waveform/model bytes."""
    total = 0
    for b in raw_data:
        total += ((b >> 4) & 0x0F) + (b & 0x0F)
    return total & 0xFF
