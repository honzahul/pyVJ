// Clouds scene — per-scene uniforms
uniform float u_p0, u_p1, u_p2, u_p3, u_p4;  // cloudcover, cloudspeed, edgeglow, edgespeed, orbspeed
uniform float u_t0, u_t1, u_t2;               // edgepulse, orbs, rays

float terrainH(vec2 xz){
  vec2 mv = xz*.15 + vec2(t*u_p1*0.03, t*u_p1*0.02);
  return -1.+fbm(mv)*3.5 + u_p0*0.5;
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
  lt = lt * (1.0 + u_t0*5.0) + u_t0*0.8;
  return tint * lt * em * u_p2;
}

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

vec3 orbRayGlow(vec3 ro, vec3 rd, vec3 orbPos, float hitD, float hitMd, float orbVal){
  vec3 v = orbPos - ro;
  float tR = max(dot(v, rd), 0.0);
  float rpD = length(v - rd * tR);
  if(tR > 0.0 && (hitMd > 0.1 || tR < hitD))
    return vec3(0.4, 0.5, 0.9) * exp(-rpD*rpD*10.0) * orbVal * 0.6;
  return vec3(0.0);
}

vec3 sceneRender(vec2 uv){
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
  float obSpd = u_p4*2.0 + 0.3;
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

    vec3 lDir=normalize(vec3(0.3,0.8,-0.2));
    float diff=max(dot(n,lDir),0.0)*0.5;
    float spec=pow(max(dot(reflect(rd,n),lDir),0.0), 16.0)*0.25;
    float fres=pow(1.0-max(dot(n,-rd),0.0), 3.0)*0.15;

    if(isTerrain){
      vec2 cUV = p.xz + vec2(t*u_p1*0.05, t*u_p1*0.03);
      float cTex = fbm(cUV * 0.5);
      float cDet = fbm(cUV * 2.0);
      vec3 cBase = mix(vec3(0.12,0.12,0.16), vec3(0.35,0.35,0.42), cTex);
      col = cBase * (diff*0.7 + 0.2);
      float sss = pow(max(dot(n, -lDir), 0.0), 2.0) * 0.08;
      col += vec3(0.1, 0.1, 0.15) * sss;
      col *= 0.85 + cDet * 0.3;
      col += vec3(0.005, 0.005, 0.02) * (1.0 - diff);
    } else {
      col=vec3(diff+0.02)+spec+fres;
    }

    if(u_p2 > 0.01){
      float egSpd = u_p3*4.0 + 0.5;
      vec3 eg = vec3(0.0);
      for(int i=0;i<4;i++){
        eg += boxEdgeGlow(p, stoneCenter(i,h), stoneSize(i), vec3(0.5,0.65,0.95), egSpd);
      }
      vec3 monoC = vec3(-3.0, h+1.5, t*0.15+5.0);
      vec3 monoS = vec3(0.15, 1.8, 0.6);
      eg += boxEdgeGlow(p, monoC, monoS, vec3(0.6,0.5,0.95), egSpd);
      col += eg;
    }

    if(u_t1 > 0.01){
      vec3 orbTint = vec3(0.3, 0.4, 0.85);
      float g = exp(-length(p-orb0)*1.5)
              + exp(-length(p-orb1)*1.5)
              + exp(-length(p-orb2)*1.5)
              + exp(-length(p-orb3)*1.5)
              + exp(-length(p-orb4)*1.5);
      col += orbTint * g * u_t1;
    }

    if(u_t2 > 0.01){
      vec3 rayTint = vec3(0.4, 0.45, 0.85);
      float g = exp(-length(p.xz-sP0.xz)*2.0)
              + exp(-length(p.xz-sP1.xz)*2.0)
              + exp(-length(p.xz-sP2.xz)*2.0)
              + exp(-length(p.xz-sP3.xz)*2.0)
              + exp(-length(p.xz-mP.xz)*1.5);
      col += rayTint * g * u_t2;
    }

    col += flash*0.8;

    float fogD=1.0-exp(-d2*(0.04+fogA*0.05));
    col=mix(col, vec3(0.02,0.02,0.04), fogD);
  }

  if(u_t1 > 0.01){
    col += orbRayGlow(ro, rd, orb0, d2, md, u_t1);
    col += orbRayGlow(ro, rd, orb1, d2, md, u_t1);
    col += orbRayGlow(ro, rd, orb2, d2, md, u_t1);
    col += orbRayGlow(ro, rd, orb3, d2, md, u_t1);
    col += orbRayGlow(ro, rd, orb4, d2, md, u_t1);
  }

  if(u_t2 > 0.01){
    col += beamRayGlow(ro, rd, sP0.xz, sP0.y, u_t2, d2, md);
    col += beamRayGlow(ro, rd, sP1.xz, sP1.y, u_t2, d2, md);
    col += beamRayGlow(ro, rd, sP2.xz, sP2.y, u_t2, d2, md);
    col += beamRayGlow(ro, rd, sP3.xz, sP3.y, u_t2, d2, md);
    col += beamRayGlow(ro, rd, mP.xz, mP.y, u_t2, d2, md);
  }

  col *= 1.0+pulse*0.4;

  return col;
}
