# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

MIDI Visual Server v2 — a real-time 3D graphics visualization app driven by MIDI input with a web-based control UI. Single-file Python application (`vj.py`).

## Running

```bash
# Install dependencies
pip install fastapi uvicorn websockets mido python-rtmidi moderngl pygame numpy

# Run the application
python vj.py
```

Web UI available at `http://localhost:8765`. Display window opens via Pygame at 1280x720.

## Architecture

The app runs three concurrent systems sharing a global `config` dictionary:

1. **RenderEngine** (daemon thread) — Pygame + ModernGL rendering loop at 60 FPS. Reads config state, sets shader uniforms, and applies exponential decay to trigger values each frame.

2. **MidiEngine** (daemon thread) — Polls MIDI input via Mido. Maps note-on messages to triggers and CC messages to parameter sliders. Supports MIDI learn mode for custom mappings.

3. **FastAPI Web Server** (main thread, port 8765) — Serves an embedded HTML/JS/CSS UI and handles WebSocket connections. All state changes are broadcast to connected clients via `broadcast_sync()`.

Data flows: MIDI input → config update → WebSocket broadcast → render reads config → GPU shader computes effects → display.

## Shader System

The fragment shader (GLSL, embedded as `FRAGMENT_SHADER` string) is the core visual engine:
- Volumetric cloud rendering via 3D FBM noise raymarching
- Cloud layer with configurable coverage and wind speed
- Lightning bolt system: procedural jagged bolts with branches, screen-space rendering
- Lightning illuminates nearby clouds (localized light based on `lSeed` position)
- New random bolt positions generated each trigger via `lSeed` uniform
- Effect uniforms driven by config: pulse, flash, quake, tear, corrupt, displace, noise, lightning
- Post-processing: vignette, scanlines, invert, desaturation

## Config State

The `config` dict (initialized from `DEFAULT_CONFIG`) contains:
- **params**: Continuous values (speed, fog, zoom, grain, cloudcover, cloudspeed) — range 0.0–1.0
- **triggers**: Impulse effects that decay per frame (pulse, flash, quake, tear, corrupt, displace, noise, lightning)
- **toggles**: Boolean switches (invert, slow)
- **midi_map**: Learned MIDI-to-control mappings (persisted in `midi_visual_config.json`)

## WebSocket Commands

The `/ws` endpoint accepts JSON with `type` field: `set_param`, `fire_trigger`, `set_toggle`, `midi_learn`, `midi_unmap`, `save_config`, `load_config`.

## Key Considerations

- All HTML/CSS/JS for the web UI is embedded inline in `vj.py` — no separate frontend files
- Thread safety relies on Python's GIL for shared config access; `broadcast_sync()` uses `asyncio.run_coroutine_threadsafe` to bridge threads to the async event loop
- Config persistence uses `midi_visual_config.json` (auto-loaded on startup if present)
- The web UI supports keyboard shortcuts: 1–8 for triggers, 9–0 for toggles
