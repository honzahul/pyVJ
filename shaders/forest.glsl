// Forest scene — per-scene uniforms
uniform float u_p0, u_p1, u_p2, u_p3;  // cloudcover, cloudspeed, edgeglow, orbspeed
uniform float u_p4, u_p5, u_p6, u_p7;   // doorvis, doorlightint, veinred, doorapproach
uniform float u_t0, u_t1, u_t2;         // edgepulse, orbs, rays
uniform float u_t3;                      // doorlight
vec3 g_doorPos;
float g_doorOpen;

float sdCap(vec3 p, vec3 a, vec3 b, float r){
  vec3 pa=p-a, ba=b-a;
  float h=clamp(dot(pa,ba)/dot(ba,ba), 0.0, 1.0);
  return length(pa-ba*h)-r;
}

float doorDF(vec3 p){
  vec3 lp = p - g_doorPos;
  // Thin frame: narrow posts + lintel
  float d = sdBox(lp - vec3(0, 2.48, 0), vec3(0.52, 0.03, 0.06));
  d = min(d, sdBox(lp - vec3(-0.51, 1.23, 0), vec3(0.02, 1.25, 0.06)));
  d = min(d, sdBox(lp - vec3( 0.51, 1.23, 0), vec3(0.02, 1.25, 0.06)));
  // Door panel
  if(g_doorOpen < 0.01){
    d = min(d, sdBox(lp - vec3(0, 1.23, 0), vec3(0.48, 1.22, 0.04)));
  } else {
    vec3 lp2 = lp;
    lp2.x += 0.48;
    lp2.xz = rot(g_doorOpen) * lp2.xz;
    lp2.x -= 0.48;
    d = min(d, sdBox(lp2 - vec3(0, 1.23, 0), vec3(0.48, 1.22, 0.04)));
  }
  return d;
}

float voidDF(vec3 p){
  vec3 lp = p - g_doorPos;
  float rmD = 4.0;
  // Back wall
  float d = sdBox(lp - vec3(0, 1.23, rmD), vec3(0.49, 1.25, 0.05));
  // Side walls
  d = min(d, sdBox(lp - vec3(-0.49, 1.23, rmD*0.5), vec3(0.05, 1.25, rmD*0.5+0.1)));
  d = min(d, sdBox(lp - vec3( 0.49, 1.23, rmD*0.5), vec3(0.05, 1.25, rmD*0.5+0.1)));
  // Ceiling
  d = min(d, sdBox(lp - vec3(0, 2.48, rmD*0.5), vec3(0.49, 0.05, rmD*0.5)));
  return d;
}

float pillarDF(vec3 p){
  float sp = 14.0;
  vec2 cid = floor(p.xz/sp);
  vec2 cp = mod(p.xz, sp) - sp*0.5;
  float chance = hash(cid*31.0);
  if(chance < 0.6) return 1e5;
  vec2 off = (vec2(hash(cid+0.1), hash(cid+0.2))-0.5)*sp*0.6;
  float fID = hash(cid*17.0);
  float h = 0.3 + fID*fID*3.7;
  vec3 lp = vec3(cp.x-off.x, p.y, cp.y-off.y);
  return sdBox(lp - vec3(0, h*0.5, 0), vec3(0.06, h*0.5+0.01, 0.06));
}

float treeDF(vec3 lp, vec2 cid){
  float tH = 5.0 + hash(cid)*6.0;
  float tR = 0.1 + hash(cid+0.5)*0.06;
  float d = sdCap(lp, vec3(0), vec3(0,tH,0), tR);
  for(int i=0;i<3;i++){
    float fi=float(i);
    float bA = fi*2.094 + hash(cid+fi*7.0)*0.6;
    float bH = tH*(0.45+hash(cid+fi*3.0)*0.4);
    float bLen = 1.2+hash(cid+fi*11.0)*1.8;
    float bUp = 0.5+hash(cid+fi*5.0)*1.0;
    vec3 bS = vec3(0, bH, 0);
    vec3 bE = bS+vec3(cos(bA)*bLen, bUp, sin(bA)*bLen);
    float bR = tR*(0.35+hash(cid+fi*2.0)*0.3);
    d = min(d, sdCap(lp, bS, bE, bR));
    float sA = bA+(hash(cid+fi*13.0)-0.5)*1.2;
    float sLen = bLen*0.5;
    vec3 sE = bE+vec3(cos(sA)*sLen, 0.2+hash(cid+fi*17.0)*0.5, sin(sA)*sLen);
    d = min(d, sdCap(lp, bE, sE, bR*0.4));
  }
  return d;
}

float forestMap(vec3 p){
  float ground = p.y;
  float sp = 7.0;
  vec2 cid = floor(p.xz/sp);
  vec2 cp = mod(p.xz, sp) - sp*0.5;
  float d = ground;
  if(hash(cid) > 0.15){
    vec2 off = (vec2(hash(cid+0.1), hash(cid+0.2))-0.5)*2.0;
    vec3 lp = vec3(cp.x-off.x, p.y, cp.y-off.y);
    d = min(d, treeDF(lp, cid));
  }
  if(u_t2 > 0.01) d = min(d, pillarDF(p));
  if(max(u_p4, u_p7) > 0.01){
    d = min(d, doorDF(p));
    d = min(d, voidDF(p));
  }
  return d;
}

vec3 forestNormal(vec3 p){
  vec2 e=vec2(0.01,0);
  return normalize(vec3(
    forestMap(p+e.xyy)-forestMap(p-e.xyy),
    forestMap(p+e.yxy)-forestMap(p-e.yxy),
    forestMap(p+e.yyx)-forestMap(p-e.yyx)
  ));
}

vec3 sceneRender(vec2 uv){
  // Camera: fly through forest corridor
  float flySpd = 1.5 + u_p1*4.0;
  float camZ = t * flySpd;
  float camX = sin(t*0.03)*0.5;
  float camH = 2.0 + zm*3.0 + sin(t*0.11)*0.3;
  vec3 ro = vec3(camX, camH + quake*2.0*sin(t*30.0), camZ);
  vec3 ta = vec3(camX*0.3, camH-0.3, camZ+20.0);
  // Door approach — camera rushes forward through forest toward the door
  g_doorPos = vec3(0.0, 0.0, camZ + 35.0);
  float rush = u_p7 * u_p7 * 36.5;
  g_doorOpen = smoothstep(0.9, 0.97, u_p7) * 1.5;
  if(u_p7 > 0.01){
    ro.z += rush;
    ta.z += rush;
    float ab = smoothstep(0.05, 0.5, u_p7);
    ta = mix(ta, g_doorPos + vec3(0, 1.3, 3.0), ab);
    ro.y = mix(ro.y, 1.7, ab);
    ro.x = mix(ro.x, 0.0, ab);
  }
  float zmF = 0.9 + zm*0.8;

  vec3 fwd=normalize(ta-ro);
  vec3 right=normalize(cross(fwd,vec3(0,1,0)));
  vec3 up=cross(right,fwd);
  vec3 rd=normalize(fwd*zmF + uv.x*right + uv.y*up);

  // Raymarch
  float d2=0.0, md=0.0;
  for(int i=0;i<48;i++){
    md=forestMap(ro+rd*d2);
    if(md<0.01 || d2>50.0) break;
    d2+=md*0.8;
  }

  // Dark sky
  vec3 skyCol = vec3(0.008,0.008,0.012);
  if(u_p0 > 0.01 && rd.y > 0.0){
    float ct = (15.0-ro.y)/rd.y;
    if(ct > 0.0){
      vec2 cp2 = (ro.xz+rd.xz*ct)*0.03;
      float cn = nse(cp2+t*u_p1*0.02)*nse(cp2*2.1);
      skyCol += vec3(0.015) * cn * u_p0;
    }
  }
  vec3 col = skyCol;

  if(md < 0.1){
    vec3 p = ro+rd*d2;
    vec3 n = forestNormal(p);
    bool isGround = p.y < 0.05;
    float doorAct = max(u_p4, u_p7);
    bool isDoor = doorAct > 0.01 && doorDF(p) < 0.05;
    bool isVoid = doorAct > 0.01 && voidDF(p) < 0.05;

    // Warm light illumination from lamp above door
    vec3 redLight = vec3(0.0);
    if(u_t3 > 0.01){
      vec3 lP = g_doorPos + vec3(0, 2.55, -2.5);
      vec3 toL = lP - p;
      float lD = length(toL);
      float dif2 = max(dot(n, normalize(toL)), 0.0);
      float att = 1.0 / (1.0 + lD*0.12 + lD*lD*0.015);
      redLight = vec3(1.0, 0.04, 0.01) * (dif2 + 0.2) * att * u_t3 * (0.5 + u_p5*3.5);
    }

    if(isVoid){
      // Total darkness behind the door
      col = vec3(0.0);
    } else if(isDoor){
      vec3 dl = p - g_doorPos;
      // Panel-local coords (undo door rotation for surface detail)
      vec3 pl = dl;
      if(g_doorOpen >= 0.01){
        pl.x += 0.48;
        pl.xz = rot(g_doorOpen) * pl.xz;
        pl.x -= 0.48;
      }
      bool isFrame = abs(dl.x) > 0.49 || dl.y > 2.45;
      if(isFrame){
        // Thin dark frame
        col = vec3(0.03) * doorAct;
        col += redLight * 0.5;
      } else {
        // Black door with glowing veins (same as trees)
        col = vec3(0.0);
        float v1 = abs(nse(vec2(pl.x*3.0, pl.y*4.0)) - 0.5);
        float v2 = abs(nse(vec2(pl.x*5.5, pl.y*7.0 + 1.0)) - 0.5);
        float vein = (1.0-smoothstep(0.0, 0.06, v1)) + (1.0-smoothstep(0.0, 0.04, v2))*0.5;
        float wave = pow(max(sin(pl.y*1.5 - t*1.2), 0.0), 3.0);
        float pulseWave = pow(max(sin(pl.y*0.8 - t*2.5), 0.0), 2.0) * pulse;
        float veinBright = vein * (u_p2*0.6 + wave*u_p2*0.4 + pulseWave*1.5 + flash*0.5);
        float branchGlow = u_t0*0.3 + pulse*0.15;
        vec3 veinCol = mix(vec3(0.8), vec3(0.95, 0.04, 0.02), u_p6);
        col += veinCol * (veinBright + branchGlow) * doorAct;
        col += redLight;
      }
    } else if(u_t2 > 0.01 && pillarDF(p) < 0.05){
      // Black pillar
      col = vec3(0.01);
      col += redLight * 0.3;
    } else if(isGround){
      float diff = max(dot(n, normalize(vec3(0.2,0.8,-0.3))), 0.0)*0.06;
      col = vec3(0.012) * (diff + 0.02);
      col += vec3(0.008) * nse(p.xz*3.0);
      float mist = exp(-p.y*5.0) * u_p0 * 0.03;
      col += vec3(mist);
      col += redLight;
    } else {
      col = vec3(0.0);
      float sp = 7.0;
      vec2 cid = floor(p.xz/sp);
      vec2 cpL = mod(p.xz, sp) - sp*0.5;
      vec2 off = (vec2(hash(cid+0.1), hash(cid+0.2))-0.5)*2.0;
      vec3 lp = vec3(cpL.x-off.x, p.y, cpL.y-off.y);
      float angle = atan(lp.z, lp.x);
      float v1 = abs(nse(vec2(angle*2.0, p.y*3.0)) - 0.5);
      float v2 = abs(nse(vec2(angle*3.5, p.y*5.0 + 1.0)) - 0.5);
      float vein = (1.0-smoothstep(0.0, 0.06, v1)) + (1.0-smoothstep(0.0, 0.04, v2))*0.5;
      float wave = pow(max(sin(p.y*1.5 - t*1.2),0.0), 3.0);
      float pulseWave = pow(max(sin(p.y*0.8 - t*2.5),0.0), 2.0) * pulse;
      float veinBright = vein * (u_p2*0.6 + wave*u_p2*0.4 + pulseWave*1.5 + flash*0.5);
      float branchGlow = u_t0*0.3 + pulse*0.15;
      vec3 veinCol = mix(vec3(0.8), vec3(0.95, 0.04, 0.02), u_p6);
      col += veinCol * (veinBright + branchGlow);
    }

    float fogD = 1.0 - exp(-d2*d2*0.0008*(1.0+fogA*4.0));
    col = mix(col, skyCol, fogD);
  }

  col += flash * 0.12;
  col *= 1.0 + pulse * 0.2;

  // Orbs: fireflies
  if(u_t1 > 0.01){
    float ospd = u_p3*2.0+0.3;
    for(int i=0;i<8;i++){
      float fi=float(i);
      vec3 oP = vec3(
        sin(t*ospd*0.15+fi*1.9)*5.0 + cos(t*0.1+fi*2.3)*3.0,
        1.0+sin(t*ospd*0.4+fi*0.7)*1.5+sin(t*0.3+fi)*0.5,
        ro.z+cos(t*ospd*0.12+fi*2.1)*6.0+sin(t*0.08+fi*1.3)*4.0
      );
      vec3 v=oP-ro;
      float tR=max(dot(v,rd),0.0);
      float rpD=length(v-rd*tR);
      col += vec3(0.7) * exp(-rpD*rpD*8.0) * u_t1 * 0.3;
    }
  }

  // Eyes on pillars
  if(u_t2 > 0.01){
    float fSp = 14.0;
    vec2 camCell = floor(ro.xz / fSp);
    for(int cx=-1;cx<=1;cx++){
      for(int cz=0;cz<=4;cz++){
        vec2 cid = camCell + vec2(float(cx), float(cz));
        float chance = hash(cid*31.0);
        if(chance > 0.6){
          vec2 figXZ = (cid+0.5)*fSp + (vec2(hash(cid+0.1),hash(cid+0.2))-0.5)*fSp*0.6;
          float fID = hash(cid*17.0);
          float pilH = 0.3 + fID*fID*3.7;
          vec3 eyeBase = vec3(figXZ.x, pilH, figXZ.y);
          vec3 toF = eyeBase-ro;
          float dep = dot(toF, fwd);
          if(dep > 8.0 && dep < 55.0){
            float zmFv = 0.9 + zm*0.8;
            vec2 sc = vec2(dot(toF,right),dot(toF,up))/dep*zmFv;
            vec2 origUv = (gl_FragCoord.xy - 0.5*R) / R.y;
            vec2 fp = (origUv-sc)*dep/zmFv;
            // Static eyes on top of pillar
            float le = length(fp-vec2(-0.06, 0.0));
            float re = length(fp-vec2( 0.06, 0.0));
            float eyeGlow = exp(-le*le*1200.0)+exp(-re*re*1200.0);
            float blink = smoothstep(0.0,0.05, abs(sin(t*0.4+fID*17.0))-0.03);
            float distFade = 1.0-smoothstep(30.0, 55.0, dep);
            float intensity = u_t2*(0.4+pulse*0.6)*distFade;
            col += vec3(0.8)*eyeGlow*blink*intensity;
          }
        }
      }
    }
  }

  // Red lamp above door
  if(u_t3 > 0.01){
    vec3 lP = g_doorPos + vec3(0, 2.55, -2.5);
    vec3 v = lP - ro;
    float proj = dot(v, rd);
    if(proj > 0.0){
      float pD = length(v - rd*proj);
      float core = exp(-pD*pD*150.0);
      float halo = exp(-pD*pD*5.0);
      float inten = u_t3 * (0.5 + u_p5*2.5);
      col += vec3(1.0, 0.04, 0.01) * (core*2.5 + halo*0.7) * inten;
    }
  }

  // Door approach — fade to total black once inside
  col *= 1.0 - smoothstep(0.88, 1.0, u_p7);

  return col;
}
