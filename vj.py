"""
MIDI Visual Server v2
=====================
pip install fastapi uvicorn websockets mido python-rtmidi moderngl pygame numpy
python vj2.py
Web UI: http://localhost:8765
"""

import asyncio, json, threading, time, sys, os, random
import pygame
from pygame.locals import *
import moderngl
import numpy as np
import mido
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse

# ============================================================
# DISPLAY
# ============================================================
DISPLAY = {
    "width": 1280,
    "height": 720,
    "fullscreen": False,
    "fps": 60,
}

# ============================================================
# CONFIG
# ============================================================
SCENES = ["clouds", "city", "forest"]

DEFAULT_CONFIG = {
    "scene": "clouds",
    "params": {
        "speed":     {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Speed"},
        "fog":       {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Fog"},
        "zoom":      {"value": 0.5, "min": 0.0, "max": 1.0, "label": "Zoom"},
        "grain":     {"value": 0.25,"min": 0.0, "max": 1.0, "label": "Grain"},
        "cloudcover": {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Cloud Cover"},
        "cloudspeed": {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Cloud Speed"},
        "edgeglow":  {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Edge Glow"},
        "edgespeed": {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Edge Speed"},
        "orbspeed":  {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Orb Speed"},
        "quality":   {"value": 0.5, "min": 0.25, "max": 1.0, "label": "Quality"},
    },
    "triggers": {
        "pulse":     {"label": "⚡ Pulse",     "decay": 0.88, "value": 0.0},
        "flash":     {"label": "💀 Flash",     "decay": 0.82, "value": 0.0},
        "quake":     {"label": "🌑 Quake",     "decay": 0.90, "value": 0.0},
        "tear":      {"label": "▦ Tear",       "decay": 0.93, "value": 0.0},
        "corrupt":   {"label": "▨ Corrupt",    "decay": 0.91, "value": 0.0},
        "displace":  {"label": "◰ Displace",   "decay": 0.92, "value": 0.0},
        "noise":     {"label": "▓ Static",     "decay": 0.90, "value": 0.0},
        "edgepulse": {"label": "◈ Edge Pulse", "decay": 0.90, "value": 0.0},
        "orbs":      {"label": "✦ Orbs",       "decay": 0.96, "value": 0.0},
        "rays":      {"label": "☀ Rays",       "decay": 0.93, "value": 0.0},
    },
    "toggles": {
        "slow":     {"label": "◷ Slow",      "value": False},
    },
    "midi_map": {},
    "midi_port": None,
    "midi_learn": False,
    "midi_learn_target": None,
}

config = json.loads(json.dumps(DEFAULT_CONFIG))
connected_ws = set()
midi_learn_mode = False
midi_learn_target = None
midi_counters = {}  # runtime hit counters per midi_key

# ============================================================
# SHADERS
# ============================================================
VERTEX_SHADER = """
#version 330
in vec2 in_pos;
void main() { gl_Position = vec4(in_pos, 0.0, 1.0); }
"""

FRAGMENT_SHADER_CLOUDS = """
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
"""

FRAGMENT_SHADER_CITY = """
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

float sdBox(vec3 p,vec3 b){vec3 q=abs(p)-b;return length(max(q,0.))+min(max(q.x,max(q.y,q.z)),0.);}

// City SDF: infinite grid of buildings with roads between them
// Block size 6.0, road width 2.0, building fills the rest
float cityMap(vec3 p){
  float ground = p.y; // ground plane at y=0

  // Repeating city grid
  float block = 6.0;
  float road = 2.0;
  vec2 cellID = floor(p.xz / block);
  vec2 cellP = mod(p.xz, block) - block*0.5; // -3..3

  // Road: if close to cell edge
  float roadDist = min(abs(cellP.x), abs(cellP.y));
  bool isRoad = roadDist > (block - road)*0.5; // outer 1.0 of each side is road

  float d = ground;
  if(!isRoad){
    // Building in this cell
    float bH = 1.0 + hash(cellID) * 8.0; // height 1-9
    float bW = 1.2 + hash(cellID+0.5) * 0.8; // width variation
    vec3 bp = vec3(cellP.x, p.y - bH*0.5, cellP.y);
    d = min(d, sdBox(bp, vec3(bW, bH*0.5, bW)));
  }
  return d;
}

vec3 cityNormal(vec3 p){
  vec2 e=vec2(0.01,0);
  return normalize(vec3(
    cityMap(p+e.xyy)-cityMap(p-e.xyy),
    cityMap(p+e.yxy)-cityMap(p-e.yxy),
    cityMap(p+e.yyx)-cityMap(p-e.yyx)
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
  // Glitch: displace
  if(displace>0.01){
    vec2 dblk=floor(gl_FragCoord.xy/(20.+displace*30.));
    float rnd=hash(dblk+floor(t*8.));
    if(rnd > 0.75-displace*0.3) uv += (vec2(hash(dblk+0.1),hash(dblk+0.2))-0.5)*displace*0.4;
  }
  // Quake
  if(quake>0.01) uv += quake*0.08*vec2(sin(t*45.),cos(t*37.));

  // Camera: fly straight down a street (x=0 is road center)
  float flySpd = 2.0 + cloudspeed * 5.0;
  float camZ = t * flySpd;
  float camX = sin(t*0.04)*0.4; // tiny sway within road
  float camH = 2.2 + zm*4.0 + sin(t*0.11)*0.3;
  vec3 ro = vec3(camX, camH + quake*2.0*sin(t*30.0), camZ);
  vec3 ta = vec3(camX*0.3, camH - 0.8, camZ + 25.0);
  float zmF = 0.8 + zm * 1.0;

  vec3 fwd=normalize(ta-ro);
  vec3 right=normalize(cross(fwd,vec3(0,1,0)));
  vec3 up=cross(right,fwd);
  vec3 rd=normalize(fwd*zmF + uv.x*right + uv.y*up);

  // Raymarch (48 steps for performance)
  float d2=0.0, md=0.0;
  for(int i=0;i<48;i++){
    md=cityMap(ro+rd*d2);
    if(md<0.01 || d2>60.0) break;
    d2+=md*0.8;
  }

  // Sky - dark overcast
  vec3 skyCol = mix(vec3(0.008,0.008,0.012), vec3(0.02,0.018,0.025), max(rd.y,0.0));
  if(cloudcover > 0.01 && rd.y > 0.0){
    float ct = (20.0-ro.y)/rd.y;
    if(ct > 0.0){
      vec2 cp = (ro.xz+rd.xz*ct)*0.05;
      float cn = nse(cp + t*cloudspeed*0.02)*nse(cp*2.1+t*cloudspeed*0.01);
      skyCol += vec3(0.02,0.02,0.025) * cn * cloudcover;
    }
  }
  vec3 col = skyCol;

  if(md < 0.1){
    vec3 p = ro+rd*d2;
    vec3 n = cityNormal(p);

    float block = 6.0;
    vec2 cellID = floor(p.xz / block);
    vec2 cellP = mod(p.xz, block) - block*0.5;
    float bH = 1.0 + hash(cellID) * 8.0;
    float bID = hash(cellID);
    bool isGround = p.y < 0.05;

    // Dim moonlight
    vec3 lDir = normalize(vec3(0.2,0.6,-0.3));
    float diff = max(dot(n,lDir),0.0)*0.15;
    float amb = 0.04;

    if(isGround){
      // Dark asphalt
      col = vec3(0.025,0.025,0.03) * (diff + amb);

      // Subtle road markings
      float roadDist = min(abs(cellP.x), abs(cellP.y));
      float lineM = abs(roadDist - 2.0);
      col += vec3(0.03,0.03,0.02) * (1.0 - smoothstep(0.0, 0.06, lineM));

      // Sparse traffic with bright fading light trails
      float spd = 0.4 + pulse * 1.5;
      float roadX = abs(cellP.x);
      float roadZ = abs(cellP.y);
      // Z-roads (few cars)
      if(roadX > 2.0 && hash(cellID) > 0.7){
        float carBase = t*spd*(0.15+hash(cellID)*0.1) + hash(cellID*3.0);
        float carZ = fract(carBase) * block - block*0.5;
        float carWZ = cellID.y*block + block*0.5 + carZ;
        float dzC = p.z - carWZ;
        float dxC = abs(cellP.x) - 2.5;
        // Headlight glow
        float dd = length(vec2(dzC, dxC));
        col += vec3(0.8) * exp(-dd*dd*25.0) * 0.4;
        // Long fading trail behind car
        float behind = max(-dzC, 0.0);
        float trailF = exp(-behind*0.35);
        float trailW = exp(-dxC*dxC*25.0);
        float trailMask = smoothstep(0.0, 0.15, -dzC);
        col += vec3(0.7) * trailF * trailW * trailMask * 0.5;
      }
      // X-roads (even fewer)
      if(roadZ > 2.0 && hash(cellID+7.0) > 0.8){
        float carBase = t*spd*(0.12+hash(cellID+20.0)*0.1) + hash(cellID*4.0);
        float carX = fract(carBase) * block - block*0.5;
        float carWX = cellID.x*block + block*0.5 + carX;
        float dxC = p.x - carWX;
        float dzC = abs(cellP.y) - 2.5;
        // Headlight glow
        float dd = length(vec2(dxC, dzC));
        col += vec3(0.8) * exp(-dd*dd*25.0) * 0.4;
        // Long fading trail behind car
        float behind = max(-dxC, 0.0);
        float trailF = exp(-behind*0.35);
        float trailW = exp(-dzC*dzC*25.0);
        float trailMask = smoothstep(0.0, 0.15, -dxC);
        col += vec3(0.7) * trailF * trailW * trailMask * 0.5;
      }

      // Foggy traffic lights at intersections
      if(roadX > 2.0 && roadZ > 2.0){
        // Each intersection has its own timing offset
        float tlHash = hash(cellID*17.0);
        float cycle = mod(t*0.3 + tlHash*20.0, 3.0); // 0-1 red, 1-2 orange, 2-3 green
        vec3 tlCol;
        if(cycle < 1.0) tlCol = vec3(0.8,0.08,0.05);
        else if(cycle < 1.5) tlCol = vec3(0.8,0.5,0.05);
        else tlCol = vec3(0.08,0.7,0.1);
        // Only some intersections have lights
        if(tlHash > 0.35){
          // Glow position: near corner of intersection, slightly elevated feel via spread
          vec2 tlP = vec2(abs(cellP.x)-2.3, abs(cellP.y)-2.3);
          float tlD = length(tlP);
          float glow = exp(-tlD*tlD*1.5) * 0.18;
          // Foggy haze around the light
          float haze = exp(-tlD*0.6) * 0.04;
          col += tlCol * (glow + haze);
        }
      }

      // Wet reflection
      if(cloudcover > 0.01){
        float wet = nse(p.xz*2.0+t*0.05) * cloudcover;
        col += col * wet * 1.2;
      }

    } else {
      // Pure black buildings - only edges and windows glow
      col = vec3(0.0);

      // Windows - mostly dark, rare dim warm light
      bool wallX = abs(n.x) > 0.5;
      bool wallZ = abs(n.z) > 0.5;
      if(wallX || wallZ){
        vec2 wUV;
        if(wallX) wUV = vec2(p.z, p.y);
        else wUV = vec2(p.x, p.y);

        vec2 wGrid = fract(wUV * vec2(1.5, 2.0));
        vec2 wID = floor(wUV*vec2(1.5,2.0));
        float flicker = hash(wID + cellID*13.0 + floor(t*0.3 + pulse*3.0));
        // 3 tiers: dark (<thresh), dim, bright
        float winThresh = 0.82 - pulse*0.5 - flash*0.3;
        float winOn = step(winThresh, flicker);
        // Bright windows: subset of lit ones (hash > 0.95)
        float brightHash = hash(wID + cellID*29.0);
        float brightness = mix(0.12, 0.5, step(0.92, brightHash));
        float winShape = smoothstep(0.1,0.2,wGrid.x) * (1.0-smoothstep(0.8,0.9,wGrid.x))
                       * smoothstep(0.1,0.2,wGrid.y) * (1.0-smoothstep(0.8,0.9,wGrid.y));
        vec3 winCol = vec3(0.5,0.45,0.3);
        col += winCol * winShape * winOn * brightness * (1.0 + flash * 2.0);
      }

      // Rooftop
      if(n.y > 0.5){
        col = vec3(0.0);
        // Red beacon on tall buildings
        if(bID > 0.7){
          float beacon = pow(sin(t*2.0+bID*10.0)*0.5+0.5, 3.0);
          float dd = length(cellP);
          col += vec3(0.8,0.05,0.02) * exp(-dd*dd*3.0) * beacon * 0.4;
        }
      }

      // Building outline glow - thin lines on actual edges
      if(edgeglow > 0.01){
        float bW = 1.2 + hash(cellID+0.5)*0.8;
        float edgeD = 100.0;
        if(abs(n.x) > 0.5){
          // X-wall: edges at cellP.y=±bW, p.y=0, p.y=bH
          float ey = abs(abs(cellP.y) - bW);
          edgeD = min(ey, min(abs(p.y - bH), p.y));
        } else if(abs(n.z) > 0.5){
          // Z-wall: edges at cellP.x=±bW, p.y=0, p.y=bH
          float ex = abs(abs(cellP.x) - bW);
          edgeD = min(ex, min(abs(p.y - bH), p.y));
        } else if(n.y > 0.5){
          // Rooftop: edges at cellP.x=±bW, cellP.y=±bW
          edgeD = min(abs(abs(cellP.x)-bW), abs(abs(cellP.y)-bW));
        }
        float em = 1.0 - smoothstep(0.0, 0.06, edgeD);
        float lt = 1.0 + edgepulse*3.0;
        col += vec3(0.7) * em * lt * edgeglow * 0.4;
      }
    }

    // Heavy distance fog
    float fogD = 1.0 - exp(-d2*d2*0.0006*(1.0+fogA*4.0));
    col = mix(col, skyCol, fogD);
  }

  // Flash - dim
  col += flash * 0.2;
  col *= 1.0 + pulse * 0.3;

  // Orbs: dim red floating embers
  if(orbs > 0.01){
    float ospd = orbspeed*2.0+0.3;
    for(int i=0;i<5;i++){
      float fi=float(i);
      vec3 oP = vec3(sin(t*ospd*0.2+fi*1.3)*8.0, 4.0+sin(t*ospd*0.3+fi)*2.0, ro.z+cos(t*ospd*0.15+fi*1.7)*8.0);
      vec3 v = oP - ro;
      float tR = max(dot(v,rd),0.0);
      float rpD = length(v - rd*tR);
      col += vec3(0.6,0.08,0.03) * exp(-rpD*rpD*4.0) * orbs * 0.4;
    }
  }

  // Rays: dim red searchlights
  if(rays > 0.01){
    for(int i=0;i<3;i++){
      float fi=float(i);
      vec3 bO = vec3(hash(vec2(fi,0.0))*20.0-10.0, 0.0, ro.z + hash(vec2(fi,1.0))*20.0-10.0);
      float angle = t*0.3+fi*2.09;
      vec3 bDir = normalize(vec3(sin(angle)*0.3, 1.0, cos(angle)*0.3));
      vec3 v = bO - ro;
      vec3 cr = cross(rd, bDir);
      float denom = dot(cr,cr);
      if(denom > 0.001){
        float perp = abs(dot(v, cr)) / sqrt(denom);
        float beam = exp(-perp*perp*2.0) * rays * 0.08;
        col += vec3(0.6,0.06,0.03) * beam;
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
    if(rnd2>0.7-tear*0.4){col.r*=1.0+tear*0.5; col.b*=1.0-tear*0.3;}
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

  // Full black & white
  float lum=dot(col,vec3(0.3,0.59,0.11));
  col=vec3(lum);

  // Scanlines
  col *= 0.97+0.03*sin(gl_FragCoord.y*2.0);

  col=clamp(col, 0.0, 1.0);
  fragColor=vec4(col, 1.0);
}
"""

FRAGMENT_SHADER_FOREST = """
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
"""

# ============================================================
# RENDER ENGINE
# ============================================================
class RenderEngine:
    def __init__(self):
        self.running = True
        self.t = 0
        self.last_time = None

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        pygame.init()
        info = pygame.display.Info()
        w = DISPLAY["width"] or info.current_w
        h = DISPLAY["height"] or info.current_h
        flags = DOUBLEBUF | OPENGL
        if DISPLAY["fullscreen"]:
            flags |= FULLSCREEN
        screen = pygame.display.set_mode((w, h), flags)

        ctx = moderngl.create_context()

        shader_sources = {
            "clouds": FRAGMENT_SHADER_CLOUDS,
            "city": FRAGMENT_SHADER_CITY,
            "forest": FRAGMENT_SHADER_FOREST,
        }
        progs = {}
        vaos = {}
        vbo = ctx.buffer(np.array([-1,-1,1,-1,-1,1,1,1], dtype='f4').tobytes())
        for name, frag in shader_sources.items():
            try:
                p = ctx.program(vertex_shader=VERTEX_SHADER, fragment_shader=frag)
                progs[name] = p
                vaos[name] = ctx.simple_vertex_array(p, vbo, 'in_pos')
                print(f"Shader '{name}' compiled OK")
            except Exception as e:
                print(f"SHADER ERROR ({name}): {e}")

        if not progs:
            pygame.quit()
            return

        active_scene = config.get("scene", "clouds")
        if active_scene not in progs:
            active_scene = next(iter(progs))
        prog = progs[active_scene]
        vao = vaos[active_scene]

        # Blit shader for upscaling low-res FBO
        blit_prog = ctx.program(
            vertex_shader='#version 330\nin vec2 in_pos;out vec2 uv;void main(){uv=in_pos*0.5+0.5;gl_Position=vec4(in_pos,0,1);}',
            fragment_shader='#version 330\nuniform sampler2D tex;in vec2 uv;out vec4 f;void main(){f=texture(tex,uv);}',
        )
        blit_vao = ctx.simple_vertex_array(blit_prog, vbo, 'in_pos')

        # Render at lower resolution, blit to screen
        fbo = None
        fbo_tex = None
        current_scale = -1.0  # force initial setup
        rw, rh = w, h

        def rebuild_fbo(scale):
            nonlocal fbo, fbo_tex, current_scale, rw, rh
            if fbo_tex:
                fbo_tex.release()
                fbo.release()
                fbo = None
                fbo_tex = None
            current_scale = scale
            rw, rh = max(1, int(w * scale)), max(1, int(h * scale))
            fbo_tex = ctx.texture((rw, rh), 4)
            fbo_tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
            fbo = ctx.framebuffer(color_attachments=[fbo_tex])
            for p in progs.values():
                try: p['R'].value = (float(rw), float(rh))
                except KeyError: pass
            print(f"Quality: {scale:.0%} ({rw}x{rh} -> {w}x{h})")

        # helper to set uniforms safely
        def su(name, val):
            try:
                prog[name].value = val
            except KeyError:
                pass

        clock = pygame.time.Clock()
        self.last_time = time.time()

        while self.running:
            for ev in pygame.event.get():
                if ev.type == QUIT or (ev.type == KEYDOWN and ev.key == K_ESCAPE):
                    self.running = False
                    break

            now = time.time()
            dt = now - self.last_time
            self.last_time = now

            # Scene switch
            new_scene = config.get("scene", "clouds")
            if new_scene in progs and new_scene != active_scene:
                active_scene = new_scene
                prog = progs[active_scene]
                vao = vaos[active_scene]
                prog['R'].value = (float(rw), float(rh))
                print(f"Scene: {active_scene}")

            p = config["params"]
            q = p["quality"]["value"]
            if abs(q - current_scale) > 0.01:
                rebuild_fbo(q)

            spd = p["speed"]["value"]
            slow = 1.0 if config["toggles"]["slow"]["value"] else 0.0
            speed_mul = 0.15 if slow > 0 else (0.1 + spd * 1.2)
            self.t += dt * speed_mul

            # decay triggers
            for name, trig in config["triggers"].items():
                trig["value"] *= trig["decay"]

            # set uniforms
            su('t', self.t)
            su('fogA', p["fog"]["value"])
            su('zm', p["zoom"]["value"])
            su('grn', p["grain"]["value"])
            su('pulse', config["triggers"]["pulse"]["value"])
            su('flash', config["triggers"]["flash"]["value"])
            su('quake', config["triggers"]["quake"]["value"])
            su('tear', config["triggers"]["tear"]["value"])
            su('corrupt', config["triggers"]["corrupt"]["value"])
            su('displace', config["triggers"]["displace"]["value"])
            su('noi', config["triggers"]["noise"]["value"])
            su('cloudcover', p["cloudcover"]["value"])
            su('cloudspeed', p["cloudspeed"]["value"])
            su('edgeglow', p["edgeglow"]["value"])
            su('edgepulse', config["triggers"]["edgepulse"]["value"])
            su('edgespeed', p["edgespeed"]["value"])
            su('orbs', config["triggers"]["orbs"]["value"])
            su('orbspeed', p["orbspeed"]["value"])
            su('rays', config["triggers"]["rays"]["value"])

            fbo.use()
            ctx.viewport = (0, 0, rw, rh)
            ctx.clear()
            vao.render(moderngl.TRIANGLE_STRIP)
            ctx.screen.use()
            ctx.viewport = (0, 0, w, h)
            fbo_tex.use(location=0)
            blit_vao.render(moderngl.TRIANGLE_STRIP)
            pygame.display.flip()
            clock.tick(DISPLAY["fps"])

        pygame.quit()

# ============================================================
# MIDI ENGINE
# ============================================================
class MidiEngine:
    def __init__(self):
        self.running = True
        self.port = None

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        global midi_learn_mode, midi_learn_target
        ports = mido.get_input_names()
        print(f"MIDI ports: {ports}")
        if not ports:
            print("No MIDI ports. Running without MIDI.")
            return
        try:
            port_name = config.get("midi_port")
            if port_name and port_name in ports:
                self.port = mido.open_input(port_name)
            else:
                self.port = mido.open_input(ports[0])
            print(f"Opened MIDI: {self.port.name}")
        except Exception as e:
            print(f"MIDI error: {e}")
            return

        while self.running:
            for msg in self.port.iter_pending():
                # MIDI Stop: reset all counters
                if msg.type == 'stop':
                    midi_counters.clear()
                    continue

                midi_key = None
                midi_value = 0
                if msg.type == 'note_on' and msg.velocity > 0:
                    midi_key = f"ch{msg.channel}:note:{msg.note}"
                    midi_value = msg.velocity / 127.0
                elif msg.type == 'control_change':
                    midi_key = f"ch{msg.channel}:cc:{msg.control}"
                    midi_value = msg.value / 127.0
                if midi_key is None:
                    continue

                if midi_learn_mode and midi_learn_target:
                    config["midi_map"][midi_key] = midi_learn_target.copy()
                    midi_learn_mode = False
                    midi_learn_target = None
                    broadcast_sync({"type": "midi_learned", "key": midi_key, "target": config["midi_map"][midi_key]})
                    broadcast_sync({"type": "config", "config": get_client_config()})
                    continue

                mapping = config["midi_map"].get(midi_key)
                if mapping:
                    # Check probability / counter mode
                    mode = mapping.get("mode", "always")
                    should_fire = True
                    if mode == "prob":
                        should_fire = random.random() < mapping.get("prob", 1.0)
                    elif mode == "every":
                        midi_counters[midi_key] = midi_counters.get(midi_key, 0) + 1
                        pos = mapping.get("every_pos", 1)
                        total = mapping.get("every_total", 4)
                        should_fire = midi_counters[midi_key] == pos
                        if midi_counters[midi_key] >= total:
                            midi_counters[midi_key] = 0

                    tgt = mapping["target"]
                    mtype = mapping["type"]
                    if should_fire:
                        if mtype == "trigger" and tgt in config["triggers"]:
                            config["triggers"][tgt]["value"] = 1.0
                            broadcast_sync({"type": "trigger_fire", "name": tgt})
                        elif mtype == "toggle" and tgt in config["toggles"]:
                            config["toggles"][tgt]["value"] = not config["toggles"][tgt]["value"]
                            broadcast_sync({"type": "toggle", "name": tgt, "value": config["toggles"][tgt]["value"]})
                    if mtype == "param" and tgt in config["params"]:
                        p = config["params"][tgt]
                        p["value"] = p["min"] + midi_value * (p["max"] - p["min"])
                        broadcast_sync({"type": "param", "name": tgt, "value": p["value"]})
                broadcast_sync({"type": "midi_activity", "key": midi_key, "value": midi_value})
            time.sleep(0.005)

# ============================================================
# WEB SERVER
# ============================================================
app = FastAPI()
loop = None

def broadcast_sync(msg):
    if loop and connected_ws:
        data = json.dumps(msg)
        for ws in list(connected_ws):
            asyncio.run_coroutine_threadsafe(ws.send_text(data), loop)

def get_client_config():
    return {
        "scene": config.get("scene", "clouds"),
        "scenes": SCENES,
        "params": {k: {"value": v["value"], "min": v["min"], "max": v["max"], "label": v["label"]}
                   for k, v in config["params"].items()},
        "triggers": {k: {"label": v["label"]} for k, v in config["triggers"].items()},
        "toggles": {k: {"label": v["label"], "value": v["value"]} for k, v in config["toggles"].items()},
        "midi_map": config["midi_map"],
        "midi_ports": mido.get_input_names(),
    }

@app.get("/")
async def index():
    return HTMLResponse(WEB_UI_HTML)

@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    global midi_learn_mode, midi_learn_target
    await ws.accept()
    connected_ws.add(ws)
    try:
        await ws.send_text(json.dumps({"type": "config", "config": get_client_config()}))
        while True:
            data = json.loads(await ws.receive_text())
            cmd = data.get("cmd")
            if cmd == "set_scene":
                name = data["name"]
                if name in SCENES:
                    config["scene"] = name
                    broadcast_sync({"type": "scene", "name": name})
            elif cmd == "set_param":
                name = data["name"]
                if name in config["params"]:
                    config["params"][name]["value"] = float(data["value"])
            elif cmd == "fire_trigger":
                name = data["name"]
                if name in config["triggers"]:
                    config["triggers"][name]["value"] = 1.0
            elif cmd == "set_toggle":
                name = data["name"]
                if name in config["toggles"]:
                    config["toggles"][name]["value"] = bool(data["value"])
            elif cmd == "midi_learn":
                midi_learn_target = {"target": data["target"], "type": data["mtype"]}
                midi_learn_mode = True
                await ws.send_text(json.dumps({"type": "midi_learn_waiting", "target": data["target"]}))
            elif cmd == "midi_set_mode":
                key = data["key"]
                if key in config["midi_map"]:
                    m = config["midi_map"][key]
                    m["mode"] = data.get("mode", "always")
                    m["prob"] = float(data.get("prob", 0.5))
                    m["every_pos"] = int(data.get("every_pos", 1))
                    m["every_total"] = int(data.get("every_total", 4))
                    midi_counters.pop(key, None)
                await ws.send_text(json.dumps({"type": "config", "config": get_client_config()}))
            elif cmd == "midi_unmap":
                key = data["key"]
                if key in config["midi_map"]:
                    del config["midi_map"][key]
                await ws.send_text(json.dumps({"type": "config", "config": get_client_config()}))
            elif cmd == "save_config":
                with open("midi_visual_config.json", "w") as f:
                    json.dump({"scene": config.get("scene", "clouds"),
                               "params": {k: v["value"] for k, v in config["params"].items()},
                               "toggles": {k: v["value"] for k, v in config["toggles"].items()},
                               "midi_map": config["midi_map"]}, f, indent=2)
                await ws.send_text(json.dumps({"type": "saved"}))
            elif cmd == "load_config":
                if os.path.exists("midi_visual_config.json"):
                    with open("midi_visual_config.json") as f:
                        saved = json.load(f)
                    for k, v in saved.get("params", {}).items():
                        if k in config["params"]: config["params"][k]["value"] = v
                    for k, v in saved.get("toggles", {}).items():
                        if k in config["toggles"]: config["toggles"][k]["value"] = v
                    config["midi_map"] = saved.get("midi_map", {})
                    s = saved.get("scene", "clouds")
                    if s in SCENES: config["scene"] = s
                await ws.send_text(json.dumps({"type": "config", "config": get_client_config()}))
    except WebSocketDisconnect:
        pass
    finally:
        connected_ws.discard(ws)

# ============================================================
# WEB UI
# ============================================================
WEB_UI_HTML = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,user-scalable=no">
<title>MIDI Visual Control</title>
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{background:#0a0a10;color:#ccc;font-family:'Courier New',monospace;padding:12px;touch-action:manipulation;-webkit-user-select:none;user-select:none}
h2{font-size:13px;color:#555;text-transform:uppercase;letter-spacing:2px;margin:12px 0 8px;border-bottom:1px solid #1a1a1a;padding-bottom:4px}
.row{display:flex;gap:6px;margin-bottom:6px;flex-wrap:wrap}
.btn{padding:14px 8px;border:1px solid #2a2a2a;border-radius:5px;background:#0e0e18;font-size:14px;color:#888;font-family:inherit;cursor:pointer;text-align:center;flex:1;min-width:80px;touch-action:manipulation;transition:all .08s}
.btn:active{transform:scale(.95)}
.btn.on{background:#fff;color:#000;border-color:#fff}
.btn.fire{background:#ff3366;color:#fff;border-color:#ff3366}
.btn.learn{background:#ffaa00;color:#000;border-color:#ffaa00;animation:blink .5s infinite}
@keyframes blink{50%{opacity:.5}}
.sw{display:flex;align-items:center;gap:8px;margin-bottom:8px}
.sw span{font-size:12px;color:#666;min-width:55px}
.sw input{flex:1;-webkit-appearance:none;height:6px;background:#1a1a2a;outline:none;border-radius:3px}
.sw input::-webkit-slider-thumb{-webkit-appearance:none;width:24px;height:24px;background:#888;border-radius:50%}
.sw .vl{font-size:11px;color:#555;min-width:35px;text-align:right}
.midi-ind{display:inline-block;width:8px;height:8px;border-radius:50%;background:#333;margin-left:6px;transition:background .1s}
.midi-ind.active{background:#0f0}
.map-item{font-size:11px;color:#666;padding:4px 8px;background:#0a0a12;border:1px solid #1a1a1a;border-radius:3px;margin:2px;display:inline-flex;align-items:center;gap:6px}
.map-item .del{color:#f44;cursor:pointer;font-weight:bold}
.status{font-size:10px;color:#333;text-align:center;margin-top:8px}
.action-row{display:flex;gap:6px;margin-top:10px}
.action-btn{padding:10px;border:1px solid #2a2a2a;border-radius:4px;background:#0e0e18;color:#666;font-size:12px;cursor:pointer;flex:1;text-align:center;font-family:inherit}
.action-btn:active{background:#1a1a2a}
.section{background:#08080e;border:1px solid #151520;border-radius:6px;padding:10px;margin-bottom:10px}
</style>
</head>
<body>
<div class="section"><h2>Scene</h2><div class="row" id="scenes"></div></div>
<div class="section"><h2>Triggers <span class="midi-ind" id="midi-light"></span></h2><div class="row" id="triggers"></div></div>
<div class="section"><h2>Toggles</h2><div class="row" id="toggles"></div></div>
<div class="section"><h2>Parameters</h2><div id="params"></div></div>
<div class="section"><h2>MIDI Mapping</h2><div id="midi-map"></div><div style="margin-top:8px"><div class="row" id="learn-targets"></div></div><div id="learn-status" style="font-size:11px;color:#ffaa00;margin-top:4px"></div></div>
<div class="action-row"><div class="action-btn" id="save-btn">Save</div><div class="action-btn" id="load-btn">Load</div></div>
<div class="status" id="status">connecting...</div>
<script>
let ws,cfg={};
function connect(){
  ws=new WebSocket('ws://'+location.host+'/ws');
  ws.onopen=()=>document.getElementById('status').textContent='connected';
  ws.onclose=()=>{document.getElementById('status').textContent='disconnected';setTimeout(connect,2000)};
  ws.onmessage=e=>{
    const d=JSON.parse(e.data);
    if(d.type==='config'){cfg=d.config;buildUI()}
    else if(d.type==='trigger_fire')flashBtn(d.name);
    else if(d.type==='toggle')updateToggle(d.name,d.value);
    else if(d.type==='param')updateParam(d.name,d.value);
    else if(d.type==='midi_activity')flashMidi();
    else if(d.type==='midi_learn_waiting')document.getElementById('learn-status').textContent='Waiting: '+d.target;
    else if(d.type==='midi_learned'){document.getElementById('learn-status').textContent='Mapped '+d.key;setTimeout(()=>document.getElementById('learn-status').textContent='',3000)}
    else if(d.type==='scene'){cfg.scene=d.name;document.querySelectorAll('[data-scene]').forEach(b=>b.classList.toggle('on',b.dataset.scene===d.name))}
    else if(d.type==='saved'){document.getElementById('status').textContent='saved';setTimeout(()=>document.getElementById('status').textContent='connected',2000)}
  };
}
function send(o){if(ws&&ws.readyState===1)ws.send(JSON.stringify(o))}
function flashBtn(n){const e=document.getElementById('trig-'+n);if(e){e.classList.add('fire');setTimeout(()=>e.classList.remove('fire'),200)}}
function flashMidi(){const e=document.getElementById('midi-light');e.classList.add('active');setTimeout(()=>e.classList.remove('active'),150)}
function updateToggle(n,v){const e=document.getElementById('tog-'+n);if(e)e.classList.toggle('on',v)}
function updateParam(n,v){const e=document.getElementById('par-'+n),vl=document.getElementById('parv-'+n);if(e)e.value=v*100;if(vl)vl.textContent=Math.round(v*100)}
function buildUI(){
  let h='';
  const sceneLabels={'clouds':'Clouds','city':'City Traffic'};
  for(const s of (cfg.scenes||['clouds'])){
    h+='<div class="btn'+(cfg.scene===s?' on':'')+'" data-scene="'+s+'">'+(sceneLabels[s]||s)+'</div>';
  }
  document.getElementById('scenes').innerHTML=h;
  document.querySelectorAll('[data-scene]').forEach(el=>{el.addEventListener('pointerdown',e=>{
    e.preventDefault();send({cmd:'set_scene',name:el.dataset.scene});
    document.querySelectorAll('[data-scene]').forEach(b=>b.classList.remove('on'));el.classList.add('on');cfg.scene=el.dataset.scene;
  })});
  h='';
  for(const[k,v]of Object.entries(cfg.triggers||{}))h+='<div class="btn" id="trig-'+k+'" data-t="'+k+'">'+v.label+'</div>';
  document.getElementById('triggers').innerHTML=h;
  document.querySelectorAll('[data-t]').forEach(el=>{el.addEventListener('pointerdown',e=>{e.preventDefault();send({cmd:'fire_trigger',name:el.dataset.t});el.classList.add('fire');setTimeout(()=>el.classList.remove('fire'),200)})});
  h='';
  for(const[k,v]of Object.entries(cfg.toggles||{}))h+='<div class="btn'+(v.value?' on':'')+'" id="tog-'+k+'" data-g="'+k+'">'+v.label+'</div>';
  document.getElementById('toggles').innerHTML=h;
  document.querySelectorAll('[data-g]').forEach(el=>{el.addEventListener('pointerdown',e=>{e.preventDefault();const on=!el.classList.contains('on');el.classList.toggle('on',on);send({cmd:'set_toggle',name:el.dataset.g,value:on})})});
  h='';
  for(const[k,v]of Object.entries(cfg.params||{}))h+='<div class="sw"><span>'+v.label+'</span><input type="range" id="par-'+k+'" min="0" max="100" value="'+Math.round(v.value*100)+'" data-p="'+k+'"><span class="vl" id="parv-'+k+'">'+Math.round(v.value*100)+'</span></div>';
  document.getElementById('params').innerHTML=h;
  document.querySelectorAll('[data-p]').forEach(el=>{el.addEventListener('input',()=>{document.getElementById('parv-'+el.dataset.p).textContent=el.value;send({cmd:'set_param',name:el.dataset.p,value:el.value/100})})});
  h='';
  for(const[key,m]of Object.entries(cfg.midi_map||{})){
    const mode=m.mode||'always',prob=m.prob||0.5,ePos=m.every_pos||1,eTotal=m.every_total||4;
    h+='<div class="map-row" style="display:flex;align-items:center;gap:6px;margin:3px 0;font-size:11px">';
    h+='<span style="color:#aaa;min-width:120px">'+key+' &gt; '+m.target+'</span>';
    h+='<select data-mmode="'+key+'" style="background:#111;color:#fff;border:1px solid #333;font-size:10px">';
    h+='<option value="always"'+(mode==='always'?' selected':'')+'>always</option>';
    h+='<option value="prob"'+(mode==='prob'?' selected':'')+'>prob</option>';
    h+='<option value="every"'+(mode==='every'?' selected':'')+'>every</option></select>';
    h+='<input data-mval="'+key+'" value="'+(mode==='prob'?Math.round(prob*100):ePos+':'+eTotal)+'" style="width:44px;background:#111;color:#fff;border:1px solid #333;font-size:10px;text-align:center;display:'+(mode==='always'?'none':'inline')+'">';
    h+='<span data-munit="'+key+'" style="font-size:9px;color:#666;display:'+(mode==='always'?'none':'inline')+'">'+(mode==='prob'?'%':'')+'</span>';
    h+=' <span class="del" data-mk="'+key+'" style="cursor:pointer;color:#f44">x</span></div>';
  }
  document.getElementById('midi-map').innerHTML=h||'<span style="font-size:11px;color:#333">No mappings</span>';
  document.querySelectorAll('[data-mk]').forEach(el=>{el.addEventListener('pointerdown',e=>{e.preventDefault();send({cmd:'midi_unmap',key:el.dataset.mk})})});
  function sendMode(k){
    const sel=document.querySelector('[data-mmode="'+k+'"]');
    const valEl=document.querySelector('[data-mval="'+k+'"]');
    const mode=sel.value,raw=valEl.value;
    let msg={cmd:'midi_set_mode',key:k,mode:mode,prob:0.5,every_pos:1,every_total:4};
    if(mode==='prob')msg.prob=parseInt(raw)/100;
    else if(mode==='every'){const p=raw.split(':');msg.every_pos=parseInt(p[0])||1;msg.every_total=parseInt(p[1])||4;}
    send(msg);
  }
  document.querySelectorAll('[data-mmode]').forEach(sel=>{sel.addEventListener('change',()=>{
    const k=sel.dataset.mmode,mode=sel.value;
    const valEl=document.querySelector('[data-mval="'+k+'"]');
    const unitEl=document.querySelector('[data-munit="'+k+'"]');
    valEl.style.display=mode==='always'?'none':'inline';
    unitEl.style.display=mode==='always'?'none':'inline';
    unitEl.textContent=mode==='prob'?'%':'';
    valEl.value=mode==='prob'?'50':'1:4';
    sendMode(k);
  })});
  document.querySelectorAll('[data-mval]').forEach(inp=>{inp.addEventListener('change',()=>{sendMode(inp.dataset.mval)})});
  h='<div style="font-size:10px;color:#444;margin-bottom:4px">Tap to MIDI-learn:</div>';
  for(const[k,v]of Object.entries(cfg.triggers||{}))h+='<div class="btn" style="font-size:10px;padding:8px 4px" data-learn="'+k+'" data-lt="trigger">'+v.label+'</div>';
  for(const[k,v]of Object.entries(cfg.toggles||{}))h+='<div class="btn" style="font-size:10px;padding:8px 4px" data-learn="'+k+'" data-lt="toggle">'+v.label+'</div>';
  for(const[k,v]of Object.entries(cfg.params||{}))h+='<div class="btn" style="font-size:10px;padding:8px 4px" data-learn="'+k+'" data-lt="param">'+v.label+'</div>';
  document.getElementById('learn-targets').innerHTML=h;
  document.querySelectorAll('[data-learn]').forEach(el=>{el.addEventListener('pointerdown',e=>{e.preventDefault();send({cmd:'midi_learn',target:el.dataset.learn,mtype:el.dataset.lt});el.classList.add('learn');setTimeout(()=>el.classList.remove('learn'),5000)})});
}
document.getElementById('save-btn').addEventListener('pointerdown',e=>{e.preventDefault();send({cmd:'save_config'})});
document.getElementById('load-btn').addEventListener('pointerdown',e=>{e.preventDefault();send({cmd:'load_config'})});
connect();

// Keyboard shortcuts
document.addEventListener('keydown',e=>{
  if(e.repeat)return;
  const triggerKeys={
    '1':'pulse','2':'flash','3':'quake',
    '4':'tear','5':'corrupt','6':'displace',
    '7':'noise','8':'edgepulse','9':'orbs','0':'rays'
  };
  const toggleKeys={
  };
  if(e.key==='Tab'){
    e.preventDefault();
    const scenes=cfg.scenes||['clouds'];
    const idx=(scenes.indexOf(cfg.scene||'clouds')+1)%scenes.length;
    send({cmd:'set_scene',name:scenes[idx]});cfg.scene=scenes[idx];
    document.querySelectorAll('[data-scene]').forEach(b=>b.classList.toggle('on',b.dataset.scene===cfg.scene));
    return;
  }
  if(triggerKeys[e.key]){
    send({cmd:'fire_trigger',name:triggerKeys[e.key]});
    flashBtn(triggerKeys[e.key]);
  }
  if(toggleKeys[e.key]){
    const n=toggleKeys[e.key];
    const el=document.getElementById('tog-'+n);
    if(el){
      const on=!el.classList.contains('on');
      el.classList.toggle('on',on);
      send({cmd:'set_toggle',name:n,value:on});
    }
  }
});
</script>
</body>
</html>
"""

# ============================================================
# MAIN
# ============================================================
def main():
    global loop
    if os.path.exists("midi_visual_config.json"):
        try:
            with open("midi_visual_config.json") as f:
                saved = json.load(f)
            for k, v in saved.get("params", {}).items():
                if k in config["params"]: config["params"][k]["value"] = v
            for k, v in saved.get("toggles", {}).items():
                if k in config["toggles"]: config["toggles"][k]["value"] = v
            config["midi_map"] = saved.get("midi_map", {})
            s = saved.get("scene", "clouds")
            if s in SCENES: config["scene"] = s
            print("Loaded config.")
        except Exception as e:
            print(f"Config error: {e}")

    print("=" * 50)
    print("  MIDI VISUAL SERVER v2")
    print("=" * 50)
    print(f"  Web UI: http://localhost:8765")
    print("  ESC to quit")
    print("=" * 50)

    renderer = RenderEngine()
    renderer.start()
    midi = MidiEngine()
    midi.start()

    cfg_uv = uvicorn.Config(app, host="0.0.0.0", port=8765, log_level="warning")
    server = uvicorn.Server(cfg_uv)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    loop.run_until_complete(server.serve())

if __name__ == "__main__":
    main()