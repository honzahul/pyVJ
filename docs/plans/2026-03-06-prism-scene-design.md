# Prism Scene Design

## Concept
3D polyhedron (icosahedron) rendered through a kaleidoscopic mirror system. Corrupted sacred geometry — clean shapes that break apart, glitch, and fragment.

## Shader Technique
- SDF raymarching for polyhedron (icosahedron base, morphable to dodecahedron/octahedron)
- UV-space kaleidoscope via angular repetition (`atan(uv.y, uv.x)` modulo segments)
- Post-process fracturing and chromatic aberration
- Wireframe rendering via edge detection on SDF

## Params (u_p0–u_p9)
| Uniform | Key | Label | Range | Default | Description |
|---------|-----|-------|-------|---------|-------------|
| u_p0 | segments | Segments | 0–1 (maps to 2–16) | 0.3 | Kaleidoscope segment count |
| u_p1 | krot | K-Rotate | 0–1 | 0.0 | Kaleidoscope rotation |
| u_p2 | deform | Deform | 0–1 | 0.0 | Noise deformation of polyhedron |
| u_p3 | mirror | Mirror | 0–1 | 0.5 | Mirror intensity |
| u_p4 | fracture | Fracture | 0–1 | 0.0 | Geometry fracturing/breaking |
| u_p5 | hue | Hue | 0–1 | 0.0 | Color hue shift |
| u_p6 | wireframe | Wire Mix | 0–1 | 0.0 | Solid to wireframe mix |
| u_p7 | pzoom | P-Zoom | 0–1 | 0.5 | Zoom on polyhedron |
| u_p8 | spin | Spin | 0–1 | 0.3 | Body rotation speed |
| u_p9 | chromatic | Chromatic | 0–1 | 0.0 | Chromatic aberration |

## Triggers (u_t0–u_t5)
| Uniform | Key | Label | Description |
|---------|-----|-------|-------------|
| u_t0 | shatter | Shatter | Explosion — pieces fly apart |
| u_t1 | flip | Mirror Flip | Invert mirror axes |
| u_t2 | gburst | Glitch Burst | Sudden intense glitch |
| u_t3 | morph | Morph | Shape transition (icosa→dodeca→octa) |
| u_t4 | invert | Invert | Color inversion |
| u_t5 | strobe | Strobe | Rapid geometry flashing |

## Files
- `scenes/prism.py` — SCENE_DEF dict
- `shaders/prism.glsl` — fragment shader defining `vec3 sceneRender(vec2 uv)`

## Audio Integration
No hardcoded audio reactivity. All audio control goes through the routing diagram (same as blob scene). User maps FFT/wave/envelope/LFO outputs to params and triggers as desired.
