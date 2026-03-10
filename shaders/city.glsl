// Abandoned street — post-apocalyptic first-person scene
// speed, lampglow, fog, rift, wavepos, wavewidth, decay, riftpulse, approach
uniform float u_p0, u_p1, u_p2, u_p3, u_p4, u_p5, u_p6, u_p7, u_p8;
// blackout, lightning, riftmove, wavetrig, flickerburst
uniform float u_t0, u_t1, u_t2, u_t3, u_t4;

// Street geometry
const float STREET_W = 3.5;
const float BUILDING_DEPTH = 5.0;
const float LAMP_SPACING = 7.0;
const float LAMP_POST_H = 3.2;
const float LAMP_ARM_LEN = 1.5;
const float LAMP_ARM_H = 0.5;
const float LAMP_R = 0.05;
const float LAMP_HEAD_R = 0.18;
const float LAMP_HEAD_H = 0.08;
const float FLOOR_H = 2.8;       // floor height for ledges/windows

// ---- SDF helpers ----

float sdCylY(vec3 p, float r, float h) {
    float dy = abs(p.y) - h;
    float dx = length(p.xz) - r;
    return min(max(dx, dy), 0.0) + length(max(vec2(dx, dy), 0.0));
}

float sdCapsule(vec3 p, vec3 a, vec3 b, float r) {
    vec3 ab = b - a;
    float t2 = clamp(dot(p - a, ab) / dot(ab, ab), 0.0, 1.0);
    return length(p - a - ab * t2) - r;
}

float sdDisc(vec3 p, float r, float h) {
    vec2 d = vec2(length(p.xz) - r, abs(p.y) - h);
    return min(max(d.x, d.y), 0.0) + length(max(d, 0.0));
}

float buildingHeight(vec2 id) {
    return 3.0 + hash(id) * 10.0;
}

// ---- Building SDF with architectural detail ----

float buildingSDF(vec3 p, vec2 bid, float bh, float bw, float cellZ, float decay) {
    float bRnd = hash(bid + 99.0);
    bh *= 1.0 - decay * 0.5 * step(0.5, bRnd);

    // Main volume
    float bx = BUILDING_DEPTH * 0.5;
    float building = sdBox(vec3(p.x, p.y - bh * 0.5, p.z), vec3(bx, bh * 0.5, cellZ * 0.4));

    // Floor ledges — horizontal bands at each floor
    float floorY = mod(p.y, FLOOR_H);
    float ledgeD = sdBox(vec3(p.x + 0.08, floorY - FLOOR_H + 0.06, p.z),
                         vec3(bx + 0.1, 0.06, cellZ * 0.41));
    building = min(building, ledgeD);

    // Vertical pilasters on facade (facing street)
    float pilasterSpacing = 1.4;
    float pz = mod(p.z + pilasterSpacing * 0.5, pilasterSpacing) - pilasterSpacing * 0.5;
    float pilaster = sdBox(vec3(p.x + 0.06, p.y - bh * 0.5, pz),
                           vec3(0.08, bh * 0.5, 0.08));
    building = min(building, pilaster);

    // Window recesses — inset into wall (subtract small boxes)
    float winRepY = mod(p.y - 0.6, FLOOR_H);
    float winRepZ = mod(p.z + 0.5, 1.2) - 0.6;
    float winRecess = sdBox(vec3(p.x + 0.15, winRepY - FLOOR_H * 0.5 + 0.3, winRepZ),
                            vec3(0.18, 0.4, 0.3));
    // Only carve into the face of the building, not all the way through
    if (abs(p.x) < bx + 0.2) {
        building = max(building, -winRecess);
    }

    // Cornice at top
    float cornice = sdBox(vec3(p.x + 0.12, p.y - bh + 0.08, p.z),
                          vec3(bx + 0.15, 0.08, cellZ * 0.42));
    building = min(building, cornice);

    // Ruined top — noise carves jagged edges
    if (decay > 0.01 && bRnd > 0.35) {
        float ruinNoise = nse(vec2(p.z * 1.5, bid.x * 7.0 + bid.y * 3.0));
        float ruinLine = bh * (0.65 + ruinNoise * 0.35) - decay * bh * 0.35 * ruinNoise;
        float carve = p.y - ruinLine;
        if (carve > 0.0) building = max(building, -carve + 0.03);
    }

    // Chunks missing from walls
    if (decay > 0.2 && hash(bid + 55.0) > 0.55) {
        vec3 holeP = vec3(p.x, p.y - bh * hash(bid + 12.0) * 0.5, p.z);
        float holeR = 0.5 + hash(bid + 33.0) * 1.0 * decay;
        building = max(building, -sdSph(holeP, holeR));
    }

    return building;
}

// ---- Scene SDF ----

float streetMap(vec3 p, float decay) {
    // Ground — slightly uneven with noise
    float groundNoise = nse(p.xz * 0.5) * 0.06 * decay;
    float d = p.y - groundNoise;

    // Sidewalk curb — raised edges along the street
    float curbW = 0.3;
    float curbH = 0.12;
    for (int side = -1; side <= 1; side += 2) {
        float cx = abs(p.x) - STREET_W + curbW * 0.5;
        if (float(side) * p.x > 0.0) {
            float curb = sdBox(vec3(cx, p.y - curbH * 0.5, 0), vec3(curbW * 0.5, curbH * 0.5, 999.0));
            d = min(d, curb);
        }
    }

    // Buildings on both sides
    for (int side = -1; side <= 1; side += 2) {
        float sx = float(side);
        float bx = p.x - sx * (STREET_W + BUILDING_DEPTH * 0.5);
        float cellZ = LAMP_SPACING;
        float iz = floor(p.z / cellZ);
        float lz = mod(p.z, cellZ) - cellZ * 0.5;
        vec2 bid = vec2(float(side), iz);
        float bh = buildingHeight(bid);
        // Flip x to face street
        float facingX = bx * sx;
        float building = buildingSDF(vec3(facingX, p.y, lz), bid, bh,
                                     BUILDING_DEPTH * 0.45, cellZ, decay);
        d = min(d, building);
    }

    // Lamp posts — gooseneck
    float camCell = floor(p.z / LAMP_SPACING);
    for (int i = -2; i < 10; i++) {
        float lampCell = camCell + float(i);
        float lz = lampCell * LAMP_SPACING + LAMP_SPACING * 0.5;
        for (int side = -1; side <= 1; side += 2) {
            float sx = float(side);
            float lx = sx * STREET_W * 0.85;
            vec3 lp = p - vec3(lx, 0.0, lz);
            float post = sdCylY(lp - vec3(0, LAMP_POST_H * 0.5, 0), LAMP_R, LAMP_POST_H * 0.5);
            vec3 armBase = vec3(0, LAMP_POST_H, 0);
            vec3 armMid  = vec3(-sx * LAMP_ARM_LEN * 0.6, LAMP_POST_H + LAMP_ARM_H, 0);
            vec3 armEnd  = vec3(-sx * LAMP_ARM_LEN, LAMP_POST_H + LAMP_ARM_H * 0.7, 0);
            float arm1 = sdCapsule(lp, armBase, armMid, LAMP_R * 0.8);
            float arm2 = sdCapsule(lp, armMid, armEnd, LAMP_R * 0.7);
            // Lamp housing: top hood (half-sphere cap) + open bottom
            vec3 hc = lp - armEnd - vec3(0, -0.06, 0); // housing center
            float hood = sdSph(hc, LAMP_HEAD_R);
            hood = max(hood, -(hc.y + 0.02));  // cut away bottom half → open downward
            // Thin rim ring at the opening
            float rimRing = length(vec2(length(hc.xz) - LAMP_HEAD_R, hc.y + 0.02)) - 0.015;
            hood = min(hood, rimRing);
            d = min(d, min(post, min(arm1, min(arm2, hood))));
        }
    }

    return d;
}

// ---- Normal with surface perturbation ----

vec3 streetNormal(vec3 p, float decay) {
    float e = 0.002;
    float d = streetMap(p, decay);
    vec3 n = normalize(vec3(
        streetMap(p + vec3(e,0,0), decay) - d,
        streetMap(p + vec3(0,e,0), decay) - d,
        streetMap(p + vec3(0,0,e), decay) - d
    ));

    // Perturb normals for surface texture — concrete/plaster micro-detail
    if (p.y > 0.1) {
        float detail = nse(p.xz * 20.0 + p.y * 15.0) * 0.08;
        float detail2 = nse(p.yz * 25.0) * 0.04;
        n.x += detail;
        n.z += detail2;
        n = normalize(n);
    }

    return n;
}

// ---- Simple AO ----

float calcAO(vec3 p, vec3 n, float decay) {
    float ao = 0.0;
    float scale = 1.0;
    for (int i = 0; i < 4; i++) {
        float dist = 0.05 + float(i) * 0.12;
        float d = streetMap(p + n * dist, decay);
        ao += (dist - d) * scale;
        scale *= 0.6;
    }
    return clamp(1.0 - ao * 3.0, 0.0, 1.0);
}

// ---- Lamp brightness system ----

float lampBrightness(float lampZ, float camZ, float wavePos, float waveWidth,
                     float lampGlow, float blackout, float waveTrig, float flickerBurst) {
    float norm = clamp((lampZ - camZ) / 80.0, 0.0, 1.0);
    float lampId = floor(lampZ / LAMP_SPACING);
    float lampHash = hash(vec2(lampId, 0.0));
    float audio = bass() * 1.0 + mid() * 0.3;
    float waveCenter = wavePos + waveTrig * fract(t * 0.8);
    float ww = max(waveWidth, 0.05);
    float waveMask = 1.0 - smoothstep(0.0, ww, abs(norm - fract(waveCenter)));
    float burst = flickerBurst * step(0.3, hash(vec2(lampId, floor(t * 12.0))));
    float brightness = lampGlow * (0.4 + audio * 0.6) + burst;
    brightness *= max(waveMask, 0.2);
    brightness *= (1.0 - blackout);
    brightness *= 0.7 + lampHash * 0.3;
    return clamp(brightness, 0.0, 1.0);
}

// ---- Rift vortex (volumetric) ----

vec3 riftGlow(vec3 ro, vec3 rd, float riftZ, float riftVis, float riftPulse, float riftMove) {
    if (riftVis < 0.01) return vec3(0.0);
    vec3 riftCenter = vec3(0.0, 4.0, riftZ);
    riftCenter.z -= riftMove * 8.0;
    vec3 oc = ro - riftCenter;
    float b = dot(oc, rd);
    float riftRadius = 3.5;
    float c = dot(oc, oc) - riftRadius * riftRadius;
    float disc = b * b - c;
    if (disc < 0.0) return vec3(0.0);
    float sqrtDisc = sqrt(disc);
    float tNear = max(-b - sqrtDisc, 0.0);
    float tFar = -b + sqrtDisc;
    if (tFar < 0.0) return vec3(0.0);

    vec3 glow = vec3(0.0);
    float dt = (tFar - tNear) / 16.0;
    for (float s = 0.0; s < 16.0; s += 1.0) {
        float tSample = tNear + (s + 0.5) * dt;
        vec3 sp = ro + rd * tSample;
        vec3 local = sp - riftCenter;
        float r = length(local);
        float rNorm = r / riftRadius;
        float angle = atan(local.x, local.y);
        float spiral = angle + r * 2.0 - t * 1.5;
        float twist = nse(vec2(spiral * 0.5, r * 3.0 + t * 0.4));
        float twist2 = nse(vec2(spiral * 1.2 + 3.0, r * 5.0 - t * 0.7));
        float crack = exp(-abs(twist - 0.5) * 12.0) * (1.0 - rNorm);
        float swirl = twist * twist2 * (1.0 - rNorm * rNorm);
        float pulseFactor = 1.0 + riftPulse * sin(t * 3.0 + r * 4.0) * 0.5;
        vec3 crackCol = vec3(0.5, 0.04, 0.02) * crack * 3.0;
        vec3 swirlCol = vec3(0.15, 0.03, 0.01) * swirl;
        vec3 sg = (crackCol + swirlCol) * pulseFactor * riftVis;
        sg *= smoothstep(1.0, 0.3, rNorm);
        glow += sg * dt * 0.3;
    }
    return glow;
}

// ---- Light position helper ----

vec3 lampLightPos(float lz, float side) {
    float sx = side;
    float postX = sx * STREET_W * 0.85;
    return vec3(postX - sx * LAMP_ARM_LEN,
                LAMP_POST_H + LAMP_ARM_H * 0.7 - 0.06, lz);
}

// ---- Main render ----

vec3 sceneRender(vec2 uv) {
    float speed       = u_p0;
    float lampGlow    = u_p1;
    float fogDensity  = u_p2;
    float riftVis     = u_p3;
    float wavePos     = u_p4;
    float waveWidth   = u_p5;
    float decay       = u_p6;
    float riftPulse   = u_p7;
    float approach    = u_p8;

    float blackout     = u_t0;
    float lightning    = u_t1;
    float riftMove     = u_t2;
    float waveTrig     = u_t3;
    float flickerBurst = u_t4;

    // Continuous camera movement along street
    float camSpeed = 1.0 + speed * 6.0;
    float camZ = t * camSpeed;
    float camY = 1.6 + quake * 0.5 * sin(t * 30.0);
    // Gentle head bob
    camY += sin(t * camSpeed * 0.8) * 0.04;
    float camX = sin(t * 0.15) * 0.3;
    vec3 ro = vec3(camX, camY, camZ);

    // Rift distance controlled by approach — closer = nearer to camera
    float riftDist = 60.0 - approach * 45.0;
    float riftZ = camZ + max(riftDist, 8.0);
    // Rift move trigger pushes it even closer
    riftZ -= riftMove * 10.0;

    vec3 ta = vec3(0.0, 2.5, camZ + 30.0);
    float fov = 0.8 + zm * 0.5;
    vec3 fwd = normalize(ta - ro);
    vec3 right = normalize(cross(fwd, vec3(0, 1, 0)));
    vec3 up = cross(right, fwd);
    vec3 rd = normalize(fwd * fov + uv.x * right + uv.y * up);

    // Sky
    vec3 skyCol = vec3(0.005, 0.005, 0.008);
    float horizGlow = exp(-abs(rd.y) * 8.0) * riftVis * 0.12;
    skyCol += vec3(0.06, 0.015, 0.008) * horizGlow;

    // Raymarch
    float totalDist = 0.0;
    float md;
    bool hit = false;
    for (int i = 0; i < 90; i++) {
        vec3 p = ro + rd * totalDist;
        md = streetMap(p, decay);
        if (md < 0.003) { hit = true; break; }
        if (totalDist > 100.0) break;
        totalDist += md * 0.7;
    }

    vec3 col = skyCol;
    vec3 rift = riftGlow(ro, rd, riftZ, riftVis, riftPulse, riftMove);

    if (hit) {
        vec3 p = ro + rd * totalDist;
        vec3 n = streetNormal(p, decay);
        float ao = calcAO(p, n, decay);

        // --- Lamp housing detection ---
        // Check if we hit the lamp hood — if viewed from below, show emissive glow inside
        bool isLampHousing = false;
        float bulbBright = 0.0;
        bool seeingInside = false;
        {
            float ncell = floor(p.z / LAMP_SPACING);
            for (int ci = -1; ci <= 1; ci++) {
                float lz = (ncell + float(ci)) * LAMP_SPACING + LAMP_SPACING * 0.5;
                for (int side = -1; side <= 1; side += 2) {
                    vec3 headCenter = lampLightPos(lz, float(side));
                    float dToBulb = length(p - headCenter);
                    if (dToBulb < LAMP_HEAD_R + 0.08) {
                        isLampHousing = true;
                        bulbBright = lampBrightness(lz, camZ, wavePos, waveWidth,
                                                    lampGlow, blackout, waveTrig, flickerBurst);
                        // Are we looking up into the open bottom? (normal points down = inside)
                        seeingInside = n.y < -0.3 || (p.y < headCenter.y - 0.01);
                    }
                }
            }
        }

        if (isLampHousing) {
            if (seeingInside) {
                // Glowing bulb visible from below — hot emissive
                vec3 bulbCol = vec3(1.0, 0.65, 0.2) * bulbBright * 2.5;
                float fr = pow(1.0 - abs(dot(n, normalize(ro - p))), 2.0);
                bulbCol += vec3(0.6, 0.35, 0.08) * fr * bulbBright;
                col = bulbCol;
            } else {
                // Top hood — dark metal, but slightly warm from internal light leaking
                col = vec3(0.02, 0.018, 0.015);
                col += vec3(0.08, 0.04, 0.01) * bulbBright * 0.15;
            }
            float fogF = 1.0 - exp(-totalDist * 0.015 * (0.3 + fogDensity * 1.5));
            col = mix(col, skyCol, fogF * 0.4);
            col += rift * exp(-totalDist * 0.01 * (0.3 + fogDensity));
        } else {

        // Material color — per-building variation
        float cellZ = LAMP_SPACING;
        float iz = floor(p.z / cellZ);
        float bSide = sign(p.x);
        vec2 bid = vec2(bSide, iz);
        float bHash = hash(bid + 7.0);
        // Concrete with subtle color variation per building
        vec3 concrete = vec3(0.035, 0.033, 0.03) * (0.6 + bHash * 0.5);
        vec3 ground = vec3(0.025, 0.025, 0.028);
        bool isGround = p.y < 0.15;
        vec3 matCol = isGround ? ground : concrete;

        // Lighting
        float amb = 0.025 * ao;
        float diff = max(dot(n, normalize(vec3(0.3, 0.8, 0.2))), 0.0) * 0.06;
        // Specular for wet surfaces
        vec3 viewDir = normalize(ro - p);
        vec3 halfDir = normalize(normalize(vec3(0.3, 0.8, 0.2)) + viewDir);
        float spec = pow(max(dot(n, halfDir), 0.0), 32.0) * 0.1;
        col = matCol * (amb + diff) + vec3(0.02) * spec;

        // Ground detail
        if (isGround) {
            // Asphalt texture
            float asphalt = nse(p.xz * 8.0) * 0.15 + nse(p.xz * 25.0) * 0.05;
            col *= 1.0 - asphalt;
            // Cracks
            float crack = nse(p.xz * 3.0) * nse(p.xz * 7.0 + 3.0);
            col -= vec3(0.006) * smoothstep(0.2, 0.35, crack) * decay;
            // Faded center line
            float centerLine = smoothstep(0.08, 0.0, abs(p.x));
            col += vec3(0.015, 0.015, 0.008) * centerLine * (1.0 - decay * 0.8);
            // Puddles — reflective wet patches
            float puddle = smoothstep(0.55, 0.6, nse(p.xz * 1.5 + 3.0));
            if (puddle > 0.0) {
                // Fake reflection — mirror sky + lamp light
                vec3 refl = skyCol * 2.0;
                // Add reflected lamp glow
                float nc = floor(camZ / LAMP_SPACING);
                for (int li = -1; li < 5; li++) {
                    float lz = (nc + float(li)) * LAMP_SPACING + LAMP_SPACING * 0.5;
                    float br = lampBrightness(lz, camZ, wavePos, waveWidth,
                                              lampGlow, blackout, waveTrig, flickerBurst);
                    for (int si = -1; si <= 1; si += 2) {
                        vec3 lpos = lampLightPos(lz, float(si));
                        float ld = length(p.xz - lpos.xz);
                        refl += vec3(0.6, 0.4, 0.1) * br * exp(-ld * ld * 0.15);
                    }
                }
                col = mix(col, refl, puddle * 0.6);
                // Slight specular sheen on wet surface
                col += vec3(0.01) * spec * puddle * 3.0;
            }
        }

        // Building walls
        if (!isGround && abs(n.x) > 0.4) {
            // Grime and stains
            float grime = nse(vec2(p.z * 2.0, p.y * 0.5)) * nse(vec2(p.z * 0.3, p.y * 3.0));
            col *= 1.0 - grime * 0.3 * decay;
            float streak = nse(vec2(p.z * 4.0, 0.0));
            float streakMask = smoothstep(0.6, 0.7, streak) * smoothstep(0.0, 2.0, p.y);
            col -= vec3(0.004) * streakMask * decay;

            // Windows — inside recesses they appear as dark voids or faint glow
            float winRepY = mod(p.y - 0.6, FLOOR_H);
            float winRepZ = mod(p.z + 0.5, 1.2) - 0.6;
            float inRecess = step(abs(winRepZ), 0.3) * step(abs(winRepY - FLOOR_H * 0.5 + 0.3), 0.4);
            vec2 wID = floor(vec2(p.z + 0.5, p.y - 0.6) / vec2(1.2, FLOOR_H));
            float winHash = hash(wID + bid * 5.0 + 13.0);
            if (inRecess > 0.5) {
                float broken = step(0.45, winHash) * decay;
                float boarded = step(0.3, hash(wID + bid + 44.0)) * step(0.35, decay);
                col = mix(col, vec3(0.003), broken * 0.8);
                col = mix(col, vec3(0.025, 0.018, 0.01), boarded * (1.0 - broken) * 0.6);
                float intact = (1.0 - broken) * (1.0 - boarded);
                float winOn = step(0.95, winHash) * 0.06;
                col += vec3(0.25, 0.2, 0.12) * winOn * intact;
            }
        }

        // Roof surfaces — debris
        if (n.y > 0.5 && p.y > 1.0) {
            float debris = nse(p.xz * 5.0) * nse(p.xz * 11.0 + 7.0);
            col = mix(col, vec3(0.02, 0.018, 0.013), smoothstep(0.2, 0.5, debris) * decay);
        }

        // Rift light on surfaces
        if (riftVis > 0.01) {
            vec3 riftCenter = vec3(0.0, 4.0, riftZ);
            vec3 toRift = riftCenter - p;
            float riftDst = length(toRift);
            float riftLight = riftVis * max(dot(n, normalize(toRift)), 0.0)
                            / (1.0 + riftDst * riftDst * 0.004);
            riftLight *= 1.0 + riftPulse * sin(t * 3.0) * 0.3;
            col += vec3(0.12, 0.02, 0.01) * riftLight;
        }

        // Lamp light pools
        float nearestCell = floor(camZ / LAMP_SPACING);
        for (int i = -2; i < 12; i++) {
            float lampCell = nearestCell + float(i);
            float lz = lampCell * LAMP_SPACING + LAMP_SPACING * 0.5;
            float bright = lampBrightness(lz, camZ, wavePos, waveWidth,
                                          lampGlow, blackout, waveTrig, flickerBurst);
            if (bright < 0.01) continue;
            for (int side = -1; side <= 1; side += 2) {
                vec3 lampPos = lampLightPos(lz, float(side));
                vec3 toLight = lampPos - p;
                float dist = length(toLight);
                float atten = 1.0 / (1.0 + dist * dist * 0.06);
                float ndotl = max(dot(n, normalize(toLight)), 0.0);
                float downBias = max(-normalize(toLight).y, 0.0) * 0.4 + 0.6;
                vec3 lampCol = vec3(0.85, 0.55, 0.18);
                col += lampCol * bright * atten * ndotl * downBias * 2.0;
            }
        }

        // Lightning
        if (lightning > 0.01) {
            col += vec3(0.15, 0.15, 0.18) * lightning * max(dot(n, vec3(0, 1, 0)), 0.0);
            col += vec3(0.05) * lightning;
        }

        // Edge lines
        float edgeEps = 0.03 + totalDist * 0.003;
        vec3 n2 = streetNormal(p + rd * edgeEps, decay);
        float edgeDot = 1.0 - abs(dot(n, n2));
        float fresnel = pow(1.0 - abs(dot(n, normalize(ro - p))), 4.0);
        float edge = max(edgeDot * 8.0, fresnel * 0.5);
        edge = clamp(edge, 0.0, 1.0);
        col += vec3(0.1, 0.11, 0.14) * edge * (1.0 - totalDist * 0.008);

        // Fog
        float fogF = 1.0 - exp(-totalDist * 0.015 * (0.3 + fogDensity * 1.5));
        fogF *= (1.0 - lightning * 0.5);
        col = mix(col, skyCol, fogF);

        // Rift behind fog
        float riftFog = exp(-totalDist * 0.01 * (0.3 + fogDensity));
        col += rift * riftFog;

        } // end else (not lamp bulb)
    } else {
        col += rift;
    }

    // Lamp halos
    float nearestCell2 = floor(camZ / LAMP_SPACING);
    for (int i = -2; i < 12; i++) {
        float lampCell = nearestCell2 + float(i);
        float lz = lampCell * LAMP_SPACING + LAMP_SPACING * 0.5;
        float bright = lampBrightness(lz, camZ, wavePos, waveWidth,
                                      lampGlow, blackout, waveTrig, flickerBurst);
        if (bright < 0.01) continue;
        for (int side = -1; side <= 1; side += 2) {
            vec3 lampPos = lampLightPos(lz, float(side));
            vec3 v = lampPos - ro;
            float tRay = dot(v, rd);
            if (tRay < 0.0) continue;
            float perpDist = length(v - rd * tRay);
            float distAtten = 1.0 / (1.0 + tRay * tRay * 0.01);
            float halo = exp(-perpDist * perpDist * 6.0) * bright * distAtten;
            float fogHalo = exp(-tRay * 0.015 * (0.3 + fogDensity * 1.5));
            col += vec3(0.8, 0.5, 0.15) * halo * fogHalo * 0.7;
        }
    }

    // Lightning sky flash
    col += vec3(0.08, 0.08, 0.1) * lightning;
    // Global effects
    col += flash * 0.15;
    col *= 1.0 + pulse * 0.2;

    return col;
}
