#version 330
uniform float t, fogA, zm, grn;
uniform float pulse, flash, quake;
uniform float tear, corrupt, displace;
uniform float noi;
uniform float cloudcover, cloudspeed;
uniform float edgeglow, edgespeed, edgepulse;
uniform float orbs, orbspeed;
uniform float rays;
uniform vec2 R;
out vec4 fragColor;

float hash(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5);}

float nse(vec2 p){
  vec2 i=floor(p),f=fract(p);
  f=f*f*(3.-2.*f);
  return mix(mix(hash(i),hash(i+vec2(1,0)),f.x),
             mix(hash(i+vec2(0,1)),hash(i+vec2(1,1)),f.x),f.y);
}

float sdCap(vec3 p, vec3 a, vec3 b, float r){
  vec3 pa=p-a, ba=b-a;
  float h=clamp(dot(pa,ba)/dot(ba,ba), 0.0, 1.0);
  return length(pa-ba*h)-r;
}

// Single tree: trunk + 3 branches + 3 sub-branches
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

void main(){
  vec2 uv=(gl_FragCoord.xy - 0.5*R) / R.y;
  vec2 origUv=uv;

  // Glitch: tear
  if(tear>0.01){
    float line=floor(gl_FragCoord.y/(3.+tear*5.));
    float rnd=hash(vec2(line,floor(t*12.)));
    if(rnd > 0.7-tear*0.4) uv.x += (hash(vec2(line,t))-0.5)*tear*0.6;
  }
  if(displace>0.01){
    vec2 dblk=floor(gl_FragCoord.xy/(20.+displace*30.));
    float rnd=hash(dblk+floor(t*8.));
    if(rnd > 0.75-displace*0.3) uv += (vec2(hash(dblk+0.1),hash(dblk+0.2))-0.5)*displace*0.4;
  }
  if(quake>0.01) uv += quake*0.08*vec2(sin(t*45.),cos(t*37.));

  // Camera: fly through forest corridor
  float flySpd = 1.5 + cloudspeed*4.0;
  float camZ = t * flySpd;
  float camX = sin(t*0.03)*0.5;
  float camH = 2.0 + zm*3.0 + sin(t*0.11)*0.3;
  vec3 ro = vec3(camX, camH + quake*2.0*sin(t*30.0), camZ);
  vec3 ta = vec3(camX*0.3, camH-0.3, camZ+20.0);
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
  if(cloudcover > 0.01 && rd.y > 0.0){
    float ct = (15.0-ro.y)/rd.y;
    if(ct > 0.0){
      vec2 cp2 = (ro.xz+rd.xz*ct)*0.03;
      float cn = nse(cp2+t*cloudspeed*0.02)*nse(cp2*2.1);
      skyCol += vec3(0.015) * cn * cloudcover;
    }
  }
  vec3 col = skyCol;

  if(md < 0.1){
    vec3 p = ro+rd*d2;
    vec3 n = forestNormal(p);
    bool isGround = p.y < 0.05;

    if(isGround){
      // Dark forest floor
      float diff = max(dot(n, normalize(vec3(0.2,0.8,-0.3))), 0.0)*0.06;
      col = vec3(0.012) * (diff + 0.02);
      col += vec3(0.008) * nse(p.xz*3.0);

      // Ground mist glow
      float mist = exp(-p.y*5.0) * cloudcover * 0.03;
      col += vec3(mist);

    } else {
      // Tree surface - pure black bark
      col = vec3(0.0);

      // Compute local tree position for vein pattern
      float sp = 7.0;
      vec2 cid = floor(p.xz/sp);
      vec2 cpL = mod(p.xz, sp) - sp*0.5;
      vec2 off = (vec2(hash(cid+0.1), hash(cid+0.2))-0.5)*2.0;
      vec3 lp = vec3(cpL.x-off.x, p.y, cpL.y-off.y);

      // Vein pattern: organic lines on surface
      float angle = atan(lp.z, lp.x);
      float v1 = abs(nse(vec2(angle*2.0, p.y*3.0)) - 0.5);
      float v2 = abs(nse(vec2(angle*3.5, p.y*5.0 + 1.0)) - 0.5);
      float vein = (1.0-smoothstep(0.0, 0.06, v1)) + (1.0-smoothstep(0.0, 0.04, v2))*0.5;

      // Traveling glow wave up the tree
      float wave = pow(max(sin(p.y*1.5 - t*1.2),0.0), 3.0);
      float pulseWave = pow(max(sin(p.y*0.8 - t*2.5),0.0), 2.0) * pulse;

      // Vein brightness: edgeglow base + pulse wave + flash
      float veinBright = vein * (edgeglow*0.6 + wave*edgeglow*0.4 + pulseWave*1.5 + flash*0.5);

      // Whole branch glow on edgepulse / pulse
      float branchGlow = edgepulse*0.3 + pulse*0.15;

      col += vec3(0.8) * (veinBright + branchGlow);
    }

    // Distance fog
    float fogD = 1.0 - exp(-d2*d2*0.0008*(1.0+fogA*4.0));
    col = mix(col, skyCol, fogD);
  }

  // Flash
  col += flash * 0.12;
  col *= 1.0 + pulse * 0.2;

  // Orbs: fireflies
  if(orbs > 0.01){
    float ospd = orbspeed*2.0+0.3;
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
      col += vec3(0.7) * exp(-rpD*rpD*8.0) * orbs * 0.3;
    }
  }

  // Dark figures on infinite grid - appear and vanish like trees
  if(rays > 0.01){
    float fSp = 14.0;
    vec2 camCell = floor(ro.xz / fSp);
    for(int cx=-1;cx<=1;cx++){
      for(int cz=0;cz<=4;cz++){
        vec2 cid = camCell + vec2(float(cx), float(cz));
        float chance = hash(cid*31.0);
        if(chance > 0.6){
          vec2 figXZ = (cid+0.5)*fSp + (vec2(hash(cid+0.1),hash(cid+0.2))-0.5)*fSp*0.6;
          vec3 fBase = vec3(figXZ.x, 0.0, figXZ.y);
          vec3 toF = fBase-ro;
          float dep = dot(toF, fwd);
          if(dep > 5.0 && dep < 55.0){
            vec2 sc = vec2(dot(toF,right),dot(toF,up))/dep*zmF;
            vec2 fp = (origUv-sc)*dep/zmF;
            float fID = hash(cid*17.0);
            // Eye height: varies per figure, roughly human head height
            float eyeH = 0.3 + fID*fID*3.7;
            // Jerky look direction
            float jerk = floor(t*0.25+fID*11.0);
            float jTilt = (hash(vec2(jerk,fID*7.0))-0.5)*0.12;
            float eyeX = jTilt;
            float eyeY = eyeH;
            // Two glowing points
            float le = length(fp-vec2(eyeX-0.08, eyeY));
            float re = length(fp-vec2(eyeX+0.08, eyeY));
            float eyeGlow = exp(-le*le*1200.0)+exp(-re*re*1200.0);
            // Rare blink
            float blink = smoothstep(0.0,0.05, abs(sin(t*0.4+fID*17.0))-0.03);
            // Fade with distance
            float distFade = 1.0-smoothstep(30.0, 55.0, dep);
            float intensity = rays*(0.4+pulse*0.6)*distFade;
            col += vec3(0.8)*eyeGlow*blink*intensity;
          }
        }
      }
    }
  }

  // Corrupt
  if(corrupt>0.01){
    float shift=corrupt*0.15;
    col.r += shift*sin(origUv.y*50.0+t*20.0);
    col.b -= shift*cos(origUv.y*40.0-t*15.0);
    float band=step(0.92-corrupt*0.2, hash(vec2(floor(gl_FragCoord.y/2.0),floor(t*20.0))));
    col=mix(col, vec3(hash(gl_FragCoord.xy+t)), band*corrupt);
  }
  if(tear>0.01){
    float line2=floor(gl_FragCoord.y/4.0);
    float rnd2=hash(vec2(line2,floor(t*12.0)));
    if(rnd2>0.7-tear*0.4){col.r*=1.0+tear*0.5;col.b*=1.0-tear*0.3;}
  }
  if(noi>0.01){
    float n2=hash(gl_FragCoord.xy*1.3+fract(t*173.0));
    col=mix(col, vec3(n2), noi*0.7);
  }

  col *= 1.0-quake*0.3;
  col += (hash(gl_FragCoord.xy+fract(t*99.0))-0.5)*grn*0.15;

  // Vignette
  vec2 vig=gl_FragCoord.xy/R - 0.5;
  col *= 1.0-dot(vig,vig)*1.2;

  // B&W
  float lum=dot(col,vec3(0.3,0.59,0.11));
  col=vec3(lum);

  // Scanlines
  col *= 0.97+0.03*sin(gl_FragCoord.y*2.0);

  col=clamp(col, 0.0, 1.0);
  fragColor=vec4(col, 1.0);
}
