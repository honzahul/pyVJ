# CLAUDE.md

This file provides guidance to Claude Code when working with this repository.

## Project Overview

MIDI Visual Server v2 — a real-time 3D graphics visualization app driven by MIDI input with a web-based control UI.

## Running

```bash
pip install fastapi uvicorn websockets mido python-rtmidi moderngl pygame numpy
python vj.py
```

Web UI: `http://localhost:8765`. Display window opens via Pygame (default 1280x720).

## Project Structure

```
vj.py                  # Entry point — loads config, starts engines + uvicorn
config/
  defaults.py          # DEFAULT_CONFIG dict, SCENES list, DISPLAY settings
  state.py             # Mutable shared state (config dict, WebSocket set, MIDI runtime state)
                       # broadcast_sync(), get_client_config(), rebuild_route_index()
                       # fire_logic_input(), recalc_gate_levels(), migrate_config()
engine/
  render.py            # RenderEngine — Pygame + ModernGL render loop (daemon thread, 60 FPS)
  midi.py              # MidiEngine — polls MIDI input via Mido, routes messages (daemon thread)
server/
  app.py               # FastAPI app + index route (serves web/index.html)
  handlers.py          # WebSocket /ws endpoint — all WS command handling
shaders/
  vertex.glsl          # Shared vertex shader (fullscreen quad)
  clouds.glsl          # Cloud scene fragment shader (volumetric raymarching + lightning)
  city.glsl            # City scene fragment shader
  forest.glsl          # Forest scene fragment shader
  planet.glsl          # Planet scene fragment shader
web/
  index.html           # Complete web UI — HTML + CSS + JS all in one file
```

## Architecture

Three concurrent systems sharing `config.state.config` dict:

1. **RenderEngine** (daemon thread) — Pygame + ModernGL, reads config state, sets shader uniforms, applies exponential decay to triggers each frame
2. **MidiEngine** (daemon thread) — polls MIDI input via Mido, routes note-on/CC/clock messages through `midi_routes` to triggers/params/logic nodes
3. **FastAPI Web Server** (main thread, port 8765) — serves web UI, handles WebSocket commands

Data flow: MIDI input → config update → WebSocket broadcast → UI update + render reads config → GPU shader → display

## Config State (`config/state.py`)

The `config` dict contains:
- **params**: Continuous values (speed, fog, zoom, grain, cloudcover, cloudspeed, edgeglow, edgespeed, orbspeed, morph, quality) — each has value/min/max/label
- **triggers**: Impulse effects that decay per frame (pulse, flash, quake, tear, corrupt, displace, noise, edgepulse, orbs, rays, slow, wireframe) — each has label/decay/value
- **toggles**: Currently empty dict (toggles removed, replaced by trigger-based effects)
- **midi_routes**: Array of route objects `{id, input, output, mode, condition}`
- **midi_inputs**: Array of MIDI input key strings
- **logic_nodes**: Array of logic node objects `{id, type, window, outputs}`
- **midi_devices**: Array of `{index, port, enabled}`
- **diagram_positions**: Client-saved block positions `{posKey: {x, y}}`
- **input_aliases**: Custom names for MIDI inputs
- **clock_settings**: Clock divider settings per input

## MIDI Routing System

Routes connect MIDI inputs to outputs with conditions:
- **Route modes**: `trigger` (fire impulse), `gate` (hold while note on), `value` (CC maps to continuous value)
- **Input key format**: `dev:{deviceIndex}:ch{channel}:{type}:{number}` or `dev:{deviceIndex}:clock`
- **Output key format**: `trigger:{name}`, `param:{name}`, or `logic:{nodeId}:{slot}`
- **Conditions**: `always`, `prob` (probability), `every` (every Nth)
- **Logic nodes**: AND/OR/XOR gates with time window, can chain to triggers or other logic nodes
- **Range inputs**: `dev:1:ch0:note:36-48` matches any note in range

## WebSocket Commands (`server/handlers.py`)

The `/ws` endpoint accepts JSON with `cmd` field:
- `set_scene`, `set_param`, `fire_trigger`, `set_display`
- `midi_learn`, `midi_learn_cancel`, `midi_input_add`, `midi_input_edit`, `midi_input_delete`
- `route_create`, `route_delete`, `route_set_condition`
- `logic_create`, `logic_delete`, `logic_set`, `logic_add_output`, `logic_remove_output`, `logic_set_output_condition`
- `midi_add_device`, `midi_remove_device`
- `set_input_alias`, `set_clock_div`
- `save_positions`, `save_config`, `load_config`, `import_config`

## Web UI (`web/index.html`)

All HTML/CSS/JS in one file. Three tabs: Control, MIDI, Screen.

### MIDI Routing Diagram
- Interactive block diagram with drag-and-drop (pointer events + capture)
- Zoom (mouse wheel, range 0.2x–3x) and pan (middle-click or click empty area)
- Canvas max size: 2000x2000 (`CANVAS_W`, `CANVAS_H` constants)
- New blocks auto-placed in visible viewport area
- Connection flow: click source → click destination (order-independent for input/output pairs)
- `connectingFrom` global tracks pending connection state
- Diagram rebuilt on every config broadcast (`buildDiagram()`)
- Block positions saved via `save_positions` command
- SVG overlay for Bezier route lines (pointer-events on stroke for click/dblclick)

### Key UI Patterns
- `cfg` holds current config received via WebSocket
- `buildUI()` rebuilds control tab, `buildDiagram()` rebuilds routing diagram
- `send(obj)` sends JSON command to server via WebSocket
- Keyboard shortcuts: 1-0 for triggers, Tab for scene cycle, Escape to cancel

## Key Considerations

- Thread safety relies on Python's GIL; `broadcast_sync()` uses `asyncio.run_coroutine_threadsafe`
- Config persistence: `midi_visual_config.json` (auto-loaded on startup)
- Shader hot-reload: shaders loaded from `shaders/` directory at render init
- Scenes: clouds, city, forest, planet — each has its own fragment shader
- `migrate_config()` handles backward compat from old single-file config format
