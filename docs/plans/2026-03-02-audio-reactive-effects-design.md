# Audio-Reactive Shader Effects Design

## Problem
Audio data currently reaches shaders only through individual routes (1 route = 1 value). Bulk audio data (full FFT spectrum, waveform, spectrogram history) cannot be passed to shaders efficiently.

## Solution
Pass audio data directly to shaders via GPU textures, and create dedicated visualizer scenes that use them.

## Audio Textures

Three textures updated every frame in RenderEngine:

| Texture | Size | Content | Sampler | Location |
|---------|------|---------|---------|----------|
| FFT spectrum | 64x1 | Log-scaled FFT bands, 0-1 | `u_fft` | 1 |
| Waveform | 512x1 | Raw audio samples, mapped 0-1 | `u_wave` | 2 |
| Spectrogram | 64x64 | FFT history (new row per frame, scrolling) | `u_spectrogram` | 3 |

### Data source
- FFT data: `st.audio_node_values[node_id]["bands"]` from the first active FFT node (or configured `audio_fft_node` ID)
- Waveform data: `st.audio_buffers[device_index]` from the first active audio device
- Spectrogram: rolling buffer of FFT rows, shifted each frame

### Texture lifecycle
- Created once in `_run_inner()` as `ctx.texture((W, H), 1, dtype='f1')` (single-channel, 8-bit)
- Updated each frame via `texture.write(data)` with numpy arrays
- Bound to locations 1, 2, 3 (location 0 reserved for blit FBO)
- If no audio device is connected, textures stay black (zeros)

## Shader Header Changes (`_header.glsl`)

```glsl
// Audio textures
uniform sampler2D u_fft;
uniform sampler2D u_wave;
uniform sampler2D u_spectrogram;

// Audio helper functions
float fftAt(float freq) { return texture(u_fft, vec2(freq, 0.5)).r; }
float waveAt(float pos) { return texture(u_wave, vec2(pos, 0.5)).r * 2.0 - 1.0; }
float spectAt(vec2 ft) { return texture(u_spectrogram, ft).r; }
float bass() { return fftAt(0.05); }
float mid() { return fftAt(0.35); }
float high() { return fftAt(0.75); }
```

All existing scenes can immediately call `bass()`, `mid()`, `high()`, or `fftAt(freq)` without any routing.

## New Scenes

### 1. `spectrum` — Frequency Visualizer
- FFT bars rising from bottom of screen
- Color by frequency: bass=red, mid=green, high=blue
- Params: `bar_width` (column width), `glow` (bloom amount), `mirror` (top/bottom mirror)
- Trigger: `bass_pulse` (flash on bass hit)
- Shader: `shaders/spectrum.glsl`
- Scene def: `scenes/spectrum.py`

### 2. `audio_landscape` — Audio Terrain
- 3D terrain generated from spectrogram: X=frequency, Z=time, Y=intensity
- Camera flies over terrain
- Waveform line on horizon
- Params: `terrain_height` (terrain amplitude), `fly_speed` (camera speed), `color_mode` (heat/neon/mono via 0-1 range)
- Trigger: `flash_beat` (beat flash)
- Shader: `shaders/audio_landscape.glsl`
- Scene def: `scenes/audio_landscape.py`

## Render Engine Changes (`engine/render.py`)

1. After shader compilation, create 3 textures (fft, wave, spectrogram)
2. Maintain a spectrogram history buffer (64x64 numpy array)
3. Each frame:
   - Find active FFT node, read band values → write to fft texture
   - Read audio device buffer → downsample to 512 samples → write to wave texture
   - Shift spectrogram buffer up, write new FFT row at bottom → write to spectrogram texture
   - Bind all 3 textures to locations 1, 2, 3 before scene render
4. Set sampler uniforms for all programs after compilation

## Files to Create
- `scenes/spectrum.py` — spectrum scene definition
- `scenes/audio_landscape.py` — audio landscape scene definition
- `shaders/spectrum.glsl` — spectrum fragment shader
- `shaders/audio_landscape.glsl` — audio landscape fragment shader

## Files to Modify
- `engine/render.py` — texture creation, update, binding
- `shaders/_header.glsl` — audio sampler uniforms + helper functions
