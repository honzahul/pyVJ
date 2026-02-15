"""WebSocket endpoint and all WS command handling."""

import json
import os

from fastapi import WebSocket, WebSocketDisconnect

import config.state as st
from config.defaults import SCENES
from config.state import get_client_config
from server.app import app


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    st.connected_ws.add(ws)
    config = st.config
    DISPLAY = st.DISPLAY
    try:
        await ws.send_text(json.dumps({"type": "config", "config": get_client_config()}))
        while True:
            data = json.loads(await ws.receive_text())
            cmd = data.get("cmd")
            if cmd == "set_scene":
                name = data["name"]
                if name in SCENES:
                    config["scene"] = name
                    st.broadcast_sync({"type": "scene", "name": name})
            elif cmd == "set_param":
                name = data["name"]
                if name in config["params"]:
                    config["params"][name]["value"] = float(data["value"])
            elif cmd == "fire_trigger":
                name = data["name"]
                if name in config["triggers"]:
                    # Toggle behavior: if > 0.5, set to 0; otherwise set to 1
                    if config["triggers"][name]["value"] > 0.5:
                        config["triggers"][name]["value"] = 0.0
                    else:
                        config["triggers"][name]["value"] = 1.0
            elif cmd == "set_display":
                if "width" in data: DISPLAY["width"] = int(data["width"])
                if "height" in data: DISPLAY["height"] = int(data["height"])
                if "fullscreen" in data: DISPLAY["fullscreen"] = bool(data["fullscreen"])
                if "display" in data: DISPLAY["display"] = int(data["display"])
                st.display_change_pending = True
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "midi_learn":
                output = data.get("output")
                st.midi_learn_target = {"output": output} if output else None
                dev = data.get("device")
                st.midi_learn_device = int(dev) if dev is not None else None
                st.midi_learn_mode = True
                await ws.send_text(json.dumps({"type": "midi_learn_waiting", "output": output, "device": dev}))
            elif cmd == "midi_learn_cancel":
                st.midi_learn_mode = False
                st.midi_learn_target = None
                st.midi_learn_device = None
                await ws.send_text(json.dumps({"type": "midi_learn_cancelled"}))
            elif cmd == "midi_input_add":
                key = data.get("key", "").strip()
                if key and key not in config.get("midi_inputs", []):
                    config.setdefault("midi_inputs", []).append(key)
                    st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "midi_input_edit":
                old_key = data.get("old_key", "")
                new_key = data.get("new_key", "").strip()
                if old_key and new_key and old_key != new_key:
                    inputs = config.get("midi_inputs", [])
                    if old_key in inputs and new_key not in inputs:
                        config["midi_inputs"] = [new_key if i == old_key else i for i in inputs]
                        for r in config.get("midi_routes", []):
                            if r["input"] == old_key:
                                r["input"] = new_key
                        st.rebuild_route_index()
                        aliases = config.get("input_aliases", {})
                        if old_key in aliases:
                            aliases[new_key] = aliases.pop(old_key)
                        cs = config.get("clock_settings", {})
                        if old_key in cs:
                            cs[new_key] = cs.pop(old_key)
                        dp = config.get("diagram_positions", {})
                        old_pk = f"input:{old_key}"
                        new_pk = f"input:{new_key}"
                        if old_pk in dp:
                            dp[new_pk] = dp.pop(old_pk)
                        st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "route_create":
                inp = data["input"]
                output = data["output"]
                dup = any(r["input"] == inp and r["output"] == output for r in config.get("midi_routes", []))
                if not dup:
                    rid = config.get("next_route_id", 1)
                    route = {
                        "id": rid, "input": inp, "output": output,
                        "mode": data.get("mode", "trigger"),
                        "condition": {"mode": "always", "prob": 0.5, "every_pos": 1, "every_total": 4}
                    }
                    config.setdefault("midi_routes", []).append(route)
                    config["next_route_id"] = rid + 1
                    st.rebuild_route_index()
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "route_delete":
                rid = int(data["id"])
                config["midi_routes"] = [r for r in config.get("midi_routes", []) if r["id"] != rid]
                st.midi_counters.pop(rid, None)
                st.gate_states.pop(rid, None)
                st.recalc_gate_levels()
                st.rebuild_route_index()
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "route_set_condition":
                rid = int(data["id"])
                for r in config.get("midi_routes", []):
                    if r["id"] == rid:
                        r["condition"] = {
                            "mode": data.get("mode", "always"),
                            "prob": float(data.get("prob", 0.5)),
                            "every_pos": int(data.get("every_pos", 1)),
                            "every_total": int(data.get("every_total", 4)),
                        }
                        st.midi_counters.pop(rid, None)
                        if "route_mode" in data:
                            old_rm = r.get("mode", "trigger")
                            r["mode"] = data["route_mode"]
                            if old_rm == "gate" and r["mode"] != "gate":
                                st.gate_states.pop(rid, None)
                                st.recalc_gate_levels()
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "midi_input_delete":
                key = data["key"]
                inputs = config.get("midi_inputs", [])
                config["midi_inputs"] = [i for i in inputs if i != key]
                removed_ids = [r["id"] for r in config.get("midi_routes", []) if r["input"] == key]
                config["midi_routes"] = [r for r in config.get("midi_routes", []) if r["input"] != key]
                for rid in removed_ids:
                    st.midi_counters.pop(rid, None)
                    st.gate_states.pop(rid, None)
                st.recalc_gate_levels()
                config.get("clock_settings", {}).pop(key, None)
                config.get("input_aliases", {}).pop(key, None)
                st.rebuild_route_index()
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "logic_create":
                ltype = data.get("type", "AND")
                lid = config.get("next_logic_id", 1)
                node = {"id": lid, "type": ltype, "outputs": [], "window": 100}
                config.setdefault("logic_nodes", []).append(node)
                config["next_logic_id"] = lid + 1
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "logic_delete":
                lid = int(data["id"])
                config["logic_nodes"] = [n for n in config.get("logic_nodes", []) if n["id"] != lid]
                prefix = f"logic:{lid}:"
                config["midi_routes"] = [r for r in config.get("midi_routes", []) if not r["output"].startswith(prefix)]
                for n in config.get("logic_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                for n in config.get("envelope_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                for n in config.get("lfo_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                st.rebuild_route_index()
                st.logic_fire_times.pop((lid, 0), None)
                st.logic_fire_times.pop((lid, 1), None)
                st.logic_gate_states.pop((lid, 0), None)
                st.logic_gate_states.pop((lid, 1), None)
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "logic_set":
                lid = int(data["id"])
                for n in config.get("logic_nodes", []):
                    if n["id"] == lid:
                        if "type" in data: n["type"] = data["type"]
                        if "window" in data: n["window"] = int(data["window"])
                        st.logic_fire_times.pop((lid, 0), None)
                        st.logic_fire_times.pop((lid, 1), None)
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "logic_add_output":
                lid = int(data["id"])
                target = data["target"]
                for n in config.get("logic_nodes", []):
                    if n["id"] == lid:
                        outputs = n.setdefault("outputs", [])
                        if not any(o["target"] == target for o in outputs):
                            outputs.append({"target": target, "condition": {}})
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "logic_remove_output":
                lid = int(data["id"])
                target = data["target"]
                for n in config.get("logic_nodes", []):
                    if n["id"] == lid:
                        n["outputs"] = [o for o in n.get("outputs", []) if o["target"] != target]
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "logic_set_output_condition":
                lid = int(data["id"])
                target = data["target"]
                cond = {"mode": data.get("mode", "always"), "prob": float(data.get("prob", 0.5)),
                        "every_pos": int(data.get("every_pos", 1)), "every_total": int(data.get("every_total", 4))}
                for n in config.get("logic_nodes", []):
                    if n["id"] == lid:
                        for o in n.get("outputs", []):
                            if o["target"] == target:
                                o["condition"] = cond
                                break
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            # ---- Envelope CRUD ----
            elif cmd == "env_create":
                eid = config.get("next_env_id", 1)
                node = {"id": eid, "attack": 100, "release": 500, "amp": 1.0, "outputs": []}
                config.setdefault("envelope_nodes", []).append(node)
                config["next_env_id"] = eid + 1
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "env_delete":
                eid = int(data["id"])
                config["envelope_nodes"] = [n for n in config.get("envelope_nodes", []) if n["id"] != eid]
                prefix = f"env:{eid}:"
                config["midi_routes"] = [r for r in config.get("midi_routes", []) if not r["output"].startswith(prefix)]
                for n in config.get("logic_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                for n in config.get("envelope_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                for n in config.get("lfo_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                st.rebuild_route_index()
                st.envelope_states.pop(eid, None)
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "env_set":
                eid = int(data["id"])
                for n in config.get("envelope_nodes", []):
                    if n["id"] == eid:
                        if "attack" in data: n["attack"] = int(data["attack"])
                        if "release" in data: n["release"] = int(data["release"])
                        if "amp" in data: n["amp"] = float(data["amp"])
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "env_add_output":
                eid = int(data["id"])
                target = data["target"]
                for n in config.get("envelope_nodes", []):
                    if n["id"] == eid:
                        outputs = n.setdefault("outputs", [])
                        if not any(o["target"] == target for o in outputs):
                            outputs.append({"target": target, "condition": {}})
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "env_remove_output":
                eid = int(data["id"])
                target = data["target"]
                for n in config.get("envelope_nodes", []):
                    if n["id"] == eid:
                        n["outputs"] = [o for o in n.get("outputs", []) if o["target"] != target]
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "env_set_output_condition":
                eid = int(data["id"])
                target = data["target"]
                cond = {"mode": data.get("mode", "always"), "prob": float(data.get("prob", 0.5)),
                        "every_pos": int(data.get("every_pos", 1)), "every_total": int(data.get("every_total", 4))}
                for n in config.get("envelope_nodes", []):
                    if n["id"] == eid:
                        for o in n.get("outputs", []):
                            if o["target"] == target:
                                o["condition"] = cond
                                break
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            # ---- LFO CRUD ----
            elif cmd == "lfo_create":
                lid = config.get("next_lfo_id", 1)
                node = {"id": lid, "wave": "sine", "rate": 1.0, "sync": False, "div": 24, "amp": 1.0, "outputs": []}
                config.setdefault("lfo_nodes", []).append(node)
                config["next_lfo_id"] = lid + 1
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "lfo_delete":
                lid = int(data["id"])
                config["lfo_nodes"] = [n for n in config.get("lfo_nodes", []) if n["id"] != lid]
                prefix = f"lfo:{lid}:"
                config["midi_routes"] = [r for r in config.get("midi_routes", []) if not r["output"].startswith(prefix)]
                for n in config.get("logic_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                for n in config.get("envelope_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                for n in config.get("lfo_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                st.rebuild_route_index()
                st.lfo_states.pop(lid, None)
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "lfo_set":
                lid = int(data["id"])
                for n in config.get("lfo_nodes", []):
                    if n["id"] == lid:
                        if "wave" in data: n["wave"] = data["wave"]
                        if "rate" in data: n["rate"] = float(data["rate"])
                        if "sync" in data: n["sync"] = bool(data["sync"])
                        if "div" in data: n["div"] = int(data["div"])
                        if "amp" in data: n["amp"] = float(data["amp"])
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "lfo_add_output":
                lid = int(data["id"])
                target = data["target"]
                for n in config.get("lfo_nodes", []):
                    if n["id"] == lid:
                        outputs = n.setdefault("outputs", [])
                        if not any(o["target"] == target for o in outputs):
                            outputs.append({"target": target, "condition": {}})
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "lfo_remove_output":
                lid = int(data["id"])
                target = data["target"]
                for n in config.get("lfo_nodes", []):
                    if n["id"] == lid:
                        n["outputs"] = [o for o in n.get("outputs", []) if o["target"] != target]
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "lfo_set_output_condition":
                lid = int(data["id"])
                target = data["target"]
                cond = {"mode": data.get("mode", "always"), "prob": float(data.get("prob", 0.5)),
                        "every_pos": int(data.get("every_pos", 1)), "every_total": int(data.get("every_total", 4))}
                for n in config.get("lfo_nodes", []):
                    if n["id"] == lid:
                        for o in n.get("outputs", []):
                            if o["target"] == target:
                                o["condition"] = cond
                                break
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            # ---- Devices ----
            elif cmd == "midi_add_device":
                port_name = data.get("port")
                if port_name:
                    devices = config.get("midi_devices", [])
                    existing_indices = [d["index"] for d in devices]
                    next_idx = max(existing_indices, default=0) + 1
                    devices.append({"index": next_idx, "port": port_name, "enabled": True})
                    config["midi_devices"] = devices
                    st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "midi_remove_device":
                idx = int(data.get("index", 0))
                devices = config.get("midi_devices", [])
                config["midi_devices"] = [d for d in devices if d["index"] != idx]
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "set_input_alias":
                key = data.get("key", "")
                alias = data.get("alias", "").strip()
                aliases = config.get("input_aliases", {})
                if alias:
                    aliases[key] = alias
                else:
                    aliases.pop(key, None)
                config["input_aliases"] = aliases
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "set_clock_div":
                key = data.get("key", "")
                div_val = int(data.get("div", 24))
                if div_val < 1: div_val = 1
                cs = config.setdefault("clock_settings", {})
                cs[key] = {"div": div_val}
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "save_positions":
                config["diagram_positions"] = data.get("positions", {})
            elif cmd == "save_config":
                with open("midi_visual_config.json", "w") as f:
                    json.dump({"scene": config.get("scene", "clouds"),
                               "params": {k: v["value"] for k, v in config["params"].items()},
                               "midi_routes": config.get("midi_routes", []),
                               "midi_inputs": config.get("midi_inputs", []),
                               "next_route_id": config.get("next_route_id", 1),
                               "logic_nodes": config.get("logic_nodes", []),
                               "next_logic_id": config.get("next_logic_id", 1),
                               "envelope_nodes": config.get("envelope_nodes", []),
                               "next_env_id": config.get("next_env_id", 1),
                               "lfo_nodes": config.get("lfo_nodes", []),
                               "next_lfo_id": config.get("next_lfo_id", 1),
                               "midi_devices": config.get("midi_devices", []),
                               "diagram_positions": config.get("diagram_positions", {}),
                               "input_aliases": config.get("input_aliases", {}),
                               "clock_settings": config.get("clock_settings", {}),
                               "display_settings": {"width": DISPLAY["width"], "height": DISPLAY["height"],
                                   "fullscreen": DISPLAY["fullscreen"], "display": DISPLAY.get("display", 0)}}, f, indent=2)
                await ws.send_text(json.dumps({"type": "saved"}))
            elif cmd == "import_config":
                saved = st.migrate_config(data.get("config", {}))
                _apply_config(config, saved, DISPLAY)
                st.rebuild_route_index()
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "load_config":
                if os.path.exists("midi_visual_config.json"):
                    with open("midi_visual_config.json") as f:
                        saved = json.load(f)
                    saved = st.migrate_config(saved)
                    _apply_config(config, saved, DISPLAY)
                    st.rebuild_route_index()
                await ws.send_text(json.dumps({"type": "config", "config": get_client_config()}))
    except WebSocketDisconnect:
        pass
    finally:
        st.connected_ws.discard(ws)


def _apply_config(config, saved, DISPLAY):
    """Apply loaded/imported config data to the running config."""
    for k, v in saved.get("params", {}).items():
        if k in config["params"]: config["params"][k]["value"] = v
    config["midi_routes"] = saved.get("midi_routes", [])
    config["midi_inputs"] = saved.get("midi_inputs", [])
    config["next_route_id"] = saved.get("next_route_id", 1)
    config["logic_nodes"] = saved.get("logic_nodes", [])
    config["next_logic_id"] = saved.get("next_logic_id", 1)
    config["envelope_nodes"] = saved.get("envelope_nodes", [])
    config["next_env_id"] = saved.get("next_env_id", 1)
    config["lfo_nodes"] = saved.get("lfo_nodes", [])
    config["next_lfo_id"] = saved.get("next_lfo_id", 1)
    config["midi_devices"] = saved.get("midi_devices", [])
    config["diagram_positions"] = saved.get("diagram_positions", {})
    config["input_aliases"] = saved.get("input_aliases", {})
    config["clock_settings"] = saved.get("clock_settings", {})
    ds = saved.get("display_settings", {})
    if ds:
        if "width" in ds: DISPLAY["width"] = ds["width"]
        if "height" in ds: DISPLAY["height"] = ds["height"]
        if "fullscreen" in ds: DISPLAY["fullscreen"] = ds["fullscreen"]
        if "display" in ds: DISPLAY["display"] = ds["display"]
        st.display_change_pending = True
    s = saved.get("scene", "clouds")
    if s in SCENES: config["scene"] = s
