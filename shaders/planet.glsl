#version 330
uniform float t, fogA, zm, grn;
uniform float pulse, flash, quake;
uniform float tear, corrupt, displace;
uniform float noi;
uniform float cloudcover, cloudspeed;
uniform float edgeglow, edgespeed, edgepulse;
uniform float orbs, orbspeed;
uniform float rays, morph;
uniform vec2 R;
out vec4 fragColor;

float hash(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5);}
float hash3(vec3 p){return fract(sin(dot(p,vec3(127.1,311.7,74.7)))*43758.5);}

float nse3(vec3 p){
  vec3 i=floor(p),f=fract(p);
  f=f*f*(3.-2.*f);
  return mix(
    mix(mix(hash3(i),hash3(i+vec3(1,0,0)),f.x),
        mix(hash3(i+vec3(0,1,0)),hash3(i+vec3(1,1,0)),f.x),f.y),
    mix(mix(hash3(i+vec3(0,0,1)),hash3(i+vec3(1,0,1)),f.x),
        mix(hash3(i+vec3(0,1,1)),hash3(i+vec3(1,1,1)),f.x),f.y),
    f.z);
}

float fbm3(vec3 p){
  float v=0.,a=.5;
  for(int i=0;i<5;i++){v+=a*nse3(p);p=p*2.1+.3;a*=.5;}
  return v;
}

float sdSphere(vec3 p, float r){ return length(p)-r; }
float sdBox(vec3 p, float r){
  vec3 q=abs(p)-vec3(r);
  return length(max(q,0.0))+min(max(q.x,max(q.y,q.z)),0.0);
}
// Rotate so cube corner (1,1,1) aligns with Y axis (poles on corners)
vec3 cubeRot(vec3 p){
  p = vec3((p.x-p.z)*0.70711, p.y, (p.x+p.z)*0.70711);
  float c=0.57735, s=0.81650;
  p = vec3(p.x, p.y*c+p.z*s, -p.y*s+p.z*c);
  return p;
}
float sdPlanet(vec3 p, float r, float m){
  float boxR = r*0.5774; // r/sqrt(3) — cube corners touch sphere surface
  return mix(sdSphere(p,r), sdBox(cubeRot(p),boxR), m);
}

// Ray-sphere for bounding volume
vec2 iSphere(vec3 ro, vec3 rd, float r){
  float b=dot(ro,rd),c=dot(ro,ro)-r*r,d=b*b-c;
  if(d<0.) return vec2(-1.);
  d=sqrt(d);
  return vec2(-b-d,-b+d);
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
    vec2 block=floor(gl_FragCoord.xy/(20.+displace*30.));
    float rnd=hash(block+floor(t*8.));
    if(rnd > 0.75-displace*0.3) uv += (vec2(hash(block+0.1),hash(block+0.2))-0.5)*displace*0.4;
  }
  if(quake>0.01) uv += quake*0.08*vec2(sin(t*45.),cos(t*37.));

  // Camera orbiting planet
  float orbRate = cloudspeed*0.3 + 0.05;
  float camDist = 3.5 + zm*2.0;
  float camA = t*orbRate;
  vec3 ro = vec3(sin(camA)*camDist, sin(t*orbRate*0.3)*0.5, cos(camA)*camDist);
  ro += quake*0.1*vec3(sin(t*30.),cos(t*37.),sin(t*41.));
  vec3 fwd = normalize(-ro);
  vec3 right = normalize(cross(fwd, vec3(0,1,0)));
  vec3 up = cross(right, fwd);
  vec3 rd = normalize(fwd*1.5 + uv.x*right + uv.y*up);

  float pR = 0.85;
  float planetRot = t*0.08;
  float m = morph; // 0=sphere, 1=cube

  vec3 col = vec3(0.);

  // Raymarch planet SDF (use bounding sphere to start closer)
  float boundR = pR*1.8; // covers cube corners
  vec2 bound = iSphere(ro, rd, boundR);
  float hitDist = 1e10;
  vec3 hitN = vec3(0.);
  bool hitPlanet = false;

  if(bound.x > 0.0){
    float d2 = bound.x * 0.95;
    for(int i=0; i<64; i++){
      float md = sdPlanet(ro+rd*d2, pR, m);
      if(md < 0.001){
        hitPlanet = true;
        hitDist = d2;
        break;
      }
      if(d2 > bound.y + 0.5) break;
      d2 += md * 0.8;
    }
  }

  // Compute normal via central differences
  if(hitPlanet){
    vec3 p = ro+rd*hitDist;
    vec2 e = vec2(0.001, 0.0);
    hitN = normalize(vec3(
      sdPlanet(p+e.xyy,pR,m)-sdPlanet(p-e.xyy,pR,m),
      sdPlanet(p+e.yxy,pR,m)-sdPlanet(p-e.yxy,pR,m),
      sdPlanet(p+e.yyx,pR,m)-sdPlanet(p-e.yyx,pR,m)
    ));
  }

  // Sun direction for day/night
  vec3 sunDir = normalize(vec3(0.8,0.3,-0.5));

  // Planet surface
  if(hitPlanet){
    vec3 p = ro+rd*hitDist;
    vec3 n = hitN;

    // Rotate surface point independently
    float cr=cos(planetRot), sr=sin(planetRot);
    // Use normalized position for texture mapping (works for both shapes)
    vec3 np = normalize(p);
    vec3 rp = vec3(np.x*cr+np.z*sr, np.y, -np.x*sr+np.z*cr);

    // Day/night
    float daylight = dot(n, sunDir);
    float dayMask = smoothstep(-0.1, 0.2, daylight);
    float nightMask = smoothstep(0.1, -0.3, daylight);

    // Continent noise (3D = no seams)
    float cNoise = fbm3(rp*2.5);
    float landThresh = 0.45 - cloudcover*0.2;
    float isLand = smoothstep(landThresh-0.02, landThresh+0.02, cNoise);

    // Surface color: grey land, very dark ocean
    vec3 surfCol = mix(vec3(0.02), vec3(0.14 + cNoise*0.08), isLand);

    // Lighting — dark side is pure black
    float diff = max(daylight, 0.0)*0.6;
    col = surfCol*diff;

    // Atmosphere fresnel rim (day side only)
    float fres = pow(1.0 - max(dot(n,-rd), 0.0), 4.0);
    col += vec3(0.1)*fres*dayMask;

    // City lights on night-side continents (only on pulse/flash)
    float trigLevel = pulse + flash;
    if(trigLevel > 0.01 && nightMask > 0.01 && isLand > 0.5){
      float ch = hash3(floor(rp*40.0));
      float city = step(0.92, ch);
      float bright = city*nightMask*(pulse*1.5 + flash*2.0);
      col += vec3(bright*0.5);
    }

    // Continent edge glow
    if(edgeglow > 0.01){
      float edgeDist = abs(cNoise - landThresh);
      float edgeMask = 1.0 - smoothstep(0.0, 0.06, edgeDist);
      float egSpd = edgespeed*4.0+0.5;
      float wave = pow(max(sin(rp.y*8.0+rp.x*5.0-t*egSpd),0.0),3.0);
      float eBright = edgeMask*(edgeglow*(0.5+wave*0.5) + edgepulse*2.0);
      eBright *= 1.0 + nightMask*2.0;
      col += vec3(eBright*0.45);
    }

    // Flash on surface
    col += flash*0.4;

    // Distance fade
    float fd = 1.0 - exp(-length(p-ro)*fogA*0.1);
    col = mix(col, vec3(0.0), fd);
  }

  // Space debris — 16 orbiting particles (orbs trigger)
  if(orbs > 0.01){
    float ospd = orbspeed*2.0+0.3;
    for(int i=0;i<16;i++){
      float fi = float(i);
      float oR = pR + 0.3 + hash(vec2(fi,0.0))*0.8;
      float incl = (hash(vec2(fi,1.0))-0.5)*1.5;
      float phase = fi*0.3927 + t*ospd*(0.2+hash(vec2(fi,2.0))*0.3);
      float ci=cos(incl), si=sin(incl), cp=cos(phase), sp=sin(phase);
      vec3 dP = vec3(cp*oR, si*sp*oR, sp*ci*oR);
      vec3 v = dP-ro;
      float tD = dot(v,rd);
      if(tD > 0.0){
        float rpD = length(v-rd*tD);
        bool behind = (tD > hitDist) && (hitDist < 1e9);
        if(!behind){
          float glow = exp(-rpD*rpD*80.0)*orbs*(0.5+pulse*1.0+flash*1.5);
          col += vec3(glow*0.35);
        }
      }
    }
  }

  // Energy ring (rays trigger)
  if(rays > 0.01){
    vec3 rN = normalize(vec3(0.2,0.9,0.1));
    float denom = dot(rd,rN);
    if(abs(denom) > 0.001){
      float tR = -dot(ro,rN)/denom;
      if(tR > 0.0 && tR < hitDist){
        vec3 rP = ro+rd*tR;
        float rD = length(rP);
        float ringR = pR+0.5;
        float rMask = 1.0 - smoothstep(0.0, 0.15, abs(rD-ringR));
        float ang = atan(rP.z, rP.x);
        float wave = pow(max(sin(ang*6.0-t*3.0),0.0),2.0);
        float rBright = rMask*rays*(0.3+wave*0.7)*(1.0+pulse*2.0);
        col += vec3(rBright*0.45);
      }
    }
  }

  // Pulse brightness
  col *= 1.0+pulse*0.4;

  // Corrupt
  if(corrupt>0.01){
    float shift=corrupt*0.15;
    col.r += shift*sin(origUv.y*50.0+t*20.0);
    col.b -= shift*cos(origUv.y*40.0-t*15.0);
    float band=step(0.92-corrupt*0.2, hash(vec2(floor(gl_FragCoord.y/2.0),floor(t*20.0))));
    col=mix(col, vec3(hash(gl_FragCoord.xy+t)), band*corrupt);
  }
  if(tear>0.01){
    float line=floor(gl_FragCoord.y/4.0);
    float rnd=hash(vec2(line,floor(t*12.0)));
    if(rnd>0.7-tear*0.4){col.r*=1.0+tear*0.5; col.b*=1.0-tear*0.3;}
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
