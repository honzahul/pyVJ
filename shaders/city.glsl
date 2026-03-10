// Abandoned street — post-apocalyptic first-person scene
// approach, lampglow, fog, figure, wavepos, wavewidth, decay, sway
uniform float u_p0, u_p1, u_p2, u_p3, u_p4, u_p5, u_p6, u_p7;
// blackout, lightning, figuremove, wavetrig, flickerburst
uniform float u_t0, u_t1, u_t2, u_t3, u_t4;

// Street geometry constants
const float STREET_W = 3.0;
const float BUILDING_DEPTH = 4.0;
const float LAMP_SPACING = 8.0;
const float LAMP_HEIGHT = 3.5;
const float LAMP_RADIUS = 0.06;
const float LAMP_BULB_R = 0.15;
const int   NUM_LAMPS = 12;

// ---- SDF helpers ----

float sdCylY(vec3 p, float r, float h) {
    float dy = abs(p.y) - h;
    float dx = length(p.xz) - r;
    return min(max(dx, dy), 0.0) + length(max(vec2(dx, dy), 0.0));
}

float buildingHeight(vec2 id) {
    return 4.0 + hash(id) * 12.0;
}

// ---- Scene SDF ----

float streetMap(vec3 p, float approach, float figureVis, float swayAmt, float decay) {
    float d = p.y; // ground plane

    // Buildings on both sides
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

    // Lamp posts on both sides
    for (int i = 0; i < NUM_LAMPS; i++) {
        float fi = float(i);
        float lz = fi * LAMP_SPACING + LAMP_SPACING * 0.5;
        for (int side = -1; side <= 1; side += 2) {
            float lx = float(side) * STREET_W * 0.85;
            vec3 lp = p - vec3(lx, 0.0, lz);
            float post = sdCylY(lp - vec3(0, LAMP_HEIGHT * 0.5, 0), LAMP_RADIUS, LAMP_HEIGHT * 0.5);
            float bulb = sdSph(lp - vec3(0, LAMP_HEIGHT, 0), LAMP_BULB_R);
            d = min(d, min(post, bulb));
        }
    }

    // Humanoid silhouette at far end
    if (figureVis > 0.01) {
        float figZ = LAMP_SPACING * float(NUM_LAMPS) + 5.0
                   - approach * LAMP_SPACING * float(NUM_LAMPS) * 0.6;
        float swX = sin(t * 0.3) * swayAmt * 0.5;
        float swY = sin(t * 0.2 + 1.0) * swayAmt * 0.15;
        vec3 fp = p - vec3(swX, 0.0, figZ);
        float head  = sdSph(fp - vec3(0, 3.8 + swY, 0), 0.35);
        float torso = sdBox(fp - vec3(0, 2.5, 0), vec3(0.5, 1.0, 0.25));
        float legL  = sdCylY(fp - vec3(-0.2, 0.8, 0), 0.12, 0.8);
        float legR  = sdCylY(fp - vec3( 0.2, 0.8, 0), 0.12, 0.8);
        float fig = min(head, min(torso, min(legL, legR)));
        d = min(d, fig);
    }

    return d;
}

// ---- Normal ----

vec3 streetNormal(vec3 p, float approach, float figureVis, float swayAmt, float decay) {
    float e = 0.002;
    float d = streetMap(p, approach, figureVis, swayAmt, decay);
    return normalize(vec3(
        streetMap(p + vec3(e,0,0), approach, figureVis, swayAmt, decay) - d,
        streetMap(p + vec3(0,e,0), approach, figureVis, swayAmt, decay) - d,
        streetMap(p + vec3(0,0,e), approach, figureVis, swayAmt, decay) - d
    ));
}

// ---- Lamp brightness system ----

float lampBrightness(int idx, float wavePos, float waveWidth, float lampGlow,
                     float blackout, float waveTrig, float flickerBurst) {
    float fi = float(idx);
    float norm = fi / float(NUM_LAMPS);

    // Per-lamp random flicker
    float flickBase = hash(vec2(fi, floor(t * 3.0 + fi * 7.0)));
    float flick = smoothstep(0.4, 0.6, flickBase);

    // Audio reactivity
    float audio = bass() * 1.5 + mid() * 0.3;

    // Wave mask — manual + triggered sweep
    float waveCenter = wavePos + waveTrig * fract(t * 0.8);
    float waveMask = 1.0 - smoothstep(0.0, max(waveWidth, 0.05), abs(norm - fract(waveCenter)));

    // Flicker burst — all lamps go wild
    float burst = flickerBurst * step(0.3, hash(vec2(fi, floor(t * 12.0))));

    // Combine
    float brightness = lampGlow * (flick * 0.5 + audio * 0.5 + burst) * max(waveMask, 0.15);
    brightness *= (1.0 - blackout);

    return clamp(brightness, 0.0, 1.0);
}

// ---- Main render ----

vec3 sceneRender(vec2 uv) {
    float approach    = u_p0;
    float lampGlow    = u_p1;
    float fogDensity  = u_p2;
    float figureVis   = u_p3;
    float wavePos     = u_p4;
    float waveWidth   = u_p5;
    float decay       = u_p6;
    float swayAmt     = u_p7;

    float blackout     = u_t0;
    float lightning    = u_t1;
    float figureMove   = u_t2;
    float waveTrig     = u_t3;
    float flickerBurst = u_t4;

    // Figure move trigger adds to approach
    float effApproach = clamp(approach + figureMove * 0.3, 0.0, 1.0);

    // Camera — first person at walking height
    float camY = 1.6 + quake * 0.5 * sin(t * 30.0);
    vec3 ro = vec3(0.0, camY, 2.0);
    vec3 ta = vec3(0.0, 2.0, 50.0 + effApproach * 40.0);

    float fov = 0.8 + zm * 0.5;
    vec3 fwd = normalize(ta - ro);
    vec3 right = normalize(cross(fwd, vec3(0, 1, 0)));
    vec3 up = cross(right, fwd);
    vec3 rd = normalize(fwd * fov + uv.x * right + uv.y * up);

    // Dark sky with ominous horizon glow
    vec3 skyCol = vec3(0.005, 0.005, 0.008);
    float horizGlow = exp(-abs(rd.y) * 8.0) * figureVis * 0.15;
    skyCol += vec3(0.08, 0.02, 0.01) * horizGlow;

    // Raymarch
    float totalDist = 0.0;
    float md;
    bool hit = false;

    for (int i = 0; i < 80; i++) {
        vec3 p = ro + rd * totalDist;
        md = streetMap(p, effApproach, figureVis, swayAmt, decay);
        if (md < 0.005) { hit = true; break; }
        if (totalDist > 120.0) break;
        totalDist += md * 0.8;
    }

    vec3 col = skyCol;

    if (hit) {
        vec3 p = ro + rd * totalDist;
        vec3 n = streetNormal(p, effApproach, figureVis, swayAmt, decay);

        // Check if we hit the silhouette
        float figZ = LAMP_SPACING * float(NUM_LAMPS) + 5.0
                   - effApproach * LAMP_SPACING * float(NUM_LAMPS) * 0.6;
        bool isFigure = (figureVis > 0.01) && (abs(p.z - figZ) < 3.0)
                      && (p.y > 0.3) && (abs(p.x) < 1.5);

        if (isFigure) {
            // Silhouette — very dark, absorbs light
            col = vec3(0.005);
            // Faint red rim light from behind
            float rim = pow(1.0 - max(dot(n, normalize(ro - p)), 0.0), 3.0);
            col += vec3(0.06, 0.01, 0.005) * rim * figureVis;
        } else {
            // Dark material
            float isGround = step(0.5, 1.0 - step(0.1, p.y));
            vec3 matCol = mix(vec3(0.015), vec3(0.02, 0.02, 0.025), isGround);

            // Minimal ambient + directional
            float amb = 0.02;
            float diff = max(dot(n, normalize(vec3(0.3, 0.8, 0.2))), 0.0) * 0.05;
            col = matCol * (amb + diff);

            // Ground: cracks + faded road markings
            if (p.y < 0.05) {
                float crack = nse(p.xz * 3.0) * nse(p.xz * 7.0 + 3.0);
                col -= vec3(0.008) * smoothstep(0.15, 0.3, crack) * decay;
                float centerLine = smoothstep(0.08, 0.0, abs(p.x));
                col += vec3(0.02, 0.02, 0.01) * centerLine * (1.0 - decay * 0.8);
            }

            // Building windows — mostly dark, rare faint glow
            if (abs(n.x) > 0.5 && p.y > 0.5) {
                vec2 wUV = vec2(p.z, p.y);
                vec2 wGrid = fract(wUV * vec2(0.8, 1.2));
                vec2 wID = floor(wUV * vec2(0.8, 1.2));
                float winShape = smoothstep(0.1, 0.2, wGrid.x) * (1.0 - smoothstep(0.8, 0.9, wGrid.x))
                               * smoothstep(0.1, 0.2, wGrid.y) * (1.0 - smoothstep(0.8, 0.9, wGrid.y));
                float winOn = step(0.96, hash(wID + 13.0)) * 0.08;
                col += vec3(0.3, 0.25, 0.15) * winShape * winOn;
            }

            // Lamp light pools on surfaces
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
                    vec3 lampCol = vec3(0.8, 0.5, 0.15); // warm sodium
                    col += lampCol * bright * atten * ndotl * 1.5;
                }
            }

            // Lightning illumination
            if (lightning > 0.01) {
                col += vec3(0.15, 0.15, 0.18) * lightning * max(dot(n, vec3(0, 1, 0)), 0.0);
                col += vec3(0.05) * lightning;
            }
        }

        // Fog
        float fogF = 1.0 - exp(-totalDist * totalDist * 0.0003 * (1.0 + fogDensity * 6.0));
        fogF *= (1.0 - lightning * 0.5); // lightning cuts fog
        col = mix(col, skyCol, fogF);
    }

    // Lamp glow halos (screen space, after fog)
    for (int i = 0; i < NUM_LAMPS; i++) {
        float bright = lampBrightness(i, wavePos, waveWidth, lampGlow,
                                      blackout, waveTrig, flickerBurst);
        if (bright < 0.01) continue;
        float lz = float(i) * LAMP_SPACING + LAMP_SPACING * 0.5;
        for (int side = -1; side <= 1; side += 2) {
            float lx = float(side) * STREET_W * 0.85;
            vec3 lampPos = vec3(lx, LAMP_HEIGHT, lz);
            vec3 v = lampPos - ro;
            float tRay = dot(v, rd);
            if (tRay < 0.0) continue;
            float perpDist = length(v - rd * tRay);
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
