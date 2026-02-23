# Audio Input System Design

## Overview

Add audio input devices and analysis modules to the routing system. Audio devices are captured via `sounddevice`, processed through chainable analysis modules (envelope follower, band filter, FFT spectrum, beat detector), and their value outputs feed into the existing routing diagram alongside MIDI.

## Architecture: Audio Processing Chain + Diagram Integration

Two types of connections in the diagram:
- **Audio connections** (PCM buffer between audio modules) — thick green lines
- **Value connections** (0-1 to params/triggers/nodes) — existing thin grey lines

```
[Audio Device 1] ──audio──► [Band Filter] ──audio(low)──► [Envelope] ──value──► param:fog
                                          ──audio(mid)──► [FFT]      ──value──► param:zoom
                                          ──audio(high)─► [Beat Det] ──trigger─► trigger:pulse
```

## Audio Engine

New `engine/audio.py` with `AudioEngine` class (daemon thread, like `MidiEngine`):

- **Device manager loop**: monitors `config["audio_devices"]`, opens/closes `sounddevice.InputStream` streams
- Each device has a callback that writes into a ring buffer
- **Processing loop** (~60 FPS): reads buffers, runs audio nodes in topological order, writes value outputs via `write_to_target()`

## Audio Devices (Global)

```python
config["audio_devices"] = [
    {"index": 1, "port": "Microphone (Realtek)", "enabled": True,
     "buffer_size": 1024, "sample_rate": 44100}
]
```

Analogous to `midi_devices` — global, shared across scenes. `buffer_size` configurable per device.

## Audio Nodes (Per-Scene)

Stored in `scene_data[scene_name]["audio_nodes"]`:

```python
"audio_nodes": [
    {"id": 1, "type": "envelope", "input": "device:1", "settings": {...}, "outputs": [...]},
    {"id": 2, "type": "bandfilter", "input": "device:1", "settings": {...}, "outputs": [...]},
    {"id": 3, "type": "envelope", "input": "audio:2:band:0", "settings": {...}, "outputs": [...]},
]
```

- `input`: audio source — `device:{idx}` or `audio:{nodeId}:band:{bandIdx}`
- `outputs`: value targets in standard format `[{"target": "param:fog", "condition": {...}}]`

## Module Types

### Envelope Follower (`type: "envelope"`)

Tracks audio signal loudness. Output: 0-1 value.

Settings: `mode` (rms/peak), `attack` (ms), `release` (ms)

Audio input: 1. Value outputs: 1 (level 0-1).

### Band Filter (`type: "bandfilter"`)

Splits signal into frequency bands. Each band has its own audio output.

Settings: `bands` (2-8, default 3), `freqs` (array of crossover frequencies, e.g. `[200, 2000]`)

Implementation: Butterworth biquad filters via scipy.signal.

Audio input: 1. Audio outputs: N (one per band — `audio:{id}:band:0`, etc.). Value outputs: none.

### FFT Spectrum (`type: "fft"`)

Spectral analysis — outputs for aggregated bands.

Settings: `bands` (4-32, default 8), `scale` (linear/log), `smoothing` (0-1), `min_db`/`max_db` (-60/0 default)

Audio input: 1. Value outputs: N (one per band, index 0..bands-1).

### Beat Detector (`type: "beat"`)

Beat/onset detection — trigger-like output.

Settings: `sensitivity` (0-1), `min_interval_ms` (minimum ms between beats)

Algorithm: energy flux — compare current energy to running average.

Audio input: 1. Value outputs: 1 (1.0 on beat, 0.0 otherwise).

## Processing Pipeline (Per Frame)

1. AudioEngine reads buffers from all active devices
2. For each audio_node in active scene (topologically sorted):
   a. Resolve input buffer (from device or preceding node)
   b. Process according to type
   c. Store audio outputs (for downstream nodes)
   d. Write value outputs via `write_to_target()`
3. Broadcast audio_levels via WebSocket (for UI visualization)

## WebSocket Commands

```
audio_device_add      {port, buffer_size?, sample_rate?}
audio_device_remove   {index}
audio_device_set      {index, buffer_size?, sample_rate?, enabled?}

audio_create          {type}
audio_delete          {id}
audio_set             {id, ...settings}
audio_set_input       {id, input}
audio_add_output      {id, target}
audio_remove_output   {id, target}
audio_set_output_condition {id, target, mode, ...}
```

## Client Config Extension

`get_client_config()` adds:
```python
"audio_nodes": sd.get("audio_nodes", []),
"audio_devices": config.get("audio_devices", []),
"audio_ports": [...],  # available audio input devices
"audio_levels": {...},  # current levels for UI visualization
```

## Audio Level Broadcast

AudioEngine broadcasts ~20-30x/sec:
```json
{"type": "audio_levels", "nodes": {"1": {"level": 0.73}, "2": {"bands": [0.8, 0.4, 0.2]}}}
```

Used for real-time VU meters and bar graphs in diagram blocks.

## UI Diagram Integration

- **Audio Device blocks** (left side): green border (vs blue MIDI), device name + mini VU meter
- **Audio processing blocks** (center): type-specific display (level indicator, bar graph, beat flash)
- **Audio connections**: thick green lines (vs thin grey value connections)
- **Connection flow**: same click-source, click-destination mechanism; system distinguishes audio vs value by port types

## Files

### New
| File | Content |
|------|---------|
| `engine/audio.py` | AudioEngine — daemon thread, device management, capture, processing pipeline |

### Modified
| File | Changes |
|------|---------|
| `config/defaults.py` | `audio_devices: []` in DEFAULT_CONFIG |
| `config/state.py` | `audio_nodes` in `_make_scene_data()`, `process_audio_nodes()`, extend `get_client_config()`, save/load/migrate |
| `server/handlers.py` | Audio device + audio node CRUD commands |
| `web/index.html` | Audio block types in diagram, device management, audio/value connection distinction |
| `vj.py` | Start AudioEngine alongside MidiEngine |

### New Dependencies
```
sounddevice   # audio capture
scipy         # band filter (Butterworth IIR)
numpy         # already used — buffer manipulation, FFT
```

## Runtime State (`config/state.py`)

```python
audio_buffers = {}       # device_index -> numpy array (latest buffer)
audio_node_buffers = {}  # node_id -> numpy array or dict of arrays (processed output)
audio_node_values = {}   # node_id -> dict of current output values
```
