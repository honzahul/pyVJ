"""
MIDI Visual Server v2
=====================
pip install fastapi uvicorn websockets mido python-rtmidi moderngl pygame numpy
python vj.py
Web UI: http://localhost:8765
"""

import asyncio
import json
import os

import uvicorn

import config.state as st
from config.defaults import SCENES
from config.state import config, migrate_config, rebuild_route_index
from engine.render import RenderEngine
from engine.midi import MidiEngine
from server.app import app
import server.handlers  # noqa: F401 — registers WebSocket route


def main():
    DISPLAY = st.DISPLAY

    if os.path.exists("midi_visual_config.json"):
        try:
            with open("midi_visual_config.json") as f:
                saved = json.load(f)
            saved = migrate_config(saved)
            for k, v in saved.get("params", {}).items():
                if k in config["params"]:
                    config["params"][k]["value"] = v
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
                DISPLAY["fullscreen"] = False
                if "display" in ds: DISPLAY["display"] = ds["display"]
            s = saved.get("scene", "clouds")
            if s in SCENES: config["scene"] = s
            rebuild_route_index()
            print("Loaded config.")
        except Exception as e:
            print(f"Config error: {e}")

    print("=" * 50)
    print("  MIDI VISUAL SERVER v2")
    print("=" * 50)
    print("  Web UI: http://localhost:8765")
    print("  ESC to quit")
    print("=" * 50)

    renderer = RenderEngine()
    renderer.start()
    midi = MidiEngine()
    midi.start()

    cfg_uv = uvicorn.Config(app, host="0.0.0.0", port=8765, log_level="warning")
    server = uvicorn.Server(cfg_uv)
    st.loop = asyncio.new_event_loop()
    asyncio.set_event_loop(st.loop)
    st.loop.run_until_complete(server.serve())


if __name__ == "__main__":
    main()
