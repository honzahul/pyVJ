"""Mutable shared state, broadcast, and helper functions.

This is the single source of truth for all runtime state.
Every module imports from here — no circular dependencies.
"""

import asyncio
import json
import math
import random
import time

from config.defaults import DEFAULT_CONFIG, DISPLAY  # noqa: F401 — re-exported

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

# Logic gate states for combinatorial gate evaluation
logic_gate_states = {}  # (node_id, slot) -> bool
logic_output_gate = {}  # node_id -> bool (current output gate state)

# Envelope runtime state
envelope_states = {}  # env_id -> {phase, value, time, gate, peak, amp_mod, atk_mod, rel_mod}

# LFO runtime state
lfo_states = {}  # lfo_id -> {phase, running, value, amp_mod, rate_mod, clock_ticks, last_random}

# Threshold runtime state
threshold_states = {}  # thr_id -> {value, above}

# Attenuator runtime state
attenuator_states = {}  # att_id -> {value, scale_mod}

# Offset runtime state
offset_states = {}  # off_id -> {value, offset_mod}

# Sequencer runtime state
sequencer_states = {}  # seq_id -> {step, value}

# Audio runtime state
audio_buffers = {}       # device_index -> numpy array (latest buffer from device)
audio_node_buffers = {}  # node_id -> numpy array or dict of arrays (processed audio output)
audio_node_values = {}   # node_id -> dict of current output values for UI
audio_device_levels = {} # device_index -> float (RMS level 0-1)

# Wire flash state (for one-shot node fires: logic, trigger-mode threshold)
node_flash = {}  # "logic:{id}" or "thr:{id}" -> float (1.0 decays to 0.0)

# Display
display_change_pending = False


def init_scene_data():
    """Populate scene_data for all registered scenes (call after scene registry is loaded)."""
    from scenes import get_all_scenes, get_scene
    for scene_name in get_all_scenes():
        if scene_name not in config["scene_data"]:
            sdef = get_scene(scene_name)
            config["scene_data"][scene_name] = _make_scene_data(sdef)


def _make_scene_data(sdef):
    """Create fresh scene_data dict from a SCENE_DEF."""
    sd = {
        "params": {},
        "triggers": {},
        "midi_routes": [],
        "logic_nodes": [],
        "envelope_nodes": [],
        "lfo_nodes": [],
        "next_route_id": 1,
        "next_logic_id": 1,
        "next_env_id": 1,
        "next_lfo_id": 1,
        "threshold_nodes": [],
        "next_threshold_id": 1,
        "attenuator_nodes": [],
        "next_attenuator_id": 1,
        "offset_nodes": [],
        "next_offset_id": 1,
        "diagram_positions": {},
        "visible_outputs": [],
        "sequencer_nodes": [],
        "next_sequencer_id": 1,
        "audio_nodes": [],
        "next_audio_id": 1,
        "shader_fft_source": None,
        "shader_wave_source": None,
    }
    for pname, pdef in sdef.get("params", {}).items():
        sd["params"][pname] = {
            "value": pdef["value"],
            "min": pdef["min"],
            "max": pdef["max"],
            "label": pdef["label"],
        }
    for tname, tdef in sdef.get("triggers", {}).items():
        sd["triggers"][tname] = {
            "label": tdef["label"],
            "value": 0.0,
        }
    return sd


# ---- Scene-aware accessors ----

def get_active_scene_data():
    return config["scene_data"].get(config["scene"], {})


def find_trigger(name):
    """Find trigger dict in global or active scene scope. Returns dict ref or None."""
    if name in config["triggers"]:
        return config["triggers"][name]
    sd = get_active_scene_data()
    return sd.get("triggers", {}).get(name)


def find_param(name):
    """Find param dict in global or active scene scope. Returns dict ref or None."""
    if name in config["params"]:
        return config["params"][name]
    sd = get_active_scene_data()
    return sd.get("params", {}).get(name)


def get_active_routes():
    return get_active_scene_data().get("midi_routes", [])


def get_active_audio_nodes():
    return get_active_scene_data().get("audio_nodes", [])


def broadcast_sync(msg):
    if loop and connected_ws:
        data = json.dumps(msg)
        for ws in list(connected_ws):
            asyncio.run_coroutine_threadsafe(ws.send_text(data), loop)


def _get_audio_ports():
    """List available audio input devices."""
    try:
        import sounddevice as sdev
        devices = sdev.query_devices()
        return [
            {"index": i, "name": d["name"], "channels": d["max_input_channels"],
             "sample_rate": d["default_samplerate"]}
            for i, d in enumerate(devices) if d["max_input_channels"] > 0
        ]
    except Exception:
        return []


def get_client_config():
    """Build the config payload sent to web clients (merged global + active scene)."""
    import mido
    from scenes import get_all_scenes

    sd = get_active_scene_data()

    # Merge params: global + scene-specific
    merged_params = {}
    for k, v in config["params"].items():
        merged_params[k] = {
            "value": v["value"], "min": v["min"], "max": v["max"],
            "label": v["label"], "scope": "global",
        }
    for k, v in sd.get("params", {}).items():
        merged_params[k] = {
            "value": v["value"], "min": v["min"], "max": v["max"],
            "label": v["label"], "scope": "scene",
        }

    # Merge triggers: global + scene-specific
    merged_triggers = {}
    for k, v in config["triggers"].items():
        merged_triggers[k] = {"label": v["label"], "scope": "global"}
    for k, v in sd.get("triggers", {}).items():
        merged_triggers[k] = {"label": v["label"], "scope": "scene"}

    return {
        "scene": config.get("scene", "clouds"),
        "scenes": get_all_scenes(),
        "params": merged_params,
        "triggers": merged_triggers,
        "midi_routes": sd.get("midi_routes", []),
        "midi_inputs": config.get("midi_inputs", []),
        "logic_nodes": sd.get("logic_nodes", []),
        "envelope_nodes": sd.get("envelope_nodes", []),
        "lfo_nodes": sd.get("lfo_nodes", []),
        "threshold_nodes": sd.get("threshold_nodes", []),
        "attenuator_nodes": sd.get("attenuator_nodes", []),
        "offset_nodes": sd.get("offset_nodes", []),
        "sequencer_nodes": sd.get("sequencer_nodes", []),
        "midi_ports": mido.get_input_names(),
        "midi_devices": config.get("midi_devices", []),
        "diagram_positions": sd.get("diagram_positions", {}),
        "visible_outputs": sd.get("visible_outputs", []),
        "input_aliases": config.get("input_aliases", {}),
        "clock_settings": config.get("clock_settings", {}),
        "audio_nodes": sd.get("audio_nodes", []),
        "audio_devices": config.get("audio_devices", []),
        "shader_fft_source": sd.get("shader_fft_source"),
        "shader_wave_source": sd.get("shader_wave_source"),
        "audio_ports": _get_audio_ports(),
        "audio_levels": {str(k): v for k, v in audio_node_values.items()},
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
    for route in get_active_routes():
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
        for route in get_active_routes():
            if route["id"] == rid:
                output = route["output"]
                otype, otarget = output.split(":", 1)
                if otype == "trigger":
                    t = find_trigger(otarget)
                    if t is not None:
                        if otarget not in levels or val > levels[otarget]:
                            levels[otarget] = val
                break
    trigger_gate_levels = levels


def write_to_target(target, value):
    """Universal write to trigger/param/logic/env/lfo target (scope-aware)."""
    parts = target.split(":", 1)
    if len(parts) < 2:
        return
    otype, otarget = parts
    if otype == "trigger":
        t = find_trigger(otarget)
        if t is not None:
            t["value"] = value
            broadcast_sync({"type": "trigger_fire", "name": otarget})
    elif otype == "param":
        p = find_param(otarget)
        if p is not None:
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
    elif otype == "thr":
        tparts = otarget.split(":")
        if len(tparts) >= 2:
            _write_threshold_port(int(tparts[0]), tparts[1], value)
    elif otype == "att":
        aparts = otarget.split(":")
        if len(aparts) >= 2:
            _write_attenuator_port(int(aparts[0]), aparts[1], value)
    elif otype == "off":
        oparts = otarget.split(":")
        if len(oparts) >= 2:
            _write_offset_port(int(oparts[0]), oparts[1], value)
    elif otype == "seq":
        sparts = otarget.split(":")
        if len(sparts) >= 2:
            _write_sequencer_port(int(sparts[0]), sparts[1], value)


def fire_logic_input(node_id, slot, visited):
    """Fire a logic node input slot and evaluate. Supports chaining with cycle prevention."""
    if node_id in visited:
        return
    visited.add(node_id)
    now = time.time()
    logic_fire_times[(node_id, slot)] = now
    sd = get_active_scene_data()
    for ln in sd.get("logic_nodes", []):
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
    sd = get_active_scene_data()
    for ln in sd.get("logic_nodes", []):
        if ln["id"] == node_id:
            a_on = logic_gate_states.get((node_id, 0), False)
            b_on = logic_gate_states.get((node_id, 1), False)
            ltype = ln.get("type", "AND")
            result = False
            if ltype == "AND":
                result = a_on and b_on
            elif ltype == "OR":
                result = a_on or b_on
            elif ltype == "XOR":
                result = a_on != b_on
            mode = ln.get("mode", "gate")
            if mode == "gate":
                was_on = logic_output_gate.get(node_id, False)
                if result != was_on:
                    logic_output_gate[node_id] = result
                    _gate_logic_outputs(ln, result)
            else:
                if result and gate_on:
                    _fire_logic_outputs(ln, set())
            break


def _fire_logic_outputs(ln, visited):
    """Fire all outputs of a logic node with condition evaluation (scope-aware)."""
    node_id = ln["id"]
    node_flash[f"logic:{node_id}"] = 1.0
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
        if lo_type == "trigger":
            t = find_trigger(lo_target)
            if t is not None:
                t["value"] = 1.0
                broadcast_sync({"type": "trigger_fire", "name": lo_target})
        elif lo_type == "param":
            p = find_param(lo_target)
            if p is not None:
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
        elif lo_type == "thr":
            tparts = lo_target.split(":")
            if len(tparts) >= 2:
                _write_threshold_port(int(tparts[0]), tparts[1], 1.0)
        elif lo_type == "att":
            aparts = lo_target.split(":")
            if len(aparts) >= 2:
                _write_attenuator_port(int(aparts[0]), aparts[1], 1.0)
        elif lo_type == "off":
            oparts = lo_target.split(":")
            if len(oparts) >= 2:
                _write_offset_port(int(oparts[0]), oparts[1], 1.0)
        elif lo_type == "seq":
            sparts = lo_target.split(":")
            if len(sparts) >= 2:
                _write_sequencer_port(int(sparts[0]), sparts[1], 1.0)


def _gate_logic_outputs(ln, gate_on):
    """Gate all outputs of a logic node on/off."""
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
            if not gate_on:
                continue
            ck = ("logic_out", node_id, oi)
            midi_counters[ck] = midi_counters.get(ck, 0) + 1
            should_out = midi_counters[ck] == oc.get("every_pos", 1)
            if midi_counters[ck] >= oc.get("every_total", 4):
                midi_counters[ck] = 0
        if not should_out:
            continue
        parts = target.split(":", 1)
        if len(parts) < 2:
            continue
        otype, otarget = parts
        if otype == "trigger":
            t = find_trigger(otarget)
            if t is not None:
                t["value"] = 1.0 if gate_on else 0.0
                if gate_on:
                    broadcast_sync({"type": "trigger_fire", "name": otarget})
        elif otype == "param":
            p = find_param(otarget)
            if p is not None:
                p["value"] = p["max"] if gate_on else p["min"]
                broadcast_sync({"type": "param", "name": otarget, "value": p["value"]})
        elif otype == "logic":
            lparts = otarget.split(":")
            if len(lparts) >= 2:
                gate_logic_input(int(lparts[0]), int(lparts[1]), gate_on)
        elif otype == "env":
            eparts = otarget.split(":")
            if len(eparts) >= 2:
                eid = int(eparts[0])
                port = eparts[1]
                if port == "trig":
                    gate_envelope(eid, gate_on)
                elif port in ("amp", "atk", "rel"):
                    _write_env_port(eid, port, 1.0 if gate_on else 0.0)
        elif otype == "lfo":
            lparts = otarget.split(":")
            if len(lparts) >= 2:
                lid = int(lparts[0])
                port = lparts[1]
                if port == "trig":
                    if gate_on:
                        _start_lfo(lid)
                    else:
                        lst = _get_lfo_state(lid)
                        lst["running"] = False
                elif port in ("amp", "rate"):
                    _write_lfo_port(lid, port, 1.0 if gate_on else 0.0)
        elif otype == "thr":
            tparts = otarget.split(":")
            if len(tparts) >= 2:
                _write_threshold_port(int(tparts[0]), tparts[1], 1.0 if gate_on else 0.0)
        elif otype == "att":
            aparts = otarget.split(":")
            if len(aparts) >= 2:
                _write_attenuator_port(int(aparts[0]), aparts[1], 1.0 if gate_on else 0.0)
        elif otype == "off":
            oparts = otarget.split(":")
            if len(oparts) >= 2:
                _write_offset_port(int(oparts[0]), oparts[1], 1.0 if gate_on else 0.0)
        elif otype == "seq":
            sparts = otarget.split(":")
            if len(sparts) >= 2:
                _write_sequencer_port(int(sparts[0]), sparts[1], 1.0 if gate_on else 0.0)


# ---- Envelope processing ----

def _get_env_state(env_id):
    if env_id not in envelope_states:
        envelope_states[env_id] = {
            "phase": "idle",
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
    sd = get_active_scene_data()
    for env_node in sd.get("envelope_nodes", []):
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

        config_amp = env_node.get("amp", 1.0)
        floor_val = env_node.get("floor", 0.0)
        envelope_shape = st["value"] * st["amp_mod"]
        out_value = floor_val + envelope_shape * (config_amp - floor_val)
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
                if out_value <= 0:
                    continue
                should_out = True
            if not should_out:
                continue
            _write_env_output(target, out_value)


def _write_env_output(target, value):
    """Write envelope output to a target (scope-aware)."""
    parts = target.split(":", 1)
    if len(parts) < 2:
        return
    otype, otarget = parts
    if otype == "trigger":
        t = find_trigger(otarget)
        if t is not None:
            t["value"] = value
    elif otype == "param":
        p = find_param(otarget)
        if p is not None:
            p["value"] = p["min"] + value * (p["max"] - p["min"])
    elif otype == "env":
        eparts = otarget.split(":")
        if len(eparts) >= 2:
            _write_env_port(int(eparts[0]), eparts[1], value)
    elif otype == "lfo":
        lparts = otarget.split(":")
        if len(lparts) >= 2:
            _write_lfo_port(int(lparts[0]), lparts[1], value)
    elif otype == "thr":
        tparts = otarget.split(":")
        if len(tparts) >= 2:
            _write_threshold_port(int(tparts[0]), tparts[1], value)
    elif otype == "att":
        aparts = otarget.split(":")
        if len(aparts) >= 2:
            _write_attenuator_port(int(aparts[0]), aparts[1], value)
    elif otype == "off":
        oparts = otarget.split(":")
        if len(oparts) >= 2:
            _write_offset_port(int(oparts[0]), oparts[1], value)
    elif otype == "seq":
        sparts = otarget.split(":")
        if len(sparts) >= 2:
            _write_sequencer_port(int(sparts[0]), sparts[1], value)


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
    sd = get_active_scene_data()
    for lfo_node in sd.get("lfo_nodes", []):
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
    """Write LFO output to a target (scope-aware)."""
    parts = target.split(":", 1)
    if len(parts) < 2:
        return
    otype, otarget = parts
    if otype == "trigger":
        t = find_trigger(otarget)
        if t is not None:
            t["value"] = value
    elif otype == "param":
        p = find_param(otarget)
        if p is not None:
            p["value"] = p["min"] + value * (p["max"] - p["min"])
    elif otype == "env":
        eparts = otarget.split(":")
        if len(eparts) >= 2:
            _write_env_port(int(eparts[0]), eparts[1], value)
    elif otype == "lfo":
        lparts = otarget.split(":")
        if len(lparts) >= 2:
            _write_lfo_port(int(lparts[0]), lparts[1], value)
    elif otype == "thr":
        tparts = otarget.split(":")
        if len(tparts) >= 2:
            _write_threshold_port(int(tparts[0]), tparts[1], value)
    elif otype == "att":
        aparts = otarget.split(":")
        if len(aparts) >= 2:
            _write_attenuator_port(int(aparts[0]), aparts[1], value)
    elif otype == "off":
        oparts = otarget.split(":")
        if len(oparts) >= 2:
            _write_offset_port(int(oparts[0]), oparts[1], value)
    elif otype == "seq":
        sparts = otarget.split(":")
        if len(sparts) >= 2:
            _write_sequencer_port(int(sparts[0]), sparts[1], value)


def decay_flashes(dt):
    """Decay flash states for one-shot node fires."""
    to_remove = []
    for k in node_flash:
        node_flash[k] = max(0.0, node_flash[k] - dt * 5.0)
        if node_flash[k] <= 0:
            to_remove.append(k)
    for k in to_remove:
        del node_flash[k]


# ---- Threshold processing ----

def _get_threshold_state(thr_id):
    if thr_id not in threshold_states:
        threshold_states[thr_id] = {"value": 0.0, "above": False}
    return threshold_states[thr_id]


def _write_threshold_port(thr_id, port, value):
    if port == "val":
        st = _get_threshold_state(thr_id)
        st["value"] = value


def process_thresholds():
    """Per-frame threshold processing. Call after LFOs and envelopes."""
    sd = get_active_scene_data()
    for thr_node in sd.get("threshold_nodes", []):
        thr_id = thr_node["id"]
        st = _get_threshold_state(thr_id)
        threshold = thr_node.get("threshold", 0.5)
        was_above = st["above"]
        is_above = st["value"] >= threshold
        if is_above != was_above:
            st["above"] = is_above
            mode = thr_node.get("mode", "gate")
            if mode == "trigger":
                if is_above:
                    _fire_threshold_outputs(thr_node, True)
                    node_flash[f"thr:{thr_id}"] = 1.0
            else:
                _fire_threshold_outputs(thr_node, is_above)


def _fire_threshold_outputs(node, gate_on):
    """Fire all outputs of a threshold node on edge transition."""
    node_id = node["id"]
    for oi, out_entry in enumerate(node.get("outputs", [])):
        target = out_entry.get("target")
        if not target:
            continue
        oc = out_entry.get("condition", {})
        oc_mode = oc.get("mode", "always")
        should_out = True
        if oc_mode == "prob":
            should_out = random.random() < oc.get("prob", 1.0)
        elif oc_mode == "every":
            if not gate_on:
                continue
            ck = ("thr_out", node_id, oi)
            midi_counters[ck] = midi_counters.get(ck, 0) + 1
            should_out = midi_counters[ck] == oc.get("every_pos", 1)
            if midi_counters[ck] >= oc.get("every_total", 4):
                midi_counters[ck] = 0
        if not should_out:
            continue
        parts = target.split(":", 1)
        if len(parts) < 2:
            continue
        otype, otarget = parts
        if otype == "trigger":
            t = find_trigger(otarget)
            if t is not None:
                t["value"] = 1.0 if gate_on else 0.0
                if gate_on:
                    broadcast_sync({"type": "trigger_fire", "name": otarget})
        elif otype == "param":
            p = find_param(otarget)
            if p is not None:
                p["value"] = p["max"] if gate_on else p["min"]
                broadcast_sync({"type": "param", "name": otarget, "value": p["value"]})
        elif otype == "logic":
            lparts = otarget.split(":")
            if len(lparts) >= 2:
                gate_logic_input(int(lparts[0]), int(lparts[1]), gate_on)
        elif otype == "env":
            eparts = otarget.split(":")
            if len(eparts) >= 2:
                eid = int(eparts[0])
                port = eparts[1]
                if port == "trig":
                    gate_envelope(eid, gate_on)
                elif port in ("amp", "atk", "rel"):
                    _write_env_port(eid, port, 1.0 if gate_on else 0.0)
        elif otype == "lfo":
            lparts = otarget.split(":")
            if len(lparts) >= 2:
                lid = int(lparts[0])
                port = lparts[1]
                if port == "trig":
                    if gate_on:
                        _start_lfo(lid)
                elif port in ("amp", "rate"):
                    _write_lfo_port(lid, port, 1.0 if gate_on else 0.0)
        elif otype == "thr":
            tparts = otarget.split(":")
            if len(tparts) >= 2:
                _write_threshold_port(int(tparts[0]), tparts[1], 1.0 if gate_on else 0.0)
        elif otype == "att":
            aparts = otarget.split(":")
            if len(aparts) >= 2:
                _write_attenuator_port(int(aparts[0]), aparts[1], 1.0 if gate_on else 0.0)
        elif otype == "off":
            oparts = otarget.split(":")
            if len(oparts) >= 2:
                _write_offset_port(int(oparts[0]), oparts[1], 1.0 if gate_on else 0.0)
        elif otype == "seq":
            sparts = otarget.split(":")
            if len(sparts) >= 2:
                _write_sequencer_port(int(sparts[0]), sparts[1], 1.0 if gate_on else 0.0)


# ---- Attenuator processing ----

def _get_attenuator_state(att_id):
    if att_id not in attenuator_states:
        attenuator_states[att_id] = {"value": 0.0, "scale_mod": 1.0}
    return attenuator_states[att_id]


def _write_attenuator_port(att_id, port, value):
    st = _get_attenuator_state(att_id)
    if port == "in":
        st["value"] = value
    elif port == "scale":
        st["scale_mod"] = value


def process_attenuators():
    """Per-frame attenuator processing. output = input * scale."""
    sd = get_active_scene_data()
    for att_node in sd.get("attenuator_nodes", []):
        att_id = att_node["id"]
        st = _get_attenuator_state(att_id)
        config_scale = att_node.get("scale", 1.0)
        out_value = max(0.0, min(1.0, st["value"] * config_scale * st["scale_mod"]))

        for out_entry in att_node.get("outputs", []):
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
            _write_node_output(target, out_value)


# ---- Offset processing ----

def _get_offset_state(off_id):
    if off_id not in offset_states:
        offset_states[off_id] = {"value": 0.0, "offset_mod": 0.0}
    return offset_states[off_id]


def _write_offset_port(off_id, port, value):
    st = _get_offset_state(off_id)
    if port == "in":
        st["value"] = value
    elif port == "ofs":
        st["offset_mod"] = value * 2.0 - 1.0  # map 0-1 to -1..+1


def process_offsets():
    """Per-frame offset processing. output = clamp(input + offset, 0, 1)."""
    sd = get_active_scene_data()
    for off_node in sd.get("offset_nodes", []):
        off_id = off_node["id"]
        st = _get_offset_state(off_id)
        config_offset = off_node.get("offset", 0.0)
        total_offset = config_offset + st["offset_mod"]
        out_value = max(0.0, min(1.0, st["value"] + total_offset))

        for out_entry in off_node.get("outputs", []):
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
            _write_node_output(target, out_value)


def _write_node_output(target, value):
    """Shared output writer for attenuator/offset nodes (same as env/lfo output)."""
    parts = target.split(":", 1)
    if len(parts) < 2:
        return
    otype, otarget = parts
    if otype == "trigger":
        t = find_trigger(otarget)
        if t is not None:
            t["value"] = value
    elif otype == "param":
        p = find_param(otarget)
        if p is not None:
            p["value"] = p["min"] + value * (p["max"] - p["min"])
    elif otype == "env":
        eparts = otarget.split(":")
        if len(eparts) >= 2:
            _write_env_port(int(eparts[0]), eparts[1], value)
    elif otype == "lfo":
        lparts = otarget.split(":")
        if len(lparts) >= 2:
            _write_lfo_port(int(lparts[0]), lparts[1], value)
    elif otype == "thr":
        tparts = otarget.split(":")
        if len(tparts) >= 2:
            _write_threshold_port(int(tparts[0]), tparts[1], value)
    elif otype == "att":
        aparts = otarget.split(":")
        if len(aparts) >= 2:
            _write_attenuator_port(int(aparts[0]), aparts[1], value)
    elif otype == "off":
        oparts = otarget.split(":")
        if len(oparts) >= 2:
            _write_offset_port(int(oparts[0]), oparts[1], value)
    elif otype == "seq":
        sparts = otarget.split(":")
        if len(sparts) >= 2:
            _write_sequencer_port(int(sparts[0]), sparts[1], value)


# ---- Sequencer processing ----

def _get_sequencer_state(seq_id):
    if seq_id not in sequencer_states:
        sequencer_states[seq_id] = {"step": 0, "value": 0.0, "direction": 1}
    return sequencer_states[seq_id]


def _write_sequencer_port(seq_id, port, value):
    st = _get_sequencer_state(seq_id)
    if port == "trig" and value > 0.5:
        # Advance to next step
        sd = get_active_scene_data()
        for seq_node in sd.get("sequencer_nodes", []):
            if seq_node["id"] == seq_id:
                steps = seq_node.get("steps", [0.5] * 8)
                mode = seq_node.get("mode", "loop")
                direction = st.get("direction", 1)
                next_step = st["step"] + direction
                if next_step >= len(steps):
                    if mode == "loop":
                        next_step = 0
                    elif mode == "pingpong":
                        st["direction"] = -1
                        next_step = max(0, len(steps) - 2)
                    else:
                        next_step = len(steps) - 1
                elif next_step < 0:
                    if mode == "pingpong":
                        st["direction"] = 1
                        next_step = min(1, len(steps) - 1)
                    else:
                        next_step = 0
                st["step"] = next_step
                st["value"] = steps[next_step] if next_step < len(steps) else 0.0
                node_flash[f"seq:{seq_id}"] = 1.0
                # Write outputs
                _fire_sequencer_outputs(seq_node, st["value"])
                break
    elif port == "reset":
        st["step"] = 0
        sd = get_active_scene_data()
        for seq_node in sd.get("sequencer_nodes", []):
            if seq_node["id"] == seq_id:
                steps = seq_node.get("steps", [0.5] * 8)
                st["value"] = steps[0] if steps else 0.0
                _fire_sequencer_outputs(seq_node, st["value"])
                break


def _fire_sequencer_outputs(seq_node, value):
    """Write sequencer output value to all connected targets."""
    for oi, out_entry in enumerate(seq_node.get("outputs", [])):
        target = out_entry.get("target")
        if not target:
            continue
        oc = out_entry.get("condition", {})
        oc_mode = oc.get("mode", "always")
        should_out = True
        if oc_mode == "prob":
            should_out = random.random() < oc.get("prob", 1.0)
        elif oc_mode == "every":
            ck = ("seq_out", seq_node["id"], oi)
            midi_counters[ck] = midi_counters.get(ck, 0) + 1
            should_out = midi_counters[ck] == oc.get("every_pos", 1)
            if midi_counters[ck] >= oc.get("every_total", 4):
                midi_counters[ck] = 0
        if not should_out:
            continue
        _write_node_output(target, value)


def migrate_config(saved):
    """Migrate old config format to current format."""
    # Old single-device format
    if "midi_port" in saved and "midi_devices" not in saved:
        port = saved.pop("midi_port")
        if port:
            saved["midi_devices"] = [{"index": 1, "port": port, "enabled": True}]
        else:
            saved["midi_devices"] = []
    # Old midi_map format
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
    # Fix old route formats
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

    saved.setdefault("audio_devices", [])

    # Migrate old flat config (no scene_data) to per-scene format
    if "scene_data" not in saved:
        _migrate_to_scene_data(saved)

    # Rename head -> blob
    if saved.get("scene") == "head":
        saved["scene"] = "blob"
    sd = saved.get("scene_data", {})
    if "head" in sd and "blob" not in sd:
        sd["blob"] = sd.pop("head")
    elif "head" in sd:
        del sd["head"]

    return saved


def _migrate_to_scene_data(saved):
    """Migrate old flat config to scene_data structure."""
    from scenes import get_all_scenes, get_scene

    scene_name = saved.get("scene", "clouds")
    scene_data = {}

    for sn in get_all_scenes():
        sdef = get_scene(sn)
        sd = _make_scene_data(sdef)

        if sn == scene_name:
            # Move per-scene params from old flat params
            old_params = saved.get("params", {})
            for pname in list(sd["params"].keys()):
                if pname in old_params:
                    if isinstance(old_params[pname], (int, float)):
                        sd["params"][pname]["value"] = old_params[pname]
                    # Remove from flat params so they don't end up in global
                    old_params.pop(pname, None)

            # Move routing data to current scene
            sd["midi_routes"] = saved.pop("midi_routes", [])
            sd["logic_nodes"] = saved.pop("logic_nodes", [])
            sd["envelope_nodes"] = saved.pop("envelope_nodes", [])
            sd["lfo_nodes"] = saved.pop("lfo_nodes", [])
            sd["next_route_id"] = saved.pop("next_route_id", 1)
            sd["next_logic_id"] = saved.pop("next_logic_id", 1)
            sd["next_env_id"] = saved.pop("next_env_id", 1)
            sd["next_lfo_id"] = saved.pop("next_lfo_id", 1)
            sd["diagram_positions"] = saved.pop("diagram_positions", {})
        else:
            # For non-active scenes, try to pick up param values
            old_params = saved.get("params", {})
            for pname in list(sd["params"].keys()):
                if pname in old_params:
                    if isinstance(old_params[pname], (int, float)):
                        sd["params"][pname]["value"] = old_params[pname]

        scene_data[sn] = sd

    saved["scene_data"] = scene_data
    # Clean up old flat keys that were moved
    for key in ("midi_routes", "logic_nodes", "envelope_nodes", "lfo_nodes",
                "next_route_id", "next_logic_id", "next_env_id", "next_lfo_id",
                "diagram_positions"):
        saved.pop(key, None)
