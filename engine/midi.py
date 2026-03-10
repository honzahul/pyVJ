"""MIDI engine — polls MIDI input, routes messages to config."""

import random
import time
import threading

import mido

import config.state as st


class MidiEngine:
    def __init__(self):
        self.running = True
        self.open_ports = {}
        self.device_threads = {}

    def start(self):
        threading.Thread(target=self._device_manager, daemon=True).start()

    def _device_manager(self):
        """Monitor config['midi_devices'] and open/close ports as needed."""
        config = st.config
        while self.running:
            desired = {d["index"]: d["port"] for d in config.get("midi_devices", []) if d.get("enabled", True)}
            for idx in list(self.open_ports.keys()):
                if idx not in desired:
                    try:
                        self.open_ports[idx].close()
                    except Exception:
                        pass
                    del self.open_ports[idx]
                    self.device_threads.pop(idx, None)
                    print(f"MIDI Dev {idx} closed")
            available = mido.get_input_names()
            for idx, port_name in desired.items():
                if idx not in self.open_ports and port_name in available:
                    try:
                        port = mido.open_input(port_name)
                        self.open_ports[idx] = port
                        t = threading.Thread(target=self._device_loop, args=(idx, port_name), daemon=True)
                        self.device_threads[idx] = t
                        t.start()
                        print(f"MIDI Dev {idx} opened: {port_name}")
                    except Exception as e:
                        print(f"MIDI Dev {idx} error opening {port_name}: {e}")
            time.sleep(0.2)

    def _device_loop(self, idx, port_name):
        """Polling loop for a single MIDI device."""
        config = st.config
        port = self.open_ports.get(idx)
        if not port:
            return
        while self.running and idx in self.open_ports:
            try:
                for msg in port.iter_pending():
                    if msg.type == 'stop':
                        prefix = f"dev:{idx}:"
                        for route in st.get_active_routes():
                            if route["input"].startswith(prefix):
                                st.midi_counters.pop(route["id"], None)
                                st.gate_states.pop(route["id"], None)
                        st.recalc_gate_levels()
                        st.midi_clock_ticks.pop(idx, None)
                        continue

                    if msg.type == 'start':
                        st.midi_clock_ticks[idx] = 0
                        continue

                    if msg.type == 'clock':
                        st.midi_clock_ticks[idx] = st.midi_clock_ticks.get(idx, 0) + 1
                        clock_key = f"dev:{idx}:clock"

                        # Send raw clock ticks to LFO clock ports (before divider)
                        raw_clock_routes = st.midi_route_index.get(clock_key, [])
                        for route in raw_clock_routes:
                            output = route["output"]
                            if output.startswith("lfo:") and output.endswith(":clock"):
                                otype, otarget = output.split(":", 1)
                                lparts = otarget.split(":")
                                if len(lparts) >= 2:
                                    st._write_lfo_port(int(lparts[0]), "clock", 1.0)

                        clk_settings = config.get("clock_settings", {}).get(clock_key, {})
                        div_val = clk_settings.get("div", 24)
                        if div_val > 0 and st.midi_clock_ticks[idx] % div_val == 0:
                            routes = st.midi_route_index.get(clock_key, [])
                            for route in routes:
                                output = route["output"]
                                # Skip LFO clock routes (already handled above)
                                if output.startswith("lfo:") and output.endswith(":clock"):
                                    continue
                                cond = route.get("condition", {})
                                mode = cond.get("mode", "always")
                                should_fire = True
                                if mode == "prob":
                                    should_fire = random.random() < cond.get("prob", 1.0)
                                elif mode == "every":
                                    counter_key = route["id"]
                                    st.midi_counters[counter_key] = st.midi_counters.get(counter_key, 0) + 1
                                    pos = cond.get("every_pos", 1)
                                    total = cond.get("every_total", 4)
                                    should_fire = st.midi_counters[counter_key] == pos
                                    if st.midi_counters[counter_key] >= total:
                                        st.midi_counters[counter_key] = 0
                                otype, otarget = output.split(":", 1)
                                if should_fire:
                                    if otype == "trigger":
                                        t = st.find_trigger(otarget)
                                        if t is not None:
                                            t["value"] = 1.0
                                            st.broadcast_sync({"type": "trigger_fire", "name": otarget})
                                    elif otype == "param":
                                        p = st.find_param(otarget)
                                        if p is not None:
                                            p["value"] = p["max"]
                                            st.broadcast_sync({"type": "param", "name": otarget, "value": p["value"]})
                                    elif otype == "logic":
                                        parts = otarget.split(":")
                                        st.fire_logic_input(int(parts[0]), int(parts[1]), set())
                                    elif otype == "env":
                                        eparts = otarget.split(":")
                                        if len(eparts) >= 2:
                                            eid = int(eparts[0])
                                            eport = eparts[1]
                                            if eport == "trig":
                                                st.fire_envelope_trigger(eid)
                                            elif eport in ("amp", "atk", "rel"):
                                                st._write_env_port(eid, eport, 1.0)
                                    elif otype == "lfo":
                                        lparts = otarget.split(":")
                                        if len(lparts) >= 2:
                                            lid = int(lparts[0])
                                            lport = lparts[1]
                                            if lport == "trig":
                                                st._start_lfo(lid)
                                            elif lport in ("amp", "rate"):
                                                st._write_lfo_port(lid, lport, 1.0)
                                    elif otype == "seq":
                                        sparts = otarget.split(":")
                                        if len(sparts) >= 2:
                                            st._write_sequencer_port(int(sparts[0]), sparts[1], 1.0)
                            st.broadcast_sync({"type": "midi_activity", "key": clock_key, "value": 1.0})
                        continue

                    midi_key = None
                    midi_value = 0
                    midi_num = None
                    is_note_off = False
                    if msg.type == 'note_on' and msg.velocity > 0:
                        midi_key = f"dev:{idx}:ch{msg.channel}:note:{msg.note}"
                        midi_value = msg.velocity / 127.0
                        midi_num = msg.note
                    elif msg.type == 'note_off' or (msg.type == 'note_on' and msg.velocity == 0):
                        midi_key = f"dev:{idx}:ch{msg.channel}:note:{msg.note}"
                        midi_value = 0
                        midi_num = msg.note
                        is_note_off = True
                    elif msg.type == 'control_change':
                        midi_key = f"dev:{idx}:ch{msg.channel}:cc:{msg.control}"
                        midi_value = msg.value / 127.0
                        midi_num = msg.control
                    if midi_key is None:
                        continue

                    # Learn mode
                    if st.midi_learn_mode and not is_note_off:
                        if st.midi_learn_device is not None and st.midi_learn_device != idx:
                            continue
                        if midi_key not in config.get("midi_inputs", []):
                            config.setdefault("midi_inputs", []).append(midi_key)
                        if st.midi_learn_target:
                            sd = config["scene_data"].get(config["scene"], {})
                            out = st.midi_learn_target["output"]
                            dup = any(r["input"] == midi_key and r["output"] == out for r in sd.get("midi_routes", []))
                            if not dup:
                                rid = sd.get("next_route_id", 1)
                                route = {
                                    "id": rid, "input": midi_key,
                                    "output": out, "mode": "trigger",
                                    "condition": {"mode": "always", "prob": 0.5, "every_pos": 1, "every_total": 4}
                                }
                                sd.setdefault("midi_routes", []).append(route)
                                sd["next_route_id"] = rid + 1
                                st.rebuild_route_index()
                        st.midi_learn_mode = False
                        st.midi_learn_target = None
                        st.midi_learn_device = None
                        st.broadcast_sync({"type": "midi_learned", "key": midi_key})
                        st.broadcast_sync({"type": "config", "config": st.get_client_config()})
                        continue

                    # Find matching routes: exact + range
                    all_routes = [(r, None) for r in st.midi_route_index.get(midi_key, [])]
                    if midi_num is not None:
                        prefix = midi_key.rsplit(":", 1)[0]
                        for rr in st.midi_range_routes:
                            if rr["prefix"] == prefix and rr["low"] <= midi_num <= rr["high"]:
                                for r in rr["routes"]:
                                    all_routes.append((r, rr))

                    activity_keys = set()
                    activity_keys.add(midi_key)

                    for route, range_info in all_routes:
                        if range_info:
                            activity_keys.add(range_info["key"])
                        rmode = route.get("mode", "trigger")

                        output = route["output"]
                        otype, otarget = output.split(":", 1)

                        is_release = is_note_off or (rmode == "gate" and midi_value == 0)
                        if is_release and rmode == "gate":
                            st.gate_states.pop(route["id"], None)
                            st.recalc_gate_levels()
                            if otype == "trigger":
                                t = st.find_trigger(otarget)
                                if t is not None:
                                    t["value"] = st.trigger_gate_levels.get(otarget, 0.0)
                            elif otype == "param":
                                p = st.find_param(otarget)
                                if p is not None:
                                    p["value"] = p["min"]
                                    st.broadcast_sync({"type": "param", "name": otarget, "value": p["value"]})
                            elif otype == "env":
                                eparts = otarget.split(":")
                                if len(eparts) >= 2 and eparts[1] == "trig":
                                    st.gate_envelope(int(eparts[0]), False)
                            elif otype == "logic":
                                lparts = otarget.split(":")
                                if len(lparts) >= 2:
                                    st.gate_logic_input(int(lparts[0]), int(lparts[1]), False)
                            elif otype == "lfo":
                                lparts = otarget.split(":")
                                if len(lparts) >= 2 and lparts[1] == "trig":
                                    lfo_st = st._get_lfo_state(int(lparts[0]))
                                    lfo_st["running"] = False
                            elif otype == "thr":
                                tparts = otarget.split(":")
                                if len(tparts) >= 2:
                                    st._write_threshold_port(int(tparts[0]), tparts[1], 0.0)
                            elif otype == "att":
                                aparts = otarget.split(":")
                                if len(aparts) >= 2:
                                    st._write_attenuator_port(int(aparts[0]), aparts[1], 0.0)
                            elif otype == "off":
                                oparts = otarget.split(":")
                                if len(oparts) >= 2:
                                    st._write_offset_port(int(oparts[0]), oparts[1], 0.0)
                            elif otype == "seq":
                                sparts = otarget.split(":")
                                if len(sparts) >= 2:
                                    st._write_sequencer_port(int(sparts[0]), sparts[1], 0.0)
                            continue
                        if is_note_off:
                            continue

                        cond = route.get("condition", {})
                        cmode = cond.get("mode", "always")
                        should_fire = True
                        if cmode == "prob":
                            should_fire = random.random() < cond.get("prob", 1.0)
                        elif cmode == "every":
                            counter_key = route["id"]
                            st.midi_counters[counter_key] = st.midi_counters.get(counter_key, 0) + 1
                            pos = cond.get("every_pos", 1)
                            total = cond.get("every_total", 4)
                            should_fire = st.midi_counters[counter_key] == pos
                            if st.midi_counters[counter_key] >= total:
                                st.midi_counters[counter_key] = 0

                        mapped = midi_value
                        if rmode == "value" and range_info and ":note:" in midi_key:
                            low, high = range_info["low"], range_info["high"]
                            mapped = (midi_num - low) / max(1, high - low)

                        if rmode == "gate" and should_fire:
                            st.gate_states[route["id"]] = mapped
                            st.recalc_gate_levels()

                        if should_fire:
                            if otype == "trigger":
                                t = st.find_trigger(otarget)
                                if t is not None:
                                    t["value"] = mapped
                                    st.broadcast_sync({"type": "trigger_fire", "name": otarget})
                            elif otype == "param":
                                p = st.find_param(otarget)
                                if p is not None:
                                    if rmode == "trigger":
                                        cur = (p["value"] - p["min"]) / max(1e-9, p["max"] - p["min"])
                                        mapped = 0.0 if cur > 0.5 else mapped
                                    p["value"] = p["min"] + mapped * (p["max"] - p["min"])
                                    st.broadcast_sync({"type": "param", "name": otarget, "value": p["value"]})
                            elif otype == "logic":
                                parts = otarget.split(":")
                                if rmode == "gate":
                                    st.gate_logic_input(int(parts[0]), int(parts[1]), True)
                                else:
                                    st.fire_logic_input(int(parts[0]), int(parts[1]), set())
                            elif otype == "env":
                                eparts = otarget.split(":")
                                if len(eparts) >= 2:
                                    eid = int(eparts[0])
                                    eport = eparts[1]
                                    if eport == "trig":
                                        if rmode == "gate":
                                            st.gate_envelope(eid, True)
                                        else:
                                            st.fire_envelope_trigger(eid)
                                    elif eport in ("amp", "atk", "rel"):
                                        if rmode == "trigger":
                                            est = st._get_env_state(eid)
                                            mod_key = {"amp": "amp_mod", "atk": "atk_mod", "rel": "rel_mod"}[eport]
                                            mapped = 0.0 if est[mod_key] > 0.5 else mapped
                                        st._write_env_port(eid, eport, mapped)
                            elif otype == "lfo":
                                lparts = otarget.split(":")
                                if len(lparts) >= 2:
                                    lid = int(lparts[0])
                                    lport = lparts[1]
                                    if lport == "trig":
                                        if rmode == "gate":
                                            st._start_lfo(lid)
                                        else:
                                            st._start_lfo(lid)
                                    elif lport in ("amp", "rate"):
                                        if rmode == "trigger":
                                            lst = st._get_lfo_state(lid)
                                            mod_key = {"amp": "amp_mod", "rate": "rate_mod"}[lport]
                                            mapped = 0.0 if lst[mod_key] > 0.5 else mapped
                                        st._write_lfo_port(lid, lport, mapped)
                            elif otype == "thr":
                                tparts = otarget.split(":")
                                if len(tparts) >= 2:
                                    tid, tport = int(tparts[0]), tparts[1]
                                    if tport == "val" and rmode == "trigger":
                                        tst = st._get_threshold_state(tid)
                                        mapped = 0.0 if tst["value"] > 0.5 else mapped
                                    st._write_threshold_port(tid, tport, mapped)
                            elif otype == "att":
                                aparts = otarget.split(":")
                                if len(aparts) >= 2:
                                    aid, aport = int(aparts[0]), aparts[1]
                                    if rmode == "trigger":
                                        ast = st._get_attenuator_state(aid)
                                        cur = ast["value"] if aport == "in" else ast["scale_mod"]
                                        mapped = 0.0 if cur > 0.5 else mapped
                                    st._write_attenuator_port(aid, aport, mapped)
                            elif otype == "off":
                                oparts = otarget.split(":")
                                if len(oparts) >= 2:
                                    oid, oport = int(oparts[0]), oparts[1]
                                    if rmode == "trigger":
                                        ost = st._get_offset_state(oid)
                                        cur = ost["value"] if oport == "in" else ost["offset_mod"]
                                        mapped = 0.0 if cur > 0.5 else mapped
                                    st._write_offset_port(oid, oport, mapped)
                            elif otype == "seq":
                                sparts = otarget.split(":")
                                if len(sparts) >= 2:
                                    st._write_sequencer_port(int(sparts[0]), sparts[1], mapped)

                    for ak in activity_keys:
                        st.broadcast_sync({"type": "midi_activity", "key": ak, "value": midi_value})
            except Exception:
                break
            time.sleep(0.005)
