"""Mutable shared state, broadcast, and helper functions.

This is the single source of truth for all runtime state.
Every module imports from here — no circular dependencies.
"""

import asyncio
import json
import math
import random
import time

from config.defaults import DEFAULT_CONFIG, DISPLAY, SCENES  # noqa: F401 — re-exported

# Deep copy of default config
config = json.loads(json.dumps(DEFAULT_CONFIG))

# WebSocket connections
connected_ws = set()
loop = None

# MIDI runtime state
midi_learn_mode = False
midi_learn_target = None
midi_learn_device = None
midi_counters = {}
midi_route_index = {}
midi_range_routes = []
logic_fire_times = {}
midi_clock_ticks = {}
gate_states = {}
trigger_gate_levels = {}

# Logic gate states for combinatorial gate evaluation (bug 4 fix)
logic_gate_states = {}  # (node_id, slot) -> bool

# Envelope runtime state
envelope_states = {}  # env_id -> {phase, value, time, gate, peak, amp_mod, atk_mod, rel_mod}

# LFO runtime state
lfo_states = {}  # lfo_id -> {phase, running, value, amp_mod, rate_mod, clock_ticks, last_random}

# Display
display_change_pending = False


def broadcast_sync(msg):
    if loop and connected_ws:
        data = json.dumps(msg)
        for ws in list(connected_ws):
            asyncio.run_coroutine_threadsafe(ws.send_text(data), loop)


def get_client_config():
    import mido
    return {
        "scene": config.get("scene", "clouds"),
        "scenes": SCENES,
        "params": {k: {"value": v["value"], "min": v["min"], "max": v["max"], "label": v["label"]}
                   for k, v in config["params"].items()},
        "triggers": {k: {"label": v["label"]} for k, v in config["triggers"].items()},
        "midi_routes": config.get("midi_routes", []),
        "midi_inputs": config.get("midi_inputs", []),
        "logic_nodes": config.get("logic_nodes", []),
        "envelope_nodes": config.get("envelope_nodes", []),
        "lfo_nodes": config.get("lfo_nodes", []),
        "midi_ports": mido.get_input_names(),
        "midi_devices": config.get("midi_devices", []),
        "diagram_positions": config.get("diagram_positions", {}),
        "input_aliases": config.get("input_aliases", {}),
        "clock_settings": config.get("clock_settings", {}),
        "display": {
            "width": DISPLAY["width"],
            "height": DISPLAY["height"],
            "fullscreen": DISPLAY["fullscreen"],
            "display_index": DISPLAY.get("display", 0),
            "modes": DISPLAY.get("modes", []),
            "num_displays": DISPLAY.get("num_displays", 1),
            "display_sizes": DISPLAY.get("display_sizes", []),
        },
    }


def rebuild_route_index():
    global midi_route_index, midi_range_routes
    midi_route_index = {}
    midi_range_routes = []
    range_map = {}
    for route in config.get("midi_routes", []):
        key = route["input"]
        parts = key.rsplit(":", 1)
        last = parts[-1] if len(parts) > 1 else ""
        if "-" in last and not key.endswith(":clock"):
            try:
                low, high = last.split("-", 1)
                low, high = int(low), int(high)
                prefix = parts[0]
                rk = f"{prefix}:{low}-{high}"
                if rk not in range_map:
                    entry = {"prefix": prefix, "low": low, "high": high, "key": key, "routes": []}
                    range_map[rk] = entry
                    midi_range_routes.append(entry)
                range_map[rk]["routes"].append(route)
            except ValueError:
                midi_route_index.setdefault(key, []).append(route)
        else:
            midi_route_index.setdefault(key, []).append(route)


def recalc_gate_levels():
    global trigger_gate_levels
    levels = {}
    for rid, val in gate_states.items():
        for route in config.get("midi_routes", []):
            if route["id"] == rid:
                output = route["output"]
                otype, otarget = output.split(":", 1)
                if otype == "trigger" and otarget in config["triggers"]:
                    if otarget not in levels or val > levels[otarget]:
                        levels[otarget] = val
                break
    trigger_gate_levels = levels


def write_to_target(target, value):
    """Universal write to trigger/param/logic/env/lfo target."""
    parts = target.split(":", 1)
    if len(parts) < 2:
        return
    otype, otarget = parts
    if otype == "trigger" and otarget in config["triggers"]:
        config["triggers"][otarget]["value"] = value
        broadcast_sync({"type": "trigger_fire", "name": otarget})
    elif otype == "param" and otarget in config["params"]:
        p = config["params"][otarget]
        p["value"] = p["min"] + value * (p["max"] - p["min"])
        broadcast_sync({"type": "param", "name": otarget, "value": p["value"]})
    elif otype == "logic":
        lparts = otarget.split(":")
        if len(lparts) >= 2:
            fire_logic_input(int(lparts[0]), int(lparts[1]), set())
    elif otype == "env":
        eparts = otarget.split(":")
        if len(eparts) >= 2:
            eid = int(eparts[0])
            port = eparts[1]
            if port == "trig":
                fire_envelope_trigger(eid)
            elif port in ("amp", "atk", "rel"):
                _write_env_port(eid, port, value)
    elif otype == "lfo":
        lparts = otarget.split(":")
        if len(lparts) >= 2:
            lid = int(lparts[0])
            port = lparts[1]
            if port == "trig":
                _start_lfo(lid)
            elif port in ("amp", "rate", "clock"):
                _write_lfo_port(lid, port, value)


def fire_logic_input(node_id, slot, visited):
    """Fire a logic node input slot and evaluate. Supports chaining with cycle prevention."""
    if node_id in visited:
        return
    visited.add(node_id)
    now = time.time()
    logic_fire_times[(node_id, slot)] = now
    for ln in config.get("logic_nodes", []):
        if ln["id"] == node_id:
            other_slot = 1 - slot
            other_time = logic_fire_times.get((node_id, other_slot), 0)
            window = ln.get("window", 100) / 1000.0
            ltype = ln.get("type", "AND")
            fire = False
            if ltype == "OR":
                fire = True
            elif ltype == "AND":
                fire = (now - other_time) <= window
            elif ltype == "XOR":
                fire = (now - other_time) > window
            if fire:
                _fire_logic_outputs(ln, visited)
            break


def gate_logic_input(node_id, slot, gate_on):
    """Handle gate on/off for a logic node input. Evaluates combinatorially."""
    logic_gate_states[(node_id, slot)] = gate_on
    for ln in config.get("logic_nodes", []):
        if ln["id"] == node_id:
            a_on = logic_gate_states.get((node_id, 0), False)
            b_on = logic_gate_states.get((node_id, 1), False)
            ltype = ln.get("type", "AND")
            fire = False
            if ltype == "AND":
                fire = a_on and b_on
            elif ltype == "OR":
                fire = a_on or b_on
            elif ltype == "XOR":
                fire = a_on != b_on
            if fire and gate_on:
                _fire_logic_outputs(ln, set())
            break


def _fire_logic_outputs(ln, visited):
    """Fire all outputs of a logic node with condition evaluation."""
    node_id = ln["id"]
    outputs = ln.get("outputs", [])
    if not outputs and ln.get("output"):
        outputs = [{"target": ln["output"], "condition": ln.get("output_condition", {})}]
    for oi, out_entry in enumerate(outputs):
        target = out_entry.get("target")
        if not target:
            continue
        oc = out_entry.get("condition", {})
        oc_mode = oc.get("mode", "always")
        should_out = True
        if oc_mode == "prob":
            should_out = random.random() < oc.get("prob", 1.0)
        elif oc_mode == "every":
            ck = ("logic_out", node_id, oi)
            midi_counters[ck] = midi_counters.get(ck, 0) + 1
            should_out = midi_counters[ck] == oc.get("every_pos", 1)
            if midi_counters[ck] >= oc.get("every_total", 4):
                midi_counters[ck] = 0
        if not should_out:
            continue
        lo_type, lo_target = target.split(":", 1)
        if lo_type == "trigger" and lo_target in config["triggers"]:
            config["triggers"][lo_target]["value"] = 1.0
            broadcast_sync({"type": "trigger_fire", "name": lo_target})
        elif lo_type == "param" and lo_target in config["params"]:
            p = config["params"][lo_target]
            p["value"] = p["max"]
            broadcast_sync({"type": "param", "name": lo_target, "value": p["value"]})
        elif lo_type == "logic":
            parts = lo_target.split(":")
            fire_logic_input(int(parts[0]), int(parts[1]), set(visited))
        elif lo_type == "env":
            eparts = lo_target.split(":")
            if len(eparts) >= 2:
                eid = int(eparts[0])
                port = eparts[1]
                if port == "trig":
                    fire_envelope_trigger(eid)
                elif port in ("amp", "atk", "rel"):
                    _write_env_port(eid, port, 1.0)
        elif lo_type == "lfo":
            lparts = lo_target.split(":")
            if len(lparts) >= 2:
                lid = int(lparts[0])
                port = lparts[1]
                if port == "trig":
                    _start_lfo(lid)
                elif port in ("amp", "rate"):
                    _write_lfo_port(lid, port, 1.0)


# ---- Envelope processing ----

def _get_env_state(env_id):
    if env_id not in envelope_states:
        envelope_states[env_id] = {
            "phase": "idle",  # idle, attack, sustain, release
            "value": 0.0,
            "time": 0.0,
            "gate": False,
            "peak": 0.0,
            "amp_mod": 1.0,
            "atk_mod": 1.0,
            "rel_mod": 1.0,
        }
    return envelope_states[env_id]


def fire_envelope_trigger(env_id):
    """One-shot: attack -> release (no sustain)."""
    st = _get_env_state(env_id)
    st["phase"] = "attack"
    st["time"] = 0.0
    st["gate"] = False


def gate_envelope(env_id, on):
    """Gate on: attack -> sustain. Gate off: release."""
    st = _get_env_state(env_id)
    if on:
        st["phase"] = "attack"
        st["time"] = 0.0
        st["gate"] = True
    else:
        st["gate"] = False
        if st["phase"] in ("attack", "sustain"):
            st["phase"] = "release"
            st["peak"] = st["value"]
            st["time"] = 0.0


def _write_env_port(env_id, port, value):
    st = _get_env_state(env_id)
    if port == "amp":
        st["amp_mod"] = value
    elif port == "atk":
        st["atk_mod"] = max(0.01, value)
    elif port == "rel":
        st["rel_mod"] = max(0.01, value)


def process_envelopes(dt):
    """Per-frame envelope processing. Call after process_lfos."""
    for env_node in config.get("envelope_nodes", []):
        env_id = env_node["id"]
        st = _get_env_state(env_id)
        attack_ms = env_node.get("attack", 100)
        release_ms = env_node.get("release", 500)
        phase = st["phase"]

        if phase == "attack":
            atk_time = max(1, attack_ms * st["atk_mod"]) / 1000.0
            st["time"] += dt
            st["value"] = min(1.0, st["time"] / atk_time)
            if st["value"] >= 1.0:
                st["value"] = 1.0
                if st["gate"]:
                    st["phase"] = "sustain"
                else:
                    st["phase"] = "release"
                    st["peak"] = 1.0
                    st["time"] = 0.0
        elif phase == "sustain":
            st["value"] = 1.0
            if not st["gate"]:
                st["phase"] = "release"
                st["peak"] = 1.0
                st["time"] = 0.0
        elif phase == "release":
            rel_time = max(1, release_ms * st["rel_mod"]) / 1000.0
            st["time"] += dt
            progress = min(1.0, st["time"] / rel_time)
            st["value"] = st["peak"] * (1.0 - progress)
            if progress >= 1.0:
                st["value"] = 0.0
                st["phase"] = "idle"
        # idle: value stays 0

        config_amp = env_node.get("amp", 1.0)
        out_value = st["value"] * config_amp * st["amp_mod"]
        out_value = max(0.0, min(1.0, out_value))

        for out_entry in env_node.get("outputs", []):
            target = out_entry.get("target")
            if not target:
                continue
            oc = out_entry.get("condition", {})
            oc_mode = oc.get("mode", "always")
            should_out = True
            if oc_mode == "prob":
                should_out = random.random() < oc.get("prob", 1.0)
            elif oc_mode == "every":
                # For envelopes, condition is checked per-frame only when value > 0
                if out_value <= 0:
                    continue
                should_out = True  # every mode doesn't apply well to continuous signals
            if not should_out:
                continue
            _write_env_output(target, out_value)


def _write_env_output(target, value):
    """Write envelope output to a target (avoiding re-entering envelope processing)."""
    parts = target.split(":", 1)
    if len(parts) < 2:
        return
    otype, otarget = parts
    if otype == "trigger" and otarget in config["triggers"]:
        config["triggers"][otarget]["value"] = value
    elif otype == "param" and otarget in config["params"]:
        p = config["params"][otarget]
        p["value"] = p["min"] + value * (p["max"] - p["min"])
    elif otype == "env":
        eparts = otarget.split(":")
        if len(eparts) >= 2:
            _write_env_port(int(eparts[0]), eparts[1], value)
    elif otype == "lfo":
        lparts = otarget.split(":")
        if len(lparts) >= 2:
            _write_lfo_port(int(lparts[0]), lparts[1], value)


# ---- LFO processing ----

LFO_CLOCK_DIVS = {
    "4/1": 384, "2/1": 192, "1/1": 96, "1/2": 48, "1/4": 24,
    "1/4T": 16, "1/4D": 36, "1/8": 12, "1/8T": 8, "1/8D": 18,
    "1/16": 6, "1/16T": 4, "1/32": 3,
}


def _get_lfo_state(lfo_id):
    if lfo_id not in lfo_states:
        lfo_states[lfo_id] = {
            "phase": 0.0,
            "running": True,
            "value": 0.0,
            "amp_mod": 1.0,
            "rate_mod": 1.0,
            "clock_ticks": 0,
            "last_random": random.random(),
        }
    return lfo_states[lfo_id]


def _lfo_wave(wave, phase, st):
    """Compute LFO waveform value (0-1) for given phase (0-1)."""
    p = phase % 1.0
    if wave == "sine":
        return 0.5 + 0.5 * math.sin(2 * math.pi * p)
    elif wave == "tri":
        return 1.0 - abs(2.0 * p - 1.0)
    elif wave == "saw":
        return p
    elif wave == "square":
        return 1.0 if p < 0.5 else 0.0
    elif wave == "random":
        return st["last_random"]
    return 0.5


def _start_lfo(lfo_id):
    st = _get_lfo_state(lfo_id)
    st["running"] = True
    st["phase"] = 0.0
    st["last_random"] = random.random()


def _write_lfo_port(lfo_id, port, value):
    st = _get_lfo_state(lfo_id)
    if port == "amp":
        st["amp_mod"] = value
    elif port == "rate":
        st["rate_mod"] = max(0.01, value)
    elif port == "clock":
        st["clock_ticks"] = st.get("clock_ticks", 0) + 1


def process_lfos(dt):
    """Per-frame LFO processing. Call BEFORE process_envelopes."""
    for lfo_node in config.get("lfo_nodes", []):
        lfo_id = lfo_node["id"]
        st = _get_lfo_state(lfo_id)
        if not st["running"]:
            continue

        wave = lfo_node.get("wave", "sine")
        rate = lfo_node.get("rate", 1.0)
        sync = lfo_node.get("sync", False)
        div_val = lfo_node.get("div", 24)

        old_phase = st["phase"]

        if sync:
            if div_val > 0:
                st["phase"] = (st["clock_ticks"] % div_val) / div_val
            else:
                st["phase"] = 0.0
        else:
            st["phase"] += dt * rate * st["rate_mod"]

        # Check for new cycle (for random S&H)
        if wave == "random":
            if int(st["phase"]) != int(old_phase) or (sync and st["phase"] < old_phase):
                st["last_random"] = random.random()

        st["value"] = _lfo_wave(wave, st["phase"], st)
        config_amp = lfo_node.get("amp", 1.0)
        out_value = st["value"] * config_amp * st["amp_mod"]
        out_value = max(0.0, min(1.0, out_value))

        for out_entry in lfo_node.get("outputs", []):
            target = out_entry.get("target")
            if not target:
                continue
            oc = out_entry.get("condition", {})
            oc_mode = oc.get("mode", "always")
            should_out = True
            if oc_mode == "prob":
                should_out = random.random() < oc.get("prob", 1.0)
            if not should_out:
                continue
            _write_lfo_output(target, out_value)


def _write_lfo_output(target, value):
    """Write LFO output to a target."""
    parts = target.split(":", 1)
    if len(parts) < 2:
        return
    otype, otarget = parts
    if otype == "trigger" and otarget in config["triggers"]:
        config["triggers"][otarget]["value"] = value
    elif otype == "param" and otarget in config["params"]:
        p = config["params"][otarget]
        p["value"] = p["min"] + value * (p["max"] - p["min"])
    elif otype == "env":
        eparts = otarget.split(":")
        if len(eparts) >= 2:
            _write_env_port(int(eparts[0]), eparts[1], value)
    elif otype == "lfo":
        lparts = otarget.split(":")
        if len(lparts) >= 2:
            _write_lfo_port(int(lparts[0]), lparts[1], value)


def migrate_config(saved):
    """Migrate old config format to routes-based format."""
    if "midi_port" in saved and "midi_devices" not in saved:
        port = saved.pop("midi_port")
        if port:
            saved["midi_devices"] = [{"index": 1, "port": port, "enabled": True}]
        else:
            saved["midi_devices"] = []
    if "midi_map" in saved and "midi_routes" not in saved:
        midi_map = saved.pop("midi_map", {})
        routes = []
        inputs = set()
        rid = 1
        for key, val in midi_map.items():
            midi_key = key if key.startswith("dev:") else f"dev:1:{key}"
            inputs.add(midi_key)
            output = f"{val['type']}:{val['target']}"
            condition = {
                "mode": val.get("mode", "always"),
                "prob": val.get("prob", 0.5),
                "every_pos": val.get("every_pos", 1),
                "every_total": val.get("every_total", 4),
            }
            routes.append({"id": rid, "input": midi_key, "output": output, "condition": condition})
            rid += 1
        saved["midi_routes"] = routes
        saved["midi_inputs"] = list(inputs)
        saved["next_route_id"] = rid
    for r in saved.get("midi_routes", []):
        if "mode" not in r:
            r["mode"] = "trigger"
        if r.get("output", "").startswith("toggle:"):
            r["output"] = "trigger:" + r["output"].split(":", 1)[1]
    for tname in ("slow", "wireframe"):
        if tname in saved.get("toggles", {}):
            saved["toggles"].pop(tname)
    for ln in saved.get("logic_nodes", []):
        for o in ln.get("outputs", []):
            if o.get("target", "").startswith("toggle:"):
                o["target"] = "trigger:" + o["target"].split(":", 1)[1]
    for ln in saved.get("logic_nodes", []):
        if "output" in ln and "outputs" not in ln:
            if ln["output"]:
                ln["outputs"] = [{"target": ln["output"], "condition": ln.get("output_condition", {})}]
            else:
                ln["outputs"] = []
            del ln["output"]
            ln.pop("output_condition", None)
    # Remove decay from old trigger configs
    for tname, tdata in saved.get("triggers", {}).items():
        if isinstance(tdata, dict):
            tdata.pop("decay", None)
    # Ensure envelope/lfo defaults exist
    saved.setdefault("envelope_nodes", [])
    saved.setdefault("next_env_id", 1)
    saved.setdefault("lfo_nodes", [])
    saved.setdefault("next_lfo_id", 1)
    return saved
