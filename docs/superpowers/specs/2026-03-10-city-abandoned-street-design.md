# City Scene Redesign: Abandoned Street

## Overview

Replace the current city flyover scene with a first-person view of an abandoned post-apocalyptic street. Flickering streetlamps line the road, reacting to audio input and MIDI control. A disturbing humanoid silhouette stands at the far end, approachable via zoom parameter.

## Visual Description

- **Perspective:** Ground-level first-person, looking down a straight street
- **Environment:** Cracked asphalt, derelict buildings on both sides (dark windows, crumbling facades), heavy fog
- **Streetlamps:** Row of lamps along both sides of the street, extending into the distance. Audio-reactive flickering (bass = flashes). Controllable wave of light sweeping from near to far.
- **Silhouette:** Large, vague humanoid figure at the end of the street. Visible as dark outline against faint backlight. Subtle sway animation. Never fully sharp — always unsettling and ambiguous.
- **Atmosphere:** Desaturated, foggy, oppressive. Lightning trigger briefly illuminates everything.

## Parameters (continuous, MIDI CC)

| Uniform | Name       | Range | Description                                      |
|---------|------------|-------|--------------------------------------------------|
| u_p0    | Approach   | 0-1   | Camera distance to silhouette (0=far, 1=close)   |
| u_p1    | Lamp Glow  | 0-1   | Base brightness of streetlamps                    |
| u_p2    | Fog        | 0-1   | Fog density                                       |
| u_p3    | Figure     | 0-1   | Silhouette visibility/intensity                   |
| u_p4    | Wave Pos   | 0-1   | Manual position of light wave along street        |
| u_p5    | Wave Width | 0-1   | Width of the light wave (how many lamps at once)  |
| u_p6    | Decay      | 0-1   | Environmental decay level (broken-ness)           |
| u_p7    | Sway       | 0-1   | How much the silhouette moves/sways               |

## Triggers (impulse, MIDI note)

| Uniform | Name          | Description                                    |
|---------|---------------|------------------------------------------------|
| u_t0    | Blackout      | All lamps go dark instantly                    |
| u_t1    | Lightning     | Flash illuminates entire street + silhouette   |
| u_t2    | Figure Move   | Silhouette lurches/shifts closer               |
| u_t3    | Wave Trigger  | Animated light wave sweeps near-to-far         |
| u_t4    | Flicker Burst | All lamps flicker wildly                       |

## Shader Architecture

### Scene SDF (`cityMap`)
- Ground plane (cracked asphalt via noise)
- Buildings on both sides as elongated boxes with window grid cutouts
- Lamp posts: thin cylinder + sphere on top, positioned at regular intervals along Z axis
- Silhouette: simple humanoid SDF (sphere head + box torso + cylinder legs) at street end

### Lamp System
Each lamp at position `z_i` along the street:
- `base_flicker = hash(lamp_id + time)` — random per-lamp flicker
- `audio_mod = bass() * lamp_glow` — audio reactivity
- `wave_mask = smoothstep(wave_pos - wave_width, wave_pos, normalized_z)` — wave control
- `blackout_mask = 1.0 - u_t0` — blackout trigger
- `final_brightness = base_flicker * audio_mod * wave_mask * blackout_mask`
- Wave trigger (u_t3): when fired, animates wave_pos internally from 0 to 1

### Silhouette
- Position: far end of street, Z offset controlled by `approach` param
- SDF: head sphere + torso box + leg cylinders, unioned
- Sway: sinusoidal offset on X/Y, amplitude controlled by `sway` param
- Figure Move trigger: adds sudden Z displacement toward camera
- Rendered darker than surroundings, with faint backlight glow

### Fog
- Exponential fog: `mix(col, fogColor, 1.0 - exp(-dist * fog_density))`
- Fog density driven by `u_p2` parameter
- Fog color: very dark blue-grey

### Lightning (u_t1)
- Brief white flash added to all surfaces
- Temporarily reduces fog (reveals more of the street)
- Makes silhouette sharply visible for an instant

## Files Changed

- `scenes/city.py` — complete rewrite of SCENE_DEF
- `shaders/city.glsl` — complete rewrite of shader

## Audio Integration

Shader uses `bass()`, `mid()`, `high()` from header for lamp reactivity. Requires `shader_fft_source` to be configured in MIDI routing for the scene.
