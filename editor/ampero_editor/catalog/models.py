"""Data models and catalog loader for the Ampero Mini Editor."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .formatters import ARGUMENT_TABLES, DLY_STR_NUM, MIC_TYPES, SUBDIVISIONS, val_to_str


def _resolve_catalog_path() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "ampero_editor" / "catalog" / "catalog.json"
        if bundled.exists():
            return bundled
    return Path(__file__).resolve().parent / "catalog.json"


CATALOG_PATH = _resolve_catalog_path()


@dataclass(frozen=True)
class ParameterSpec:
    index: int
    name: str
    min_val: int
    max_val: int
    default: int
    formatter: str
    enum_values: tuple[str, ...] | None = None
    is_sync_toggle: bool = False
    sync_target: int | None = None
    sync_switch: int | None = None
    sync_wire_max: int | None = None

    def choices(self, synced: bool = False) -> tuple[str, ...] | None:
        if synced:
            return SUBDIVISIONS
        if self.enum_values is not None:
            return self.enum_values
        if self.formatter.startswith("arg:"):
            return ARGUMENT_TABLES.get(int(self.formatter.split(":", 1)[1]))
        if self.formatter == "mic_type":
            return MIC_TYPES
        if self.formatter == "dly_num":
            return DLY_STR_NUM
        return None

    def effective_max(self, synced: bool = False) -> int:
        return 10 if synced else self.max_val

    def format_value(self, val: int, synced: bool = False) -> str:
        return val_to_str(self.formatter, val, self.enum_values, synced=synced)


@dataclass(frozen=True)
class EffectSpec:
    module_id: int
    mcu_id: int
    pc_encode: int
    name: str
    category: str
    params: tuple[ParameterSpec, ...]
    user_ir_slot: int | None = None
    user_clone_slot: int | None = None

    def param_count(self) -> int:
        return len(self.params)

    def default_params(self) -> list[int]:
        vals = [p.default for p in self.params]
        while len(vals) < 15:
            vals.append(0)
        return vals[:15]

    def is_param_synced(self, param_idx: int, params: list[int]) -> bool:
        if 0 <= param_idx < len(self.params):
            sw = self.params[param_idx].sync_switch
            if sw is not None and 0 <= sw < len(params):
                return params[sw] != 0
        return False


@dataclass(frozen=True)
class ModuleSpec:
    id: int
    code: str
    name: str
    effects: tuple[EffectSpec, ...]
    by_mcu_id: dict[int, EffectSpec] = field(repr=False)
    by_pc_encode: dict[int, EffectSpec] = field(repr=False)


@dataclass(frozen=True)
class DrumStyleSpec:
    id: int
    name: str
    default_bpm: int


class FirmwareCatalog:
    """In-memory index of all 9 modules, 317 effects, parameters, and 100 drum styles."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.firmware_version: str = data["firmware_version"]
        self.machine_type: int = data["machine_type"]
        self.modules: list[ModuleSpec] = []
        self.user_ir_names: list[str] = [f"User IR {i + 1}" for i in range(10)]
        self.user_clone_names: list[str] = [f"Sound Clone {i + 1}" for i in range(10)]

        for m in data["modules"]:
            effects: list[EffectSpec] = []
            by_mcu: dict[int, EffectSpec] = {}
            by_pc: dict[int, EffectSpec] = {}
            for e in m["effects"]:
                params = tuple(
                    ParameterSpec(
                        index=p["index"],
                        name=p["name"],
                        min_val=p["min"],
                        max_val=p["max"],
                        default=p["default"],
                        formatter=p["formatter"],
                        enum_values=tuple(p["enum_values"]) if "enum_values" in p else None,
                        is_sync_toggle=p.get("is_sync_toggle", False),
                        sync_target=p.get("sync_target"),
                        sync_switch=p.get("sync_switch"),
                        sync_wire_max=p.get("sync_wire_max"),
                    )
                    for p in e["params"]
                )
                eff = EffectSpec(
                    module_id=m["id"],
                    mcu_id=e["mcu_id"],
                    pc_encode=e["pc_encode"],
                    name=e["name"],
                    category=e["category"],
                    params=params,
                    user_ir_slot=e.get("user_ir_slot"),
                    user_clone_slot=e.get("user_clone_slot"),
                )
                effects.append(eff)
                by_mcu[eff.mcu_id] = eff
                by_pc[eff.pc_encode] = eff
            self.modules.append(
                ModuleSpec(
                    id=m["id"],
                    code=m["code"],
                    name=m["name"],
                    effects=tuple(effects),
                    by_mcu_id=by_mcu,
                    by_pc_encode=by_pc,
                )
            )

        self.drum_styles: list[DrumStyleSpec] = [
            DrumStyleSpec(id=d["id"], name=d["name"], default_bpm=d["default_bpm"])
            for d in data["drum_styles"]
        ]

    @classmethod
    def load(cls, path: Path = CATALOG_PATH) -> "FirmwareCatalog":
        return cls(json.loads(path.read_text(encoding="utf-8")))

    def get_module(self, module_id: int) -> ModuleSpec:
        return self.modules[module_id]

    def get_effect_by_pc(self, module_id: int, pc_encode: int) -> EffectSpec:
        mod = self.modules[module_id]
        return mod.by_pc_encode.get(pc_encode, mod.effects[0])

    def get_effect_by_mcu(self, module_id: int, mcu_id: int) -> EffectSpec:
        mod = self.modules[module_id]
        return mod.by_mcu_id.get(mcu_id, mod.effects[0])

    def mcu_to_pc(self, module_id: int, mcu_id: int) -> int:
        return self.get_effect_by_mcu(module_id, mcu_id).pc_encode

    def pc_to_mcu(self, module_id: int, pc_encode: int) -> int:
        return self.get_effect_by_pc(module_id, pc_encode).mcu_id

    def display_effect_name(self, effect: EffectSpec) -> str:
        if effect.user_ir_slot is not None:
            custom = self.user_ir_names[effect.user_ir_slot]
            return f"User IR {effect.user_ir_slot + 1}: {custom}" if custom and custom != f"User IR {effect.user_ir_slot + 1}" else effect.name
        if effect.user_clone_slot is not None:
            custom = self.user_clone_names[effect.user_clone_slot]
            return f"Clone {effect.user_clone_slot + 1}: {custom}" if custom and custom != f"Sound Clone {effect.user_clone_slot + 1}" else effect.name
        return effect.name


# ---- Runtime State Models ----

def preset_code(bank: int, patch: int) -> str:
    """Format bank (1=User, 0=Factory) + 0-based patch (0..98) as P01-1..P33-3 / F01-1..F33-3."""
    prefix = "P" if bank == 1 else "F"
    bank_num = (patch // 3) + 1
    sub_num = (patch % 3) + 1
    return f"{prefix}{bank_num:02d}-{sub_num}"


@dataclass
class ModuleState:
    enabled: bool = False
    pc_encode: int = 0
    params: list[int] = field(default_factory=lambda: [0] * 15)


@dataclass
class ExpSlot:
    module_pc: int = 0   # 0=Off, 1..9=FX1..RVB
    effect_pc: int = 0   # 16-bit PC_Encode
    param_idx: int = 0
    min_val: int = 0     # 0..100
    max_val: int = 100   # 0..100
    curve: int = 0       # 0=Line, 1=Exp, 2=Log


@dataclass
class QuickKnob:
    module_pc: int = 0   # KNOB_FUNC_PC_MCU index 0..11
    effect_pc: int = 0   # 16-bit PC_Encode
    param_idx: int = 0


@dataclass
class Preset:
    bank: int = 1          # 1=User, 0=Factory
    patch: int = 0         # 0..98
    delete_state: int = 0
    name: str = "Init Preset"
    volume: int = 50       # 0..99
    tempo: int = 120       # 40..250 BPM
    vol_position: int = 0  # 0=Pre, 1=Post
    ctrl_assign: list[int] = field(default_factory=lambda: [0] * 9)  # bitmask 0..7 for CTRL1..3
    ctrl_fun: int = 0      # 0=CTRL, 1=Tap
    ctrl_tap_flag: int = 0
    ctrl_led: int = 0
    exp1_vol_min: int = 0
    exp1_vol_max: int = 100
    exp1_vol_curve: int = 0
    exp_targets: list[int] = field(default_factory=lambda: [1, 1])  # [EXP1, EXP2]: 0=Vol, 1=Para
    exp_slots: list[ExpSlot] = field(default_factory=lambda: [ExpSlot() for _ in range(8)])
    modules: list[ModuleState] = field(default_factory=lambda: [ModuleState() for _ in range(9)])
    signal_chain: list[int] = field(default_factory=lambda: list(range(9)))
    knobs: list[QuickKnob] = field(default_factory=lambda: [QuickKnob() for _ in range(3)])

    @property
    def code(self) -> str:
        return preset_code(self.bank, self.patch)

    def clone(self) -> "Preset":
        return Preset(
            bank=self.bank,
            patch=self.patch,
            delete_state=self.delete_state,
            name=self.name,
            volume=self.volume,
            tempo=self.tempo,
            vol_position=self.vol_position,
            ctrl_assign=list(self.ctrl_assign),
            ctrl_fun=self.ctrl_fun,
            ctrl_tap_flag=self.ctrl_tap_flag,
            ctrl_led=self.ctrl_led,
            exp1_vol_min=self.exp1_vol_min,
            exp1_vol_max=self.exp1_vol_max,
            exp1_vol_curve=self.exp1_vol_curve,
            exp_targets=list(self.exp_targets),
            exp_slots=[ExpSlot(**s.__dict__) for s in self.exp_slots],
            modules=[ModuleState(m.enabled, m.pc_encode, list(m.params)) for m in self.modules],
            signal_chain=list(self.signal_chain),
            knobs=[QuickKnob(**k.__dict__) for k in self.knobs],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": "ampero-mini-preset-v1",
            "bank": self.bank,
            "patch": self.patch,
            "name": self.name,
            "volume": self.volume,
            "tempo": self.tempo,
            "vol_position": self.vol_position,
            "ctrl_assign": list(self.ctrl_assign),
            "ctrl_fun": self.ctrl_fun,
            "ctrl_tap_flag": self.ctrl_tap_flag,
            "ctrl_led": self.ctrl_led,
            "exp1_vol_min": self.exp1_vol_min,
            "exp1_vol_max": self.exp1_vol_max,
            "exp1_vol_curve": self.exp1_vol_curve,
            "exp_targets": list(self.exp_targets),
            "exp_slots": [s.__dict__ for s in self.exp_slots],
            "modules": [
                {"enabled": m.enabled, "pc_encode": m.pc_encode, "params": list(m.params)}
                for m in self.modules
            ],
            "signal_chain": list(self.signal_chain),
            "knobs": [k.__dict__ for k in self.knobs],
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Preset":
        return cls(
            bank=int(d.get("bank", 1)),
            patch=int(d.get("patch", 0)),
            name=str(d.get("name", "Imported"))[:18],
            volume=max(0, min(99, int(d.get("volume", 50)))),
            tempo=max(40, min(250, int(d.get("tempo", 120)))),
            vol_position=int(d.get("vol_position", 0)) & 1,
            ctrl_assign=[int(x) for x in d.get("ctrl_assign", [0] * 9)][:9],
            ctrl_fun=int(d.get("ctrl_fun", 0)),
            ctrl_tap_flag=int(d.get("ctrl_tap_flag", 0)),
            ctrl_led=int(d.get("ctrl_led", 0)),
            exp1_vol_min=int(d.get("exp1_vol_min", 0)),
            exp1_vol_max=int(d.get("exp1_vol_max", 100)),
            exp1_vol_curve=int(d.get("exp1_vol_curve", 0)),
            exp_targets=[int(x) for x in d.get("exp_targets", [1, 1])][:2],
            exp_slots=[ExpSlot(**s) for s in d.get("exp_slots", [])][:8]
            + [ExpSlot() for _ in range(max(0, 8 - len(d.get("exp_slots", []))))],
            modules=[
                ModuleState(
                    enabled=bool(m.get("enabled", False)),
                    pc_encode=int(m.get("pc_encode", 0)),
                    params=([int(x) for x in m.get("params", [])] + [0] * 15)[:15],
                )
                for m in d.get("modules", [])
            ][:9],
            signal_chain=[int(x) for x in d.get("signal_chain", list(range(9)))][:9],
            knobs=[QuickKnob(**k) for k in d.get("knobs", [])][:3]
            + [QuickKnob() for _ in range(max(0, 3 - len(d.get("knobs", []))))],
        )


@dataclass
class GlobalSettings:
    firmware_version: str = "V2.2"
    tuner_ref_pitch: int = 440  # 432..447 Hz
    tuner_on: bool = False
    drum_playing: bool = False
    drum_style: int = 0         # 0..99
    drum_volume: int = 50       # 0..99
    drum_tempo: int = 120       # 40..250
    input_gain: int = 20        # 0..40 -> -20..+20 dB
    unbal_output: int = 1       # 0=Inst, 1=Line
    bal_output: int = 0         # 0=Inst, 1=Line
    unbal_out_mode: int = 0
    fs_funcs: list[int] = field(default_factory=lambda: [0] * 11)  # PC IDs for FS1..FS3+4
    ext_fs_funcs: list[int] = field(default_factory=lambda: [0, 1, 2, 3, 4])  # Ext FS L/R Tap/Hold/L+R
    brightness: int = 1         # 0..1
    contrast: int = 50          # 0..100
    midi_channel: int = 0       # 0=Omni, 1..16
    usb_audio_l: int = 1        # 0=Dry, 1=Effect
    usb_audio_r: int = 1        # 0=Dry, 1=Effect
    nocab_l: bool = False
    nocab_r: bool = False
    bank_preselect: bool = False
    exp2_connect_type: int = 0  # 0=EXP, 1=Single FS, 2=Dual FS
    usb_input_gain: int = 20    # 0..40 -> -20..+20 dB
    usb_out_gain: int = 20      # 0..26 -> -20..+6 dB
    drum_looper_sync: bool = True
    name_num_sel: int = 0       # 0=Mode 1, 1=Mode 2
    skin_type: int = 0          # 0..6
    language_type: int = 0      # 0..8
    looper_fs: list[int] = field(default_factory=lambda: [0, 2, 0, 0])  # FS1..FS4
    bpm_sync: bool = False
    global_eq_on: bool = False
    # Unbiased values (MIDI wire adds +100):
    # [lowFreq(20..1190), lowGain(0..24), midFreq(20..1190), midQ(0..99),
    #  midGain(0..24), hiFreq(20..1190), hiGain(0..24), volume(0..100)]
    global_eq_params: list[int] = field(default_factory=lambda: [100, 12, 1000, 6, 12, 1040, 12, 50])


@dataclass
class UserSlotInfo:
    slot: int
    name: str
    empty: bool = True
    checksum: int = 0
