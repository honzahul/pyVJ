// Blob scene — disgusting organic mass with skin, veins, spikes, audio-reactive
uniform float u_p0, u_p1, u_p2, u_p3, u_p4, u_p5, u_p6;
// spikes, veins, veinspeed, fftmorph, wavemorph, skincolor, mucus
uniform float u_t0, u_t1, u_t2, u_t3;
// throb, burst, spasm, veinpulse

// --- SDF helpers ---
float smin(float a, float b, float k) {
    float h = clamp(0.5 + 0.5 * (b - a) / k, 0.0, 1.0);
    return mix(b, a, h) - k * h * (1.0 - h);
}

// --- Spike field: sharp conical protrusions ---
float spikeField(vec3 p) {
    float growth = u_p0;
    if (growth < 0.01) return 0.0;

    vec3 dir = normalize(p);
    // Spike sites from low-freq noise on sphere surface
    vec2 sph = vec2(atan(dir.z, dir.x), asin(clamp(dir.y, -1.0, 1.0)));

    // Multiple spike clusters at different scales
    float site1 = nse(sph * 3.0 + 0.5);
    float site2 = nse(sph * 5.0 + 2.3);
    // Hard threshold = spike or no spike
    float mask1 = smoothstep(0.55, 0.62, site1);
    float mask2 = smoothstep(0.6, 0.68, site2) * 0.6;
    float mask = max(mask1, mask2);

    // Spike shape: distance from surface along radial direction
    float r = length(p);
    float surfDist = r - 1.3; // distance from base sphere surface
    // Conical taper: thin at tip
    float spikeLen = growth * 1.2;
    float taper = 1.0 - smoothstep(0.0, spikeLen, surfDist);
    float width = 0.04 + 0.06 * taper;
    // How far is this point from the spike axis (radial line)?
    // Use angular distance from spike center as lateral offset
    float angDist1 = abs(site1 - 0.585) * 8.0;
    float angDist2 = abs(site2 - 0.64) * 10.0;
    float angDist = mask1 > mask2 ? angDist1 : angDist2;

    float spike = max(0.0, spikeLen - surfDist) * mask * smoothstep(width * 2.0, 0.0, angDist);

    // Audio: FFT drives spike pulsing
    float fftVal = fftAt(sph.x * 0.5 + 0.5) * u_p3;
    spike *= 1.0 + fftVal * 2.0;

    return spike;
}

// --- Vein pattern (3D) with traveling pulse ---
float veinPattern3D(vec3 p, float spd, out float veinDist) {
    float v = 0.0;
    vec3 q = p * 4.0 + t * spd * 0.2;

    float n1 = nse(q.xy);
    float n2 = nse(q.yz + 3.7);
    float n3 = nse(q.xz + 7.1);

    // Sharp vein ridges
    float r1 = 1.0 - abs(n1 * 2.0 - 1.0);
    float r2 = 1.0 - abs(n2 * 2.0 - 1.0);
    float r3 = 1.0 - abs(n3 * 2.0 - 1.0);
    v += pow(r1, 8.0) * 0.5;
    v += pow(r2, 7.0) * 0.35;
    v += pow(r3, 9.0) * 0.25;

    // Fine capillary network
    vec3 q2 = p * 12.0 + t * spd * 0.35;
    float fn = nse(q2.xy + q2.z);
    float fn2 = nse(q2.yz - q2.x * 0.7);
    v += pow(1.0 - abs(fn * 2.0 - 1.0), 5.0) * 0.12;
    v += pow(1.0 - abs(fn2 * 2.0 - 1.0), 5.0) * 0.08;

    // veinDist: parametric distance along main vein for traveling pulse
    veinDist = n1 * 0.5 + n2 * 0.3 + n3 * 0.2;

    return v;
}

// --- Traveling light pulse inside veins ---
float veinSignal(float veinDist, float veinAmt) {
    float sig = u_t3; // veinpulse trigger
    if (sig < 0.01) return 0.0;
    // Pulse travels along vein parametric distance
    float pulsePos = fract(t * 1.5);
    float d = abs(veinDist - pulsePos);
    d = min(d, 1.0 - d); // wrap around
    // Sharp bright pulse
    float glow = exp(-d * d * 80.0) * sig;
    // Secondary echo
    float echo = exp(-pow(abs(veinDist - fract(pulsePos + 0.3)), 2.0) * 50.0) * sig * 0.4;
    return (glow + echo) * veinAmt;
}

// --- Main SDF ---
float map(vec3 p) {
    // Base blob
    float baseR = 1.3;
    float d = length(p) - baseR;

    // FFT morph: frequency bands create horizontal ridged rings
    // Bass pushes equator, mids push mid-latitudes, highs push poles
    float fftMorph = u_p3;
    if (fftMorph > 0.01) {
        vec3 dir = normalize(p + 0.001);
        float elev = dir.y; // -1 to 1 pole to pole
        // Stack 8 frequency bands as latitude rings
        for (int i = 0; i < 8; i++) {
            float fi = float(i) / 7.0;
            float bandCenter = fi * 2.0 - 1.0; // -1 to 1
            float bandWidth = 0.3;
            float ring = exp(-(elev - bandCenter) * (elev - bandCenter) / (bandWidth * bandWidth));
            float fftVal = fftAt(fi);
            d -= ring * fftVal * fftMorph * 0.5;
        }
    }

    // Wave morph: waveform wraps around blob as radial spiky distortion
    // Creates jagged, erratic surface — like the blob is screaming
    float waveMorph = u_p4;
    if (waveMorph > 0.01) {
        vec3 dir = normalize(p + 0.001);
        float ang = atan(dir.z, dir.x) / 6.2832 + 0.5; // 0-1 horizontal
        float elev = asin(clamp(dir.y, -1.0, 1.0)) / 3.1416 + 0.5; // 0-1 vertical
        // Sample waveform at different wrapping for horizontal and vertical
        float w1 = waveAt(ang);
        float w2 = waveAt(fract(ang * 3.0 + elev * 2.0));
        // Spiky: abs of waveform = sharp peaks
        float spiky = abs(w1) * 0.7 + abs(w2) * 0.3;
        // Only push outward (positive displacement) for jagged look
        d -= spiky * spiky * waveMorph * 0.8;
    }

    // Organic noise morph (always-on subtle)
    float bn = nse(p.xy * 1.5 + t * 0.08) * 0.5
             + nse(p.yz * 2.3 - t * 0.06) * 0.3
             + nse(p.xz * 3.1 + t * 0.04) * 0.2;
    d -= bn * 0.15;

    // Throb — whole blob pulses
    d -= u_t0 * 0.3 * (0.5 + 0.5 * sin(t * 18.0));

    // Burst — violent asymmetric eruption
    float burst = u_t1;
    if (burst > 0.01) {
        float bn2 = nse(p.xy * 3.0 + t * 10.0) + nse(p.yz * 4.0 - t * 7.0);
        d -= burst * bn2 * 0.45;
    }

    // Spasm — rapid jitter
    if (u_t2 > 0.01) {
        d -= u_t2 * nse(p.xz * 10.0 + t * 18.0) * 0.12;
    }

    // Pulse (global)
    d -= pulse * 0.1;

    // Lumpy growths — slowly drifting
    float lump1 = sdSph(p - vec3(0.8 * sin(t * 0.15), 0.5 * cos(t * 0.12), 0.6), 0.5);
    float lump2 = sdSph(p - vec3(-0.7 * cos(t * 0.13), -0.5, 0.5 * sin(t * 0.17)), 0.45);
    float lump3 = sdSph(p - vec3(0.3, 0.8 * sin(t * 0.1), -0.7 * cos(t * 0.14)), 0.4);
    d = smin(d, lump1, 0.5);
    d = smin(d, lump2, 0.5);
    d = smin(d, lump3, 0.45);

    // Spikes
    float spk = spikeField(p);
    if (spk > 0.01) {
        d -= spk;
    }

    return d;
}

// --- Normal calculation ---
vec3 calcN(vec3 p) {
    vec2 e = vec2(0.004, 0.0);
    return normalize(vec3(
        map(p + e.xyy) - map(p - e.xyy),
        map(p + e.yxy) - map(p - e.yxy),
        map(p + e.yyx) - map(p - e.yyx)
    ));
}

vec3 sceneRender(vec2 uv) {
    // Camera — slow creeping orbit
    float zmF = 0.8 + zm * 1.5;
    float spd = t * 0.1;
    float camR = 4.5;
    float camY = 0.2 + sin(t * 0.05) * 0.25;

    vec3 ro = vec3(cos(spd) * camR, camY, sin(spd) * camR);
    vec3 ta = vec3(0.0, -0.1, 0.0);
    ro += quake * 0.12 * vec3(sin(t * 40.0), cos(t * 35.0), sin(t * 30.0));

    vec3 fwd = normalize(ta - ro);
    vec3 right = normalize(cross(fwd, vec3(0, 1, 0)));
    vec3 up = cross(right, fwd);
    vec3 rd = normalize(fwd * zmF + uv.x * right + uv.y * up);

    // Background — diseased darkness
    float bgN = nse(uv * 2.0 + t * 0.01) * 0.012;
    vec3 bgCol = vec3(0.01 + bgN, 0.006, 0.015 + bgN * 0.5);
    vec3 col = bgCol;

    // Raymarch
    float d2 = 0.0, md = 0.0;
    for (int i = 0; i < 90; i++) {
        md = map(ro + rd * d2);
        if (md < 0.0008 || d2 > 15.0) break;
        d2 += md * 0.55;
    }

    if (md < 0.05) {
        vec3 p = ro + rd * d2;
        vec3 n = calcN(p);

        // Harsh unflattering light
        vec3 L1 = normalize(vec3(0.3, 0.85, 0.4));
        vec3 L2 = normalize(vec3(-0.6, -0.15, -0.5));
        vec3 L3 = normalize(vec3(0.0, -1.0, 0.2)); // underlight for creepy
        float diff = max(dot(n, L1), 0.0);
        float diff2 = max(dot(n, L2), 0.0) * 0.1;
        float diff3 = max(dot(n, L3), 0.0) * 0.06;
        float spec = pow(max(dot(reflect(rd, n), L1), 0.0), 16.0);
        float fres = pow(1.0 - max(dot(n, -rd), 0.0), 3.5);
        float ao = 1.0 - 0.4 * (1.0 - smoothstep(0.0, 0.15, map(p + n * 0.15)));

        // Skin — sickly, fleshy
        float skinMix = u_p5;
        vec3 skinBase = mix(vec3(0.75, 0.55, 0.42), vec3(0.42, 0.28, 0.18), skinMix);
        // Yellowish-green undertone
        skinBase = mix(skinBase, vec3(0.5, 0.48, 0.28), 0.12);

        col = skinBase * (diff * 0.45 + diff2 + diff3 + 0.08) * ao;

        // Subsurface scattering — fleshy red
        float sss = pow(max(dot(n, -L1), 0.0), 1.3) * 0.3;
        col += vec3(0.6, 0.04, 0.02) * sss;
        // Backlit translucency
        float backSSS = pow(max(dot(rd, L1), 0.0), 3.5) * 0.2;
        col += vec3(0.65, 0.04, 0.01) * backSSS;

        // Veins with traveling signal
        float veinVis = u_p1;
        float veinSpd = u_p2 * 4.0 + 0.3;
        if (veinVis > 0.01) {
            float veinDist;
            float v = veinPattern3D(p, veinSpd, veinDist);
            float veinPulse = 1.0 + u_t0 * 3.0 + pulse * 1.5;
            // Dark vein color underneath skin
            vec3 veinCol = mix(vec3(0.35, 0.02, 0.1), vec3(0.55, 0.0, 0.15), v);
            col += veinCol * v * veinVis * veinPulse;
            // Deep vein SSS glow
            col += vec3(0.2, 0.01, 0.04) * v * veinVis * sss * 3.0;

            // Traveling light pulse inside veins
            float sig = veinSignal(veinDist, v);
            if (sig > 0.01) {
                vec3 sigCol = vec3(0.9, 0.15, 0.2); // bright sick red
                col += sigCol * sig * veinVis * 3.0;
                // Glow halo around signal
                col += vec3(0.4, 0.05, 0.08) * sig * veinVis * fres * 2.0;
            }
        }

        // Spikes — bone-like keratin
        float spk = spikeField(p);
        if (spk > 0.02) {
            float spikeBlend = smoothstep(0.02, 0.2, spk);
            // Yellowish bone/horn color at tip, reddish base
            float tipness = smoothstep(0.0, 0.8, spk / max(u_p0, 0.01));
            vec3 spikeBase = vec3(0.35, 0.1, 0.06);
            vec3 spikeTip = vec3(0.7, 0.65, 0.4);
            vec3 spikeCol = mix(spikeBase, spikeTip, tipness);
            spikeCol *= (diff * 0.7 + 0.2);
            // Hard sharp specular on spikes
            float spikeSpec = pow(max(dot(reflect(rd, n), L1), 0.0), 40.0);
            spikeCol += vec3(1.0, 0.9, 0.7) * spikeSpec * 0.5;
            col = mix(col, spikeCol, spikeBlend * 0.8);
        }

        // Mucus / slime layer
        float mucus = u_p6;
        if (mucus > 0.01) {
            // Wet shiny coating
            float mucusSpec = pow(max(dot(reflect(rd, n), L1), 0.0), 60.0);
            col += vec3(0.5, 0.55, 0.3) * mucusSpec * mucus;
            // Iridescent Fresnel
            float iriShift = nse(p.xy * 8.0 + t * 0.3) * 6.28;
            vec3 iriCol = vec3(
                0.5 + 0.5 * sin(iriShift),
                0.5 + 0.5 * sin(iriShift + 2.1),
                0.5 + 0.5 * sin(iriShift + 4.2)
            );
            col += iriCol * fres * mucus * 0.2;
            // Slimy drip highlights
            float drip = pow(max(sin(p.y * 15.0 - t * 2.0), 0.0), 8.0);
            col += vec3(0.3, 0.35, 0.15) * drip * mucus * 0.15 * fres;
        }

        // Oily Fresnel sheen
        col += vec3(0.08, 0.06, 0.04) * fres * 0.7;

        // Sweaty specular
        col += spec * 0.1 * vec3(1.0, 0.85, 0.7);

        // Pore / skin texture
        float pores = nse(p.xy * 25.0) * nse(p.yz * 22.0);
        col *= 0.85 + pores * 0.3;
        // Larger blotchy discoloration
        float blotch = nse(p.xz * 3.0 + 1.0);
        col = mix(col, col * vec3(0.8, 0.7, 0.6), blotch * 0.15);

        // Creepy underlight flush
        col += vec3(0.04, 0.0, 0.01) * diff3 * 3.0;

        // Pulse flush
        col += vec3(0.08, 0.01, 0.0) * pulse;

        // Burst: sickly eruption glow
        col += vec3(0.35, 0.05, 0.1) * u_t1 * 0.6;

        // Spasm color jitter
        col += vec3(0.06, 0.0, 0.1) * u_t2 * fres;

        // Fog
        float fogD = 1.0 - exp(-d2 * (0.04 + fogA * 0.08));
        col = mix(col, bgCol, fogD);

        col += flash * 0.3;
    }

    // Breathing
    float breathe = sin(t * 0.25) * 0.012;
    col *= 1.0 + pulse * 0.2 + breathe;

    return col;
}
