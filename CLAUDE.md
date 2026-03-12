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

## Build

```bash
python -m PyInstaller vj.spec --noconfirm
```

Produces `dist\MIDIVisualServer\MIDIVisualServer.exe`. Uses `build.bat` wrapper or run directly.

## Project Structure

```
vj.py                  # Entry point — loads config, starts engines + uvicorn
config/
  defaults.py          # DEFAULT_CONFIG dict (global params/triggers), DISPLAY settings
  state.py             # Mutable shared state (config dict, WebSocket set, MIDI runtime state)
                       # broadcast_sync(), get_client_config(), rebuild_route_index()
                       # find_trigger(), find_param(), get_active_scene_data()
                       # fire_logic_input(), recalc_gate_levels(), migrate_config()
scenes/
  __init__.py          # Auto-discovery scene registry (get_all_scenes, get_scene)
  clouds.py            # Clouds scene definition (SCENE_DEF)
  city.py              # City scene definition
  forest.py            # Forest scene definition
  planet.py            # Planet scene definition
engine/
  render.py            # RenderEngine — Pygame + ModernGL render loop (daemon thread, 60 FPS)
  midi.py              # MidiEngine — polls MIDI input via Mido, routes messages (daemon thread)
server/
  app.py               # FastAPI app + index route (serves web/index.html)
  handlers.py          # WebSocket /ws endpoint — all WS command handling
shaders/
  vertex.glsl          # Shared vertex shader (fullscreen quad)
  _header.glsl         # Shared GLSL header — global uniforms + utility functions
  _footer.glsl         # Shared GLSL footer — post-processing main()
  clouds.glsl          # Cloud scene — defines sceneRender(vec2 uv)
  city.glsl            # City scene — defines sceneRender(vec2 uv)
  forest.glsl          # Forest scene — defines sceneRender(vec2 uv)
  planet.glsl          # Planet scene — defines sceneRender(vec2 uv)
web/
  index.html           # Complete web UI — HTML + CSS + JS all in one file
```

## Architecture

### Scene-as-Module Pattern

Adding a new scene requires only 2 files:
1. **`scenes/newscene.py`** — Python scene definition with `SCENE_DEF` dict
2. **`shaders/newscene.glsl`** — Fragment shader defining `vec3 sceneRender(vec2 uv)`

Scene definitions specify per-scene params, triggers, shader filename, and uniform mappings:
```python
SCENE_DEF = {
    "name": "ocean", "label": "Ocean", "shader": "ocean.glsl", "desat": 0.6,
    "params": {"wavelength": {"value": 0.5, "min": 0.0, "max": 1.0, "label": "Waves", "uniform": "u_p0"}},
    "triggers": {"splash": {"label": "Splash", "uniform": "u_t0"}},
}
```

### Three Concurrent Systems

All share `config.state.config` dict:

1. **RenderEngine** (daemon thread) — Pygame + ModernGL, reads config state, sets shader uniforms
2. **MidiEngine** (daemon thread) — polls MIDI input via Mido, routes note-on/CC/clock messages through per-scene `midi_routes`
3. **FastAPI Web Server** (main thread, port 8765) — serves web UI, handles WebSocket commands

Data flow: MIDI input → config update → WebSocket broadcast → UI update + render reads config → GPU shader → display

### GLSL Shader Composition

Scene shaders are assembled at startup: `_header.glsl` + `scenename.glsl` + `_footer.glsl`
- Header: global uniforms (t, fogA, zm, grn, pulse, flash, quake, tear, corrupt, displace, noi, R), utility functions (hash, nse, fbm, rot, sdBox, sdSph)
- Scene: per-scene uniforms (u_p0–u_p9, u_t0–u_t9) + `vec3 sceneRender(vec2 uv)` function
- Footer: post-processing main() (UV glitches, desaturation via u_desat, vignette, scanlines)

## Config State (`config/state.py`)

The `config` dict contains:
- **params**: Global continuous values (speed, fog, zoom, grain, quality) — each has value/min/max/label
- **triggers**: Global impulse glitch effects (pulse, flash, quake, tear, corrupt, displace, noise, slow, wireframe) — each has label/value
- **scene_data**: Per-scene data keyed by scene name, each containing:
  - `params` — per-scene continuous values (e.g. cloudcover, morph)
  - `triggers` — per-scene impulse effects (e.g. edgepulse, orbs, rays)
  - `midi_routes` — array of route objects `{id, input, output, mode, condition}`
  - `logic_nodes`, `envelope_nodes`, `lfo_nodes` — per-scene processing nodes
  - `diagram_positions` — client-saved block positions
  - `next_route_id`, `next_logic_id`, `next_env_id`, `next_lfo_id` — ID counters
- **midi_inputs**: Array of MIDI input key strings (global, shared across scenes)
- **midi_devices**: Array of `{index, port, enabled}` (global)
- **input_aliases**: Custom names for MIDI inputs (global)
- **clock_settings**: Clock divider settings per input (global)

### Scope-aware Accessors

- `find_trigger(name)` — searches global triggers first, then active scene triggers
- `find_param(name)` — searches global params first, then active scene params
- `get_active_scene_data()` — returns `config["scene_data"][config["scene"]]`
- `get_active_routes()` — returns current scene's midi_routes
- `get_client_config()` — builds merged global+scene data with `scope` tags for UI

## MIDI Routing System

Routes are **per-scene** — each scene has its own routing diagram, logic nodes, envelopes, and LFOs.
MIDI inputs and devices are **global** (shared across all scenes).

- **Route modes**: `trigger` (fire impulse), `gate` (hold while note on), `value` (CC maps to continuous value)
- **Input key format**: `dev:{deviceIndex}:ch{channel}:{type}:{number}` or `dev:{deviceIndex}:clock`
- **Output key format**: `trigger:{name}`, `param:{name}`, `logic:{nodeId}:{slot}`, `env:{id}:{port}`, `lfo:{id}:{port}`
- **Conditions**: `always`, `prob` (probability), `every` (every Nth)
- **Logic nodes**: AND/OR/XOR gates with time window, can chain to triggers or other logic nodes
- **Range inputs**: `dev:1:ch0:note:36-48` matches any note in range

## WebSocket Commands (`server/handlers.py`)

The `/ws` endpoint accepts JSON with `cmd` field:
- `set_scene`, `set_param`, `fire_trigger`, `set_display`
- `midi_learn`, `midi_learn_cancel`, `midi_input_add`, `midi_input_edit`, `midi_input_delete`
- `route_create`, `route_delete`, `route_set_condition`
- `logic_create`, `logic_delete`, `logic_set`, `logic_add_output`, `logic_remove_output`, `logic_set_output_condition`
- `env_create`, `env_delete`, `env_set`, `env_add_output`, `env_remove_output`, `env_set_output_condition`
- `lfo_create`, `lfo_delete`, `lfo_set`, `lfo_add_output`, `lfo_remove_output`, `lfo_set_output_condition`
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
- Scene-specific output blocks have blue right border (`.scene-specific` CSS class)
- Diagram rebuilt on every config broadcast (`buildDiagram()`)
- Block positions saved per-scene via `save_positions` command

### Key UI Patterns
- `cfg` holds current config received via WebSocket (merged global + scene data)
- `buildUI()` rebuilds control tab, `buildDiagram()` rebuilds routing diagram
- `send(obj)` sends JSON command to server via WebSocket
- Keyboard shortcuts: 1-0 for triggers, Tab for scene cycle, Escape to cancel

## Key Considerations

- Thread safety relies on Python's GIL; `broadcast_sync()` uses `asyncio.run_coroutine_threadsafe`
- Config persistence: `midi_visual_config.json` (auto-loaded on startup)
- Shaders compiled at startup from `shaders/` directory (header + scene + footer)
- `migrate_config()` handles backward compat from old flat config format → per-scene `scene_data`
- Scene switch triggers `rebuild_route_index()` and full config broadcast to UI
