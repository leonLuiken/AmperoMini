"""Extract the complete Ampero Mini V2.2 effect, parameter, sync, IR, and drum catalog from firmware C sources."""

from __future__ import annotations

import json
import re
import struct
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[3]
AUDIO_DIR = REPO_ROOT / "MainMCU" / "Audio"
SYS_IR_BIN = REPO_ROOT / "Tools" / "Bin" / "SysWavIR.bin"
OUTPUT_JSON = Path(__file__).resolve().parent / "catalog.json"

MODULE_SPECS = [
    {
        "id": 0,
        "code": "FX1",
        "name": "FX1",
        "file": "fx1_parameters.c",
        "encode_array": "FX1_TYPE_Encode",
        "default_array": "FX1_ParaDefaultValue",
        "sync_array": "FX1_SyncTab",
        "max_tab_array": "FX1_Max",
        "para_name_array": "FX1_AlgorParaName",
        "algor_name_array": "FX1_AlgorName",
        "display_fn": "GetParaValDisplayFX1",
        "max_fn": "GetParaMaxValFX1",
        "default_max": 100,
        "default_fmt": "ValToStr6",
        "clone_offset": 0,  # Algors 55..59 -> Clone slots 0..4
    },
    {
        "id": 1,
        "code": "FX2",
        "name": "FX2",
        "file": "fx2_parameters.c",
        "encode_array": "FX2_TYPE_Encode",
        "default_array": "FX2_ParaDefaultValue",
        "sync_array": "FX2_SyncTab",
        "max_tab_array": "FX2_Max",
        "para_name_array": "FX2_AlgorParaName",
        "algor_name_array": "FX2_AlgorName",
        "display_fn": "GetParaValDisplayFX2",
        "max_fn": "GetParaMaxValFX2",
        "default_max": 100,
        "default_fmt": "ValToStr6",
        "clone_offset": 0,  # Algors 55..59 -> Clone slots 0..4
    },
    {
        "id": 2,
        "code": "AMP",
        "name": "AMP",
        "file": "amp_parameters.c",
        "encode_array": "AMP_TYPE_Encode",
        "default_array": "AMP_ParaDefaultValue",
        "sync_array": None,
        "max_tab_array": None,
        "para_name_array": "AMP_AlgorParaName",
        "algor_name_array": "AMP_AlgorName",
        "display_fn": "GetParaValDisplayAMP",
        "max_fn": "GetParaMaxValAMP",
        "default_max": 100,
        "default_fmt": "ValToStr6",
        "clone_offset": 5,  # Algors 55..59 -> Clone slots 5..9
    },
    {
        "id": 3,
        "code": "NR",
        "name": "NR",
        "file": "noise_reduction_parameters.c",
        "encode_array": "NR_TYPE_Encode",
        "default_array": "NR_ParaDefaultValue",
        "sync_array": None,
        "max_tab_array": None,
        "para_name_array": "NR_AlgorParaName",
        "algor_name_array": "NR_AlgorName",
        "display_fn": "GetParaValDisplayNR",
        "max_fn": "GetParaMaxValNR",
        "default_max": 100,
        "default_fmt": "ValToStr6",
        "clone_offset": None,
    },
    {
        "id": 4,
        "code": "CAB",
        "name": "CAB",
        "file": "ir_cab_parameters.c",
        "encode_array": "CAB_TYPE_Encode",
        "default_array": "CAB_ParaDefaultValue",
        "sync_array": None,
        "max_tab_array": None,
        "para_name_array": "IR_CAB_AlgorParaName",
        "algor_name_array": None,
        "display_fn": "GetParaValDisplayIR_CAB",
        "max_fn": "GetParaMaxValIR_CAB",
        "default_max": 100,
        "default_fmt": "ValToStr6",
        "clone_offset": None,
    },
    {
        "id": 5,
        "code": "EQ",
        "name": "EQ",
        "file": "eq_parameters.c",
        "encode_array": "EQ_TYPE_Encode",
        "default_array": "EQ_ParaDefaultValue",
        "sync_array": None,
        "max_tab_array": None,
        "para_name_array": "EQ_AlgorParaName",
        "algor_name_array": "EQ_AlgorName",
        "display_fn": "GetParaValDisplayEQ",
        "max_fn": "GetParaMaxValEQ",
        "default_max": 24,
        "default_fmt": "ValtoStr12",
        "clone_offset": None,
    },
    {
        "id": 6,
        "code": "FX3",
        "name": "FX3",
        "file": "fx3_mod_parameters.c",
        "encode_array": "FX3_TYPE_Encode",
        "default_array": "FX3_ParaDefaultValue",
        "sync_array": "FX3_SyncTab",
        "max_tab_array": "FX3_Max",
        "para_name_array": "FX3_MOD_AlgorParaName",
        "algor_name_array": "FX3_AlgorName",
        "display_fn": "GetParaValDisplayFX3_MOD",
        "max_fn": "GetParaMaxValFX3_MOD",
        "default_max": 100,
        "default_fmt": "ValToStr6",
        "clone_offset": None,
    },
    {
        "id": 7,
        "code": "DLY",
        "name": "DLY",
        "file": "delay_parameters.c",
        "encode_array": "DLY_TYPE_Encode",
        "default_array": "DLY_ParaDefaultValue",
        "sync_array": "Delay_SyncTab",
        "max_tab_array": "Delay_Max",
        "para_name_array": "DLY_AlgorParaName",
        "algor_name_array": "DLY_AlgorName",
        "display_fn": "GetParaValDisplayDLY",
        "max_fn": "GetParaMaxValDLY",
        "default_max": 100,
        "default_fmt": "ValToStr6",
        "clone_offset": None,
    },
    {
        "id": 8,
        "code": "RVB",
        "name": "RVB",
        "file": "reverb_parameters.c",
        "encode_array": "REB_TYPE_Encode",
        "default_array": "RVB_ParaDefaultValue",
        "sync_array": None,
        "max_tab_array": None,
        "para_name_array": "REVB_AlgorParaName",
        "algor_name_array": "REVB_AlgorName",
        "display_fn": "GetParaValDisplayREVB",
        "max_fn": "GetParaMaxValREVB",
        "default_max": 100,
        "default_fmt": "ValToStr6",
        "clone_offset": None,
    },
]


def strip_c_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    return text


def eval_int_expr(expr: str, symbols: dict[str, int]) -> int:
    expr = expr.strip()
    if expr in symbols:
        return symbols[expr]
    # Replace known identifiers with their values
    def repl(m: re.Match[str]) -> str:
        name = m.group(0)
        if name in symbols:
            return str(symbols[name])
        return name

    substituted = re.sub(r"\b[A-Za-z_][A-Za-z0-9_]*\b", repl, expr)
    # Only allow safe integer arithmetic tokens
    if not re.fullmatch(r"[0-9a-fA-FxX\s+\-*/()|&<>]+", substituted):
        raise ValueError(f"Cannot evaluate C expression: {expr!r} -> {substituted!r}")
    return int(eval(substituted, {"__builtins__": {}}, {}))


def parse_enums_and_defines(header_text: str) -> dict[str, int]:
    text = strip_c_comments(header_text)
    symbols: dict[str, int] = {}

    for m in re.finditer(r"#define\s+([A-Za-z_][A-Za-z0-9_]*)\s+([^\n]+)", text):
        name, val = m.group(1), m.group(2).strip()
        try:
            symbols[name] = eval_int_expr(val, symbols)
        except ValueError:
            pass

    for m in re.finditer(r"enum(?:\s+[A-Za-z_][A-Za-z0-9_]*)?\s*\{([^}]*)\}", text, flags=re.S):
        body = m.group(1)
        cur = 0
        for item in body.split(","):
            item = item.strip()
            if not item:
                continue
            if "=" in item:
                k, v = item.split("=", 1)
                k = k.strip()
                cur = eval_int_expr(v.strip(), symbols)
                symbols[k] = cur
            else:
                symbols[item] = cur
            cur += 1
    return symbols


def parse_c_arrays(c_text: str) -> dict[str, str]:
    """Return mapping of C array name -> raw initializer body inside `{ ... }`."""
    text = strip_c_comments(c_text)
    arrays: dict[str, str] = {}
    pattern = re.compile(
        r"(?:static\s+)?(?:const\s+)?[A-Za-z0-9_]+(?:\s*\*|\s+const|\s+)+([A-Za-z_][A-Za-z0-9_]*)\s*\[[^\]]*\]\s*=\s*\{(.*?)\}\s*;",
        flags=re.S,
    )
    for m in pattern.finditer(text):
        arrays[m.group(1)] = m.group(2)
    return arrays


def parse_string_list(body: str) -> list[str]:
    return [m.group(1) for m in re.finditer(r'"([^"]*)"', body)]


def parse_ident_list(body: str) -> list[str]:
    return [x.strip() for x in body.split(",") if x.strip()]


def parse_int_list(body: str, symbols: dict[str, int]) -> list[int]:
    return [eval_int_expr(x.strip(), symbols) for x in body.split(",") if x.strip()]


def extract_function_body(c_text: str, fn_name: str) -> str:
    text = strip_c_comments(c_text)
    m = re.search(rf"\b{re.escape(fn_name)}\s*\([^)]*\)\s*\{{", text)
    if not m:
        raise ValueError(f"Function {fn_name} not found")
    start = m.end()
    depth = 1
    i = start
    while i < len(text) and depth > 0:
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
        i += 1
    return text[start : i - 1]


def parse_switch_cases(
    fn_body: str, symbols: dict[str, int]
) -> list[tuple[list[tuple[int | None, int]], str]]:
    """Parse `switch(Flag)` into list of ([(algor_or_None_if_0xffff, para_idx), ...], block_code)."""
    m = re.search(r"switch\s*\(\s*Flag\s*\)\s*\{", fn_body)
    if not m:
        return []
    start = m.end()
    depth = 1
    i = start
    while i < len(fn_body) and depth > 0:
        if fn_body[i] == "{":
            depth += 1
        elif fn_body[i] == "}":
            depth -= 1
        i += 1
    switch_body = fn_body[start : i - 1]

    case_re = re.compile(
        r"case\s+\(\(\(\(uint(?:16|32)_t\)\(([^)]+)\)\)<<(?:8|16)\)\s*\|\s*\(\(uint(?:16|32)_t\)\(([^)]+)\)\)\)\s*:"
    )

    # Split into segments by `case ...:` and `default:`
    tokens: list[tuple[str, int, int, tuple[int | None, int] | None]] = []
    for cm in case_re.finditer(switch_body):
        alg_raw = cm.group(1).strip()
        para_raw = cm.group(2).strip()
        alg_val = eval_int_expr(alg_raw, symbols)
        para_val = eval_int_expr(para_raw, symbols)
        tokens.append(("case", cm.start(), cm.end(), (None if alg_val == 0xFFFF else alg_val, para_val)))
    for dm in re.finditer(r"\bdefault\s*:", switch_body):
        tokens.append(("default", dm.start(), dm.end(), None))
    tokens.sort(key=lambda t: t[1])

    groups: list[tuple[list[tuple[int | None, int]], str]] = []
    pending_cases: list[tuple[int | None, int]] = []

    for idx, (kind, _s, end, key) in enumerate(tokens):
        next_start = tokens[idx + 1][1] if idx + 1 < len(tokens) else len(switch_body)
        code = switch_body[end:next_start].strip()
        if kind == "case" and key is not None:
            pending_cases.append(key)
            if code:
                groups.append((pending_cases, code))
                pending_cases = []
        elif kind == "default":
            pending_cases = []
    return groups


def parse_max_val_code(code: str) -> int:
    """Extract unsynced MaxVal from a GetParaMaxVal case block."""
    # Synced cases look like: if(para == 1) MaxVal = 10; else MaxVal = 100; (or vice versa)
    assignments = [int(m.group(1)) for m in re.finditer(r"MaxVal\s*=\s*(\d+)\s*;", code)]
    if not assignments:
        raise ValueError(f"No MaxVal assignment in: {code!r}")
    if len(assignments) == 1:
        return assignments[0]
    # Pick the non-10 value (10 is the synced subdivision max)
    non_ten = [a for a in assignments if a != 10]
    return non_ten[0] if non_ten else assignments[-1]


def parse_display_code(code: str) -> tuple[str, list[str] | None]:
    """Return (formatter_id, inline_enum_values_or_None)."""
    # 1. ValToStr* / ValtoStr*
    m = re.search(r"\b(Val[Tt]oStr\d+)\s*\(", code)
    if m:
        return m.group(1), None

    # 2. get_argument_name(idx, val)
    m = re.search(r"get_argument_name\s*\(\s*(\d+)\s*,", code)
    if m:
        return f"arg:{m.group(1)}", None

    # 3. MicTypeParaDisplayStr
    if "MicTypeParaDisplayStr" in code:
        return "mic_type", None

    # 4. DlyStrNum
    if "DlyStrNum" in code:
        return "dly_num", None

    # 5. Inline if(val == k) StrCopy(..., "...")
    inline_matches = re.findall(
        r"val\s*==\s*(\d+)\s*\)\s*StrCopy\s*\([^,]+,\s*(?:\([^)]*\))?\s*\"([^\"]+)\"",
        code,
    )
    if inline_matches:
        ordered = {int(k): v for k, v in inline_matches}
        max_k = max(ordered)
        return "enum", [ordered.get(i, str(i)) for i in range(max_k + 1)]

    raise ValueError(f"Unhandled display formatter code: {code!r}")


def category_for_effect(mod_code: str, pc_encode: int, mcu_id: int) -> str:
    if mod_code == "FX1":
        if mcu_id >= 55:
            return "Sound Clone"
        if pc_encode < 0x0020:
            return "Dynamic"
        if pc_encode < 0x0040:
            return "Filter / Pitch"
        if pc_encode < 0x0100:
            return "Drive / Dist"
        return "Mod / Special"
    if mod_code == "FX2":
        if mcu_id >= 55:
            return "Sound Clone"
        if pc_encode < 0x0030:
            return "Drive / Dist"
        if pc_encode < 0x0050:
            return "Dynamic"
        if pc_encode < 0x0070:
            return "Filter / Pitch"
        return "Mod / Special"
    if mod_code == "AMP":
        if mcu_id >= 55:
            return "Sound Clone"
        if pc_encode < 0x0030:
            return "Clean"
        if pc_encode < 0x0060:
            return "Drive"
        if pc_encode < 0x0120:
            return "Hi-Gain"
        if pc_encode < 0x0140:
            return "Bass"
        return "Acoustic / Clean"
    if mod_code == "CAB":
        if mcu_id < 50:
            return "Factory Cab IR"
        if mcu_id < 60:
            return "Acoustic IR"
        return "User IR"
    if mod_code == "FX3":
        return "Modulation" if pc_encode < 0x0040 else "Filter / Pitch"
    return mod_code


def load_factory_ir_names() -> list[str]:
    names: list[str] = []
    if SYS_IR_BIN.exists():
        data = SYS_IR_BIN.read_bytes()
        stride = 4128
        for i in range(60):
            chunk = data[i * stride : i * stride + 32]
            if not chunk or chunk[0] == 0xFF:
                names.append(f"Factory IR {i + 1}")
            else:
                raw = bytes(b for b in chunk if b != 0xFF).split(b"\x00", 1)[0]
                names.append(raw.decode("ascii", errors="replace").strip() or f"Factory IR {i + 1}")
    else:
        names = [f"Factory IR {i + 1}" for i in range(60)]
    return names


def extract_drum_styles() -> list[dict[str, Any]]:
    const_text = (AUDIO_DIR / "algorithmParaNameConstData.c").read_text(encoding="utf-8", errors="replace")
    arrays = parse_c_arrays(const_text)
    names = parse_string_list(arrays["DrumName"])
    bpms = parse_int_list(arrays["DefaultDrumBpm"], {})
    assert len(names) == 100 and len(bpms) == 100
    return [{"id": i, "name": names[i], "default_bpm": bpms[i]} for i in range(100)]


def extract_catalog() -> dict[str, Any]:
    id_map_h = (AUDIO_DIR / "algorithm_id_map.h").read_text(encoding="utf-8", errors="replace")
    id_map_c = (AUDIO_DIR / "algorithm_id_map.c").read_text(encoding="utf-8", errors="replace")
    defaults_c = (AUDIO_DIR / "effect_parameter_defaults.c").read_text(encoding="utf-8", errors="replace")
    sync_c = (AUDIO_DIR / "SyncTab.c").read_text(encoding="utf-8", errors="replace")

    symbols = parse_enums_and_defines(id_map_h)
    id_arrays = parse_c_arrays(id_map_c)
    def_arrays = parse_c_arrays(defaults_c)
    sync_arrays = parse_c_arrays(sync_c)
    factory_ir_names = load_factory_ir_names()

    modules_out: list[dict[str, Any]] = []

    for spec in MODULE_SPECS:
        mod_c = (AUDIO_DIR / spec["file"]).read_text(encoding="utf-8", errors="replace")
        mod_arrays = parse_c_arrays(mod_c)

        encodes = parse_int_list(id_arrays[spec["encode_array"]], symbols)
        count = len(encodes)

        # Parameter name tables
        para_name_ptrs = parse_ident_list(mod_arrays[spec["para_name_array"]])
        assert len(para_name_ptrs) == count, f"{spec['code']}: {len(para_name_ptrs)} != {count}"

        # Default value tables
        def_ptrs = parse_ident_list(def_arrays[spec["default_array"]])
        assert len(def_ptrs) == count, f"{spec['code']}: {len(def_ptrs)} != {count}"

        # Sync tables (optional)
        sync_ptrs = parse_ident_list(sync_arrays[spec["sync_array"]]) if spec["sync_array"] else None
        max_tab_ptrs = parse_ident_list(sync_arrays[spec["max_tab_array"]]) if spec["max_tab_array"] else None

        # Effect names
        if spec["code"] == "CAB":
            effect_names = factory_ir_names + [f"User IR {i + 1}" for i in range(10)]
        else:
            effect_names = parse_string_list(mod_arrays[spec["algor_name_array"]])
            if spec["clone_offset"] is not None:
                while len(effect_names) < count:
                    clone_num = spec["clone_offset"] + (len(effect_names) - 55) + 1
                    effect_names.append(f"Sound Clone {clone_num}")
        assert len(effect_names) == count, f"{spec['code']}: names {len(effect_names)} != {count}"

        # Max values from switch(Flag)
        max_map: dict[tuple[int | None, int], int] = {}
        max_body = extract_function_body(mod_c, spec["max_fn"])
        for keys, code in parse_switch_cases(max_body, symbols):
            mval = parse_max_val_code(code)
            for k in keys:
                max_map[k] = mval

        # Display formatters from switch(Flag)
        fmt_map: dict[tuple[int | None, int], tuple[str, list[str] | None]] = {}
        disp_body = extract_function_body(mod_c, spec["display_fn"])
        for keys, code in parse_switch_cases(disp_body, symbols):
            fmt = parse_display_code(code)
            for k in keys:
                fmt_map[k] = fmt

        effects_out: list[dict[str, Any]] = []
        for mcu_id in range(count):
            pc_encode = encodes[mcu_id]
            pnames = parse_string_list(mod_arrays[para_name_ptrs[mcu_id]])
            pdefaults = parse_int_list(def_arrays[def_ptrs[mcu_id]], symbols)
            assert len(pdefaults) >= len(pnames), (
                f"{spec['code']} algor {mcu_id} ({effect_names[mcu_id]}): "
                f"defaults {len(pdefaults)} < params {len(pnames)}"
            )

            sync_vals: list[int] = []
            max_tab_vals: list[int] = []
            if sync_ptrs and max_tab_ptrs:
                sync_vals = parse_int_list(sync_arrays[sync_ptrs[mcu_id]], symbols)
                max_tab_vals = parse_int_list(sync_arrays[max_tab_ptrs[mcu_id]], symbols)

            # Build map: target_param_idx -> (sync_switch_idx, wire_max)
            synced_targets: dict[int, tuple[int, int]] = {}
            sync_switches: dict[int, int] = {}
            for p_idx, sv in enumerate(sync_vals):
                if p_idx < len(pnames) and sv > 0:
                    target_idx = sv - 1
                    wire_max = max_tab_vals[target_idx] if target_idx < len(max_tab_vals) else 100
                    synced_targets[target_idx] = (p_idx, wire_max)
                    sync_switches[p_idx] = target_idx

            params_out: list[dict[str, Any]] = []
            for p_idx, pname in enumerate(pnames):
                max_val = max_map.get((mcu_id, p_idx), max_map.get((None, p_idx), spec["default_max"]))
                fmt_id, enum_vals = fmt_map.get(
                    (mcu_id, p_idx),
                    fmt_map.get((None, p_idx), (spec["default_fmt"], None)),
                )
                p_info: dict[str, Any] = {
                    "index": p_idx,
                    "name": pname,
                    "min": 0,
                    "max": max_val,
                    "default": pdefaults[p_idx],
                    "formatter": fmt_id,
                }
                if enum_vals is not None:
                    p_info["enum_values"] = enum_vals
                if p_idx in sync_switches:
                    p_info["is_sync_toggle"] = True
                    p_info["sync_target"] = sync_switches[p_idx]
                if p_idx in synced_targets:
                    sw_idx, wire_max = synced_targets[p_idx]
                    p_info["sync_switch"] = sw_idx
                    p_info["sync_wire_max"] = wire_max
                params_out.append(p_info)

            effect_entry: dict[str, Any] = {
                "mcu_id": mcu_id,
                "pc_encode": pc_encode,
                "name": effect_names[mcu_id],
                "category": category_for_effect(spec["code"], pc_encode, mcu_id),
                "params": params_out,
            }
            if spec["code"] == "CAB" and mcu_id >= 60:
                effect_entry["user_ir_slot"] = mcu_id - 60
            if spec["clone_offset"] is not None and mcu_id >= 55:
                effect_entry["user_clone_slot"] = spec["clone_offset"] + (mcu_id - 55)
            effects_out.append(effect_entry)

        modules_out.append(
            {
                "id": spec["id"],
                "code": spec["code"],
                "name": spec["name"],
                "effects": effects_out,
            }
        )

    return {
        "firmware_version": "V2.2",
        "machine_type": 5,
        "modules": modules_out,
        "drum_styles": extract_drum_styles(),
    }


def main() -> None:
    catalog = extract_catalog()
    OUTPUT_JSON.write_text(json.dumps(catalog, indent=2), encoding="utf-8")
    total_effects = sum(len(m["effects"]) for m in catalog["modules"])
    total_params = sum(len(e["params"]) for m in catalog["modules"] for e in m["effects"])
    print(
        f"Extracted {len(catalog['modules'])} modules, {total_effects} effects, "
        f"{total_params} parameters, {len(catalog['drum_styles'])} drum styles -> {OUTPUT_JSON}"
    )


if __name__ == "__main__":
    main()
