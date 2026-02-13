"""Mutable shared state, broadcast, and helper functions.

This is the single source of truth for all runtime state.
Every module imports from here — no circular dependencies.
"""

import asyncio
import json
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
                    elif lo_type == "logic":
                        parts = lo_target.split(":")
                        fire_logic_input(int(parts[0]), int(parts[1]), set(visited))
            break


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
    return saved
