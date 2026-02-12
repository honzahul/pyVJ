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

float fbm(vec2 p){
  float v=0.,a=.5;
  for(int i=0;i<4;i++){v+=a*nse(p);p=p*2.1+.3;a*=.5;}
  return v;
}

mat2 rot(float a){float c=cos(a),s=sin(a);return mat2(c,-s,s,c);}
float sdBox(vec3 p,vec3 b){vec3 q=abs(p)-b;return length(max(q,0.))+min(max(q.x,max(q.y,q.z)),0.);}
float sdSph(vec3 p,float r){return length(p)-r;}

float terrainH(vec2 xz){
  vec2 mv = xz*.15 + vec2(t*cloudspeed*0.03, t*cloudspeed*0.02);
  return -1.+fbm(mv)*3.5 + cloudcover*0.5;
}

vec3 stoneCenter(int i, float h){
  float fi=float(i);
  float a=fi*1.57;
  return vec3(cos(a)*6., h+.7+pulse*.3, sin(a)*6.+t*.2);
}
vec3 stoneSize(int i){
  float fi=float(i);
  return vec3(.3, 1.+sin(fi*3.)*.3, .15);
}

float map(vec3 p){
  float h=terrainH(p.xz);
  float d=p.y-h;
  for(int i=0;i<4;i++){
    vec3 sp=p-stoneCenter(i,h);
    d=min(d, sdBox(sp, stoneSize(i)));
  }
  d=min(d, sdSph(p-vec3(4.,6.,-10.), 1.5));
  vec3 mp=p-vec3(-3., h+1.5, t*.15+5.);
  d=min(d, sdBox(mp, vec3(.15,1.8,.6)));
  return d;
}

vec3 calcN(vec3 p){
  vec2 e=vec2(.01,0);
  return normalize(vec3(
    map(p+e.xyy)-map(p-e.xyy),
    map(p+e.yxy)-map(p-e.yxy),
    map(p+e.yyx)-map(p-e.yyx)
  ));
}

// Edge glow for a single box
vec3 boxEdgeGlow(vec3 worldP, vec3 center, vec3 sz, vec3 tint, float espd){
  vec3 lp = worldP - center;
  float dist = sdBox(lp, sz);
  if(dist > 0.1) return vec3(0.);
  vec3 q = abs(lp);
  vec3 faceDist = abs(q - sz);
  float f1=faceDist.x, f2=faceDist.y, f3=faceDist.z;
  float minF = min(f1, min(f2,f3));
  float maxF = max(f1, max(f2,f3));
  float midF = f1+f2+f3 - minF - maxF;
  float edgeDist = length(vec2(minF, midF));
  float em = 1.0 - smoothstep(0.0, 0.15, edgeDist);
  float lt = pow(max(sin(lp.y*15. - t*espd*3.0), 0.0), 6.0)
           + pow(max(sin(lp.y*10. + t*espd*2.0 + 1.5), 0.0), 5.0) * 0.7
           + pow(max(sin((lp.x+lp.z)*12. + t*espd*2.0), 0.0), 6.0) * 0.5;
  lt = lt * (1.0 + edgepulse*5.0) + edgepulse*0.8;
  return tint * lt * em * edgeglow;
}

// Vertical beam glow visible along ray
vec3 beamRayGlow(vec3 ro, vec3 rd, vec2 bXZ, float baseY, float rv, float hitD, float hitMd){
  vec2 dxz = rd.xz;
  vec2 oxz = ro.xz - bXZ;
  float a = dot(dxz, dxz);
  if(a < 0.001) return vec3(0.0);
  float tR = max(-dot(oxz, dxz) / a, 0.0);
  if(tR <= 0.0 || (hitMd < 0.1 && tR > hitD)) return vec3(0.0);
  float minD = length(oxz + dxz * tR);
  float hitY = ro.y + rd.y * tR;
  float vFade = smoothstep(baseY - 0.5, baseY + 0.5, hitY) * exp(-(hitY - baseY) * 0.08);
  return vec3(0.3, 0.35, 0.75) * exp(-minD * minD * 5.0) * rv * vFade;
}

// Orb glow visible along ray (for sky + occluded check)
vec3 orbRayGlow(vec3 ro, vec3 rd, vec3 orbPos, float hitD, float hitMd, float orbVal){
  vec3 v = orbPos - ro;
  float tR = max(dot(v, rd), 0.0);
  float rpD = length(v - rd * tR);
  if(tR > 0.0 && (hitMd > 0.1 || tR < hitD))
    return vec3(0.4, 0.5, 0.9) * exp(-rpD*rpD*10.0) * orbVal * 0.6;
  return vec3(0.0);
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
  // Glitch: displace
  if(displace>0.01){
    vec2 block=floor(gl_FragCoord.xy/(20.+displace*30.));
    float rnd=hash(block+floor(t*8.));
    if(rnd > 0.75-displace*0.3) uv += (vec2(hash(block+0.1),hash(block+0.2))-0.5)*displace*0.4;
  }
  // Quake
  if(quake>0.01) uv += quake*0.08*vec2(sin(t*45.),cos(t*37.));

  // Camera
  float zmF=0.6+zm*1.5;
  float camA=t*0.06;
  float camR=9.0;
  float drift=t*0.2;
  vec3 ro=vec3(cos(camA)*camR+quake*0.3*sin(t*30.), 2.5+sin(t*0.12)*0.5+pulse*0.5, drift+sin(camA)*camR);
  vec3 ta=vec3(0, 1.5, drift);
  vec3 fwd=normalize(ta-ro);
  vec3 right=normalize(cross(fwd,vec3(0,1,0)));
  vec3 up=cross(right,fwd);
  vec3 rd=normalize(fwd*zmF + uv.x*right + uv.y*up);

  // Raymarch
  float d2=0.0, md=0.0;
  for(int i=0;i<64;i++){
    md=map(ro+rd*d2);
    if(md<0.002 || d2>30.0) break;
    d2+=md*0.7;
  }

  // Dark stormy sky
  vec3 skyCol=mix(vec3(0.01,0.01,0.02), vec3(0.04,0.03,0.06), max(rd.y,0.0));
  vec3 col=skyCol;

  // Precompute traveling orb positions
  float obSpd = orbspeed*2.0 + 0.3;
  vec3 sP0,sP1,sP2,sP3,mP;
  {
    float a0=0.*1.57; vec2 xz0=vec2(cos(a0)*6., sin(a0)*6.+t*.2);
    float a1=1.*1.57; vec2 xz1=vec2(cos(a1)*6., sin(a1)*6.+t*.2);
    float a2=2.*1.57; vec2 xz2=vec2(cos(a2)*6., sin(a2)*6.+t*.2);
    float a3=3.*1.57; vec2 xz3=vec2(cos(a3)*6., sin(a3)*6.+t*.2);
    vec2 mxz=vec2(-3., t*.15+5.);
    sP0=vec3(xz0.x, terrainH(xz0)+1.2, xz0.y);
    sP1=vec3(xz1.x, terrainH(xz1)+1.2, xz1.y);
    sP2=vec3(xz2.x, terrainH(xz2)+1.2, xz2.y);
    sP3=vec3(xz3.x, terrainH(xz3)+1.2, xz3.y);
    mP =vec3(mxz.x, terrainH(mxz)+2.0, mxz.y);
  }
  // 5 orbs traveling between stones/monolith with arc
  float f0=fract(t*obSpd*0.15), f1=fract(t*obSpd*0.15+0.25), f2=fract(t*obSpd*0.15+0.5);
  float f3=fract(t*obSpd*0.12), f4=fract(t*obSpd*0.12+0.5);
  vec3 orb0=mix(sP0,sP1,f0); orb0.y+=sin(f0*3.14159)*0.6;
  vec3 orb1=mix(sP1,sP2,f1); orb1.y+=sin(f1*3.14159)*0.6;
  vec3 orb2=mix(sP2,sP3,f2); orb2.y+=sin(f2*3.14159)*0.6;
  vec3 orb3=mix(sP3,mP, f3); orb3.y+=sin(f3*3.14159)*0.8;
  vec3 orb4=mix(mP, sP0,f4); orb4.y+=sin(f4*3.14159)*0.8;

  if(md<0.1){
    vec3 p=ro+rd*d2;
    vec3 n=calcN(p);
    float h=terrainH(p.xz);
    bool isTerrain = (p.y - h) < 0.1;

    // Lighting
    vec3 lDir=normalize(vec3(0.3,0.8,-0.2));
    float diff=max(dot(n,lDir),0.0)*0.5;
    float spec=pow(max(dot(reflect(rd,n),lDir),0.0), 16.0)*0.25;
    float fres=pow(1.0-max(dot(n,-rd),0.0), 3.0)*0.15;

    if(isTerrain){
      // Cloud-like terrain surface
      vec2 cUV = p.xz + vec2(t*cloudspeed*0.05, t*cloudspeed*0.03);
      float cTex = fbm(cUV * 0.5);
      float cDet = fbm(cUV * 2.0);
      vec3 cBase = mix(vec3(0.12,0.12,0.16), vec3(0.35,0.35,0.42), cTex);
      col = cBase * (diff*0.7 + 0.2);
      float sss = pow(max(dot(n, -lDir), 0.0), 2.0) * 0.08;
      col += vec3(0.1, 0.1, 0.15) * sss;
      col *= 0.85 + cDet * 0.3;
      col += vec3(0.005, 0.005, 0.02) * (1.0 - diff);
    } else {
      // Monoliths / stones - dark solid
      col=vec3(diff+0.02)+spec+fres;
    }

    // Edge glow on boxes (trigger)
    if(edgeglow > 0.01){
      float egSpd = edgespeed*4.0 + 0.5;
      vec3 eg = vec3(0.0);
      for(int i=0;i<4;i++){
        eg += boxEdgeGlow(p, stoneCenter(i,h), stoneSize(i), vec3(0.5,0.65,0.95), egSpd);
      }
      vec3 monoC = vec3(-3.0, h+1.5, t*0.15+5.0);
      vec3 monoS = vec3(0.15, 1.8, 0.6);
      eg += boxEdgeGlow(p, monoC, monoS, vec3(0.6,0.5,0.95), egSpd);
      col += eg;
    }

    // Traveling orb illumination on surfaces (trigger)
    if(orbs > 0.01){
      vec3 orbTint = vec3(0.3, 0.4, 0.85);
      float g = exp(-length(p-orb0)*1.5)
              + exp(-length(p-orb1)*1.5)
              + exp(-length(p-orb2)*1.5)
              + exp(-length(p-orb3)*1.5)
              + exp(-length(p-orb4)*1.5);
      col += orbTint * g * orbs;
    }

    // Rays - surface illumination from vertical beams
    if(rays > 0.01){
      vec3 rayTint = vec3(0.4, 0.45, 0.85);
      float g = exp(-length(p.xz-sP0.xz)*2.0)
              + exp(-length(p.xz-sP1.xz)*2.0)
              + exp(-length(p.xz-sP2.xz)*2.0)
              + exp(-length(p.xz-sP3.xz)*2.0)
              + exp(-length(p.xz-mP.xz)*1.5);
      col += rayTint * g * rays;
    }

    // Flash
    col += flash*0.8;

    // Fog
    float fogD=1.0-exp(-d2*(0.04+fogA*0.05));
    col=mix(col, vec3(0.02,0.02,0.04), fogD);
  }

  // Traveling orb glow visible in scene (even against sky)
  if(orbs > 0.01){
    col += orbRayGlow(ro, rd, orb0, d2, md, orbs);
    col += orbRayGlow(ro, rd, orb1, d2, md, orbs);
    col += orbRayGlow(ro, rd, orb2, d2, md, orbs);
    col += orbRayGlow(ro, rd, orb3, d2, md, orbs);
    col += orbRayGlow(ro, rd, orb4, d2, md, orbs);
  }

  // Rays - vertical light beams visible in scene
  if(rays > 0.01){
    col += beamRayGlow(ro, rd, sP0.xz, sP0.y, rays, d2, md);
    col += beamRayGlow(ro, rd, sP1.xz, sP1.y, rays, d2, md);
    col += beamRayGlow(ro, rd, sP2.xz, sP2.y, rays, d2, md);
    col += beamRayGlow(ro, rd, sP3.xz, sP3.y, rays, d2, md);
    col += beamRayGlow(ro, rd, mP.xz, mP.y, rays, d2, md);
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
  // Tear color
  if(tear>0.01){
    float line=floor(gl_FragCoord.y/4.0);
    float rnd=hash(vec2(line,floor(t*12.0)));
    if(rnd>0.7-tear*0.4){col.r*=1.0+tear*0.5; col.b*=1.0-tear*0.3;}
  }
  // Static
  if(noi>0.01){
    float n2=hash(gl_FragCoord.xy*1.3+fract(t*173.0));
    col=mix(col, vec3(n2), noi*0.7);
  }

  col *= 1.0-quake*0.3;
  col += (hash(gl_FragCoord.xy+fract(t*99.0))-0.5)*grn*0.15;

  // Vignette
  vec2 vig=gl_FragCoord.xy/R - 0.5;
  col *= 1.0-dot(vig,vig)*1.2;

  // Desaturate
  float lum=dot(col, vec3(0.3,0.59,0.11));
  col=mix(vec3(lum), col, 0.2);

  // Scanlines
  col *= 0.97+0.03*sin(gl_FragCoord.y*2.0);

  col=clamp(col, 0.0, 1.0);
  fragColor=vec4(col, 1.0);
}
