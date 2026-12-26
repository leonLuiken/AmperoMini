"""High-level Ampero Mini protocol client supporting both real USB-MIDI and the simulator."""

from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass
from typing import Callable, Iterable, Sequence

from ..catalog.models import FirmwareCatalog, GlobalSettings, Preset, UserSlotInfo
from . import codec
from . import constants as C
from .transport import MidiTransport


@dataclass
class DeviceEvent:
    """Unsolicited notification received from the hardware (front-panel edits, patch changes, etc.)."""

    kind: str
    data: dict


EventCallback = Callable[[DeviceEvent], None]
ProgressCallback = Callable[[int, int], None]


class _Waiter:
    def __init__(self, expected_addrs: set[int]) -> None:
        self.expected_addrs = expected_addrs
        self.queue: queue.Queue[tuple[int, bytes]] = queue.Queue()


class AmperoClient:
    """Thread-safe Ampero Mini V2.2 protocol client with full firmware quirk workarounds."""

    def __init__(self, catalog: FirmwareCatalog, transport: MidiTransport | None = None) -> None:
        self.catalog = catalog
        self._transport: MidiTransport | None = None
        self._tx_lock = threading.RLock()
        self._waiter_lock = threading.Lock()
        self._waiter: _Waiter | None = None
        self._event_cb: EventCallback | None = None
        self.midi_channel: int = 0  # 0-based channel for CC/PC (Omni matches any)
        self.connected: bool = False
        self.machine_type: int = 0
        if transport is not None:
            self.attach_transport(transport)

    @property
    def transport(self) -> MidiTransport | None:
        return self._transport

    def set_event_callback(self, cb: EventCallback | None) -> None:
        self._event_cb = cb

    def attach_transport(self, transport: MidiTransport) -> None:
        self.disconnect()
        self._transport = transport
        self._transport.set_receive_callback(self._on_midi_message)

    def connect(self, timeout: float = 2.0) -> tuple[int, int, int]:
        """Open transport, verify Ampero Mini (MACHINE_TYPE=5), enable MidiSync.

        Returns `(machine_type, current_bank, current_patch_0based)`.
        """
        if self._transport is None:
            raise RuntimeError("No MIDI transport attached")
        if not self._transport.is_open:
            self._transport.open()

        # 1. Verify device via SOFTWARE_STATE
        _addr, state = self._request_sysex(C.ADDR_SOFTWARE_STATE, expected={C.ADDR_SOFTWARE_STATE}, timeout=timeout)
        if len(state) < 2 or state[0] != 1:
            raise RuntimeError(f"Unexpected SOFTWARE_STATE response: {state.hex()}")
        self.machine_type = state[1]

        # 2. Enable MidiSync & fetch current active bank/patch (SOFTWARE_SYNC returns 1-based patch!)
        _addr, sync = self._request_sysex(C.ADDR_SOFTWARE_SYNC, expected={C.ADDR_SOFTWARE_SYNC}, timeout=timeout)
        if len(sync) < 3 or sync[0] != 1:
            raise RuntimeError(f"Unexpected SOFTWARE_SYNC response: {sync.hex()}")
        bank = sync[1] & 1
        patch = max(0, min(98, sync[2] - 1))
        self.connected = True
        return self.machine_type, bank, patch

    def disconnect(self) -> None:
        self.connected = False
        if self._transport is not None:
            try:
                self._transport.set_receive_callback(None)
                self._transport.close()
            except Exception:
                pass

    # ---- Low-level Send / Receive ----

    def _send_raw(self, data: bytes) -> None:
        if self._transport is None or not self._transport.is_open:
            raise RuntimeError("Not connected to Ampero Mini")
        self._transport.send(data)

    def _send_sysex(self, cmd: int, addr: int, payload: Sequence[int] = ()) -> None:
        self._send_raw(codec.build_sysex(cmd, addr, payload))

    def _send_cc(self, cc: int, val: int) -> None:
        self._send_raw(codec.build_cc(cc, val, self.midi_channel))

    def _send_pc(self, program: int) -> None:
        self._send_raw(codec.build_pc(program, self.midi_channel))

    def _request_sysex(
        self,
        addr: int,
        payload: Sequence[int] = (),
        expected: set[int] | None = None,
        cmd: int = C.CMD_DATA_REQUEST,
        timeout: float = 2.0,
    ) -> tuple[int, bytes]:
        exp = expected if expected is not None else {addr}
        waiter = _Waiter(exp)
        with self._tx_lock:
            with self._waiter_lock:
                self._waiter = waiter
            try:
                self._send_sysex(cmd, addr, payload)
                return waiter.queue.get(timeout=timeout)
            except queue.Empty as exc:
                raise TimeoutError(f"Timed out waiting for SysEx reply for {addr:#010x}") from exc
            finally:
                with self._waiter_lock:
                    if self._waiter is waiter:
                        self._waiter = None

    def _on_midi_message(self, data: bytes) -> None:
        if not data:
            return
        if data[0] == C.SYSEX_START:
            parsed = codec.parse_sysex(data)
            if parsed is None:
                return
            _cmd, addr, payload = parsed
            with self._waiter_lock:
                waiter = self._waiter
                if waiter is not None and addr in waiter.expected_addrs:
                    waiter.queue.put((addr, payload))
                    return
            self._dispatch_sysex_event(addr, payload)
        elif (data[0] & 0xF0) == 0xB0 and len(data) >= 3:
            self._dispatch_cc_event(data[1], data[2])

    def _emit_event(self, kind: str, **kwargs) -> None:
        if self._event_cb is not None:
            self._event_cb(DeviceEvent(kind=kind, data=kwargs))

    def _dispatch_sysex_event(self, addr: int, payload: bytes) -> None:
        if addr == C.ADDR_GLOBAL_PATCH and len(payload) >= 2:
            self._emit_event("patch_changed", bank=payload[0] & 1, patch=max(0, payload[1] - 1))
        elif addr == C.ADDR_SAVE_CTRL and len(payload) >= 2:
            self._emit_event("patch_saved", bank=payload[0] & 1, patch=max(0, payload[1] - 1))
        elif addr == C.ADDR_PRESENT_VOLUME and len(payload) >= 1:
            self._emit_event("volume_changed", volume=min(99, payload[0]))
        elif addr == C.ADDR_PRESENT_TEMPO_TIME and len(payload) >= 4:
            # Device -> Host sends base-128 [0, 0, bpm/128, bpm%128]!
            bpm = payload[2] * 128 + payload[3]
            if 40 <= bpm <= 250:
                self._emit_event("tempo_changed", tempo=bpm)
        elif addr == C.ADDR_PRESENT_ALGOR_SEQUENCE and len(payload) >= 9:
            self._emit_event("signal_chain_changed", sequence=list(payload[:9]))
        elif 0x10010000 <= addr <= 0x1009FFFF:
            mod = ((addr >> 16) & 0xFF) - 1
            sub = addr & 0xFF
            if 0 <= mod < 9:
                if sub == 0 and len(payload) >= 1:
                    self._emit_event("module_onoff", module=mod, enabled=payload[0] != 0)
                elif sub == 1 and len(payload) >= 2:
                    self._emit_event("module_effect", module=mod, pc_encode=(payload[0] << 8) | payload[1])
                elif sub == 2 and len(payload) >= 5:
                    enc = (payload[0] << 8) | payload[1]
                    p_idx = payload[2]
                    wire = payload[3] * 128 + payload[4]
                    self._emit_event("module_param", module=mod, pc_encode=enc, param_idx=p_idx, wire_val=wire)
        elif addr == C.ADDR_DRUM_PLAY_STOP and len(payload) >= 1:
            self._emit_event("drum_play", playing=payload[0] != 0)
        elif addr == C.ADDR_DRUM_STYLE and len(payload) >= 1:
            self._emit_event("drum_style", style=min(99, payload[0]))
        elif addr == C.ADDR_DRUM_VOLUME and len(payload) >= 1:
            self._emit_event("drum_volume", volume=min(99, payload[0]))
        elif addr == C.ADDR_GLOBAL_TEMPO and len(payload) >= 2:
            self._emit_event("drum_tempo", tempo=max(40, min(250, payload[0] * 128 + payload[1])))
        elif addr == C.ADDR_GLOBAL_EQ_ONOFF and len(payload) >= 1:
            self._emit_event("global_eq_on", enabled=payload[0] != 0)
        elif addr == C.ADDR_GLOBAL_EQ_PARA and len(payload) >= 3:
            idx = payload[0]
            val = payload[1] * 128 + payload[2] - 100
            self._emit_event("global_eq_param", index=idx, value=val)
        elif addr == C.ADDR_TUNER_REF_PITCH and len(payload) >= 1:
            self._emit_event("tuner_ref_pitch", hz=435 + payload[0])

    def _dispatch_cc_event(self, cc: int, val: int) -> None:
        if cc == C.CC_TUNER_ONOFF:
            self._emit_event("tuner_on", enabled=val >= 64)
        elif cc == C.CC_DRUM_PLAY_STOP:
            self._emit_event("drum_play", playing=val >= 64)

    # ---- Global Settings & Global EQ ----

    def fetch_globals(self, timeout: float = 2.0) -> GlobalSettings:
        """Fetch full global settings + separately query overlapping BPM Sync & Looper FS4 fields."""
        _addr, blob = self._request_sysex(C.ADDR_MIDI_GLOBAL_DATA, timeout=timeout)
        g = codec.decode_global_wire(blob)

        # Work around firmware GlobalAddr overlap at bytes 53..54!
        try:
            _, b = self._request_sysex(C.ADDR_GLOBAL_BPM_SYNC, timeout=timeout)
            if b:
                g.bpm_sync = b[0] != 0
        except TimeoutError:
            pass
        try:
            _, b = self._request_sysex(C.ADDR_GLOBAL_LOOPER_FS_BASE + 3, timeout=timeout)
            if b:
                g.looper_fs[3] = min(3, b[0])
        except TimeoutError:
            pass
        return g

    def set_global_byte(self, addr: int, value: int) -> None:
        with self._tx_lock:
            self._send_sysex(C.CMD_DATA_SEND, addr, [value & 0x7F])

    def set_nocab_isolate(self, nocab_l: bool, nocab_r: bool) -> None:
        with self._tx_lock:
            self._send_sysex(C.CMD_DATA_SEND, C.ADDR_GLOBAL_CAB_ISOLATE, [1 if nocab_l else 0, 1 if nocab_r else 0])

    def set_global_eq_on(self, enabled: bool) -> None:
        self.set_global_byte(C.ADDR_GLOBAL_EQ_ONOFF, 1 if enabled else 0)

    def set_global_eq_param(self, index: int, unbiased_val: int) -> None:
        wire = max(0, int(unbiased_val) + 100)
        with self._tx_lock:
            self._send_sysex(C.CMD_DATA_SEND, C.ADDR_GLOBAL_EQ_PARA, [index & 0x07, wire // 128, wire % 128])

    # ---- Preset Read / Write (Chunked SysEx) ----

    def read_running_preset(self, timeout: float = 3.0) -> Preset:
        """Read the active RAM/DSP preset (including unsaved edits)."""
        return self._read_preset_chunked(is_current=True, bank=1, patch=0, timeout=timeout)

    def read_preset(self, bank: int, patch: int, timeout: float = 3.0) -> Preset:
        """Read a saved preset from Flash (`bank`: 1=User, 0=Factory; `patch`: 0..98)."""
        return self._read_preset_chunked(is_current=False, bank=bank, patch=patch, timeout=timeout)

    def _read_preset_chunked(self, is_current: bool, bank: int, patch: int, timeout: float) -> Preset:
        req_addr = C.ADDR_MIDI_RUNNING_DATA if is_current else C.ADDR_MIDI_PRESENT_DATA
        start_addr = C.ADDR_CURRENT_DATA_START if is_current else C.ADDR_PRESENT_DATA_START
        start_ack = C.ADDR_CURRENT_START_ACK if is_current else C.ADDR_PRESENT_START_ACK
        trans_addr = C.ADDR_CURRENT_DATA_TRANS if is_current else C.ADDR_PRESENT_DATA_TRANS
        trans_ack = C.ADDR_CURRENT_TRANS_ACK if is_current else C.ADDR_PRESENT_TRANS_ACK
        end_addr = C.ADDR_CURRENT_DATA_END if is_current else C.ADDR_PRESENT_DATA_END

        req_payload = () if is_current else (bank & 1, patch & 0x7F)
        waiter = _Waiter({start_addr, trans_addr, end_addr})

        with self._tx_lock:
            with self._waiter_lock:
                self._waiter = waiter
            try:
                self._send_sysex(C.CMD_DATA_REQUEST, req_addr, req_payload)
                addr, data = waiter.queue.get(timeout=timeout)
                if addr != start_addr or len(data) < 6:
                    raise RuntimeError(f"Expected preset START, got {addr:#x}")
                rx_bank, rx_patch = data[0], data[1]
                total_size = data[2] * 128 + data[3]
                chunk_size = data[4] * 128 + data[5]
                buf = bytearray(total_size)

                self._send_sysex(C.CMD_DATA_SEND, start_ack, [rx_bank, rx_patch, 0x01])

                while True:
                    addr, data = waiter.queue.get(timeout=timeout)
                    if addr == trans_addr and len(data) >= 4:
                        pkt = data[2] * 128 + data[3]
                        chunk = data[4:]
                        off = pkt * chunk_size
                        buf[off : off + len(chunk)] = chunk
                        self._send_sysex(C.CMD_DATA_SEND, trans_ack, [rx_bank, rx_patch, data[2], data[3], 0x01])
                    elif addr == end_addr:
                        break
                    else:
                        raise RuntimeError(f"Unexpected packet during preset read: {addr:#x}")

                return codec.decode_preset_wire(buf, self.catalog, check_crc=True)
            except queue.Empty as exc:
                raise TimeoutError("Timed out reading preset from Ampero Mini") from exc
            finally:
                with self._waiter_lock:
                    if self._waiter is waiter:
                        self._waiter = None

    def write_preset(self, preset: Preset, target_patch: int | None = None, timeout: float = 3.0) -> None:
        """Write and save a full preset to User bank slot `0..98` (always bank=1 per firmware PresetEffective!)."""
        p = preset.clone()
        p.bank = 1
        if target_patch is not None:
            p.patch = max(0, min(98, target_patch))
        blob = codec.encode_preset_wire(p, self.catalog, force_user_bank=True)
        chunk_size = C.PRESET_CHUNK_SIZE
        total_packs = (len(blob) + chunk_size - 1) // chunk_size

        waiter = _Waiter({C.ADDR_PRESENT_START_ACK, C.ADDR_PRESENT_TRANS_ACK, C.ADDR_PRESENT_END_ACK})
        with self._tx_lock:
            with self._waiter_lock:
                self._waiter = waiter
            try:
                self._send_sysex(
                    C.CMD_DATA_SEND,
                    C.ADDR_PRESENT_DATA_START,
                    [1, p.patch, len(blob) // 128, len(blob) % 128, chunk_size // 128, chunk_size % 128],
                )
                addr, data = waiter.queue.get(timeout=timeout)
                if addr != C.ADDR_PRESENT_START_ACK or len(data) < 3 or data[2] != 1:
                    raise RuntimeError("Preset write START not acknowledged")

                for pkt in range(total_packs):
                    chunk = blob[pkt * chunk_size : (pkt + 1) * chunk_size]
                    self._send_sysex(
                        C.CMD_DATA_SEND,
                        C.ADDR_PRESENT_DATA_TRANS,
                        bytes([1, p.patch, pkt // 128, pkt % 128]) + chunk,
                    )
                    addr, data = waiter.queue.get(timeout=timeout)
                    if addr != C.ADDR_PRESENT_TRANS_ACK or len(data) < 5 or data[4] != 1:
                        raise RuntimeError(f"Preset chunk {pkt} rejected")

                self._send_sysex(
                    C.CMD_DATA_SEND,
                    C.ADDR_PRESENT_DATA_END,
                    [1, p.patch, total_packs // 128, total_packs % 128],
                )
                addr, data = waiter.queue.get(timeout=timeout)
                if addr != C.ADDR_PRESENT_END_ACK or len(data) < 5 or data[4] != 1:
                    raise RuntimeError("Preset write failed CRC verification on device")
            except queue.Empty as exc:
                raise TimeoutError("Timed out writing preset to Ampero Mini") from exc
            finally:
                with self._waiter_lock:
                    if self._waiter is waiter:
                        self._waiter = None

    # ---- Realtime Preset Selection & Editing ----

    def select_preset(self, bank: int, patch: int) -> None:
        """Select a preset via CC 0 (Bank Select: 0=Factory, 1=User) + Program Change."""
        with self._tx_lock:
            self._send_cc(C.CC_BANK_SELECT, 1 if bank == 1 else 0)
            self._send_pc(max(0, min(98, patch)))

    def set_module_enabled(self, module_id: int, enabled: bool) -> None:
        """Toggle module 0..8 using MIDI CC 48..56 (avoids firmware SysEx UFX*_MODULE_ONOFF bug!)."""
        with self._tx_lock:
            self._send_cc(C.CC_MODULE_ONOFF_BASE + module_id, 127 if enabled else 0)

    def set_module_effect(self, module_id: int, pc_encode: int) -> None:
        addr = C.ADDR_UMODULE_BASE + module_id * 0x10000 + 1
        with self._tx_lock:
            self._send_sysex(C.CMD_DATA_SEND, addr, [(pc_encode >> 8) & 0xFF, pc_encode & 0xFF])

    def set_module_param(
        self,
        module_id: int,
        pc_encode: int,
        param_idx: int,
        mcu_val: int,
        synced: bool = False,
        sync_wire_max: int | None = None,
    ) -> None:
        wire_val = codec.mcu_param_to_wire(mcu_val, sync_wire_max) if (synced and sync_wire_max) else int(mcu_val)
        addr = C.ADDR_UMODULE_BASE + module_id * 0x10000 + 2
        with self._tx_lock:
            self._send_sysex(
                C.CMD_DATA_SEND,
                addr,
                [(pc_encode >> 8) & 0xFF, pc_encode & 0xFF, param_idx & 0x7F, wire_val // 128, wire_val % 128],
            )

    def set_patch_volume(self, volume: int) -> None:
        """Set live patch volume (0..99) via CC 7 (PRESENT_VOLUME SysEx is Dev->Host only)."""
        with self._tx_lock:
            self._send_cc(C.CC_PATCH_VOLUME, max(0, min(99, volume)))

    def set_patch_tempo(self, bpm: int) -> None:
        """Set live patch tempo (40..250 BPM) using 4-nibble hex encoding (Host->Dev quirk)."""
        v = max(40, min(250, int(bpm)))
        with self._tx_lock:
            self._send_sysex(
                C.CMD_DATA_SEND,
                C.ADDR_PRESENT_TEMPO_TIME,
                [(v >> 12) & 0x0F, (v >> 8) & 0x0F, (v >> 4) & 0x0F, v & 0x0F],
            )

    def tap_tempo(self) -> None:
        with self._tx_lock:
            self._send_cc(C.CC_TAP_TEMPO, 127)

    def set_signal_chain(self, sequence: Sequence[int]) -> None:
        seq = list(sequence)
        if sorted(seq) != list(range(9)):
            raise ValueError(f"Signal chain must be a permutation of 0..8, got {seq}")
        with self._tx_lock:
            self._send_sysex(C.CMD_DATA_SEND, C.ADDR_PRESENT_ALGOR_SEQUENCE, seq)

    def set_vol_position(self, post: bool) -> None:
        with self._tx_lock:
            self._send_cc(C.CC_VOLUME_EXP_POSITION, 1 if post else 0)

    def rename_and_save_preset(self, patch: int, name: str) -> None:
        """Rename current preset (0..98 in User bank) via UPATCH_NAME_1 (null-terminated!)."""
        raw = name.encode("ascii", errors="replace")[:16] + b"\x00"
        with self._tx_lock:
            self._send_sysex(C.CMD_DATA_SEND, C.ADDR_UPATCH_NAME_1, bytes([1, patch & 0x7F]) + raw)

    def save_current_preset(self, patch: int) -> None:
        """Save current running preset into User bank slot `0..98`."""
        with self._tx_lock:
            self._send_sysex(C.CMD_DATA_SEND, C.ADDR_SAVE_CTRL, [1, max(0, min(98, patch))])

    # ---- CTRL, EXP & Quick Access Knobs ----

    def set_ctrl_assign(self, module_id: int, mask: int) -> None:
        with self._tx_lock:
            self._send_sysex(C.CMD_DATA_SEND, C.ADDR_CTRL_BASE + module_id, [mask & 0x07])

    def set_ctrl_function(self, func: int) -> None:
        with self._tx_lock:
            self._send_sysex(C.CMD_DATA_SEND, C.ADDR_PRESENT_CTRL_FUN, [func & 0x03])

    def set_ctrl_led(self, on: bool) -> None:
        with self._tx_lock:
            self._send_sysex(C.CMD_DATA_SEND, C.ADDR_PRESENT_CTRL_LED, [1 if on else 0])

    def trigger_ctrl_switch(self, ctrl_num: int) -> None:
        """Trigger CTRL 1/2/3 via CC 85/86/87."""
        cc = {1: C.CC_CTRL1_SWITCH, 2: C.CC_CTRL2_SWITCH, 3: C.CC_CTRL3_SWITCH}[ctrl_num]
        with self._tx_lock:
            self._send_cc(cc, 127)

    def set_exp_mode(self, exp_index: int, mode: int) -> None:
        with self._tx_lock:
            self._send_sysex(C.CMD_DATA_SEND, C.ADDR_PRESENT_EXP_TARGET, [exp_index & 1, mode & 1])

    def set_exp_target(self, exp_index: int, target_idx: int, module_pc: int, effect_pc: int, param_idx: int) -> None:
        base = C.ADDR_EXP1_TARGET_BASE if exp_index == 0 else C.ADDR_EXP2_TARGET_BASE
        addr = base + target_idx * 3
        with self._tx_lock:
            self._send_sysex(
                C.CMD_DATA_SEND,
                addr,
                [module_pc & 0x7F, (effect_pc >> 8) & 0xFF, effect_pc & 0xFF, param_idx & 0x7F],
            )

    def set_exp_range(self, exp_index: int, target_idx: int, min_val: int, max_val: int, curve: int) -> None:
        base = C.ADDR_EXP1_PARAM_BASE if exp_index == 0 else C.ADDR_EXP2_PARAM_BASE
        off = target_idx * 3
        with self._tx_lock:
            self._send_sysex(C.CMD_DATA_SEND, base + off + 0, [max(0, min(100, min_val))])
            self._send_sysex(C.CMD_DATA_SEND, base + off + 1, [max(0, min(100, max_val))])
            self._send_sysex(C.CMD_DATA_SEND, base + off + 2, [max(0, min(2, curve))])

    def set_exp1_vol_range(self, min_val: int, max_val: int, curve: int) -> None:
        with self._tx_lock:
            self._send_sysex(C.CMD_DATA_SEND, C.ADDR_EXP1_VOL_MIN, [max(0, min(100, min_val))])
            self._send_sysex(C.CMD_DATA_SEND, C.ADDR_EXP1_VOL_MAX, [max(0, min(100, max_val))])
            self._send_sysex(C.CMD_DATA_SEND, C.ADDR_EXP1_VOL_CURVE, [max(0, min(2, curve))])

    def set_quick_knob(self, knob_idx: int, module_pc: int, effect_pc: int, param_idx: int) -> None:
        addr = C.ADDR_KNOB1_TARGET + knob_idx * 0x100
        with self._tx_lock:
            self._send_sysex(
                C.CMD_DATA_SEND,
                addr,
                [module_pc & 0x7F, (effect_pc >> 8) & 0xFF, effect_pc & 0xFF, param_idx & 0x7F],
            )

    # ---- User IR (0..9) & Sound Clone (0..9) ----

    def query_user_ir(self, slot: int, timeout: float = 2.0) -> UserSlotInfo:
        _addr, data = self._request_sysex(C.ADDR_MIDI_IR_DATA, [slot & 0x7F], timeout=timeout)
        return self._parse_slot_info(slot, data)

    def query_all_user_irs(self, timeout: float = 2.0) -> list[UserSlotInfo]:
        slots = [self.query_user_ir(i, timeout=timeout) for i in range(10)]
        for s in slots:
            self.catalog.user_ir_names[s.slot] = s.name if not s.empty else f"User IR {s.slot + 1}"
        return slots

    def upload_user_ir(
        self,
        slot: int,
        name: str,
        samples_q23: Sequence[int],
        progress_cb: ProgressCallback | None = None,
        timeout: float = 2.0,
    ) -> None:
        raw = codec.pack_ir_raw(name, samples_q23)
        self._upload_bulk(C.ADDR_MIDI_IR_DATA, slot, raw, progress_cb=progress_cb, timeout=timeout)
        self.catalog.user_ir_names[slot] = name[:15]

    def rename_user_ir(self, slot: int, name: str) -> None:
        raw = name.encode("ascii", errors="replace")[:31].ljust(32, b"\x00")
        with self._tx_lock:
            self._send_sysex(C.CMD_DATA_SEND, C.ADDR_IR_RENAME, bytes([slot & 0x7F]) + raw)
        self.catalog.user_ir_names[slot] = name[:31]

    def delete_user_ir(self, slot: int) -> None:
        with self._tx_lock:
            self._send_sysex(C.CMD_DATA_SEND, C.ADDR_IR_DELETE, [slot & 0x7F])
        self.catalog.user_ir_names[slot] = f"User IR {slot + 1}"

    def query_user_clone(self, slot: int, timeout: float = 2.0) -> UserSlotInfo:
        _addr, data = self._request_sysex(C.ADDR_MIDI_CLONE_DATA, [slot & 0x7F], timeout=timeout)
        return self._parse_slot_info(slot, data)

    def query_all_user_clones(self, timeout: float = 2.0) -> list[UserSlotInfo]:
        slots = [self.query_user_clone(i, timeout=timeout) for i in range(10)]
        for s in slots:
            self.catalog.user_clone_names[s.slot] = s.name if not s.empty else f"Sound Clone {s.slot + 1}"
        return slots

    def upload_user_clone(
        self,
        slot: int,
        name: str,
        clo_bytes: bytes,
        progress_cb: ProgressCallback | None = None,
        timeout: float = 2.0,
    ) -> None:
        raw = codec.pack_clone_raw(name, clo_bytes)
        self._upload_bulk(C.ADDR_MIDI_CLONE_DATA, slot, raw, progress_cb=progress_cb, timeout=timeout)
        self.catalog.user_clone_names[slot] = name[:15]

    def rename_user_clone(self, slot: int, name: str) -> None:
        raw = name.encode("ascii", errors="replace")[:31].ljust(32, b"\x00")
        with self._tx_lock:
            self._send_sysex(C.CMD_DATA_SEND, C.ADDR_CLONE_RENAME, bytes([slot & 0x7F]) + raw)
        self.catalog.user_clone_names[slot] = name[:31]

    def delete_user_clone(self, slot: int) -> None:
        with self._tx_lock:
            self._send_sysex(C.CMD_DATA_SEND, C.ADDR_CLONE_DELETE, [slot & 0x7F])
        self.catalog.user_clone_names[slot] = f"Sound Clone {slot + 1}"

    def _parse_slot_info(self, slot: int, data: bytes) -> UserSlotInfo:
        if len(data) < 69:
            return UserSlotInfo(slot=slot, name="", empty=True)
        if not codec.verify_nibble_crc(data, 67):
            raise ValueError(f"Slot {slot} metadata CRC mismatch")
        raw_name = codec.nibbles_decode(data[1:65])
        checksum = ((data[65] & 0x0F) << 4) | (data[66] & 0x0F)
        if raw_name[0] == 0xFF:
            return UserSlotInfo(slot=slot, name="", empty=True, checksum=0)
        name = raw_name.split(b"\x00", 1)[0].replace(b"\xff", b"").decode("ascii", errors="replace").strip()
        return UserSlotInfo(slot=slot, name=name, empty=False, checksum=checksum)

    def _upload_bulk(
        self,
        addr: int,
        slot: int,
        raw: bytes,
        progress_cb: ProgressCallback | None = None,
        timeout: float = 2.0,
    ) -> None:
        packets = codec.build_bulk_packets(raw, slot, data_size=14)
        total = len(packets)
        for idx, (pack_num, payload) in enumerate(packets):
            for attempt in range(3):
                _raddr, ack = self._request_sysex(addr, payload, expected={addr}, cmd=C.CMD_DATA_SEND, timeout=timeout)
                if len(ack) >= 4 and ack[3] == 1:
                    break
                if attempt == 2:
                    raise RuntimeError(f"Bulk upload packet {pack_num} failed ACK after 3 attempts")
            if progress_cb is not None:
                progress_cb(idx + 1, total)

    # ---- Tuner, Drum Machine & Looper ----

    def set_tuner_on(self, on: bool) -> None:
        with self._tx_lock:
            self._send_cc(C.CC_TUNER_ONOFF, 127 if on else 0)

    def set_tuner_ref_pitch(self, hz: int) -> None:
        val = max(0, min(12, int(hz) - 435))
        self.set_global_byte(C.ADDR_TUNER_REF_PITCH, val)

    def set_drum_screen(self, on: bool) -> None:
        with self._tx_lock:
            self._send_cc(C.CC_DRUM_SCREEN_ONOFF, 127 if on else 0)

    def set_drum_play(self, playing: bool) -> None:
        with self._tx_lock:
            self._send_cc(C.CC_DRUM_PLAY_STOP, 127 if playing else 0)

    def set_drum_style(self, style: int) -> None:
        with self._tx_lock:
            self._send_cc(C.CC_DRUM_STYLE, max(0, min(99, style)))

    def set_drum_volume(self, volume: int) -> None:
        with self._tx_lock:
            self._send_cc(C.CC_DRUM_VOLUME, max(0, min(99, volume)))

    def set_drum_tempo(self, bpm: int) -> None:
        v = max(40, min(250, int(bpm)))
        with self._tx_lock:
            self._send_sysex(C.CMD_DATA_SEND, C.ADDR_GLOBAL_TEMPO, [v // 128, v % 128])

    def set_looper_screen(self, on: bool) -> None:
        with self._tx_lock:
            self._send_cc(C.CC_LOOPER_SCREEN_ONOFF, 127 if on else 0)

    def looper_rec_overdub(self) -> None:
        with self._tx_lock:
            self._send_cc(C.CC_LOOPER_REC_OVERDUB, 127)

    def looper_play_stop(self, play: bool) -> None:
        with self._tx_lock:
            self._send_cc(C.CC_LOOPER_PLAY_STOP, 127 if play else 0)

    def looper_half_speed(self, half: bool) -> None:
        # Firmware CC 65 is inverted: <64 = half speed, >=64 = normal speed!
        with self._tx_lock:
            self._send_cc(C.CC_LOOPER_SPEED, 0 if half else 127)

    def looper_reverse(self, reverse: bool) -> None:
        # Firmware CC 66 is inverted: <64 = reverse, >=64 = forward!
        with self._tx_lock:
            self._send_cc(C.CC_LOOPER_PLAY_BACK, 0 if reverse else 127)

    def looper_clear(self) -> None:
        with self._tx_lock:
            self._send_cc(C.CC_LOOPER_CLEAR, 127)

    def looper_rec_level(self, level: int) -> None:
        with self._tx_lock:
            self._send_cc(C.CC_LOOPER_REC_LEVEL, max(0, min(99, level)))

    def looper_loop_level(self, level: int) -> None:
        with self._tx_lock:
            self._send_cc(C.CC_LOOPER_LOOP_LEVEL, max(0, min(99, level)))

    def looper_pre_post(self, pre: bool) -> None:
        with self._tx_lock:
            self._send_cc(C.CC_LOOPER_PRE_POST, 127 if pre else 0)
