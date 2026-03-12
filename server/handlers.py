"""WebSocket endpoint and all WS command handling."""

import json
import os

from fastapi import WebSocket, WebSocketDisconnect

import config.state as st
from config.state import get_client_config
from server.app import app
from scenes import get_all_scenes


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
                if name in get_all_scenes():
                    config["scene"] = name
                    st.rebuild_route_index()
                    st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "set_param":
                name = data["name"]
                p = st.find_param(name)
                if p is not None:
                    p["value"] = float(data["value"])
            elif cmd == "fire_trigger":
                name = data["name"]
                t = st.find_trigger(name)
                if t is not None:
                    if t["value"] > 0.5:
                        t["value"] = 0.0
                    else:
                        t["value"] = 1.0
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
                        # Update routes in ALL scenes
                        for sd in config["scene_data"].values():
                            for r in sd.get("midi_routes", []):
                                if r["input"] == old_key:
                                    r["input"] = new_key
                        st.rebuild_route_index()
                        aliases = config.get("input_aliases", {})
                        if old_key in aliases:
                            aliases[new_key] = aliases.pop(old_key)
                        cs = config.get("clock_settings", {})
                        if old_key in cs:
                            cs[new_key] = cs.pop(old_key)
                        # Update positions in ALL scenes
                        for sd in config["scene_data"].values():
                            dp = sd.get("diagram_positions", {})
                            old_pk = f"input:{old_key}"
                            new_pk = f"input:{new_key}"
                            if old_pk in dp:
                                dp[new_pk] = dp.pop(old_pk)
                        st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "route_create":
                sd = config["scene_data"][config["scene"]]
                inp = data["input"]
                output = data["output"]
                dup = any(r["input"] == inp and r["output"] == output for r in sd.get("midi_routes", []))
                if not dup:
                    rid = sd.get("next_route_id", 1)
                    route = {
                        "id": rid, "input": inp, "output": output,
                        "mode": data.get("mode", "trigger"),
                        "condition": {"mode": "always", "prob": 0.5, "every_pos": 1, "every_total": 4}
                    }
                    sd.setdefault("midi_routes", []).append(route)
                    sd["next_route_id"] = rid + 1
                    st.rebuild_route_index()
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "route_delete":
                sd = config["scene_data"][config["scene"]]
                rid = int(data["id"])
                sd["midi_routes"] = [r for r in sd.get("midi_routes", []) if r["id"] != rid]
                st.midi_counters.pop(rid, None)
                st.gate_states.pop(rid, None)
                st.recalc_gate_levels()
                st.rebuild_route_index()
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "route_set_condition":
                sd = config["scene_data"][config["scene"]]
                rid = int(data["id"])
                for r in sd.get("midi_routes", []):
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
                # Remove routes referencing this input in ALL scenes
                for sd in config["scene_data"].values():
                    removed_ids = [r["id"] for r in sd.get("midi_routes", []) if r["input"] == key]
                    sd["midi_routes"] = [r for r in sd.get("midi_routes", []) if r["input"] != key]
                    for rid in removed_ids:
                        st.midi_counters.pop(rid, None)
                        st.gate_states.pop(rid, None)
                st.recalc_gate_levels()
                config.get("clock_settings", {}).pop(key, None)
                config.get("input_aliases", {}).pop(key, None)
                st.rebuild_route_index()
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "logic_create":
                sd = config["scene_data"][config["scene"]]
                ltype = data.get("type", "AND")
                lid = sd.get("next_logic_id", 1)
                node = {"id": lid, "type": ltype, "mode": "gate", "outputs": [], "window": 100}
                sd.setdefault("logic_nodes", []).append(node)
                sd["next_logic_id"] = lid + 1
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "logic_delete":
                sd = config["scene_data"][config["scene"]]
                lid = int(data["id"])
                sd["logic_nodes"] = [n for n in sd.get("logic_nodes", []) if n["id"] != lid]
                prefix = f"logic:{lid}:"
                sd["midi_routes"] = [r for r in sd.get("midi_routes", []) if not r["output"].startswith(prefix)]
                for n in sd.get("logic_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                for n in sd.get("envelope_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                for n in sd.get("lfo_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                for n in sd.get("threshold_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                st.rebuild_route_index()
                st.logic_fire_times.pop((lid, 0), None)
                st.logic_fire_times.pop((lid, 1), None)
                st.logic_gate_states.pop((lid, 0), None)
                st.logic_gate_states.pop((lid, 1), None)
                st.logic_output_gate.pop(lid, None)
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "logic_set":
                sd = config["scene_data"][config["scene"]]
                lid = int(data["id"])
                for n in sd.get("logic_nodes", []):
                    if n["id"] == lid:
                        if "type" in data: n["type"] = data["type"]
                        if "window" in data: n["window"] = int(data["window"])
                        if "mode" in data: n["mode"] = data["mode"] if data["mode"] in ("gate", "trigger") else "gate"
                        st.logic_fire_times.pop((lid, 0), None)
                        st.logic_fire_times.pop((lid, 1), None)
                        st.logic_output_gate.pop(lid, None)
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "logic_add_output":
                sd = config["scene_data"][config["scene"]]
                lid = int(data["id"])
                target = data["target"]
                for n in sd.get("logic_nodes", []):
                    if n["id"] == lid:
                        outputs = n.setdefault("outputs", [])
                        if not any(o["target"] == target for o in outputs):
                            outputs.append({"target": target, "condition": {}})
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "logic_remove_output":
                sd = config["scene_data"][config["scene"]]
                lid = int(data["id"])
                target = data["target"]
                for n in sd.get("logic_nodes", []):
                    if n["id"] == lid:
                        n["outputs"] = [o for o in n.get("outputs", []) if o["target"] != target]
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "logic_set_output_condition":
                sd = config["scene_data"][config["scene"]]
                lid = int(data["id"])
                target = data["target"]
                cond = {"mode": data.get("mode", "always"), "prob": float(data.get("prob", 0.5)),
                        "every_pos": int(data.get("every_pos", 1)), "every_total": int(data.get("every_total", 4))}
                for n in sd.get("logic_nodes", []):
                    if n["id"] == lid:
                        for o in n.get("outputs", []):
                            if o["target"] == target:
                                o["condition"] = cond
                                break
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            # ---- Envelope CRUD ----
            elif cmd == "env_create":
                sd = config["scene_data"][config["scene"]]
                eid = sd.get("next_env_id", 1)
                node = {"id": eid, "attack": 100, "release": 500, "amp": 1.0, "floor": 0.0, "outputs": []}
                sd.setdefault("envelope_nodes", []).append(node)
                sd["next_env_id"] = eid + 1
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "env_delete":
                sd = config["scene_data"][config["scene"]]
                eid = int(data["id"])
                sd["envelope_nodes"] = [n for n in sd.get("envelope_nodes", []) if n["id"] != eid]
                prefix = f"env:{eid}:"
                sd["midi_routes"] = [r for r in sd.get("midi_routes", []) if not r["output"].startswith(prefix)]
                for n in sd.get("logic_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                for n in sd.get("envelope_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                for n in sd.get("lfo_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                for n in sd.get("threshold_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                st.rebuild_route_index()
                st.envelope_states.pop(eid, None)
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "env_set":
                sd = config["scene_data"][config["scene"]]
                eid = int(data["id"])
                for n in sd.get("envelope_nodes", []):
                    if n["id"] == eid:
                        if "attack" in data: n["attack"] = int(data["attack"])
                        if "release" in data: n["release"] = int(data["release"])
                        if "amp" in data: n["amp"] = float(data["amp"])
                        if "floor" in data: n["floor"] = float(data["floor"])
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "env_add_output":
                sd = config["scene_data"][config["scene"]]
                eid = int(data["id"])
                target = data["target"]
                for n in sd.get("envelope_nodes", []):
                    if n["id"] == eid:
                        outputs = n.setdefault("outputs", [])
                        if not any(o["target"] == target for o in outputs):
                            outputs.append({"target": target, "condition": {}})
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "env_remove_output":
                sd = config["scene_data"][config["scene"]]
                eid = int(data["id"])
                target = data["target"]
                for n in sd.get("envelope_nodes", []):
                    if n["id"] == eid:
                        n["outputs"] = [o for o in n.get("outputs", []) if o["target"] != target]
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "env_set_output_condition":
                sd = config["scene_data"][config["scene"]]
                eid = int(data["id"])
                target = data["target"]
                cond = {"mode": data.get("mode", "always"), "prob": float(data.get("prob", 0.5)),
                        "every_pos": int(data.get("every_pos", 1)), "every_total": int(data.get("every_total", 4))}
                for n in sd.get("envelope_nodes", []):
                    if n["id"] == eid:
                        for o in n.get("outputs", []):
                            if o["target"] == target:
                                o["condition"] = cond
                                break
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            # ---- LFO CRUD ----
            elif cmd == "lfo_create":
                sd = config["scene_data"][config["scene"]]
                lid = sd.get("next_lfo_id", 1)
                node = {"id": lid, "wave": "sine", "rate": 1.0, "sync": False, "div": 24, "amp": 1.0, "outputs": []}
                sd.setdefault("lfo_nodes", []).append(node)
                sd["next_lfo_id"] = lid + 1
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "lfo_delete":
                sd = config["scene_data"][config["scene"]]
                lid = int(data["id"])
                sd["lfo_nodes"] = [n for n in sd.get("lfo_nodes", []) if n["id"] != lid]
                prefix = f"lfo:{lid}:"
                sd["midi_routes"] = [r for r in sd.get("midi_routes", []) if not r["output"].startswith(prefix)]
                for n in sd.get("logic_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                for n in sd.get("envelope_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                for n in sd.get("lfo_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                for n in sd.get("threshold_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                st.rebuild_route_index()
                st.lfo_states.pop(lid, None)
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "lfo_set":
                sd = config["scene_data"][config["scene"]]
                lid = int(data["id"])
                for n in sd.get("lfo_nodes", []):
                    if n["id"] == lid:
                        if "wave" in data: n["wave"] = data["wave"]
                        if "rate" in data: n["rate"] = float(data["rate"])
                        if "sync" in data: n["sync"] = bool(data["sync"])
                        if "div" in data: n["div"] = int(data["div"])
                        if "amp" in data: n["amp"] = float(data["amp"])
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "lfo_add_output":
                sd = config["scene_data"][config["scene"]]
                lid = int(data["id"])
                target = data["target"]
                for n in sd.get("lfo_nodes", []):
                    if n["id"] == lid:
                        outputs = n.setdefault("outputs", [])
                        if not any(o["target"] == target for o in outputs):
                            outputs.append({"target": target, "condition": {}})
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "lfo_remove_output":
                sd = config["scene_data"][config["scene"]]
                lid = int(data["id"])
                target = data["target"]
                for n in sd.get("lfo_nodes", []):
                    if n["id"] == lid:
                        n["outputs"] = [o for o in n.get("outputs", []) if o["target"] != target]
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "lfo_set_output_condition":
                sd = config["scene_data"][config["scene"]]
                lid = int(data["id"])
                target = data["target"]
                cond = {"mode": data.get("mode", "always"), "prob": float(data.get("prob", 0.5)),
                        "every_pos": int(data.get("every_pos", 1)), "every_total": int(data.get("every_total", 4))}
                for n in sd.get("lfo_nodes", []):
                    if n["id"] == lid:
                        for o in n.get("outputs", []):
                            if o["target"] == target:
                                o["condition"] = cond
                                break
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            # ---- Threshold CRUD ----
            elif cmd == "thr_create":
                sd = config["scene_data"][config["scene"]]
                tid = sd.get("next_threshold_id", 1)
                node = {"id": tid, "threshold": 0.5, "mode": "gate", "outputs": []}
                sd.setdefault("threshold_nodes", []).append(node)
                sd["next_threshold_id"] = tid + 1
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "thr_delete":
                sd = config["scene_data"][config["scene"]]
                tid = int(data["id"])
                sd["threshold_nodes"] = [n for n in sd.get("threshold_nodes", []) if n["id"] != tid]
                prefix = f"thr:{tid}:"
                sd["midi_routes"] = [r for r in sd.get("midi_routes", []) if not r["output"].startswith(prefix)]
                for n in sd.get("logic_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                for n in sd.get("envelope_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                for n in sd.get("lfo_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                for n in sd.get("threshold_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                st.rebuild_route_index()
                st.threshold_states.pop(tid, None)
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "thr_set":
                sd = config["scene_data"][config["scene"]]
                tid = int(data["id"])
                for n in sd.get("threshold_nodes", []):
                    if n["id"] == tid:
                        if "threshold" in data: n["threshold"] = float(data["threshold"])
                        if "mode" in data: n["mode"] = data["mode"] if data["mode"] in ("gate", "trigger") else "gate"
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "thr_add_output":
                sd = config["scene_data"][config["scene"]]
                tid = int(data["id"])
                target = data["target"]
                for n in sd.get("threshold_nodes", []):
                    if n["id"] == tid:
                        outputs = n.setdefault("outputs", [])
                        if not any(o["target"] == target for o in outputs):
                            outputs.append({"target": target, "condition": {}})
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "thr_remove_output":
                sd = config["scene_data"][config["scene"]]
                tid = int(data["id"])
                target = data["target"]
                for n in sd.get("threshold_nodes", []):
                    if n["id"] == tid:
                        n["outputs"] = [o for o in n.get("outputs", []) if o["target"] != target]
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "thr_set_output_condition":
                sd = config["scene_data"][config["scene"]]
                tid = int(data["id"])
                target = data["target"]
                cond = {"mode": data.get("mode", "always"), "prob": float(data.get("prob", 0.5)),
                        "every_pos": int(data.get("every_pos", 1)), "every_total": int(data.get("every_total", 4))}
                for n in sd.get("threshold_nodes", []):
                    if n["id"] == tid:
                        for o in n.get("outputs", []):
                            if o["target"] == target:
                                o["condition"] = cond
                                break
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            # ---- Attenuator CRUD ----
            elif cmd == "att_create":
                sd = config["scene_data"][config["scene"]]
                aid = sd.get("next_attenuator_id", 1)
                node = {"id": aid, "scale": 1.0, "outputs": []}
                sd.setdefault("attenuator_nodes", []).append(node)
                sd["next_attenuator_id"] = aid + 1
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "att_delete":
                sd = config["scene_data"][config["scene"]]
                aid = int(data["id"])
                sd["attenuator_nodes"] = [n for n in sd.get("attenuator_nodes", []) if n["id"] != aid]
                prefix = f"att:{aid}:"
                sd["midi_routes"] = [r for r in sd.get("midi_routes", []) if not r["output"].startswith(prefix)]
                for nlist_key in ("logic_nodes", "envelope_nodes", "lfo_nodes", "threshold_nodes", "attenuator_nodes", "offset_nodes"):
                    for n in sd.get(nlist_key, []):
                        n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                st.rebuild_route_index()
                st.attenuator_states.pop(aid, None)
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "att_set":
                sd = config["scene_data"][config["scene"]]
                aid = int(data["id"])
                for n in sd.get("attenuator_nodes", []):
                    if n["id"] == aid:
                        if "scale" in data: n["scale"] = float(data["scale"])
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "att_add_output":
                sd = config["scene_data"][config["scene"]]
                aid = int(data["id"])
                target = data["target"]
                for n in sd.get("attenuator_nodes", []):
                    if n["id"] == aid:
                        outputs = n.setdefault("outputs", [])
                        if not any(o["target"] == target for o in outputs):
                            outputs.append({"target": target, "condition": {}})
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "att_remove_output":
                sd = config["scene_data"][config["scene"]]
                aid = int(data["id"])
                target = data["target"]
                for n in sd.get("attenuator_nodes", []):
                    if n["id"] == aid:
                        n["outputs"] = [o for o in n.get("outputs", []) if o["target"] != target]
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "att_set_output_condition":
                sd = config["scene_data"][config["scene"]]
                aid = int(data["id"])
                target = data["target"]
                cond = {"mode": data.get("mode", "always"), "prob": float(data.get("prob", 0.5)),
                        "every_pos": int(data.get("every_pos", 1)), "every_total": int(data.get("every_total", 4))}
                for n in sd.get("attenuator_nodes", []):
                    if n["id"] == aid:
                        for o in n.get("outputs", []):
                            if o["target"] == target:
                                o["condition"] = cond
                                break
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            # ---- Offset CRUD ----
            elif cmd == "off_create":
                sd = config["scene_data"][config["scene"]]
                oid = sd.get("next_offset_id", 1)
                node = {"id": oid, "offset": 0.0, "outputs": []}
                sd.setdefault("offset_nodes", []).append(node)
                sd["next_offset_id"] = oid + 1
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "off_delete":
                sd = config["scene_data"][config["scene"]]
                oid = int(data["id"])
                sd["offset_nodes"] = [n for n in sd.get("offset_nodes", []) if n["id"] != oid]
                prefix = f"off:{oid}:"
                sd["midi_routes"] = [r for r in sd.get("midi_routes", []) if not r["output"].startswith(prefix)]
                for nlist_key in ("logic_nodes", "envelope_nodes", "lfo_nodes", "threshold_nodes", "attenuator_nodes", "offset_nodes"):
                    for n in sd.get(nlist_key, []):
                        n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                st.rebuild_route_index()
                st.offset_states.pop(oid, None)
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "off_set":
                sd = config["scene_data"][config["scene"]]
                oid = int(data["id"])
                for n in sd.get("offset_nodes", []):
                    if n["id"] == oid:
                        if "offset" in data: n["offset"] = float(data["offset"])
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "off_add_output":
                sd = config["scene_data"][config["scene"]]
                oid = int(data["id"])
                target = data["target"]
                for n in sd.get("offset_nodes", []):
                    if n["id"] == oid:
                        outputs = n.setdefault("outputs", [])
                        if not any(o["target"] == target for o in outputs):
                            outputs.append({"target": target, "condition": {}})
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "off_remove_output":
                sd = config["scene_data"][config["scene"]]
                oid = int(data["id"])
                target = data["target"]
                for n in sd.get("offset_nodes", []):
                    if n["id"] == oid:
                        n["outputs"] = [o for o in n.get("outputs", []) if o["target"] != target]
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "off_set_output_condition":
                sd = config["scene_data"][config["scene"]]
                oid = int(data["id"])
                target = data["target"]
                cond = {"mode": data.get("mode", "always"), "prob": float(data.get("prob", 0.5)),
                        "every_pos": int(data.get("every_pos", 1)), "every_total": int(data.get("every_total", 4))}
                for n in sd.get("offset_nodes", []):
                    if n["id"] == oid:
                        for o in n.get("outputs", []):
                            if o["target"] == target:
                                o["condition"] = cond
                                break
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            # ---- Sequencer ----
            elif cmd == "seq_create":
                sd = config["scene_data"][config["scene"]]
                sid = sd.get("next_sequencer_id", 1)
                node = {"id": sid, "steps": [0.5] * 8, "mode": "loop", "outputs": []}
                sd.setdefault("sequencer_nodes", []).append(node)
                sd["next_sequencer_id"] = sid + 1
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "seq_delete":
                sd = config["scene_data"][config["scene"]]
                sid = int(data["id"])
                sd["sequencer_nodes"] = [n for n in sd.get("sequencer_nodes", []) if n["id"] != sid]
                prefix = f"seq:{sid}:"
                sd["midi_routes"] = [r for r in sd.get("midi_routes", []) if not r["output"].startswith(prefix)]
                for nlist_key in ("logic_nodes", "envelope_nodes", "lfo_nodes", "threshold_nodes", "attenuator_nodes", "offset_nodes", "sequencer_nodes"):
                    for n in sd.get(nlist_key, []):
                        n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                st.rebuild_route_index()
                st.sequencer_states.pop(sid, None)
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "seq_set":
                sd = config["scene_data"][config["scene"]]
                sid = int(data["id"])
                for n in sd.get("sequencer_nodes", []):
                    if n["id"] == sid:
                        if "steps" in data: n["steps"] = [float(v) for v in data["steps"]]
                        if "mode" in data: n["mode"] = data["mode"]
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "seq_add_output":
                sd = config["scene_data"][config["scene"]]
                sid = int(data["id"])
                target = data["target"]
                for n in sd.get("sequencer_nodes", []):
                    if n["id"] == sid:
                        outputs = n.setdefault("outputs", [])
                        if not any(o["target"] == target for o in outputs):
                            outputs.append({"target": target, "condition": {}})
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "seq_remove_output":
                sd = config["scene_data"][config["scene"]]
                sid = int(data["id"])
                target = data["target"]
                for n in sd.get("sequencer_nodes", []):
                    if n["id"] == sid:
                        n["outputs"] = [o for o in n.get("outputs", []) if o["target"] != target]
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "seq_set_output_condition":
                sd = config["scene_data"][config["scene"]]
                sid = int(data["id"])
                target = data["target"]
                cond = {"mode": data.get("mode", "always"), "prob": float(data.get("prob", 0.5)),
                        "every_pos": int(data.get("every_pos", 1)), "every_total": int(data.get("every_total", 4))}
                for n in sd.get("sequencer_nodes", []):
                    if n["id"] == sid:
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
            # ---- Audio Devices ----
            elif cmd == "audio_add_device":
                port_name = data.get("port")
                if port_name:
                    devices = config.get("audio_devices", [])
                    existing_indices = [d["index"] for d in devices]
                    next_idx = max(existing_indices, default=0) + 1
                    # Look up channel count from available ports
                    ports = st._get_audio_ports()
                    port_info = next((p for p in ports if p["name"] == port_name), None)
                    hw_channels = port_info["channels"] if port_info else 1
                    devices.append({
                        "index": next_idx, "port": port_name, "enabled": True,
                        "buffer_size": int(data.get("buffer_size", 1024)),
                        "sample_rate": int(data.get("sample_rate", 44100)),
                        "channel": "mix" if hw_channels >= 2 else "mono",
                        "channels": hw_channels,
                    })
                    config["audio_devices"] = devices
                    st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "audio_remove_device":
                idx = int(data.get("index", 0))
                devices = config.get("audio_devices", [])
                config["audio_devices"] = [d for d in devices if d["index"] != idx]
                # Clear input on audio nodes referencing this device in all scenes
                for sd_val in config["scene_data"].values():
                    for n in sd_val.get("audio_nodes", []):
                        if n.get("input") == f"device:{idx}":
                            n["input"] = ""
                    # Clear shader sources if they referenced this device
                    dev_ref = f"dev:{idx}"
                    if sd_val.get("shader_fft_source") == dev_ref:
                        sd_val["shader_fft_source"] = None
                    if sd_val.get("shader_wave_source") == dev_ref:
                        sd_val["shader_wave_source"] = None
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "audio_device_set":
                idx = int(data.get("index", 0))
                for d in config.get("audio_devices", []):
                    if d["index"] == idx:
                        if "buffer_size" in data:
                            d["buffer_size"] = int(data["buffer_size"])
                        if "sample_rate" in data:
                            d["sample_rate"] = int(data["sample_rate"])
                        if "enabled" in data:
                            d["enabled"] = bool(data["enabled"])
                        if "channel" in data:
                            d["channel"] = data["channel"]
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            # ---- Audio Nodes ----
            elif cmd == "audio_create":
                sd = config["scene_data"][config["scene"]]
                atype = data.get("type", "envelope")
                aid = sd.get("next_audio_id", 1)
                default_settings = {
                    "envelope": {"mode": "rms", "attack": 10, "release": 100, "gain": 40},
                    "bandfilter": {"bands": 3, "freqs": [200, 2000]},
                    "fft": {"bands": 8, "scale": "log", "smoothing": 0.8, "min_db": -60, "max_db": 0},
                    "beat": {"sensitivity": 0.5, "min_interval_ms": 100},
                }
                node = {
                    "id": aid, "type": atype, "input": "",
                    "settings": default_settings.get(atype, {}),
                    "outputs": [],
                }
                sd.setdefault("audio_nodes", []).append(node)
                sd["next_audio_id"] = aid + 1
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "audio_delete":
                sd = config["scene_data"][config["scene"]]
                aid = int(data["id"])
                sd["audio_nodes"] = [n for n in sd.get("audio_nodes", []) if n["id"] != aid]
                # Remove references from other audio nodes that use this as input
                prefix = f"audio:{aid}:"
                for n in sd.get("audio_nodes", []):
                    if n.get("input", "").startswith(prefix):
                        n["input"] = ""
                # Clear shader source if it referenced this node
                node_ref = f"node:{aid}"
                if sd.get("shader_fft_source") == node_ref:
                    sd["shader_fft_source"] = None
                if sd.get("shader_wave_source") == node_ref:
                    sd["shader_wave_source"] = None
                # Clean up runtime state
                st.audio_node_buffers.pop(aid, None)
                st.audio_node_values.pop(aid, None)
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "audio_set":
                sd = config["scene_data"][config["scene"]]
                aid = int(data["id"])
                for n in sd.get("audio_nodes", []):
                    if n["id"] == aid:
                        if "settings" in data:
                            n["settings"].update(data["settings"])
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "audio_set_input":
                sd = config["scene_data"][config["scene"]]
                aid = int(data["id"])
                for n in sd.get("audio_nodes", []):
                    if n["id"] == aid:
                        n["input"] = data.get("input", "")
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "audio_add_output":
                sd = config["scene_data"][config["scene"]]
                aid = int(data["id"])
                target = data["target"]
                if target == "shader:fft":
                    sd["shader_fft_source"] = f"node:{aid}"
                elif target == "shader:wave":
                    sd["shader_wave_source"] = f"node:{aid}"
                else:
                    for n in sd.get("audio_nodes", []):
                        if n["id"] == aid:
                            outputs = n.setdefault("outputs", [])
                            if not any(o["target"] == target for o in outputs):
                                entry = {"target": target, "condition": {}}
                                if n.get("type") in ("fft", "bandfilter"):
                                    entry["band"] = int(data.get("band", 0))
                                outputs.append(entry)
                            break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "audio_remove_output":
                sd = config["scene_data"][config["scene"]]
                aid = int(data["id"])
                target = data["target"]
                for n in sd.get("audio_nodes", []):
                    if n["id"] == aid:
                        n["outputs"] = [o for o in n.get("outputs", []) if o["target"] != target]
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "audio_set_output_condition":
                sd = config["scene_data"][config["scene"]]
                aid = int(data["id"])
                target = data["target"]
                cond = {"mode": data.get("mode", "always"), "prob": float(data.get("prob", 0.5)),
                        "every_pos": int(data.get("every_pos", 1)), "every_total": int(data.get("every_total", 4))}
                band = data.get("band")
                for n in sd.get("audio_nodes", []):
                    if n["id"] == aid:
                        for o in n.get("outputs", []):
                            if o["target"] == target:
                                o["condition"] = cond
                                if band is not None and n.get("type") == "fft":
                                    o["band"] = int(band)
                                break
                        break
                st.broadcast_sync({"type": "config", "config": get_client_config()})
            # ---- Shader source connections ----
            elif cmd == "shader_set_source":
                sd = config["scene_data"][config["scene"]]
                which = data.get("which")  # "fft" or "wave"
                source = data.get("source")  # string like "dev:0" or "node:1", or None to clear
                if which == "fft":
                    sd["shader_fft_source"] = source if source else None
                elif which == "wave":
                    sd["shader_wave_source"] = source if source else None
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
                sd = config["scene_data"].get(config["scene"])
                if sd is not None:
                    sd["diagram_positions"] = data.get("positions", {})
                    sd["visible_outputs"] = data.get("visible_outputs", sd.get("visible_outputs", []))
            elif cmd == "save_config":
                save_data = _build_save_data(config, DISPLAY)
                with open("midi_visual_config.json", "w") as f:
                    json.dump(save_data, f, indent=2)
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


def _build_save_data(config, DISPLAY):
    """Build the JSON-serializable save data."""
    save_data = {
        "scene": config.get("scene", "clouds"),
        "params": {k: v["value"] for k, v in config["params"].items()},
        "scene_data": {},
        "midi_inputs": config.get("midi_inputs", []),
        "midi_devices": config.get("midi_devices", []),
        "input_aliases": config.get("input_aliases", {}),
        "clock_settings": config.get("clock_settings", {}),
        "audio_devices": config.get("audio_devices", []),
        "display_settings": {
            "width": DISPLAY["width"], "height": DISPLAY["height"],
            "fullscreen": DISPLAY["fullscreen"], "display": DISPLAY.get("display", 0),
        },
    }
    for scene_name, sd in config.get("scene_data", {}).items():
        save_data["scene_data"][scene_name] = {
            "params": {k: v["value"] for k, v in sd.get("params", {}).items()},
            "midi_routes": sd.get("midi_routes", []),
            "logic_nodes": sd.get("logic_nodes", []),
            "envelope_nodes": sd.get("envelope_nodes", []),
            "lfo_nodes": sd.get("lfo_nodes", []),
            "threshold_nodes": sd.get("threshold_nodes", []),
            "next_route_id": sd.get("next_route_id", 1),
            "next_logic_id": sd.get("next_logic_id", 1),
            "next_env_id": sd.get("next_env_id", 1),
            "next_lfo_id": sd.get("next_lfo_id", 1),
            "next_threshold_id": sd.get("next_threshold_id", 1),
            "attenuator_nodes": sd.get("attenuator_nodes", []),
            "next_attenuator_id": sd.get("next_attenuator_id", 1),
            "offset_nodes": sd.get("offset_nodes", []),
            "next_offset_id": sd.get("next_offset_id", 1),
            "sequencer_nodes": sd.get("sequencer_nodes", []),
            "next_sequencer_id": sd.get("next_sequencer_id", 1),
            "diagram_positions": sd.get("diagram_positions", {}),
            "visible_outputs": sd.get("visible_outputs", []),
            "audio_nodes": sd.get("audio_nodes", []),
            "next_audio_id": sd.get("next_audio_id", 1),
            "shader_fft_source": sd.get("shader_fft_source"),
            "shader_wave_source": sd.get("shader_wave_source"),
        }
    return save_data


def _apply_config(config, saved, DISPLAY):
    """Apply loaded/imported config data to the running config."""
    from scenes import get_all_scenes

    # Apply global params
    for k, v in saved.get("params", {}).items():
        if k in config["params"]:
            if isinstance(v, (int, float)):
                config["params"][k]["value"] = v

    # Apply scene_data
    if "scene_data" in saved:
        for scene_name, saved_sd in saved["scene_data"].items():
            if scene_name in config["scene_data"]:
                sd = config["scene_data"][scene_name]
                # Apply per-scene param values
                for k, v in saved_sd.get("params", {}).items():
                    if k in sd["params"]:
                        if isinstance(v, (int, float)):
                            sd["params"][k]["value"] = v
                # Apply routing data
                sd["midi_routes"] = saved_sd.get("midi_routes", [])
                sd["logic_nodes"] = saved_sd.get("logic_nodes", [])
                sd["envelope_nodes"] = saved_sd.get("envelope_nodes", [])
                sd["lfo_nodes"] = saved_sd.get("lfo_nodes", [])
                sd["threshold_nodes"] = saved_sd.get("threshold_nodes", [])
                sd["next_route_id"] = saved_sd.get("next_route_id", 1)
                sd["next_logic_id"] = saved_sd.get("next_logic_id", 1)
                sd["next_env_id"] = saved_sd.get("next_env_id", 1)
                sd["next_lfo_id"] = saved_sd.get("next_lfo_id", 1)
                sd["next_threshold_id"] = saved_sd.get("next_threshold_id", 1)
                sd["attenuator_nodes"] = saved_sd.get("attenuator_nodes", [])
                sd["next_attenuator_id"] = saved_sd.get("next_attenuator_id", 1)
                sd["offset_nodes"] = saved_sd.get("offset_nodes", [])
                sd["next_offset_id"] = saved_sd.get("next_offset_id", 1)
                sd["sequencer_nodes"] = saved_sd.get("sequencer_nodes", [])
                sd["next_sequencer_id"] = saved_sd.get("next_sequencer_id", 1)
                sd["diagram_positions"] = saved_sd.get("diagram_positions", {})
                sd["visible_outputs"] = saved_sd.get("visible_outputs", [])
                sd["audio_nodes"] = saved_sd.get("audio_nodes", [])
                sd["next_audio_id"] = saved_sd.get("next_audio_id", 1)
                sd["shader_fft_source"] = saved_sd.get("shader_fft_source")
                sd["shader_wave_source"] = saved_sd.get("shader_wave_source")

    config["midi_inputs"] = saved.get("midi_inputs", [])
    config["midi_devices"] = saved.get("midi_devices", [])
    config["input_aliases"] = saved.get("input_aliases", {})
    config["clock_settings"] = saved.get("clock_settings", {})
    config["audio_devices"] = saved.get("audio_devices", [])
    ds = saved.get("display_settings", {})
    if ds:
        if "width" in ds: DISPLAY["width"] = ds["width"]
        if "height" in ds: DISPLAY["height"] = ds["height"]
        if "fullscreen" in ds: DISPLAY["fullscreen"] = ds["fullscreen"]
        if "display" in ds: DISPLAY["display"] = ds["display"]
        st.display_change_pending = True
    s = saved.get("scene", "clouds")
    if s in get_all_scenes():
        config["scene"] = s
