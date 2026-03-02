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
