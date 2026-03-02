# Audio-Reactive Shader Effects Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Pass bulk audio data (FFT, waveform, spectrogram) to shaders via GPU textures, add helper functions, and create two audio-reactive visualizer scenes.

**Architecture:** Audio engine already captures devices and runs FFT/envelope/beat nodes. We add a shared audio texture manager in the render engine that reads `st.audio_node_values` and `st.audio_buffers` each frame, writes to ModernGL textures, and binds them at locations 1-3. Scene shaders access audio via `sampler2D` uniforms and helper functions in `_header.glsl`.

**Tech Stack:** Python (ModernGL, NumPy), GLSL 330

---

### Task 1: Add audio sampler uniforms and helpers to shader header

**Files:**
- Modify: `shaders/_header.glsl`

**Step 1: Add audio uniform declarations and helper functions**

Add after line 7 (`uniform vec2 R;`), before `out vec4 fragColor;`:

```glsl
// Audio data textures (updated every frame by render engine)
uniform sampler2D u_fft;          // 64x1 — FFT spectrum bands (0-1)
uniform sampler2D u_wave;         // 512x1 — raw waveform samples (0=silence, 0.5=zero crossing, 1=max)
uniform sampler2D u_spectrogram;  // 64x64 — FFT history (bottom=newest row)
```

Add after the `sdSph` function (end of file):

```glsl
// Audio helper functions
float fftAt(float freq){return texture(u_fft,vec2(clamp(freq,0.,1.),0.5)).r;}
float waveAt(float pos){return texture(u_wave,vec2(clamp(pos,0.,1.),0.5)).r*2.0-1.0;}
float spectAt(vec2 ft){return texture(u_spectrogram,clamp(ft,0.,1.)).r;}
float bass(){return fftAt(0.05);}
float mid(){return fftAt(0.35);}
float high(){return fftAt(0.75);}
```

**Step 2: Verify all existing shaders still compile**

Run: `python -c "from engine.render import _load_scene_shader; from scenes import get_all_scenes; [print(f'{s} OK') for s in get_all_scenes()]"`

This is a syntax check only — actual compilation happens at runtime. The new uniforms won't cause errors because GLSL allows unused samplers.

**Step 3: Commit**

```
feat: add audio texture uniforms and helpers to shader header
```

---

### Task 2: Create and bind audio textures in render engine

**Files:**
- Modify: `engine/render.py`

**Step 1: Add audio texture creation after FBO setup (after line 191 `print(f"Quality: ...")`)**

Add a new section for audio texture initialization (before `def su(name, val):`):

```python
        # --- Audio textures (FFT, waveform, spectrogram) ---
        FFT_SIZE = 64
        WAVE_SIZE = 512
        SPECT_ROWS = 64

        audio_fft_tex = ctx.texture((FFT_SIZE, 1), 1, dtype='f1')
        audio_fft_tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
        audio_wave_tex = ctx.texture((WAVE_SIZE, 1), 1, dtype='f1')
        audio_wave_tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
        audio_spect_tex = ctx.texture((FFT_SIZE, SPECT_ROWS), 1, dtype='f1')
        audio_spect_tex.filter = (moderngl.LINEAR, moderngl.LINEAR)

        spect_buffer = np.zeros((SPECT_ROWS, FFT_SIZE), dtype=np.uint8)

        # Bind sampler uniforms for all programs
        for pname, p in progs.items():
            for uname, loc in [('u_fft', 1), ('u_wave', 2), ('u_spectrogram', 3)]:
                try:
                    p[uname].value = loc
                except KeyError:
                    pass
```

**Step 2: Add audio texture update in the render loop**

Add before `# Global uniforms` comment (before line `su('t', self.t)`):

```python
            # --- Update audio textures ---
            # Find first active FFT node for spectrum data
            fft_bands = None
            wave_buf = None
            active_audio_nodes = sd.get("audio_nodes", [])
            for anode in active_audio_nodes:
                if anode.get("type") == "fft" and fft_bands is None:
                    av = st.audio_node_values.get(anode["id"], {})
                    fft_bands = av.get("bands")
                if anode.get("input", "").startswith("device:") and wave_buf is None:
                    dev_idx = int(anode["input"].split(":")[1])
                    wave_buf = st.audio_buffers.get(dev_idx)

            # FFT texture
            if fft_bands and len(fft_bands) > 0:
                # Resample bands to FFT_SIZE using linear interpolation
                src = np.array(fft_bands, dtype=np.float32)
                x_new = np.linspace(0, len(src) - 1, FFT_SIZE)
                x_old = np.arange(len(src))
                resampled = np.interp(x_new, x_old, src)
                fft_data = np.clip(resampled * 255, 0, 255).astype(np.uint8)
                audio_fft_tex.write(fft_data.tobytes())

            # Waveform texture
            if wave_buf is not None and len(wave_buf) > 0:
                # Downsample to WAVE_SIZE
                indices = np.linspace(0, len(wave_buf) - 1, WAVE_SIZE).astype(int)
                samples = wave_buf[indices]
                # Map from [-1,1] to [0,255]
                wave_data = np.clip((samples * 0.5 + 0.5) * 255, 0, 255).astype(np.uint8)
                audio_wave_tex.write(wave_data.tobytes())

            # Spectrogram texture (scroll + new row)
            if fft_bands and len(fft_bands) > 0:
                # Shift rows up (oldest row disappears)
                spect_buffer[:-1] = spect_buffer[1:]
                # Write new row at bottom
                src = np.array(fft_bands, dtype=np.float32)
                x_new = np.linspace(0, len(src) - 1, FFT_SIZE)
                x_old = np.arange(len(src))
                resampled = np.interp(x_new, x_old, src)
                spect_buffer[-1] = np.clip(resampled * 255, 0, 255).astype(np.uint8)
                audio_spect_tex.write(spect_buffer.tobytes())
```

**Step 3: Bind textures before rendering**

Add before `fbo.use()` (the line `fbo.use()`):

```python
            audio_fft_tex.use(location=1)
            audio_wave_tex.use(location=2)
            audio_spect_tex.use(location=3)
```

**Step 4: Test by running the app**

Run: `python vj.py`
Expected: App starts without errors, existing scenes render normally. Audio textures are black (zeros) if no audio device connected.

**Step 5: Commit**

```
feat: add audio texture pipeline (FFT, waveform, spectrogram) to render engine
```

---

### Task 3: Create spectrum visualizer scene

**Files:**
- Create: `scenes/spectrum.py`
- Create: `shaders/spectrum.glsl`

**Step 1: Create scene definition**

`scenes/spectrum.py`:
```python
SCENE_DEF = {
    "name": "spectrum",
    "label": "Spectrum",
    "shader": "spectrum.glsl",
    "desat": 0.2,
    "params": {
        "bar_width":  {"value": 0.5, "min": 0.0, "max": 1.0, "label": "Bar Width",  "uniform": "u_p0"},
        "glow":       {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Glow",       "uniform": "u_p1"},
        "mirror":     {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Mirror",     "uniform": "u_p2"},
        "color_shift":{"value": 0.0, "min": 0.0, "max": 1.0, "label": "Color Shift","uniform": "u_p3"},
        "smoothing":  {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Smoothing",  "uniform": "u_p4"},
    },
    "triggers": {
        "bass_pulse": {"label": "Bass Pulse", "uniform": "u_t0"},
        "strobe":     {"label": "Strobe",     "uniform": "u_t1"},
    },
}
```

**Step 2: Create spectrum shader**

`shaders/spectrum.glsl`:
```glsl
// Spectrum visualizer — per-scene uniforms
uniform float u_p0, u_p1, u_p2, u_p3, u_p4; // bar_width, glow, mirror, color_shift, smoothing
uniform float u_t0, u_t1;                     // bass_pulse, strobe

vec3 freqColor(float f, float shift){
    // Rainbow: bass=red, mid=green, high=blue, with hue shift
    float h = f * 0.8 + shift;
    vec3 c = clamp(abs(mod(h * 6.0 + vec3(0, 4, 2), 6.0) - 3.0) - 1.0, 0.0, 1.0);
    return c;
}

vec3 sceneRender(vec2 uv){
    vec2 suv = uv;
    // Normalize uv to 0-1 range for bar placement
    float aspect = R.x / R.y;
    vec2 nuv = vec2(uv.x / aspect + 0.5, uv.y + 0.5);

    // Mirror mode: work with absolute y, render both halves
    float barY = nuv.y;
    if(u_p2 > 0.5){
        barY = abs(uv.y) * 2.0; // 0 at center, 1 at edges
    }

    // Number of bars (8 to 48 based on bar_width)
    float nBars = mix(8.0, 48.0, u_p0);
    float barIdx = floor(nuv.x * nBars);
    float barFrac = fract(nuv.x * nBars);
    float freq = (barIdx + 0.5) / nBars;

    // Get FFT value for this bar
    float val = fftAt(freq);

    // Bar shape
    float barGap = mix(0.3, 0.05, u_p0);
    float inBar = smoothstep(barGap, barGap + 0.05, barFrac) * smoothstep(barGap, barGap + 0.05, 1.0 - barFrac);
    float barH = val;
    float inHeight = step(barY, barH);

    // Color
    vec3 barColor = freqColor(freq, u_p3);
    barColor *= 0.6 + val * 0.8; // brighter when louder
    barColor += u_t0 * vec3(0.5, 0.1, 0.1) * bass(); // bass pulse tint

    // Glow effect: soft additive light above bar tops
    float glowDist = max(barY - barH, 0.0);
    float glowAmt = exp(-glowDist * (8.0 - u_p1 * 6.0)) * val * u_p1;
    vec3 glowCol = barColor * glowAmt;

    // Waveform line in the middle
    float wPos = nuv.x;
    float wVal = waveAt(wPos) * 0.15;
    float wCenter = u_p2 > 0.5 ? 0.0 : 0.5;
    float wY = uv.y - wCenter;
    float wLine = exp(-abs(wY - wVal) * R.y * 0.15) * 0.3;
    vec3 wCol = vec3(0.5, 0.7, 1.0) * wLine;

    // Combine
    vec3 col = vec3(0.01, 0.01, 0.02); // dark background
    col += barColor * inBar * inHeight;
    col += glowCol;
    col += wCol;

    // Strobe
    col += u_t1 * 0.8;

    // Bass pulse screen shake is handled by the global quake, but add brightness
    col *= 1.0 + u_t0 * 0.3;

    return col;
}
```

**Step 3: Test by running the app and switching to spectrum scene**

Run: `python vj.py`
Switch to "spectrum" scene in web UI. Verify bars appear (black if no audio). If audio device + FFT node is set up, bars should react.

**Step 4: Commit**

```
feat: add spectrum visualizer scene
```

---

### Task 4: Create audio landscape scene

**Files:**
- Create: `scenes/audio_landscape.py`
- Create: `shaders/audio_landscape.glsl`

**Step 1: Create scene definition**

`scenes/audio_landscape.py`:
```python
SCENE_DEF = {
    "name": "audio_landscape",
    "label": "Audio Landscape",
    "shader": "audio_landscape.glsl",
    "desat": 0.4,
    "params": {
        "terrain_h":  {"value": 0.5, "min": 0.0, "max": 1.0, "label": "Terrain Height", "uniform": "u_p0"},
        "fly_speed":  {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Fly Speed",      "uniform": "u_p1"},
        "color_mode": {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Color Mode",     "uniform": "u_p2"},
        "cam_height": {"value": 0.5, "min": 0.0, "max": 1.0, "label": "Camera Height",  "uniform": "u_p3"},
        "glow_amt":   {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Glow",           "uniform": "u_p4"},
    },
    "triggers": {
        "flash_beat": {"label": "Beat Flash", "uniform": "u_t0"},
        "invert":     {"label": "Invert",     "uniform": "u_t1"},
    },
}
```

**Step 2: Create audio landscape shader**

`shaders/audio_landscape.glsl`:
```glsl
// Audio Landscape — per-scene uniforms
uniform float u_p0, u_p1, u_p2, u_p3, u_p4; // terrain_h, fly_speed, color_mode, cam_height, glow_amt
uniform float u_t0, u_t1;                     // flash_beat, invert

float terrainAt(vec2 p){
    // Sample spectrogram: x = frequency, y = time offset
    float freq = clamp(p.x * 0.5 + 0.5, 0.0, 1.0);  // map x to 0-1
    float timeOff = clamp(1.0 - p.y * 0.02, 0.0, 1.0); // closer = newer
    float h = spectAt(vec2(freq, timeOff));
    // Add some noise for organic feel
    h += nse(p * 2.0) * 0.1;
    return h * u_p0 * 3.0;
}

vec3 terrainColor(float h, float freq, float mode){
    // Heat mode (0.0): black -> red -> yellow -> white
    vec3 heat = mix(vec3(0.0), vec3(1.0, 0.2, 0.0), smoothstep(0.0, 0.3, h));
    heat = mix(heat, vec3(1.0, 0.8, 0.0), smoothstep(0.3, 0.6, h));
    heat = mix(heat, vec3(1.0), smoothstep(0.6, 1.0, h));

    // Neon mode (0.5): frequency-based rainbow
    float hue = freq + h * 0.3;
    vec3 neon = clamp(abs(mod(hue * 6.0 + vec3(0, 4, 2), 6.0) - 3.0) - 1.0, 0.0, 1.0);
    neon *= 0.5 + h * 1.5;

    // Mono mode (1.0): white/blue
    vec3 mono = mix(vec3(0.0, 0.05, 0.1), vec3(0.7, 0.8, 1.0), h);

    // Blend based on mode
    vec3 col = mix(heat, neon, smoothstep(0.0, 0.5, mode));
    col = mix(col, mono, smoothstep(0.5, 1.0, mode));
    return col;
}

vec3 sceneRender(vec2 uv){
    float flyT = t * (0.1 + u_p1 * 0.5);

    // Camera setup — flying over terrain
    float camH = 1.5 + u_p3 * 3.0 + bass() * 0.5;
    vec3 ro = vec3(0.0, camH, flyT);
    vec3 ta = vec3(0.0, camH * 0.3, flyT + 5.0);

    vec3 fwd = normalize(ta - ro);
    vec3 right = normalize(cross(fwd, vec3(0, 1, 0)));
    vec3 up = cross(right, fwd);
    float zmF = 0.8 + zm * 1.0;
    vec3 rd = normalize(fwd * zmF + uv.x * right + uv.y * up);

    // Raymarching over terrain grid
    vec3 col = vec3(0.01, 0.01, 0.03); // sky
    float dist = 0.0;
    bool hit = false;
    vec3 hitP = vec3(0.0);

    // Stepped terrain march (faster than SDF)
    for(int i = 0; i < 80; i++){
        vec3 p = ro + rd * dist;
        float h = terrainAt(p.xz);
        if(p.y < h){
            hit = true;
            hitP = p;
            break;
        }
        dist += max(0.05, (p.y - h) * 0.5);
        if(dist > 40.0) break;
    }

    if(hit){
        // Compute normal via central differences
        vec2 e = vec2(0.05, 0.0);
        float hc = terrainAt(hitP.xz);
        vec3 n = normalize(vec3(
            terrainAt(hitP.xz + e.xy) - terrainAt(hitP.xz - e.xy),
            2.0 * e.x,
            terrainAt(hitP.xz + e.yx) - terrainAt(hitP.xz - e.yx)
        ));

        float freq = clamp(hitP.x * 0.5 + 0.5, 0.0, 1.0);
        vec3 tCol = terrainColor(hc / max(u_p0 * 3.0, 0.01), freq, u_p2);

        // Simple directional lighting
        vec3 lDir = normalize(vec3(0.3, 0.8, -0.2));
        float diff = max(dot(n, lDir), 0.0) * 0.6 + 0.3;
        col = tCol * diff;

        // Edge glow (based on steepness)
        float steepness = 1.0 - n.y;
        col += tCol * steepness * u_p4 * 0.5;

        // Distance fog
        float fogD = 1.0 - exp(-dist * (0.03 + fogA * 0.04));
        col = mix(col, vec3(0.01, 0.01, 0.03), fogD);
    }

    // Waveform line at horizon
    float horizY = (ta.y - ro.y) / (rd.y + 0.001) * rd.y + uv.y;
    float wVal = waveAt(uv.x * 0.5 + 0.5) * 0.1;
    float wLine = exp(-abs(uv.y - 0.1 - wVal) * R.y * 0.08) * 0.15;
    col += vec3(0.3, 0.5, 1.0) * wLine;

    // Beat flash
    col += u_t0 * 0.4 * vec3(1.0, 0.8, 0.6);

    // Bass-reactive ambient glow
    col += vec3(0.1, 0.02, 0.0) * bass() * u_p4;

    // Invert
    if(u_t1 > 0.01) col = mix(col, 1.0 - col, u_t1);

    col *= 1.0 + pulse * 0.3;
    return col;
}
```

**Step 3: Test by running the app and switching to audio_landscape scene**

Run: `python vj.py`
Switch to "Audio Landscape" in web UI. Verify terrain renders (flat if no audio). With audio + FFT node, terrain should react to frequencies.

**Step 4: Commit**

```
feat: add audio landscape terrain scene
```

---

### Task 5: Handle waveform data availability in render engine

**Files:**
- Modify: `engine/render.py`

The waveform texture needs raw audio data from `st.audio_buffers` which is keyed by device index. We also need to handle the case where no audio device has a ring buffer but the AudioEngine stores data differently.

**Step 1: Add fallback for waveform source**

In the audio texture update section (Task 2), improve the wave_buf resolution to also check `st.audio_buffers` directly (not just via audio nodes):

```python
            # If no wave_buf found from nodes, try first active audio device directly
            if wave_buf is None:
                for dev_cfg in config.get("audio_devices", []):
                    dev_idx = dev_cfg["index"]
                    if dev_idx in st.audio_buffers:
                        wave_buf = st.audio_buffers[dev_idx]
                        break
```

Note: `st.audio_buffers` may not be populated since `AudioEngine` uses ring buffers internally. Check if `_get_latest_buffer` stores to `st.audio_buffers`.

**Step 2: Check audio engine stores device buffers for render access**

Read `engine/audio.py` around the device processing to see if `st.audio_buffers` gets populated. If not, add a line in `_process_frame` that stores the latest buffer.

In `engine/audio.py`, in `_process_frame`, after getting the device buffer (line ~225), add:
```python
                st.audio_buffers[dev_idx] = buf
```

This ensures the render engine always has access to the latest raw audio for the waveform texture.

**Step 3: Test**

Run: `python vj.py` with an audio device. Verify waveform texture shows in spectrum scene.

**Step 4: Commit**

```
fix: ensure raw audio buffer is available for waveform texture
```

---

### Summary of changes

| File | Action |
|------|--------|
| `shaders/_header.glsl` | Add `u_fft`, `u_wave`, `u_spectrogram` uniforms + helper functions |
| `engine/render.py` | Create textures, update each frame, bind before render |
| `engine/audio.py` | Store raw buffer in `st.audio_buffers` for waveform access |
| `scenes/spectrum.py` | New scene definition |
| `shaders/spectrum.glsl` | New spectrum visualizer shader |
| `scenes/audio_landscape.py` | New scene definition |
| `shaders/audio_landscape.glsl` | New audio landscape shader |
