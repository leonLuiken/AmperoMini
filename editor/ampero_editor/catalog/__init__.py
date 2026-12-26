"""Ampero Mini firmware effect/parameter catalog package."""

from .formatters import SUBDIVISIONS, global_eq_freq_hz, val_to_str
from .models import (
    DrumStyleSpec,
    EffectSpec,
    ExpSlot,
    FirmwareCatalog,
    GlobalSettings,
    ModuleSpec,
    ModuleState,
    ParameterSpec,
    Preset,
    QuickKnob,
    UserSlotInfo,
    preset_code,
)

__all__ = [
    "DrumStyleSpec",
    "EffectSpec",
    "ExpSlot",
    "FirmwareCatalog",
    "GlobalSettings",
    "ModuleSpec",
    "ModuleState",
    "ParameterSpec",
    "Preset",
    "QuickKnob",
    "SUBDIVISIONS",
    "UserSlotInfo",
    "global_eq_freq_hz",
    "preset_code",
    "val_to_str",
]
