"""
MIDI Visual Server v2
=====================
pip install fastapi uvicorn websockets mido python-rtmidi moderngl pygame numpy
python vj.py
Web UI: http://localhost:8765
"""

import os
import sys
import traceback

# When frozen, redirect all output to a log file AND change cwd to exe dir
if getattr(sys, 'frozen', False):
    _exe_dir = os.path.dirname(sys.executable)
    os.chdir(_exe_dir)
    _log_path = os.path.join(_exe_dir, "crash_log.txt")
    _log_file = open(_log_path, "w", buffering=1)  # line-buffered
    sys.stdout = _log_file
    sys.stderr = _log_file

try:
    import asyncio
    import json

    import uvicorn

    import config.state as st
    from config.state import config, migrate_config, rebuild_route_index
    from scenes import get_all_scenes
    from engine.render import RenderEngine
    from engine.midi import MidiEngine
    from engine.audio import AudioEngine
    from server.app import app
    import server.handlers  # noqa: F401 — registers WebSocket route


    def main():
        DISPLAY = st.DISPLAY

        # Populate scene_data from scene registry
        st.init_scene_data()

        if os.path.exists("midi_visual_config.json"):
            try:
                with open("midi_visual_config.json") as f:
                    saved = json.load(f)
                saved = migrate_config(saved)

                # Apply global params
                for k, v in saved.get("params", {}).items():
                    if k in config["params"]:
                        if isinstance(v, (int, float)):
                            config["params"][k]["value"] = v

                # Apply scene_data
                for scene_name, saved_sd in saved.get("scene_data", {}).items():
                    if scene_name in config["scene_data"]:
                        sd = config["scene_data"][scene_name]
                        for k, v in saved_sd.get("params", {}).items():
                            if k in sd["params"] and isinstance(v, (int, float)):
                                sd["params"][k]["value"] = v
                        sd["midi_routes"] = saved_sd.get("midi_routes", [])
                        sd["logic_nodes"] = saved_sd.get("logic_nodes", [])
                        sd["envelope_nodes"] = saved_sd.get("envelope_nodes", [])
                        sd["lfo_nodes"] = saved_sd.get("lfo_nodes", [])
                        sd["next_route_id"] = saved_sd.get("next_route_id", 1)
                        sd["next_logic_id"] = saved_sd.get("next_logic_id", 1)
                        sd["next_env_id"] = saved_sd.get("next_env_id", 1)
                        sd["next_lfo_id"] = saved_sd.get("next_lfo_id", 1)
                        sd["threshold_nodes"] = saved_sd.get("threshold_nodes", [])
                        sd["next_threshold_id"] = saved_sd.get("next_threshold_id", 1)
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
                    DISPLAY["fullscreen"] = False
                    if "display" in ds: DISPLAY["display"] = ds["display"]
                s = saved.get("scene", "clouds")
                if s in get_all_scenes(): config["scene"] = s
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
        audio = AudioEngine()
        audio.start()

        cfg_uv = uvicorn.Config(app, host="0.0.0.0", port=8765, log_level="warning")
        server = uvicorn.Server(cfg_uv)
        st.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(st.loop)
        st.loop.run_until_complete(server.serve())


    if __name__ == "__main__":
        main()

except Exception:
    traceback.print_exc()
    if getattr(sys, 'frozen', False):
        sys.stdout.flush()
        sys.stderr.flush()
