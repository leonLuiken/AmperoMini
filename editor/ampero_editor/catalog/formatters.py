"""Exact Python port of Ampero Mini parameter display formatters from algorithmParaNameConstData.c."""

from __future__ import annotations

from typing import Sequence

SUBDIVISIONS: tuple[str, ...] = (
    "1/1", "1/2", "1/2D", "1/2T", "1/4", "1/4D", "1/4T", "1/8", "1/8D", "1/8T", "1/16",
)

MIC_TYPES: tuple[str, ...] = (
    "Off", "Dyn57", "Dyn58", "Dyn421", "Dyn16", "Dyn112",
    "Dyn609", "ConU67", "Con87A", "Con U87", "Rib 121",
)

DLY_STR_NUM: tuple[str, ...] = tuple(str(i) for i in range(1, 13))

# Exact mirror of argument_name[] / get_argument_name(idx, val) in algorithmParaNameConstData.c
ARGUMENT_TABLES: dict[int, tuple[str, ...]] = {
    0: ("Off", "On"),
    1: ("I", "II"),
    2: ("Standard", "Jumbo", "Enhanced", "Piezo"),
    3: ("Guitar", "Bass"),
    4: ("LP", "HP"),
    5: ("Vintage", "Modern"),
    6: ("Normal", "Scoop", "Edge"),
    7: ("1", "2", "3", "4"),
    8: ("Chorus", "Vibrato"),
    9: ("Sine", "Triangle", "Square", "Sawtooth"),
    10: ("1", "2", "3", "4", "5", "6"),
    11: ("Line", "Exp", "Log"),
    12: ("-2 Oct", "-1 Oct", "+1 Oct", "+2 Oct", "+/-1 Oct", "+/-2 Oct"),
    13: ("I", "II", "III"),
    14: ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"),
    15: ("Major", "Minor", "H.Minor", "Dorian", "Phrygian", "Lydian", "Mixolydian", "Locrian"),
    16: (
        "-Oct", "-7th", "-6th", "-5th", "-4th", "-3th", "-2th",
        "+2th", "+3th", "+4th", "+5th", "+6th", "+7th", "+Oct",
    ),
    17: ("None", "Left", "Right", "Both"),
    18: ("Off", "100Hz", "200Hz", "400Hz"),
    19: ("33kHz", "8kHz", "4kHz", "2kHz"),
    20: ("1", "2", "3", "4", "5", "6"),
}


def val_to_str(fmt_id: str, val: int, enum_values: Sequence[str] | None = None, synced: bool = False) -> str:
    """Format a raw MCU parameter value identically to the Ampero Mini LCD."""
    v = int(val)
    if synced:
        idx = min(max(v, 0), len(SUBDIVISIONS) - 1)
        return SUBDIVISIONS[idx]

    if enum_values:
        if 0 <= v < len(enum_values):
            return enum_values[v]
        return str(v)

    if fmt_id.startswith("arg:"):
        table_idx = int(fmt_id.split(":", 1)[1])
        table = ARGUMENT_TABLES.get(table_idx, ())
        return table[v] if 0 <= v < len(table) else str(v)

    if fmt_id == "mic_type":
        return MIC_TYPES[v] if 0 <= v < len(MIC_TYPES) else str(v)

    if fmt_id == "dly_num":
        return DLY_STR_NUM[v] if 0 <= v < len(DLY_STR_NUM) else str(v)

    if fmt_id == "subdivision":
        return SUBDIVISIONS[min(max(v, 0), 10)]

    # Numeric ValToStr1..ValtoStr24 from algorithmParaNameConstData.c
    if fmt_id == "ValToStr1":
        return "0" if v == 0 else f"+{v}"
    if fmt_id == "ValToStr2":
        return "0" if v == 0 else f"-{v}"
    if fmt_id == "ValToStr3":
        s = v - 50
        return f"+{s}" if s > 0 else str(s)
    if fmt_id == "ValToStr4":
        return "Off" if v == 0 else str(v)
    if fmt_id == "ValToStr5":
        s = v - 50
        return f"+{s} Cents" if s > 0 else f"{s} Cents"
    if fmt_id == "ValToStr6":
        return str(v)
    if fmt_id == "ValtoStr7":
        return f"{10 * v + 50}Hz"
    if fmt_id == "ValtoStr8":
        if v < 80:
            return f"{10 * v + 200}Hz"
        if v == 80:
            return "1kHz"
        return f"{(v - 70) / 10:.1f}kHz"
    if fmt_id == "ValtoStr9":
        return f"{(100 * v + 1000) / 1000:.1f}kHz"
    if fmt_id == "ValtoStr10":
        return f"{(100 * v + 5000) / 1000:.1f}kHz"
    if fmt_id == "ValtoStr11":
        if v >= 99:
            return "10"
        return f"{(v + 1) / 10:.1f}"
    if fmt_id == "ValtoStr12":
        db = v - 12
        return f"+{db} dB" if db > 0 else f"{db} dB"
    if fmt_id == "ValtoStr13":
        return f"{v + 20}ms"
    if fmt_id == "ValtoStr14":
        return f"{v + 20}ms"
    if fmt_id == "ValtoStr15":
        return f"{v}ms"
    if fmt_id == "ValtoStr16":
        return "Off" if v >= 200 else f"{v / 10:.1f}"
    if fmt_id == "ValtoStr17":
        if v == 0:
            return "Off"
        if v >= 1000:
            return "1.0kHz"
        return f"{v}Hz"
    if fmt_id == "ValtoStr18":
        if v < 1000:
            return f"{v}Hz"
        if v >= 1190:
            return "20.0kHz"
        return f"{(v - 990) / 10:.1f}kHz"
    if fmt_id == "ValtoStr19":
        return f"{v + 80}ms"
    if fmt_id == "ValtoStr20":
        return "Off" if v == 0 else f"{v + 19}Hz"
    if fmt_id == "ValtoStr21":
        return "Off" if v >= 1801 else f"{10 * v + 2000}Hz"
    if fmt_id == "ValToStr22":
        s = v - 24
        return f"+{s}" if s > 0 else str(s)
    if fmt_id == "ValtoStr23":
        return f"{(v + 10) / 100:.2f}Hz"
    if fmt_id == "ValtoStr24":
        return f"{v + 20}ms"

    return str(v)


def global_eq_freq_hz(unbiased_val: int) -> float:
    """Convert unbiased Global EQ frequency value (20..1190) to Hz (20..20000)."""
    v = max(20, min(1190, int(unbiased_val)))
    if v <= 1000:
        return float(v)
    return float(1000 + (v - 1000) * 100)
