// Prism — cyberpunk machine with kaleidoscope + polyhedra
// segments, krot, deform, mirror, fracture, hue, wiremix, pzoom, spin, chromatic
uniform float u_p0, u_p1, u_p2, u_p3, u_p4, u_p5, u_p6, u_p7, u_p8, u_p9;
// shatter, flip, gburst, morph, invert, strobe
uniform float u_t0, u_t1, u_t2, u_t3, u_t4, u_t5;

// ---- SDF primitives ----

float sdIcosahedron(vec3 p, float r) {
    float phi = (1.0 + sqrt(5.0)) * 0.5;
    p = abs(p);
    float d = dot(p, normalize(vec3(1, phi, 0)));
    d = max(d, dot(p, normalize(vec3(0, 1, phi))));
    d = max(d, dot(p, normalize(vec3(phi, 0, 1))));
    return d - r;
}

float sdOctahedron(vec3 p, float r) {
    p = abs(p);
    return (p.x + p.y + p.z - r) * 0.57735;
}

float sdDodecahedron(vec3 p, float r) {
    float phi = (1.0 + sqrt(5.0)) * 0.5;
    p = abs(p);
    float d = dot(p, normalize(vec3(0, 1, phi)));
    d = max(d, dot(p, normalize(vec3(1, phi, 0))));
    d = max(d, dot(p, normalize(vec3(phi, 0, 1))));
    d = max(d, dot(p, normalize(vec3(1, 1, 1))));
    return d - r;
}

// Repeating box lattice — machine internals
float sdLattice(vec3 p, float spacing) {
    vec3 q = mod(p + spacing * 0.5, spacing) - spacing * 0.5;
    float bar1 = sdBox(q, vec3(0.02, 0.02, spacing));
    float bar2 = sdBox(q, vec3(spacing, 0.02, 0.02));
    float bar3 = sdBox(q, vec3(0.02, spacing, 0.02));
    return min(bar1, min(bar2, bar3));
}

// Concentric rings
float sdRing(vec3 p, float radius, float thick) {
    float d2 = length(p.xz) - radius;
    return length(vec2(d2, p.y)) - thick;
}

// ---- Kaleidoscope ----

vec2 kaleidoscope(vec2 uv, float segs, float krot, float flipAmt) {
    float a = atan(uv.y, uv.x) + krot;
    float r = length(uv);
    float segAngle = 6.28318 / max(2.0, segs);
    a = mod(a, segAngle);
    float mirrorMix = step(0.5, fract(a / segAngle * 0.5));
    a = mix(a, segAngle - a, mirrorMix);
    a = mix(a, -a, flipAmt * 0.5);
    return vec2(cos(a), sin(a)) * r;
}

// ---- Fracture UV ----

vec2 fractureUV(vec2 uv, float amt) {
    if (amt < 0.01) return uv;
    vec2 cell = floor(uv * (4.0 + amt * 8.0));
    float rnd = hash(cell + floor(t * 2.0));
    if (rnd > 1.0 - amt * 0.5) {
        uv += (vec2(hash(cell + 1.0), hash(cell + 2.0)) - 0.5) * amt * 0.25;
        float angle = (hash(cell + 3.0) - 0.5) * amt * 1.0;
        vec2 center = (cell + 0.5) / (4.0 + amt * 8.0);
        uv = center + rot(angle) * (uv - center);
    }
    return uv;
}

// ---- Machine scene SDF ----

float mapMachine(vec3 p, float morphAmt, float deformAmt, float shatterAmt) {
    // Shatter — crack apart
    if (shatterAmt > 0.01) {
        vec3 cellId = floor(p * 2.5 + 0.5);
        vec3 ofs = vec3(hash(cellId.xy), hash(cellId.yz), hash(cellId.xz + 7.0)) - 0.5;
        p += ofs * shatterAmt * 2.5;
    }

    // Deform
    if (deformAmt > 0.01) {
        p += nse(p.xz * 2.0 + t * 0.3) * deformAmt * 0.3;
    }

    // Audio-reactive — bass/mid/high drive rings + core
    float aBass = bass();
    float aMid  = mid();
    float aHigh = high();

    // Central polyhedron — morph between shapes, bass breathes size
    float phase = fract(morphAmt * 0.5);
    float coreR = 0.7 + pulse * 0.15 + aBass * 0.12;
    float core;
    if (phase < 0.333) {
        core = mix(sdIcosahedron(p, coreR), sdDodecahedron(p, coreR), phase * 3.0);
    } else if (phase < 0.666) {
        core = mix(sdDodecahedron(p, coreR), sdOctahedron(p, coreR), (phase - 0.333) * 3.0);
    } else {
        core = mix(sdOctahedron(p, coreR), sdIcosahedron(p, coreR), (phase - 0.666) * 3.0);
    }

    // Spinning rings around the core
    vec3 rp1 = p; rp1.xz = rot(t * 0.8) * rp1.xz;
    float ring1 = sdRing(rp1, 1.1 + aBass * 0.3, 0.025 + aBass * 0.01);

    vec3 rp2 = p; rp2.xy = rot(t * -0.6) * rp2.xy;
    float ring2 = sdRing(rp2, 1.3 + aMid * 0.25, 0.02 + aMid * 0.008);

    vec3 rp3 = p; rp3.yz = rot(t * 0.5) * rp3.yz;
    float ring3 = sdRing(rp3, 1.5 + aHigh * 0.2, 0.015 + aHigh * 0.006);

    // Internal lattice visible through cracks
    float audioEnergy = (aBass + aMid + aHigh) * 0.333;
    float lattice = sdLattice(p, 0.4) - 0.005;

    // Combine: core shell with lattice inside
    float shell = max(core, -(core + 0.08));  // hollow shell
    float inner = max(lattice, -core - 0.02); // lattice clipped to inside
    float d = min(shell, inner);
    d = min(d, ring1);
    d = min(d, ring2);
    d = min(d, ring3);

    return d;
}

// ---- Normal ----

vec3 getNormal(vec3 p, float morph, float def, float shat) {
    float e = 0.001;
    float d = mapMachine(p, morph, def, shat);
    return normalize(vec3(
        mapMachine(p + vec3(e,0,0), morph, def, shat) - d,
        mapMachine(p + vec3(0,e,0), morph, def, shat) - d,
        mapMachine(p + vec3(0,0,e), morph, def, shat) - d
    ));
}

// ---- Neon color palette ----

vec3 neonColor(float id, float hueShift) {
    // Cyberpunk: cyan, magenta, orange
    vec3 c1 = vec3(0.0, 0.9, 1.0);   // cyan
    vec3 c2 = vec3(1.0, 0.0, 0.6);   // magenta
    vec3 c3 = vec3(1.0, 0.4, 0.0);   // orange
    float h = fract(id + hueShift);
    if (h < 0.333) return mix(c1, c2, h * 3.0);
    if (h < 0.666) return mix(c2, c3, (h - 0.333) * 3.0);
    return mix(c3, c1, (h - 0.666) * 3.0);
}

// ---- Render ----

vec3 renderMachine(vec2 uv, float morph, float def, float shat,
                   float spinSpd, float zoomAmt, float wireMix, float hueShift) {
    float zmF = 0.8 + zm * 1.5;
    float camDist = 3.0 + (1.0 - zoomAmt) * 4.0;
    vec3 ro = vec3(0, 0, -camDist);
    vec3 rd = normalize(vec3(uv, zmF));

    // Camera orbit
    float ca = t * spinSpd * 0.5;
    mat2 camRot = rot(ca);
    ro.xz = camRot * ro.xz;
    rd.xz = camRot * rd.xz;

    // Slight vertical bob
    ro.y += sin(t * spinSpd * 0.3) * 0.3;

    float totalDist = 0.0;
    vec3 col = vec3(0.0);
    float glow = 0.0;

    for (int i = 0; i < 100; i++) {
        vec3 p = ro + rd * totalDist;
        float d = mapMachine(p, morph, def, shat);

        // Accumulate glow near surfaces
        glow += 0.015 / (0.1 + abs(d) * 5.0);

        if (d < 0.001) {
            vec3 n = getNormal(p, morph, def, shat);

            // Dark metallic base
            vec3 baseCol = vec3(0.02, 0.025, 0.03);

            // Lighting — harsh industrial
            vec3 l1 = normalize(vec3(1, 2, -1));
            vec3 l2 = normalize(vec3(-1, -0.5, 0.5));
            float diff1 = max(dot(n, l1), 0.0);
            float diff2 = max(dot(n, l2), 0.0);
            float spec = pow(max(dot(reflect(-l1, n), normalize(ro - p)), 0.0), 64.0);

            col = baseCol + vec3(0.08, 0.09, 0.12) * diff1 + vec3(0.03, 0.01, 0.05) * diff2;
            col += vec3(0.6, 0.7, 0.8) * spec * 0.5;

            // Fresnel — neon edge glow
            float fresnel = pow(1.0 - abs(dot(n, normalize(ro - p))), 4.0);
            vec3 edgeColor = neonColor(dot(n, vec3(0.3, 0.5, 0.7)) + t * 0.02, hueShift);
            col += edgeColor * fresnel * 0.8;

            // Panel lines — glowing seams
            float seam1 = smoothstep(0.02, 0.0, abs(fract(p.x * 3.0) - 0.5));
            float seam2 = smoothstep(0.02, 0.0, abs(fract(p.y * 3.0) - 0.5));
            float seam3 = smoothstep(0.02, 0.0, abs(fract(p.z * 3.0) - 0.5));
            float seams = max(seam1, max(seam2, seam3)) * 0.3;
            col += edgeColor * seams;

            // Audio-reactive lattice glow — internal bars light up with energy
            float aEnergy = (bass() + mid() + high()) * 0.333;
            col += edgeColor * seams * aEnergy * 1.5;

            // Wireframe mode — neon edges dominate
            if (wireMix > 0.01) {
                float edgeDet = fresnel + seams;
                vec3 wireCol = edgeColor * 1.5;
                col = mix(col, wireCol * edgeDet + baseCol * (1.0 - edgeDet), wireMix);
            }

            // Distance fog
            float fog = 1.0 - exp(-totalDist * (0.06 + fogA * 0.15));
            col = mix(col, vec3(0.0), fog);
            break;
        }

        totalDist += d;
        if (totalDist > 25.0) break;
    }

    // Ambient glow from near-misses
    vec3 glowCol = neonColor(0.3, hueShift);
    col += glowCol * glow * 0.04;

    // Background — dark grid floor
    if (totalDist > 24.0) {
        float grid = smoothstep(0.97, 1.0, max(
            abs(sin(uv.x * 15.0)),
            abs(sin(uv.y * 15.0))
        ));
        col = vec3(0.005) + vec3(0.0, 0.02, 0.03) * grid;
    }

    // Global effects
    col += flash * 0.25;
    col *= 1.0 + pulse * 0.4;

    return col;
}

vec3 sceneRender(vec2 uv) {
    float segments = 2.0 + u_p0 * 14.0;
    float krotation = u_p1 * 6.28318 + t * 0.05;
    float deformAmt = u_p2;
    float mirrorAmt = u_p3;
    float fractureAmt = u_p4;
    float hueShift = u_p5;
    float wireMix = u_p6;
    float zoomAmt = u_p7;
    float spinSpeed = u_p8;
    float chromatic = u_p9;

    float shatterAmt = u_t0;
    float flipAmt = u_t1;
    float gburstAmt = u_t2;
    float morphAmt = u_t3;
    float invertAmt = u_t4;
    float strobeAmt = u_t5;

    // Glitch burst
    fractureAmt += gburstAmt * 0.6;
    deformAmt += gburstAmt * 0.4;
    chromatic += gburstAmt * 0.5;

    // Fracture UV
    vec2 fuv = fractureUV(uv, fractureAmt);

    // Kaleidoscope
    vec2 kuv = kaleidoscope(fuv, segments, krotation, flipAmt);
    vec2 renderUv = mix(fuv, kuv, mirrorAmt);

    vec3 col;

    // Chromatic aberration
    if (chromatic > 0.01) {
        float offset = chromatic * 0.025;
        vec3 cR = renderMachine(renderUv + vec2(offset, 0), morphAmt, deformAmt, shatterAmt, spinSpeed, zoomAmt, wireMix, hueShift);
        vec3 cG = renderMachine(renderUv, morphAmt, deformAmt, shatterAmt, spinSpeed, zoomAmt, wireMix, hueShift);
        vec3 cB = renderMachine(renderUv - vec2(offset, 0), morphAmt, deformAmt, shatterAmt, spinSpeed, zoomAmt, wireMix, hueShift);
        col = vec3(cR.r, cG.g, cB.b);
    } else {
        col = renderMachine(renderUv, morphAmt, deformAmt, shatterAmt, spinSpeed, zoomAmt, wireMix, hueShift);
    }

    // Strobe
    if (strobeAmt > 0.1) {
        col *= step(0.5, fract(t * 15.0 * strobeAmt));
    }

    // Invert
    col = mix(col, 1.0 - col, invertAmt);

    return col;
}
