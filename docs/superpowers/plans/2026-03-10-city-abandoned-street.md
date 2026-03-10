# City Abandoned Street Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the city scene with a first-person post-apocalyptic abandoned street featuring audio-reactive flickering streetlamps and a distant humanoid silhouette.

**Architecture:** Complete rewrite of `scenes/city.py` (SCENE_DEF with 8 params + 5 triggers) and `shaders/city.glsl` (SDF raymarched street scene). The shader uses the existing header's `bass()`, `mid()`, `high()` audio functions, `pulse`/`flash`/`quake` globals, and utility functions (`hash`, `nse`, `fbm`, `rot`, `sdBox`, `sdSph`). Scene auto-discovery in `scenes/__init__.py` handles registration — no changes needed there.

**Tech Stack:** GLSL 330 (fragment shader), Python (scene definition dict)

**Spec:** `docs/superpowers/specs/2026-03-10-city-abandoned-street-design.md`

---

## Chunk 1: Scene Definition + Shader

### Task 1: Rewrite scene definition

**Files:**
- Modify: `scenes/city.py` (complete rewrite)

- [ ] **Step 1: Rewrite `scenes/city.py`**

Replace entire file with new SCENE_DEF:

```python
SCENE_DEF = {
    "name": "city",
    "label": "City",
    "shader": "city.glsl",
    "desat": 0.7,
    "params": {
        "approach":   {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Approach",    "uniform": "u_p0"},
        "lampglow":   {"value": 0.5, "min": 0.0, "max": 1.0, "label": "Lamp Glow",   "uniform": "u_p1"},
        "streetfog":  {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Fog",         "uniform": "u_p2"},
        "figure":     {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Figure",      "uniform": "u_p3"},
        "wavepos":    {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Wave Pos",    "uniform": "u_p4"},
        "wavewidth":  {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Wave Width",  "uniform": "u_p5"},
        "decay":      {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Decay",       "uniform": "u_p6"},
        "sway":       {"value": 0.2, "min": 0.0, "max": 1.0, "label": "Sway",        "uniform": "u_p7"},
    },
    "triggers": {
        "blackout":     {"label": "Blackout",      "uniform": "u_t0"},
        "lightning":    {"label": "Lightning",      "uniform": "u_t1"},
        "figuremove":   {"label": "Figure Move",    "uniform": "u_t2"},
        "wavetrig":     {"label": "Wave Trigger",   "uniform": "u_t3"},
        "flickerburst": {"label": "Flicker Burst",  "uniform": "u_t4"},
    },
}
```

- [ ] **Step 2: Commit scene definition**

```bash
git add scenes/city.py
git commit -m "feat(city): rewrite scene def for abandoned street"
```

### Task 2: Write the abandoned street shader

**Files:**
- Modify: `shaders/city.glsl` (complete rewrite)

**Context:** The shader is sandwiched between `_header.glsl` (provides `t`, `fogA`, `zm`, `grn`, `pulse`, `flash`, `quake`, `tear`, `corrupt`, `displace`, `noi`, `R`, `u_fft`, `u_wave`, `u_spectrogram`, utility functions `hash`, `nse`, `fbm`, `rot`, `sdBox`, `sdSph`, audio helpers `bass()`, `mid()`, `high()`, `fftAt()`, `waveAt()`) and `_footer.glsl` (provides `main()`, post-processing, reads `sceneRender(uv)`). The scene shader must define `vec3 sceneRender(vec2 uv)`.

- [ ] **Step 1: Write shader — uniform declarations + SDF building blocks**

Top of `shaders/city.glsl`:

```glsl
// Abandoned street — post-apocalyptic first-person scene
// approach, lampglow, fog, figure, wavepos, wavewidth, decay, sway
uniform float u_p0, u_p1, u_p2, u_p3, u_p4, u_p5, u_p6, u_p7;
// blackout, lightning, figuremove, wavetrig, flickerburst
uniform float u_t0, u_t1, u_t2, u_t3, u_t4;
```

SDF functions needed:
- `streetMap(vec3 p)` — ground plane + buildings + lamp posts + silhouette
- `streetNormal(vec3 p)` — central differences normal
- Helper: `sdCylinder(vec3 p, float r, float h)` — for lamp posts and figure legs
- Helper: `lampBrightness(int lampIndex, float totalLamps, ...)` — per-lamp brightness calculation combining audio, wave, blackout

- [ ] **Step 2: Write shader — SDF scene map**

The street layout:
- Ground at y=0, street along Z axis
- Buildings: boxes at x < -streetWidth and x > streetWidth, varying height via hash
- Lamp posts: thin cylinders at regular Z intervals on both sides (x = +/-streetEdge), sphere on top
- Silhouette: at far Z, position shifts with approach param

```glsl
// Street geometry constants
const float STREET_W = 3.0;      // half-width of street
const float BUILDING_DEPTH = 4.0; // building depth from street edge
const float LAMP_SPACING = 8.0;   // distance between lamps along Z
const float LAMP_HEIGHT = 3.5;    // lamp post height
const float LAMP_RADIUS = 0.06;   // post thickness
const float LAMP_BULB_R = 0.15;   // bulb sphere radius
const int   NUM_LAMPS = 12;       // lamps per side

float sdCylY(vec3 p, float r, float h) {
    float dy = abs(p.y) - h;
    float dx = length(p.xz) - r;
    return min(max(dx, dy), 0.0) + length(max(vec2(dx, dy), 0.0));
}

float buildingHeight(vec2 id) {
    return 4.0 + hash(id) * 12.0;
}

float streetMap(vec3 p, float approach, float figureVis, float sway, float decay) {
    float d = p.y; // ground plane

    // Buildings — both sides
    for (int side = -1; side <= 1; side += 2) {
        float sx = float(side);
        float bx = p.x - sx * (STREET_W + BUILDING_DEPTH * 0.5);
        float cellZ = LAMP_SPACING;
        float iz = floor(p.z / cellZ);
        float lz = mod(p.z, cellZ) - cellZ * 0.5;
        vec2 bid = vec2(float(side), iz);
        float bh = buildingHeight(bid);
        // Decay: some buildings partially collapsed
        bh *= 1.0 - decay * 0.4 * step(0.6, hash(bid + 99.0));
        float bw = BUILDING_DEPTH * 0.45;
        d = min(d, sdBox(vec3(bx, p.y - bh * 0.5, lz), vec3(bw, bh * 0.5, cellZ * 0.4)));
    }

    // Lamp posts — both sides
    for (int i = 0; i < NUM_LAMPS; i++) {
        float fi = float(i);
        float lz = fi * LAMP_SPACING + LAMP_SPACING * 0.5;
        for (int side = -1; side <= 1; side += 2) {
            float lx = float(side) * STREET_W * 0.85;
            vec3 lp = p - vec3(lx, 0.0, lz);
            // Post
            float post = sdCylY(lp - vec3(0, LAMP_HEIGHT * 0.5, 0), LAMP_RADIUS, LAMP_HEIGHT * 0.5);
            // Bulb
            float bulb = sdSph(lp - vec3(0, LAMP_HEIGHT, 0), LAMP_BULB_R);
            d = min(d, min(post, bulb));
        }
    }

    // Silhouette — humanoid figure at far end
    if (figureVis > 0.01) {
        float figZ = LAMP_SPACING * float(NUM_LAMPS) + 5.0 - approach * LAMP_SPACING * float(NUM_LAMPS) * 0.6;
        float swayX = sin(t * 0.3) * sway * 0.5;
        float swayY = sin(t * 0.2 + 1.0) * sway * 0.15;
        vec3 fp = p - vec3(swayX, 0.0, figZ);
        // Head
        float head = sdSph(fp - vec3(0, 3.8 + swayY, 0), 0.35);
        // Torso
        float torso = sdBox(fp - vec3(0, 2.5, 0), vec3(0.5, 1.0, 0.25));
        // Legs
        float legL = sdCylY(fp - vec3(-0.2, 0.8, 0), 0.12, 0.8);
        float legR = sdCylY(fp - vec3(0.2, 0.8, 0), 0.12, 0.8);
        float fig = min(head, min(torso, min(legL, legR)));
        d = min(d, fig);
    }

    return d;
}
```

- [ ] **Step 3: Write shader — normal calculation**

```glsl
vec3 streetNormal(vec3 p, float approach, float figureVis, float sway, float decay) {
    float e = 0.002;
    float d = streetMap(p, approach, figureVis, sway, decay);
    return normalize(vec3(
        streetMap(p + vec3(e,0,0), approach, figureVis, sway, decay) - d,
        streetMap(p + vec3(0,e,0), approach, figureVis, sway, decay) - d,
        streetMap(p + vec3(0,0,e), approach, figureVis, sway, decay) - d
    ));
}
```

- [ ] **Step 4: Write shader — lamp brightness system**

```glsl
float lampBrightness(int idx, float wavePos, float waveWidth, float lampGlow,
                     float blackout, float waveTrig, float flickerBurst) {
    float fi = float(idx);
    float norm = fi / float(NUM_LAMPS); // 0..1 along street

    // Base flicker — per-lamp random timing
    float flickBase = hash(vec2(fi, floor(t * 3.0 + fi * 7.0)));
    float flick = smoothstep(0.4, 0.6, flickBase);

    // Audio reactivity — bass drives lamp brightness
    float audio = bass() * 1.5 + mid() * 0.3;

    // Wave mask — manual position + triggered animation
    float waveCenter = wavePos + waveTrig * t * 0.8; // trigger animates position
    float waveMask = 1.0 - smoothstep(0.0, max(waveWidth, 0.05), abs(norm - fract(waveCenter)));

    // Flicker burst — all lamps go wild
    float burst = flickerBurst * step(0.3, hash(vec2(fi, floor(t * 12.0))));

    // Combine
    float brightness = lampGlow * (flick * 0.5 + audio * 0.5 + burst) * max(waveMask, 0.15);

    // Blackout kills everything
    brightness *= (1.0 - blackout);

    return clamp(brightness, 0.0, 1.0);
}
```

- [ ] **Step 5: Write shader — sceneRender function**

```glsl
vec3 sceneRender(vec2 uv) {
    float approach    = u_p0;
    float lampGlow    = u_p1;
    float fogDensity  = u_p2;
    float figureVis   = u_p3;
    float wavePos     = u_p4;
    float waveWidth   = u_p5;
    float decay       = u_p6;
    float sway        = u_p7;

    float blackout     = u_t0;
    float lightning    = u_t1;
    float figureMove   = u_t2;
    float waveTrig     = u_t3;
    float flickerBurst = u_t4;

    // Figure move trigger adds to approach
    float effApproach = clamp(approach + figureMove * 0.3, 0.0, 1.0);

    // Camera — first person, walking height, looking down street
    float camZ = 2.0;
    float camY = 1.6 + quake * 0.5 * sin(t * 30.0);
    vec3 ro = vec3(0.0, camY, camZ);

    // Look target shifts with approach
    float lookZ = 50.0 + effApproach * 40.0;
    vec3 ta = vec3(0.0, 2.0, lookZ);

    float fov = 0.8 + zm * 0.5;
    vec3 fwd = normalize(ta - ro);
    vec3 right = normalize(cross(fwd, vec3(0, 1, 0)));
    vec3 up = cross(right, fwd);
    vec3 rd = normalize(fwd * fov + uv.x * right + uv.y * up);

    // Dark sky
    vec3 skyCol = vec3(0.005, 0.005, 0.008);
    // Faint ominous glow on horizon behind figure
    float horizGlow = exp(-abs(rd.y) * 8.0) * figureVis * 0.15;
    skyCol += vec3(0.08, 0.02, 0.01) * horizGlow;

    // Raymarch
    float totalDist = 0.0;
    float marchDist;
    bool hit = false;

    for (int i = 0; i < 80; i++) {
        vec3 p = ro + rd * totalDist;
        marchDist = streetMap(p, effApproach, figureVis, sway, decay);
        if (marchDist < 0.005) { hit = true; break; }
        if (totalDist > 120.0) break;
        totalDist += marchDist * 0.8;
    }

    vec3 col = skyCol;

    if (hit) {
        vec3 p = ro + rd * totalDist;
        vec3 n = streetNormal(p, effApproach, figureVis, sway, decay);

        // Determine what we hit — figure vs environment
        float figZ = LAMP_SPACING * float(NUM_LAMPS) + 5.0 - effApproach * LAMP_SPACING * float(NUM_LAMPS) * 0.6;
        bool isFigure = (figureVis > 0.01) && (abs(p.z - figZ) < 3.0) && (p.y > 0.3) && (abs(p.x) < 1.5);

        if (isFigure) {
            // Silhouette — very dark, absorbs light
            col = vec3(0.005);
            // Faint red rim light from behind
            float rim = pow(1.0 - max(dot(n, normalize(ro - p)), 0.0), 3.0);
            col += vec3(0.06, 0.01, 0.005) * rim * figureVis;
        } else {
            // Base dark material
            float isGround = 1.0 - step(0.1, p.y) * step(0.5, abs(n.y));
            vec3 matCol = mix(vec3(0.02, 0.02, 0.025), vec3(0.015), isGround);

            // Ambient + directional
            float amb = 0.02;
            vec3 lDir = normalize(vec3(0.3, 0.8, 0.2));
            float diff = max(dot(n, lDir), 0.0) * 0.05;
            col = matCol * (amb + diff);

            // Ground cracks / asphalt texture
            if (p.y < 0.05) {
                float crack = nse(p.xz * 3.0) * nse(p.xz * 7.0 + 3.0);
                col -= vec3(0.008) * smoothstep(0.15, 0.3, crack) * decay;
                // Road markings (faded)
                float centerLine = smoothstep(0.08, 0.0, abs(p.x));
                col += vec3(0.02, 0.02, 0.01) * centerLine * (1.0 - decay * 0.8);
            }

            // Building windows — dark, some faintly cracked/glowing
            if (abs(n.x) > 0.5 && p.y > 0.5) {
                vec2 wUV = vec2(p.z, p.y);
                vec2 wGrid = fract(wUV * vec2(0.8, 1.2));
                vec2 wID = floor(wUV * vec2(0.8, 1.2));
                float winShape = smoothstep(0.1, 0.2, wGrid.x) * (1.0 - smoothstep(0.8, 0.9, wGrid.x))
                               * smoothstep(0.1, 0.2, wGrid.y) * (1.0 - smoothstep(0.8, 0.9, wGrid.y));
                // Most windows dark, very rare faint glow
                float winOn = step(0.96, hash(wID + 13.0)) * 0.08;
                col += vec3(0.3, 0.25, 0.15) * winShape * winOn;
            }

            // Lamp light contribution — each lamp casts a pool of light
            for (int i = 0; i < NUM_LAMPS; i++) {
                float bright = lampBrightness(i, wavePos, waveWidth, lampGlow,
                                              blackout, waveTrig, flickerBurst);
                if (bright < 0.01) continue;
                float lz = float(i) * LAMP_SPACING + LAMP_SPACING * 0.5;
                for (int side = -1; side <= 1; side += 2) {
                    float lx = float(side) * STREET_W * 0.85;
                    vec3 lampPos = vec3(lx, LAMP_HEIGHT, lz);
                    vec3 toLight = lampPos - p;
                    float dist = length(toLight);
                    float atten = 1.0 / (1.0 + dist * dist * 0.08);
                    float ndotl = max(dot(n, normalize(toLight)), 0.0);
                    // Warm sodium lamp color
                    vec3 lampCol = vec3(0.8, 0.5, 0.15);
                    col += lampCol * bright * atten * ndotl * 1.5;
                }
            }

            // Lightning flash — illuminates everything briefly
            if (lightning > 0.01) {
                col += vec3(0.15, 0.15, 0.18) * lightning * max(dot(n, vec3(0, 1, 0)), 0.0);
                col += vec3(0.05) * lightning;
            }
        }

        // Fog
        float fogF = 1.0 - exp(-totalDist * totalDist * 0.0003 * (1.0 + fogDensity * 6.0));
        // Lightning temporarily cuts fog
        fogF *= (1.0 - lightning * 0.5);
        col = mix(col, skyCol, fogF);
    }

    // Lamp glow halos (additive, in screen space, after fog)
    for (int i = 0; i < NUM_LAMPS; i++) {
        float bright = lampBrightness(i, wavePos, waveWidth, lampGlow,
                                      blackout, waveTrig, flickerBurst);
        if (bright < 0.01) continue;
        float lz = float(i) * LAMP_SPACING + LAMP_SPACING * 0.5;
        for (int side = -1; side <= 1; side += 2) {
            float lx = float(side) * STREET_W * 0.85;
            vec3 lampPos = vec3(lx, LAMP_HEIGHT, lz);
            // Project lamp into view space
            vec3 v = lampPos - ro;
            float tRay = dot(v, rd);
            if (tRay < 0.0) continue;
            float perpDist = length(v - rd * tRay);
            // Distance attenuation for glow
            float distAtten = 1.0 / (1.0 + tRay * tRay * 0.01);
            float halo = exp(-perpDist * perpDist * 8.0) * bright * distAtten;
            float fogHalo = exp(-tRay * 0.02 * (1.0 + fogDensity * 3.0));
            col += vec3(0.8, 0.5, 0.15) * halo * fogHalo * 0.6;
        }
    }

    // Lightning sky flash
    col += vec3(0.08, 0.08, 0.1) * lightning;

    // Global effects
    col += flash * 0.15;
    col *= 1.0 + pulse * 0.2;

    return col;
}
```

- [ ] **Step 6: Assemble the full shader file and save**

Combine all the above into `shaders/city.glsl` — uniforms, constants, helpers, SDF, normal, lamp brightness, sceneRender.

- [ ] **Step 7: Run the application to visually verify**

```bash
python vj.py
```

Expected: Application starts, city scene shows an abandoned street with flickering lamps and a distant silhouette. Switch to city scene in web UI, verify:
- Lamps flicker
- Fog param works
- Approach zooms toward figure
- Wave pos/trigger sweeps lamps
- Blackout kills lights
- Lightning illuminates scene

- [ ] **Step 8: Commit shader**

```bash
git add shaders/city.glsl
git commit -m "feat(city): abandoned street shader with lamps, figure, and fog"
```

### Task 3: Iterate and tune

- [ ] **Step 1: Visual tuning pass**

Run the app and adjust:
- Lamp brightness levels and audio sensitivity
- Fog density range
- Silhouette visibility and sway amounts
- Wave animation speed
- Building proportions

Fix any shader compilation errors.

- [ ] **Step 2: Final commit**

```bash
git add scenes/city.py shaders/city.glsl
git commit -m "fix(city): visual tuning for abandoned street scene"
```
