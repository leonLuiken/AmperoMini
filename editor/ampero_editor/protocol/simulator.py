"""Byte-accurate Ampero Mini V2.2 firmware simulator over MidiTransport.

Loads real factory presets from Tools/Bin/SysBank.bin when present and emulates the exact
USB-MIDI SysEx & CC protocol of MainMCU/Components/MIDI/MidiDeal.c.
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from typing import Callable

from ..catalog.models import FirmwareCatalog, GlobalSettings, Preset
from . import codec
from . import constants as C
from .transport import MidiTransport


def _resolve_sysbank_path() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "ampero_editor" / "data" / "SysBank.bin"
        if bundled.exists():
            return bundled
    return Path(__file__).resolve().parents[3] / "Tools" / "Bin" / "SysBank.bin"


DEFAULT_SYSBANK_PATH = _resolve_sysbank_path()


class AmperoMiniSimulator(MidiTransport):
    """Virtual Ampero Mini V2.2 device implementing the exact firmware MIDI/SysEx protocol."""

    def __init__(
        self,
        catalog: FirmwareCatalog,
        sysbank_path: Path | None = DEFAULT_SYSBANK_PATH,
        simulated_latency_s: float = 0.0,
    ) -> None:
        super().__init__()
        self.catalog = catalog
        self.simulated_latency_s = simulated_latency_s
        self._open = False
        self._lock = threading.RLock()

        # Banks: factory[0..98] (bank=0), user[0..98] (bank=1)
        if sysbank_path is not None and sysbank_path.exists():
            self.factory_presets: list[Preset] = codec.load_sysbank_presets(sysbank_path, catalog, bank=0)
            self.user_presets: list[Preset] = [p.clone() for p in self.factory_presets]
            for p in self.user_presets:
                p.bank = 1
        else:
            self.factory_presets = [self._make_default_preset(0, i) for i in range(99)]
            self.user_presets = [self._make_default_preset(1, i) for i in range(99)]

        self.current_bank: int = 1   # 1=User, 0=Factory
        self.current_patch: int = 0  # 0..98
        self.running_preset: Preset = self.user_presets[0].clone()
        self.globals = GlobalSettings()
        self.midi_sync = False
        self._cc0_factory = False  # CC0command = !cc_val

        # Looper internal state
        self.looper_screen = False
        self.looper_state = 0      # 0=OFF, 1=REC, 2=PLAY, 3=DUB, 4=STOP, 5=CLEAR
        self.looper_half_speed = False
        self.looper_reverse = False
        self.looper_rec_level = 50
        self.looper_loop_level = 50
        self.looper_pre = False
        self.drum_screen = False
        self.screen_locked = False

        # User IR slots (0..9): (name, raw_4096_bytes_or_None)
        self.user_irs: list[tuple[str, bytes | None]] = [("", None) for _ in range(10)]
        self.user_irs[0] = ("Custom 4x12 V30", bytes([0x10, 0x00, 0x00, 0x00]) * 1024)
        self.user_clones: list[tuple[str, bytes | None]] = [("", None) for _ in range(10)]
        self.user_clones[5] = ("JCM800 Mod", b"VTSI" + bytes(8188))

        # Chunked transfer state (Device -> Host and Host -> Device)
        self._tx_blob: bytes = b""
        self._tx_bank: int = 1
        self._tx_patch: int = 0
        self._tx_chunk_size: int = C.PRESET_CHUNK_SIZE
        self._tx_pack_num: int = 0
        self._tx_cur: int = 0
        self._tx_is_current: bool = False

        self._rx_buf: bytearray = bytearray()
        self._rx_total_size: int = 0
        self._rx_chunk_size: int = C.PRESET_CHUNK_SIZE
        self._rx_bank: int = 1
        self._rx_patch: int = 0
        self._rx_is_current: bool = False

        # Bulk IR / Clone RX buffers
        self._ir_rx_nibbles: bytearray = bytearray(C.IR_RAW_SIZE * 2 + 64)
        self._clone_rx_nibbles: bytearray = bytearray(C.CLONE_RAW_SIZE * 2 + 64)

        self._last_tap_ms: float | None = None

    def _make_default_preset(self, bank: int, patch: int) -> Preset:
        p = Preset(bank=bank, patch=patch, name=f"{'User' if bank == 1 else 'Factory'} {patch + 1:02d}")
        for m in range(9):
            eff = self.catalog.get_module(m).effects[0]
            p.modules[m].pc_encode = eff.pc_encode
            p.modules[m].params = eff.default_params()
        p.modules[2].enabled = True  # AMP on
        p.modules[4].enabled = True  # CAB on
        return p

    @property
    def name(self) -> str:
        return "Ampero Mini Simulator (V2.2)"

    @property
    def is_open(self) -> bool:
        return self._open

    def open(self) -> None:
        self._open = True

    def close(self) -> None:
        self._open = False
        self.midi_sync = False

    def _reply(self, msg: bytes) -> None:
        if self.simulated_latency_s > 0:
            time.sleep(self.simulated_latency_s)
        self._emit(msg)

    def _reply_sysex(self, addr: int, data: bytes | list[int] = b"") -> None:
        self._reply(codec.build_sysex(C.CMD_DATA_SEND, addr, data))

    def send(self, data: bytes) -> None:
        if not self._open:
            raise RuntimeError("Simulator transport is not open")
        if not data:
            return
        with self._lock:
            status = data[0]
            if status == C.SYSEX_START:
                parsed = codec.parse_sysex(data)
                if parsed is not None:
                    cmd, addr, payload = parsed
                    if cmd == C.CMD_DATA_REQUEST:
                        self._handle_sysex_request(addr, payload)
                    else:
                        self._handle_sysex_send(addr, payload)
            elif (status & 0xF0) == 0xC0 and len(data) >= 2:
                self._handle_pc(data[1])
            elif (status & 0xF0) == 0xB0 and len(data) >= 3:
                self._handle_cc(data[1], data[2])

    # ---- Program Change & CC ----

    def _load_preset(self, bank: int, patch: int) -> None:
        patch = max(0, min(98, patch))
        bank = bank & 1
        self.current_bank = bank
        self.current_patch = patch
        src = self.user_presets[patch] if bank == 1 else self.factory_presets[patch]
        self.running_preset = src.clone()

    def _handle_pc(self, program: int) -> None:
        patch = min(98, program)
        bank = 0 if self._cc0_factory else 1
        self._load_preset(bank, patch)

    def _handle_cc(self, cc: int, val: int) -> None:
        if cc == C.CC_BANK_SELECT:
            self._cc0_factory = (val == 0)
        elif cc == C.CC_PATCH_VOLUME:
            self.running_preset.volume = min(99, val)
        elif cc == C.CC_VOLUME_EXP_POSITION:
            self.running_preset.vol_position = 1 if val >= 1 else 0
        elif cc == C.CC_EXP_1_ONOFF:
            self.running_preset.exp_targets[0] = 1 if val >= 64 else 0
        elif cc in (C.CC_BANK_DEL, C.CC_BANK_ADD, C.CC_PATCH_DEL, C.CC_PATCH_ADD):
            cur_idx = (0 if self.current_bank == 1 else 99) + self.current_patch
            delta = {C.CC_BANK_DEL: -3, C.CC_BANK_ADD: 3, C.CC_PATCH_DEL: -1, C.CC_PATCH_ADD: 1}[cc]
            new_idx = (cur_idx + delta) % 198
            self._load_preset(1 if new_idx < 99 else 0, new_idx % 99)
        elif C.CC_MODULE_ONOFF_BASE <= cc <= C.CC_MODULE_ONOFF_BASE + 8:
            mod = cc - C.CC_MODULE_ONOFF_BASE
            self.running_preset.modules[mod].enabled = val >= 64
        elif cc == C.CC_TUNER_ONOFF:
            self.globals.tuner_on = val >= 64
        elif cc == C.CC_DRUM_SCREEN_ONOFF:
            self.drum_screen = val >= 64
        elif cc == C.CC_DRUM_PLAY_STOP:
            self.globals.drum_playing = val >= 64
        elif cc == C.CC_DRUM_STYLE:
            self.globals.drum_style = min(99, val)
        elif cc == C.CC_DRUM_VOLUME:
            self.globals.drum_volume = min(99, val)
        elif cc == C.CC_DRUM_TEMPO_H:
            self.globals.drum_tempo = min(250, val + 128)
        elif cc == C.CC_DRUM_TEMPO_L:
            self.globals.drum_tempo = max(40, val)
        elif cc == C.CC_LOOPER_SCREEN_ONOFF:
            self.looper_screen = val >= 64
        elif cc == C.CC_LOOPER_REC_OVERDUB:
            if self.looper_state in (0, 5):
                self.looper_state = 1
            elif self.looper_state in (1, 3, 4):
                self.looper_state = 2
            elif self.looper_state == 2:
                self.looper_state = 3
        elif cc == C.CC_LOOPER_PLAY_STOP:
            self.looper_state = 2 if val >= 64 else 4
        elif cc == C.CC_LOOPER_SPEED:
            self.looper_half_speed = val < 64
        elif cc == C.CC_LOOPER_PLAY_BACK:
            self.looper_reverse = val < 64
        elif cc == C.CC_LOOPER_CLEAR:
            self.looper_state = 5
        elif cc == C.CC_LOOPER_REC_LEVEL:
            self.looper_rec_level = min(99, val)
        elif cc == C.CC_LOOPER_LOOP_LEVEL:
            self.looper_loop_level = min(99, val)
        elif cc == C.CC_LOOPER_PRE_POST:
            self.looper_state = 5
            self.looper_pre = val >= 64
        elif cc == C.CC_CTRL_ONOFF:
            if self.running_preset.ctrl_fun == 0:
                self.running_preset.ctrl_led ^= 1
                for m in range(9):
                    if self.running_preset.ctrl_assign[m] & 1:
                        self.running_preset.modules[m].enabled = not self.running_preset.modules[m].enabled
        elif cc in (C.CC_CTRL1_SWITCH, C.CC_CTRL2_SWITCH, C.CC_CTRL3_SWITCH):
            bit = 1 << (cc - C.CC_CTRL1_SWITCH)
            for m in range(9):
                if self.running_preset.ctrl_assign[m] & bit:
                    self.running_preset.modules[m].enabled = not self.running_preset.modules[m].enabled
        elif cc == C.CC_TEMPO_MSB:
            self.running_preset.tempo = max(40, min(250, val * 128 + (self.running_preset.tempo % 128)))
        elif cc == C.CC_TEMPO_LSB:
            self.running_preset.tempo = max(40, min(250, (self.running_preset.tempo // 128) * 128 + val))
        elif cc == C.CC_TAP_TEMPO:
            now = time.monotonic() * 1000.0
            if self._last_tap_ms is not None:
                diff = now - self._last_tap_ms
                if 240.0 <= diff <= 1500.0:
                    self.running_preset.tempo = max(40, min(250, int(round(60000.0 / diff))))
            self._last_tap_ms = now
        elif cc == C.CC_SCREEN_LOCK_UNLOCK:
            self.screen_locked = val < 64

    # ---- SysEx Request (CMD = 0x11) ----

    def _handle_sysex_request(self, addr: int, payload: bytes) -> None:
        if addr == C.ADDR_SOFTWARE_STATE:
            self._reply_sysex(addr, [0x01, C.MACHINE_TYPE_AMPERO_MINI])
        elif addr == C.ADDR_GLOBAL_MACHINE_TYPE:
            self._reply_sysex(addr, [C.MACHINE_TYPE_AMPERO_MINI])
        elif addr == C.ADDR_SOFTWARE_SYNC:
            self.midi_sync = True
            self._reply_sysex(addr, [0x01, self.current_bank, self.current_patch + 1])
        elif addr == C.ADDR_MIDI_GLOBAL_DATA:
            self._reply_sysex(addr, codec.encode_global_wire(self.globals))
        elif addr == C.ADDR_MIDI_RUNNING_DATA:
            self._start_preset_tx(self.running_preset, is_current=True)
        elif addr == C.ADDR_MIDI_PRESENT_DATA and len(payload) >= 2:
            bank = payload[0] & 1
            patch = max(0, min(98, payload[1]))
            preset = self.user_presets[patch] if bank == 1 else self.factory_presets[patch]
            self._start_preset_tx(preset, is_current=False)
        elif addr == C.ADDR_PRESENT_ALGOR_SEQUENCE:
            self._reply_sysex(addr, self.running_preset.signal_chain)
        elif addr == C.ADDR_GLOBAL_DRUM_LOOPER_SYNC:
            self._reply_sysex(addr, [1 if self.globals.drum_looper_sync else 0])
        elif addr == C.ADDR_GLOBAL_SKIN:
            self._reply_sysex(addr, [self.globals.skin_type])
        elif addr == C.ADDR_GLOBAL_LANGUAGE:
            self._reply_sysex(addr, [self.globals.language_type])
        elif C.ADDR_GLOBAL_LOOPER_FS_BASE <= addr <= C.ADDR_GLOBAL_LOOPER_FS_BASE + 3:
            idx = addr - C.ADDR_GLOBAL_LOOPER_FS_BASE
            self._reply_sysex(addr, [self.globals.looper_fs[idx]])
        elif addr == C.ADDR_GLOBAL_BPM_SYNC:
            self._reply_sysex(addr, [1 if self.globals.bpm_sync else 0])
        elif addr == C.ADDR_GLOBAL_EQ_ONOFF:
            self._reply_sysex(addr, [1 if self.globals.global_eq_on else 0])
        elif addr == C.ADDR_GLOBAL_EQ_PARA and len(payload) >= 1:
            idx = min(7, payload[0])
            wire = self.globals.global_eq_params[idx] + 100
            self._reply_sysex(addr, [idx, wire // 128, wire % 128])
        elif addr == C.ADDR_MIDI_IR_DATA and len(payload) >= 1:
            self._reply_ir_info(payload[0])
        elif addr == C.ADDR_MIDI_CLONE_DATA and len(payload) >= 1:
            self._reply_clone_info(payload[0])

    def _start_preset_tx(self, preset: Preset, is_current: bool) -> None:
        blob = codec.encode_preset_wire(preset, self.catalog)
        self._tx_blob = blob
        self._tx_bank = preset.bank
        self._tx_patch = preset.patch
        self._tx_chunk_size = C.PRESET_CHUNK_SIZE
        self._tx_pack_num = (len(blob) + self._tx_chunk_size - 1) // self._tx_chunk_size
        self._tx_cur = 0
        self._tx_is_current = is_current
        start_addr = C.ADDR_CURRENT_DATA_START if is_current else C.ADDR_PRESENT_DATA_START
        self._reply_sysex(
            start_addr,
            [
                self._tx_bank,
                self._tx_patch,
                len(blob) // 128,
                len(blob) % 128,
                self._tx_chunk_size // 128,
                self._tx_chunk_size % 128,
            ],
        )

    def _send_next_tx_chunk(self) -> None:
        if self._tx_cur < self._tx_pack_num:
            start = self._tx_cur * self._tx_chunk_size
            chunk = self._tx_blob[start : start + self._tx_chunk_size]
            trans_addr = C.ADDR_CURRENT_DATA_TRANS if self._tx_is_current else C.ADDR_PRESENT_DATA_TRANS
            self._reply_sysex(
                trans_addr,
                bytes([self._tx_bank, self._tx_patch, self._tx_cur // 128, self._tx_cur % 128]) + chunk,
            )
        else:
            end_addr = C.ADDR_CURRENT_DATA_END if self._tx_is_current else C.ADDR_PRESENT_DATA_END
            self._reply_sysex(
                end_addr,
                [self._tx_bank, self._tx_patch, self._tx_pack_num // 128, self._tx_pack_num % 128],
            )

    def _reply_ir_info(self, slot: int) -> None:
        if not (0 <= slot < 10):
            return
        name, wav = self.user_irs[slot]
        if wav is None:
            name_raw = b"\xff" * 32
            csum = 0
        else:
            name_raw = (name.encode("ascii", errors="replace")[:15] + b"\x00").ljust(16, b"\x00") + b"\xff" * 16
            csum = codec.calc_waveform_nibble_checksum(wav)
        body = bytes([slot]) + codec.nibbles_encode(name_raw) + bytes([(csum >> 4) & 0x0F, csum & 0x0F])
        crc = codec.calc_nibble_crc(body)
        self._reply_sysex(C.ADDR_MIDI_IR_DATA, body + bytes([(crc >> 4) & 0x0F, crc & 0x0F]))

    def _reply_clone_info(self, slot: int) -> None:
        if not (0 <= slot < 10):
            return
        name, clo = self.user_clones[slot]
        if clo is None:
            name_raw = b"\xff" * 32
            csum = 0
        else:
            name_raw = (name.encode("ascii", errors="replace")[:15] + b"\x00").ljust(32, b"\x00")
            csum = codec.calc_waveform_nibble_checksum(clo)
        body = bytes([slot]) + codec.nibbles_encode(name_raw) + bytes([(csum >> 4) & 0x0F, csum & 0x0F])
        crc = codec.calc_nibble_crc(body)
        self._reply_sysex(C.ADDR_MIDI_CLONE_DATA, body + bytes([(crc >> 4) & 0x0F, crc & 0x0F]))

    # ---- SysEx Write / Send (CMD = 0x12) ----

    def _handle_sysex_send(self, addr: int, payload: bytes) -> None:
        # Keepalive ACK
        if addr == C.ADDR_MIDI_ACK_DATA:
            self._reply_sysex(addr, [0x01])
            return

        # Device->Host Preset TX ACKs from Host
        if addr in (C.ADDR_PRESENT_START_ACK, C.ADDR_CURRENT_START_ACK):
            if len(payload) >= 3 and payload[2] == 1:
                self._tx_cur = 0
                self._send_next_tx_chunk()
            return
        if addr in (C.ADDR_PRESENT_TRANS_ACK, C.ADDR_CURRENT_TRANS_ACK):
            if len(payload) >= 5:
                if payload[4] == 1:
                    self._tx_cur += 1
                self._send_next_tx_chunk()
            return

        # Host->Device Preset Upload
        if addr in (C.ADDR_PRESENT_DATA_START, C.ADDR_CURRENT_DATA_START) and len(payload) >= 6:
            self._rx_is_current = (addr == C.ADDR_CURRENT_DATA_START)
            self._rx_bank = payload[0]
            self._rx_patch = payload[1]
            self._rx_total_size = payload[2] * 128 + payload[3]
            self._rx_chunk_size = payload[4] * 128 + payload[5]
            self._rx_buf = bytearray(self._rx_total_size)
            ack_addr = C.ADDR_CURRENT_START_ACK if self._rx_is_current else C.ADDR_PRESENT_START_ACK
            self._reply_sysex(ack_addr, [self._rx_bank, self._rx_patch, 0x01])
            return
        if addr in (C.ADDR_PRESENT_DATA_TRANS, C.ADDR_CURRENT_DATA_TRANS) and len(payload) >= 4:
            pkt = payload[2] * 128 + payload[3]
            chunk = payload[4:]
            off = pkt * self._rx_chunk_size
            self._rx_buf[off : off + len(chunk)] = chunk
            ack_addr = C.ADDR_CURRENT_TRANS_ACK if self._rx_is_current else C.ADDR_PRESENT_TRANS_ACK
            self._reply_sysex(ack_addr, [payload[0], payload[1], payload[2], payload[3], 0x01])
            return
        if addr in (C.ADDR_PRESENT_DATA_END, C.ADDR_CURRENT_DATA_END) and len(payload) >= 4:
            ok = 0
            try:
                preset = codec.decode_preset_wire(self._rx_buf, self.catalog, check_crc=True)
                preset.bank = 1
                preset.patch = max(0, min(98, preset.patch))
                self.user_presets[preset.patch] = preset.clone()
                self.current_bank = 1
                self.current_patch = preset.patch
                self.running_preset = preset.clone()
                ok = 1
            except ValueError:
                ok = 0
            ack_addr = C.ADDR_CURRENT_END_ACK if self._rx_is_current else C.ADDR_PRESENT_END_ACK
            self._reply_sysex(ack_addr, [payload[0], payload[1], payload[2], payload[3], ok])
            return

        # Realtime Module Type & Parameters (0x10010000..0x10090002)
        if 0x10010000 <= addr <= 0x1009FFFF:
            mod_idx = ((addr >> 16) & 0xFF) - 1
            sub = addr & 0xFF
            if 0 <= mod_idx < 9:
                if sub == 0 and len(payload) >= 1:
                    # Mirrors firmware quirk: FX1 only via SysEx!
                    self.running_preset.modules[0].enabled = payload[0] != 0
                elif sub == 1 and len(payload) >= 2:
                    enc = (payload[0] << 8) | payload[1]
                    eff = self.catalog.get_effect_by_pc(mod_idx, enc)
                    self.running_preset.modules[mod_idx].pc_encode = eff.pc_encode
                    self.running_preset.modules[mod_idx].params = eff.default_params()
                elif sub == 2 and len(payload) >= 5:
                    enc = (payload[0] << 8) | payload[1]
                    p_idx = payload[2]
                    wire_val = payload[3] * 128 + payload[4]
                    eff = self.catalog.get_effect_by_pc(mod_idx, enc)
                    mstate = self.running_preset.modules[mod_idx]
                    mstate.pc_encode = eff.pc_encode
                    if 0 <= p_idx < len(eff.params):
                        pspec = eff.params[p_idx]
                        if eff.is_param_synced(p_idx, mstate.params) and pspec.sync_wire_max:
                            mstate.params[p_idx] = codec.wire_param_to_mcu(wire_val, pspec.sync_wire_max)
                        else:
                            mstate.params[p_idx] = min(pspec.max_val, wire_val)
            return

        # Patch Rename (UPATCH_NAME_1..16)
        if C.ADDR_UPATCH_NAME_1 <= addr <= C.ADDR_UPATCH_NAME_1 + 0x1E and len(payload) >= 2:
            patch = max(0, min(98, payload[1]))
            name = payload[2:].split(b"\x00", 1)[0].decode("ascii", errors="replace")[:16]
            self.running_preset.name = name
            self.running_preset.bank = 1
            self.running_preset.patch = patch
            self.user_presets[patch] = self.running_preset.clone()
            return

        # Save Preset
        if addr == C.ADDR_SAVE_CTRL and len(payload) >= 2:
            patch = max(0, min(98, payload[1]))
            self.running_preset.bank = 1
            self.running_preset.patch = patch
            self.current_bank = 1
            self.current_patch = patch
            self.user_presets[patch] = self.running_preset.clone()
            return

        # Preset Tempo (4 hex nibbles Host->Dev!)
        if addr == C.ADDR_PRESENT_TEMPO_TIME and len(payload) >= 4:
            bpm = (payload[0] << 12) | (payload[1] << 8) | (payload[2] << 4) | payload[3]
            self.running_preset.tempo = max(40, min(250, bpm))
            return

        # Signal Chain
        if addr == C.ADDR_PRESENT_ALGOR_SEQUENCE and len(payload) >= 9:
            seq = list(payload[:9])
            if sorted(seq) == list(range(9)):
                self.running_preset.signal_chain = seq
            return

        # CTRL assignments & settings
        if C.ADDR_CTRL_BASE <= addr <= C.ADDR_CTRL_BASE + 8 and len(payload) >= 1:
            self.running_preset.ctrl_assign[addr - C.ADDR_CTRL_BASE] = payload[0] & 0x07
            return
        if addr == C.ADDR_PRESENT_CTRL_FUN and len(payload) >= 1:
            self.running_preset.ctrl_fun = min(1, payload[0])
            return
        if addr == C.ADDR_PRESENT_CTRL_LED and len(payload) >= 1:
            self.running_preset.ctrl_led = payload[0] & 1
            return
        if addr == C.ADDR_SYS_CTRL_TAP_FLAG and len(payload) >= 1:
            self.running_preset.ctrl_tap_flag = payload[0] & 1
            return
        if addr == C.ADDR_PRESENT_EXP_TARGET and len(payload) >= 2:
            exp_idx = payload[0] & 1
            self.running_preset.exp_targets[exp_idx] = payload[1] & 1
            return

        # EXP1 / EXP2 Targets
        if addr in (0x00000100, 0x00000103, 0x00000106, 0x00000109) and len(payload) >= 4:
            slot = (addr - 0x00000100) // 3
            self._set_exp_target(slot, payload)
            return
        if addr in (0x00000300, 0x00000303, 0x00000306, 0x00000309) and len(payload) >= 4:
            slot = 4 + (addr - 0x00000300) // 3
            self._set_exp_target(slot, payload)
            return
        if C.ADDR_EXP1_PARAM_BASE <= addr <= C.ADDR_EXP1_PARAM_BASE + 11 and len(payload) >= 1:
            off = addr - C.ADDR_EXP1_PARAM_BASE
            self._set_exp_range(off // 3, off % 3, payload[0])
            return
        if C.ADDR_EXP2_PARAM_BASE <= addr <= C.ADDR_EXP2_PARAM_BASE + 11 and len(payload) >= 1:
            off = addr - C.ADDR_EXP2_PARAM_BASE
            self._set_exp_range(4 + off // 3, off % 3, payload[0])
            return
        if addr == C.ADDR_EXP1_VOL_MIN and len(payload) >= 1:
            self.running_preset.exp1_vol_min = min(100, payload[0])
            return
        if addr == C.ADDR_EXP1_VOL_MAX and len(payload) >= 1:
            self.running_preset.exp1_vol_max = min(100, payload[0])
            return
        if addr == C.ADDR_EXP1_VOL_CURVE and len(payload) >= 1:
            self.running_preset.exp1_vol_curve = min(2, payload[0])
            return

        # Quick Access Knobs
        if addr in (C.ADDR_KNOB1_TARGET, C.ADDR_KNOB2_TARGET, C.ADDR_KNOB3_TARGET) and len(payload) >= 4:
            k_idx = (addr - C.ADDR_KNOB1_TARGET) // 0x100
            self.running_preset.knobs[k_idx].module_pc = payload[0]
            self.running_preset.knobs[k_idx].effect_pc = (payload[1] << 8) | payload[2]
            self.running_preset.knobs[k_idx].param_idx = payload[3]
            return

        # Tuner / Drum / Global Settings
        if addr == C.ADDR_TUNER_REF_PITCH and len(payload) >= 1:
            self.globals.tuner_ref_pitch = max(432, min(447, 435 + payload[0]))
        elif addr == C.ADDR_TUNER_MODE and len(payload) >= 1:
            self.globals.tuner_on = payload[0] != 0
        elif addr == C.ADDR_DRUM_STYLE and len(payload) >= 1:
            self.globals.drum_style = min(99, payload[0])
        elif addr == C.ADDR_DRUM_VOLUME and len(payload) >= 1:
            self.globals.drum_volume = min(99, payload[0])
        elif addr == C.ADDR_GLOBAL_TEMPO and len(payload) >= 2:
            bpm = max(40, min(250, payload[0] * 128 + payload[1]))
            if self.globals.bpm_sync:
                self.running_preset.tempo = bpm
            else:
                self.globals.drum_tempo = bpm
        elif addr == C.ADDR_GLOBAL_INPUT and len(payload) >= 1:
            self.globals.input_gain = min(40, payload[0])
        elif addr == C.ADDR_GLOBAL_OUTPUT_UNBAL and len(payload) >= 1:
            self.globals.unbal_output = payload[0] & 1
        elif addr == C.ADDR_GLOBAL_OUTPUT_BAL and len(payload) >= 1:
            self.globals.bal_output = payload[0] & 1
        elif C.ADDR_GLOBAL_FS_BASE <= addr <= C.ADDR_GLOBAL_FS_BASE + 10 and len(payload) >= 1:
            self.globals.fs_funcs[addr - C.ADDR_GLOBAL_FS_BASE] = payload[0]
        elif C.ADDR_GLOBAL_EXT_FS_BASE <= addr <= C.ADDR_GLOBAL_EXT_FS_BASE + 4 and len(payload) >= 1:
            self.globals.ext_fs_funcs[addr - C.ADDR_GLOBAL_EXT_FS_BASE] = payload[0]
        elif addr == C.ADDR_GLOBAL_DRUM_LOOPER_SYNC and len(payload) >= 1:
            self.globals.drum_looper_sync = payload[0] != 0
        elif addr == C.ADDR_GLOBAL_NAME_NUM_SEL and len(payload) >= 1:
            self.globals.name_num_sel = payload[0] & 1
        elif addr == C.ADDR_GLOBAL_USB_OUT_GAIN and len(payload) >= 1:
            self.globals.usb_out_gain = min(26, payload[0])
        elif addr == C.ADDR_GLOBAL_SKIN and len(payload) >= 1:
            self.globals.skin_type = min(6, payload[0])
        elif addr == C.ADDR_GLOBAL_LANGUAGE and len(payload) >= 1:
            self.globals.language_type = min(8, payload[0])
        elif C.ADDR_GLOBAL_LOOPER_FS_BASE <= addr <= C.ADDR_GLOBAL_LOOPER_FS_BASE + 3 and len(payload) >= 1:
            self.globals.looper_fs[addr - C.ADDR_GLOBAL_LOOPER_FS_BASE] = min(3, payload[0])
        elif addr == C.ADDR_GLOBAL_BPM_SYNC and len(payload) >= 1:
            self.globals.bpm_sync = payload[0] != 0
        elif addr == C.ADDR_GLOBAL_EQ_ONOFF and len(payload) >= 1:
            self.globals.global_eq_on = payload[0] != 0
        elif addr == C.ADDR_GLOBAL_EQ_PARA and len(payload) >= 3:
            idx = min(7, payload[0])
            wire = payload[1] * 128 + payload[2]
            _lbl, lo, hi, _def, _fmt = C.GLOBAL_EQ_SPECS[idx]
            self.globals.global_eq_params[idx] = max(lo, min(hi, wire - 100))
        elif addr == C.ADDR_GLOBAL_BRIGHTNESS and len(payload) >= 1:
            self.globals.brightness = payload[0] & 1
        elif addr == C.ADDR_GLOBAL_CONTRAST and len(payload) >= 1:
            self.globals.contrast = min(100, payload[0])
        elif addr == C.ADDR_GLOBAL_MIDI_CHANNEL and len(payload) >= 1:
            self.globals.midi_channel = min(16, payload[0])
        elif addr == C.ADDR_GLOBAL_USB_AUDIO_L and len(payload) >= 1:
            self.globals.usb_audio_l = payload[0] & 1
        elif addr == C.ADDR_GLOBAL_USB_AUDIO_R and len(payload) >= 1:
            self.globals.usb_audio_r = payload[0] & 1
        elif addr == C.ADDR_GLOBAL_CAB_ISOLATE and len(payload) >= 2:
            self.globals.nocab_l = payload[0] != 0
            self.globals.nocab_r = payload[1] != 0
        elif addr == C.ADDR_GLOBAL_BANK_PRESEL and len(payload) >= 1:
            self.globals.bank_preselect = payload[0] != 0
        elif addr == C.ADDR_GLOBAL_EXP2_TYPE and len(payload) >= 1:
            self.globals.exp2_connect_type = min(2, payload[0])
        elif addr == C.ADDR_USB_INPUT_GAIN and len(payload) >= 1:
            self.globals.usb_input_gain = min(40, payload[0])

        # User IR Upload / Rename / Delete
        elif addr == C.ADDR_MIDI_IR_DATA and len(payload) >= 33:
            self._handle_ir_packet(payload)
        elif addr == C.ADDR_IR_RENAME and len(payload) >= 2:
            slot = payload[0]
            if 0 <= slot < 10 and self.user_irs[slot][1] is not None:
                name = payload[1:].split(b"\x00", 1)[0].decode("ascii", errors="replace")[:31]
                self.user_irs[slot] = (name, self.user_irs[slot][1])
        elif addr == C.ADDR_IR_DELETE and len(payload) >= 1:
            slot = payload[0]
            if 0 <= slot < 10:
                self.user_irs[slot] = ("", None)

        # User Clone Upload / Rename / Delete
        elif addr == C.ADDR_MIDI_CLONE_DATA and len(payload) >= 33:
            self._handle_clone_packet(payload)
        elif addr == C.ADDR_CLONE_RENAME and len(payload) >= 2:
            slot = payload[0]
            if 0 <= slot < 10 and self.user_clones[slot][1] is not None:
                name = payload[1:].split(b"\x00", 1)[0].decode("ascii", errors="replace")[:31]
                self.user_clones[slot] = (name, self.user_clones[slot][1])
        elif addr == C.ADDR_CLONE_DELETE and len(payload) >= 1:
            slot = payload[0]
            if 0 <= slot < 10:
                self.user_clones[slot] = ("", None)

    def _set_exp_target(self, slot: int, payload: bytes) -> None:
        s = self.running_preset.exp_slots[slot]
        s.module_pc = payload[0]
        s.effect_pc = (payload[1] << 8) | payload[2]
        s.param_idx = payload[3]

    def _set_exp_range(self, slot: int, field_idx: int, val: int) -> None:
        s = self.running_preset.exp_slots[slot]
        if field_idx == 0:
            s.min_val = min(100, val)
        elif field_idx == 1:
            s.max_val = min(100, val)
        else:
            s.curve = min(2, val)

    def _handle_ir_packet(self, payload: bytes) -> None:
        slot = payload[0]
        pack_hi, pack_lo = payload[1], payload[2]
        pack_num = (pack_hi * 128) | pack_lo
        nibbles = payload[3:31]
        crc_actual = ((payload[31] & 0x0F) << 4) | (payload[32] & 0x0F)
        crc_ok = codec.calc_nibble_crc(nibbles) == crc_actual and 0 <= slot < 10
        if crc_ok:
            off = pack_num * 28
            self._ir_rx_nibbles[off : off + 28] = nibbles
            if pack_num == C.IR_PACK_MAX:
                raw = codec.nibbles_decode(self._ir_rx_nibbles[: C.IR_RAW_SIZE * 2])
                name = raw[:16].split(b"\x00", 1)[0].replace(b"\xff", b"").decode("ascii", errors="replace").strip()
                self.user_irs[slot] = (name or f"User IR {slot + 1}", raw[32:4128])
        self._reply_sysex(C.ADDR_MIDI_IR_DATA, [slot, pack_hi, pack_lo, 1 if crc_ok else 0])

    def _handle_clone_packet(self, payload: bytes) -> None:
        slot = payload[0]
        pack_hi, pack_lo = payload[1], payload[2]
        pack_num = (pack_hi * 128) | pack_lo
        nibbles = payload[3:31]
        crc_actual = ((payload[31] & 0x0F) << 4) | (payload[32] & 0x0F)
        crc_ok = codec.calc_nibble_crc(nibbles) == crc_actual and 0 <= slot < 10
        if crc_ok:
            off = pack_num * 28
            self._clone_rx_nibbles[off : off + 28] = nibbles
            if pack_num == C.CLONE_PACK_MAX:
                raw = codec.nibbles_decode(self._clone_rx_nibbles[: C.CLONE_RAW_SIZE * 2])
                name = raw[:16].split(b"\x00", 1)[0].replace(b"\xff", b"").decode("ascii", errors="replace").strip()
                self.user_clones[slot] = (name or f"Sound Clone {slot + 1}", raw[32:8224])
        self._reply_sysex(C.ADDR_MIDI_CLONE_DATA, [slot, pack_hi, pack_lo, 1 if crc_ok else 0])
