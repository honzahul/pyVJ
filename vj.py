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
    "display": 0,
}
display_change_pending = False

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
        "slow":      {"label": "◷ Slow",       "decay": 0.92, "value": 0.0},
        "wireframe": {"label": "⬡ Wire",       "decay": 0.90, "value": 0.0},
    },
    "toggles": {},
    "midi_routes": [],
    "midi_inputs": [],
    "next_route_id": 1,
    "logic_nodes": [],
    "next_logic_id": 1,
    "midi_devices": [],
    "diagram_positions": {},
    "input_aliases": {},
    "clock_settings": {},
    "midi_learn": False,
    "midi_learn_target": None,
}

config = json.loads(json.dumps(DEFAULT_CONFIG))
connected_ws = set()
midi_learn_mode = False
midi_learn_target = None  # {"output": "trigger:pulse"} or None (learn input only)
midi_learn_device = None  # None = all devices, int = specific device index
midi_counters = {}  # runtime hit counters per route id
midi_route_index = {}  # midi_key -> [route, ...]
midi_range_routes = []  # [{"prefix":..., "low":int, "high":int, "key":str, "routes":[...]}]
logic_fire_times = {}  # (node_id, slot) -> timestamp
midi_clock_ticks = {}  # device_index -> tick count
gate_states = {}  # route_id -> value (0.0-1.0)
trigger_gate_levels = {}  # trigger_name -> max gate value

def rebuild_route_index():
    global midi_route_index, midi_range_routes
    midi_route_index = {}
    midi_range_routes = []
    range_map = {}  # prefix+low+high -> entry
    for route in config.get("midi_routes", []):
        key = route["input"]
        parts = key.rsplit(":", 1)
        last = parts[-1] if len(parts) > 1 else ""
        if "-" in last and not key.endswith(":clock"):
            try:
                low, high = last.split("-", 1)
                low, high = int(low), int(high)
                prefix = parts[0]
                rk = f"{prefix}:{low}-{high}"
                if rk not in range_map:
                    entry = {"prefix": prefix, "low": low, "high": high, "key": key, "routes": []}
                    range_map[rk] = entry
                    midi_range_routes.append(entry)
                range_map[rk]["routes"].append(route)
            except ValueError:
                midi_route_index.setdefault(key, []).append(route)
        else:
            midi_route_index.setdefault(key, []).append(route)

def recalc_gate_levels():
    global trigger_gate_levels
    levels = {}
    for rid, val in gate_states.items():
        for route in config.get("midi_routes", []):
            if route["id"] == rid:
                output = route["output"]
                otype, otarget = output.split(":", 1)
                if otype == "trigger" and otarget in config["triggers"]:
                    if otarget not in levels or val > levels[otarget]:
                        levels[otarget] = val
                break
    trigger_gate_levels = levels

def fire_logic_input(node_id, slot, visited):
    """Fire a logic node input slot and evaluate. Supports chaining with cycle prevention."""
    if node_id in visited:
        return
    visited.add(node_id)
    now = time.time()
    logic_fire_times[(node_id, slot)] = now
    for ln in config.get("logic_nodes", []):
        if ln["id"] == node_id:
            other_slot = 1 - slot
            other_time = logic_fire_times.get((node_id, other_slot), 0)
            window = ln.get("window", 100) / 1000.0
            ltype = ln.get("type", "AND")
            fire = False
            if ltype == "OR":
                fire = True
            elif ltype == "AND":
                fire = (now - other_time) <= window
            elif ltype == "XOR":
                fire = (now - other_time) > window
            if fire:
                outputs = ln.get("outputs", [])
                # Migrate old single output
                if not outputs and ln.get("output"):
                    outputs = [{"target": ln["output"], "condition": ln.get("output_condition", {})}]
                for oi, out_entry in enumerate(outputs):
                    target = out_entry.get("target")
                    if not target:
                        continue
                    oc = out_entry.get("condition", {})
                    oc_mode = oc.get("mode", "always")
                    should_out = True
                    if oc_mode == "prob":
                        should_out = random.random() < oc.get("prob", 1.0)
                    elif oc_mode == "every":
                        ck = ("logic_out", node_id, oi)
                        midi_counters[ck] = midi_counters.get(ck, 0) + 1
                        should_out = midi_counters[ck] == oc.get("every_pos", 1)
                        if midi_counters[ck] >= oc.get("every_total", 4):
                            midi_counters[ck] = 0
                    if not should_out:
                        continue
                    lo_type, lo_target = target.split(":", 1)
                    if lo_type == "trigger" and lo_target in config["triggers"]:
                        config["triggers"][lo_target]["value"] = 1.0
                        broadcast_sync({"type": "trigger_fire", "name": lo_target})
                    elif lo_type == "logic":
                        parts = lo_target.split(":")
                        fire_logic_input(int(parts[0]), int(parts[1]), set(visited))
            break

def migrate_config(saved):
    """Migrate old config format to routes-based format."""
    # Migrate midi_port -> midi_devices
    if "midi_port" in saved and "midi_devices" not in saved:
        port = saved.pop("midi_port")
        if port:
            saved["midi_devices"] = [{"index": 1, "port": port, "enabled": True}]
        else:
            saved["midi_devices"] = []
    # Migrate old midi_map dict -> midi_routes array
    if "midi_map" in saved and "midi_routes" not in saved:
        midi_map = saved.pop("midi_map", {})
        routes = []
        inputs = set()
        rid = 1
        for key, val in midi_map.items():
            midi_key = key if key.startswith("dev:") else f"dev:1:{key}"
            inputs.add(midi_key)
            output = f"{val['type']}:{val['target']}"
            condition = {
                "mode": val.get("mode", "always"),
                "prob": val.get("prob", 0.5),
                "every_pos": val.get("every_pos", 1),
                "every_total": val.get("every_total", 4),
            }
            routes.append({"id": rid, "input": midi_key, "output": output, "condition": condition})
            rid += 1
        saved["midi_routes"] = routes
        saved["midi_inputs"] = list(inputs)
        saved["next_route_id"] = rid
    # Migrate routes: add mode if missing, convert toggle routes to trigger
    for r in saved.get("midi_routes", []):
        if "mode" not in r:
            r["mode"] = "trigger"
        if r.get("output", "").startswith("toggle:"):
            r["output"] = "trigger:" + r["output"].split(":", 1)[1]
    # Migrate old toggle values to trigger values
    for tname in ("slow", "wireframe"):
        if tname in saved.get("toggles", {}):
            val = saved["toggles"].pop(tname)
            # Don't need to set trigger value - it starts at 0
    # Migrate logic node outputs: toggle -> trigger
    for ln in saved.get("logic_nodes", []):
        for o in ln.get("outputs", []):
            if o.get("target", "").startswith("toggle:"):
                o["target"] = "trigger:" + o["target"].split(":", 1)[1]
    # Migrate logic nodes: old single output -> outputs array
    for ln in saved.get("logic_nodes", []):
        if "output" in ln and "outputs" not in ln:
            if ln["output"]:
                ln["outputs"] = [{"target": ln["output"], "condition": ln.get("output_condition", {})}]
            else:
                ln["outputs"] = []
            del ln["output"]
            ln.pop("output_condition", None)
    return saved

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
        global display_change_pending
        pygame.init()
        # Enumerate displays and modes
        num_disp = 1
        try:
            num_disp = pygame.display.get_num_displays()
        except Exception:
            pass
        modes = pygame.display.list_modes()
        DISPLAY["modes"] = [[m[0], m[1]] for m in modes] if modes else [[1280, 720]]
        DISPLAY["num_displays"] = num_disp

        def create_window():
            nonlocal w, h
            info = pygame.display.Info()
            w = DISPLAY["width"] or info.current_w
            h = DISPLAY["height"] or info.current_h
            flags = DOUBLEBUF | OPENGL
            disp_idx = DISPLAY.get("display", 0)
            if DISPLAY["fullscreen"]:
                flags |= FULLSCREEN
            os.environ['SDL_VIDEO_WINDOW_POS'] = ''
            if disp_idx > 0:
                try:
                    sizes = pygame.display.get_desktop_sizes()
                    x_offset = sum(s[0] for s in sizes[:disp_idx])
                    os.environ['SDL_VIDEO_WINDOW_POS'] = f'{x_offset},0'
                except Exception:
                    pass
            return pygame.display.set_mode((w, h), flags)

        w, h = 0, 0
        screen = create_window()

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

        # Blit shader for upscaling low-res FBO + wireframe post-processing
        blit_prog = ctx.program(
            vertex_shader='#version 330\nin vec2 in_pos;out vec2 uv;void main(){uv=in_pos*0.5+0.5;gl_Position=vec4(in_pos,0,1);}',
            fragment_shader="""#version 330
uniform sampler2D tex;
uniform float wireframe;
in vec2 uv;
out vec4 f;
void main(){
    vec4 c=texture(tex,uv);
    if(wireframe>0.01){
        vec2 ts=1.0/textureSize(tex,0);
        float tl=dot(texture(tex,uv+vec2(-ts.x,ts.y)).rgb,vec3(.299,.587,.114));
        float t=dot(texture(tex,uv+vec2(0,ts.y)).rgb,vec3(.299,.587,.114));
        float tr=dot(texture(tex,uv+vec2(ts.x,ts.y)).rgb,vec3(.299,.587,.114));
        float l=dot(texture(tex,uv+vec2(-ts.x,0)).rgb,vec3(.299,.587,.114));
        float r=dot(texture(tex,uv+vec2(ts.x,0)).rgb,vec3(.299,.587,.114));
        float bl=dot(texture(tex,uv+vec2(-ts.x,-ts.y)).rgb,vec3(.299,.587,.114));
        float b=dot(texture(tex,uv+vec2(0,-ts.y)).rgb,vec3(.299,.587,.114));
        float br=dot(texture(tex,uv+vec2(ts.x,-ts.y)).rgb,vec3(.299,.587,.114));
        float gx=tl+2.0*l+bl-tr-2.0*r-br;
        float gy=tl+2.0*t+tr-bl-2.0*b-br;
        float edge=clamp(sqrt(gx*gx+gy*gy)*3.0,0.0,1.0);
        c.rgb=mix(c.rgb,c.rgb*edge*3.0,wireframe);
    }
    f=c;
}""",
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

            # Handle display change
            if display_change_pending:
                display_change_pending = False
                try:
                    screen = create_window()
                    current_scale = -1.0  # force FBO rebuild
                    print(f"Display: {w}x{h} fs={DISPLAY['fullscreen']} disp={DISPLAY.get('display',0)}")
                except Exception as e:
                    print(f"Display change error: {e}")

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
            slow_val = config["triggers"]["slow"]["value"]
            normal_speed = 0.1 + spd * 1.2
            speed_mul = normal_speed * (1.0 - slow_val) + 0.15 * slow_val
            self.t += dt * speed_mul

            # decay triggers
            for name, trig in config["triggers"].items():
                trig["value"] *= trig["decay"]
            # Apply gate levels (hold trigger value while gate is active)
            for tname, level in trigger_gate_levels.items():
                if tname in config["triggers"] and config["triggers"][tname]["value"] < level:
                    config["triggers"][tname]["value"] = level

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
            try: blit_prog['wireframe'].value = config["triggers"]["wireframe"]["value"]
            except KeyError: pass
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
        self.open_ports = {}      # {index: mido.Input}
        self.device_threads = {}  # {index: Thread}

    def start(self):
        threading.Thread(target=self._device_manager, daemon=True).start()

    def _device_manager(self):
        """Monitor config['midi_devices'] and open/close ports as needed."""
        while self.running:
            desired = {d["index"]: d["port"] for d in config.get("midi_devices", []) if d.get("enabled", True)}
            # Close removed devices
            for idx in list(self.open_ports.keys()):
                if idx not in desired:
                    try:
                        self.open_ports[idx].close()
                    except Exception:
                        pass
                    del self.open_ports[idx]
                    self.device_threads.pop(idx, None)
                    print(f"MIDI Dev {idx} closed")
            # Open new devices
            available = mido.get_input_names()
            for idx, port_name in desired.items():
                if idx not in self.open_ports and port_name in available:
                    try:
                        port = mido.open_input(port_name)
                        self.open_ports[idx] = port
                        t = threading.Thread(target=self._device_loop, args=(idx, port_name), daemon=True)
                        self.device_threads[idx] = t
                        t.start()
                        print(f"MIDI Dev {idx} opened: {port_name}")
                    except Exception as e:
                        print(f"MIDI Dev {idx} error opening {port_name}: {e}")
            time.sleep(0.2)

    def _device_loop(self, idx, port_name):
        """Polling loop for a single MIDI device."""
        global midi_learn_mode, midi_learn_target, midi_learn_device
        port = self.open_ports.get(idx)
        if not port:
            return
        while self.running and idx in self.open_ports:
            try:
                for msg in port.iter_pending():
                    if msg.type == 'stop':
                        # Clear counters and gate states for routes belonging to this device
                        prefix = f"dev:{idx}:"
                        for route in config.get("midi_routes", []):
                            if route["input"].startswith(prefix):
                                midi_counters.pop(route["id"], None)
                                gate_states.pop(route["id"], None)
                        recalc_gate_levels()
                        midi_clock_ticks.pop(idx, None)
                        continue

                    if msg.type == 'start':
                        midi_clock_ticks[idx] = 0
                        continue

                    if msg.type == 'clock':
                        midi_clock_ticks[idx] = midi_clock_ticks.get(idx, 0) + 1
                        clock_key = f"dev:{idx}:clock"
                        clk_settings = config.get("clock_settings", {}).get(clock_key, {})
                        div_val = clk_settings.get("div", 24)
                        if div_val > 0 and midi_clock_ticks[idx] % div_val == 0:
                            routes = midi_route_index.get(clock_key, [])
                            for route in routes:
                                cond = route.get("condition", {})
                                mode = cond.get("mode", "always")
                                should_fire = True
                                if mode == "prob":
                                    should_fire = random.random() < cond.get("prob", 1.0)
                                elif mode == "every":
                                    counter_key = route["id"]
                                    midi_counters[counter_key] = midi_counters.get(counter_key, 0) + 1
                                    pos = cond.get("every_pos", 1)
                                    total = cond.get("every_total", 4)
                                    should_fire = midi_counters[counter_key] == pos
                                    if midi_counters[counter_key] >= total:
                                        midi_counters[counter_key] = 0
                                output = route["output"]
                                otype, otarget = output.split(":", 1)
                                if should_fire:
                                    if otype == "trigger" and otarget in config["triggers"]:
                                        config["triggers"][otarget]["value"] = 1.0
                                        broadcast_sync({"type": "trigger_fire", "name": otarget})
                                    elif otype == "logic":
                                        parts = otarget.split(":")
                                        fire_logic_input(int(parts[0]), int(parts[1]), set())
                            broadcast_sync({"type": "midi_activity", "key": clock_key, "value": 1.0})
                        continue

                    midi_key = None
                    midi_value = 0
                    midi_num = None
                    is_note_off = False
                    if msg.type == 'note_on' and msg.velocity > 0:
                        midi_key = f"dev:{idx}:ch{msg.channel}:note:{msg.note}"
                        midi_value = msg.velocity / 127.0
                        midi_num = msg.note
                    elif msg.type == 'note_off' or (msg.type == 'note_on' and msg.velocity == 0):
                        midi_key = f"dev:{idx}:ch{msg.channel}:note:{msg.note}"
                        midi_value = 0
                        midi_num = msg.note
                        is_note_off = True
                    elif msg.type == 'control_change':
                        midi_key = f"dev:{idx}:ch{msg.channel}:cc:{msg.control}"
                        midi_value = msg.value / 127.0
                        midi_num = msg.control
                    if midi_key is None:
                        continue

                    # Learn mode - only on note-on and CC
                    if midi_learn_mode and not is_note_off:
                        if midi_learn_device is not None and midi_learn_device != idx:
                            continue
                        if midi_key not in config.get("midi_inputs", []):
                            config.setdefault("midi_inputs", []).append(midi_key)
                        if midi_learn_target:
                            out = midi_learn_target["output"]
                            dup = any(r["input"] == midi_key and r["output"] == out for r in config.get("midi_routes", []))
                            if not dup:
                                rid = config.get("next_route_id", 1)
                                route = {
                                    "id": rid, "input": midi_key,
                                    "output": out, "mode": "trigger",
                                    "condition": {"mode": "always", "prob": 0.5, "every_pos": 1, "every_total": 4}
                                }
                                config.setdefault("midi_routes", []).append(route)
                                config["next_route_id"] = rid + 1
                                rebuild_route_index()
                        midi_learn_mode = False
                        midi_learn_target = None
                        midi_learn_device = None
                        broadcast_sync({"type": "midi_learned", "key": midi_key})
                        broadcast_sync({"type": "config", "config": get_client_config()})
                        continue

                    # Find matching routes: exact + range
                    all_routes = [(r, None) for r in midi_route_index.get(midi_key, [])]
                    if midi_num is not None:
                        prefix = midi_key.rsplit(":", 1)[0]
                        for rr in midi_range_routes:
                            if rr["prefix"] == prefix and rr["low"] <= midi_num <= rr["high"]:
                                for r in rr["routes"]:
                                    all_routes.append((r, rr))

                    activity_keys = set()
                    activity_keys.add(midi_key)

                    for route, range_info in all_routes:
                        if range_info:
                            activity_keys.add(range_info["key"])
                        rmode = route.get("mode", "trigger")

                        # Note-off / CC value=0 in gate mode → release
                        is_release = is_note_off or (rmode == "gate" and midi_value == 0)
                        if is_release and rmode == "gate":
                            gate_states.pop(route["id"], None)
                            recalc_gate_levels()
                            output = route["output"]
                            otype, otarget = output.split(":", 1)
                            if otype == "param" and otarget in config["params"]:
                                p = config["params"][otarget]
                                p["value"] = p["min"]
                                broadcast_sync({"type": "param", "name": otarget, "value": p["value"]})
                            continue
                        if is_note_off:
                            continue

                        # Condition check
                        cond = route.get("condition", {})
                        cmode = cond.get("mode", "always")
                        should_fire = True
                        if cmode == "prob":
                            should_fire = random.random() < cond.get("prob", 1.0)
                        elif cmode == "every":
                            counter_key = route["id"]
                            midi_counters[counter_key] = midi_counters.get(counter_key, 0) + 1
                            pos = cond.get("every_pos", 1)
                            total = cond.get("every_total", 4)
                            should_fire = midi_counters[counter_key] == pos
                            if midi_counters[counter_key] >= total:
                                midi_counters[counter_key] = 0

                        # Calculate mapped value
                        mapped = midi_value
                        if rmode == "value" and range_info and ":note:" in midi_key:
                            low, high = range_info["low"], range_info["high"]
                            mapped = (midi_num - low) / max(1, high - low)

                        output = route["output"]
                        otype, otarget = output.split(":", 1)

                        # Gate on
                        if rmode == "gate" and should_fire:
                            gate_states[route["id"]] = mapped
                            recalc_gate_levels()

                        if should_fire:
                            if otype == "trigger" and otarget in config["triggers"]:
                                config["triggers"][otarget]["value"] = mapped
                                broadcast_sync({"type": "trigger_fire", "name": otarget})
                            elif otype == "logic":
                                parts = otarget.split(":")
                                fire_logic_input(int(parts[0]), int(parts[1]), set())
                        # Params: trigger mode always updates (backward compat), others check condition
                        if otype == "param" and otarget in config["params"]:
                            if rmode == "trigger" or should_fire:
                                p = config["params"][otarget]
                                p["value"] = p["min"] + mapped * (p["max"] - p["min"])
                                broadcast_sync({"type": "param", "name": otarget, "value": p["value"]})

                    for ak in activity_keys:
                        broadcast_sync({"type": "midi_activity", "key": ak, "value": midi_value})
            except Exception:
                break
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
        "midi_routes": config.get("midi_routes", []),
        "midi_inputs": config.get("midi_inputs", []),
        "logic_nodes": config.get("logic_nodes", []),
        "midi_ports": mido.get_input_names(),
        "midi_devices": config.get("midi_devices", []),
        "diagram_positions": config.get("diagram_positions", {}),
        "input_aliases": config.get("input_aliases", {}),
        "clock_settings": config.get("clock_settings", {}),
        "display": {
            "width": DISPLAY["width"],
            "height": DISPLAY["height"],
            "fullscreen": DISPLAY["fullscreen"],
            "display_index": DISPLAY.get("display", 0),
            "modes": DISPLAY.get("modes", []),
            "num_displays": DISPLAY.get("num_displays", 1),
        },
    }

@app.get("/")
async def index():
    return HTMLResponse(WEB_UI_HTML)

@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    global midi_learn_mode, midi_learn_target, midi_learn_device, display_change_pending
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
            elif cmd == "set_display":
                global display_change_pending
                if "width" in data: DISPLAY["width"] = int(data["width"])
                if "height" in data: DISPLAY["height"] = int(data["height"])
                if "fullscreen" in data: DISPLAY["fullscreen"] = bool(data["fullscreen"])
                if "display" in data: DISPLAY["display"] = int(data["display"])
                display_change_pending = True
                broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "midi_learn":
                # output is optional - if absent, just learn input
                output = data.get("output")  # e.g. "trigger:pulse"
                midi_learn_target = {"output": output} if output else None
                dev = data.get("device")  # None=all, int=specific device index
                midi_learn_device = int(dev) if dev is not None else None
                midi_learn_mode = True
                await ws.send_text(json.dumps({"type": "midi_learn_waiting", "output": output, "device": dev}))
            elif cmd == "midi_learn_cancel":
                midi_learn_mode = False
                midi_learn_target = None
                midi_learn_device = None
                await ws.send_text(json.dumps({"type": "midi_learn_cancelled"}))
            elif cmd == "midi_input_add":
                key = data.get("key", "").strip()
                if key and key not in config.get("midi_inputs", []):
                    config.setdefault("midi_inputs", []).append(key)
                    broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "midi_input_edit":
                old_key = data.get("old_key", "")
                new_key = data.get("new_key", "").strip()
                if old_key and new_key and old_key != new_key:
                    inputs = config.get("midi_inputs", [])
                    if old_key in inputs and new_key not in inputs:
                        config["midi_inputs"] = [new_key if i == old_key else i for i in inputs]
                        for r in config.get("midi_routes", []):
                            if r["input"] == old_key:
                                r["input"] = new_key
                        rebuild_route_index()
                        # Move alias
                        aliases = config.get("input_aliases", {})
                        if old_key in aliases:
                            aliases[new_key] = aliases.pop(old_key)
                        # Move clock settings
                        cs = config.get("clock_settings", {})
                        if old_key in cs:
                            cs[new_key] = cs.pop(old_key)
                        # Move diagram position
                        dp = config.get("diagram_positions", {})
                        old_pk = f"input:{old_key}"
                        new_pk = f"input:{new_key}"
                        if old_pk in dp:
                            dp[new_pk] = dp.pop(old_pk)
                        broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "route_create":
                inp = data["input"]
                output = data["output"]
                dup = any(r["input"] == inp and r["output"] == output for r in config.get("midi_routes", []))
                if not dup:
                    rid = config.get("next_route_id", 1)
                    route = {
                        "id": rid, "input": inp, "output": output,
                        "mode": data.get("mode", "trigger"),
                        "condition": {"mode": "always", "prob": 0.5, "every_pos": 1, "every_total": 4}
                    }
                    config.setdefault("midi_routes", []).append(route)
                    config["next_route_id"] = rid + 1
                    rebuild_route_index()
                broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "route_delete":
                rid = int(data["id"])
                config["midi_routes"] = [r for r in config.get("midi_routes", []) if r["id"] != rid]
                midi_counters.pop(rid, None)
                gate_states.pop(rid, None)
                recalc_gate_levels()
                rebuild_route_index()
                broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "route_set_condition":
                rid = int(data["id"])
                for r in config.get("midi_routes", []):
                    if r["id"] == rid:
                        r["condition"] = {
                            "mode": data.get("mode", "always"),
                            "prob": float(data.get("prob", 0.5)),
                            "every_pos": int(data.get("every_pos", 1)),
                            "every_total": int(data.get("every_total", 4)),
                        }
                        midi_counters.pop(rid, None)
                        if "route_mode" in data:
                            old_rm = r.get("mode", "trigger")
                            r["mode"] = data["route_mode"]
                            if old_rm == "gate" and r["mode"] != "gate":
                                gate_states.pop(rid, None)
                                recalc_gate_levels()
                        break
                broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "midi_input_delete":
                key = data["key"]
                inputs = config.get("midi_inputs", [])
                config["midi_inputs"] = [i for i in inputs if i != key]
                # Also delete routes using this input
                removed_ids = [r["id"] for r in config.get("midi_routes", []) if r["input"] == key]
                config["midi_routes"] = [r for r in config.get("midi_routes", []) if r["input"] != key]
                for rid in removed_ids:
                    midi_counters.pop(rid, None)
                    gate_states.pop(rid, None)
                recalc_gate_levels()
                # Clean up clock settings and aliases
                config.get("clock_settings", {}).pop(key, None)
                config.get("input_aliases", {}).pop(key, None)
                rebuild_route_index()
                broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "logic_create":
                ltype = data.get("type", "AND")
                lid = config.get("next_logic_id", 1)
                node = {"id": lid, "type": ltype, "outputs": [], "window": 100}
                config.setdefault("logic_nodes", []).append(node)
                config["next_logic_id"] = lid + 1
                broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "logic_delete":
                lid = int(data["id"])
                config["logic_nodes"] = [n for n in config.get("logic_nodes", []) if n["id"] != lid]
                # Remove routes targeting this logic node
                prefix = f"logic:{lid}:"
                config["midi_routes"] = [r for r in config.get("midi_routes", []) if not r["output"].startswith(prefix)]
                # Remove outputs in other logic nodes that target this one
                for n in config.get("logic_nodes", []):
                    n["outputs"] = [o for o in n.get("outputs", []) if not o.get("target", "").startswith(prefix)]
                rebuild_route_index()
                logic_fire_times.pop((lid, 0), None)
                logic_fire_times.pop((lid, 1), None)
                broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "logic_set":
                lid = int(data["id"])
                for n in config.get("logic_nodes", []):
                    if n["id"] == lid:
                        if "type" in data: n["type"] = data["type"]
                        if "window" in data: n["window"] = int(data["window"])
                        logic_fire_times.pop((lid, 0), None)
                        logic_fire_times.pop((lid, 1), None)
                        break
                broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "logic_add_output":
                lid = int(data["id"])
                target = data["target"]
                for n in config.get("logic_nodes", []):
                    if n["id"] == lid:
                        outputs = n.setdefault("outputs", [])
                        # Don't duplicate same target
                        if not any(o["target"] == target for o in outputs):
                            outputs.append({"target": target, "condition": {}})
                        break
                broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "logic_remove_output":
                lid = int(data["id"])
                target = data["target"]
                for n in config.get("logic_nodes", []):
                    if n["id"] == lid:
                        n["outputs"] = [o for o in n.get("outputs", []) if o["target"] != target]
                        break
                broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "logic_set_output_condition":
                lid = int(data["id"])
                target = data["target"]
                cond = {"mode": data.get("mode", "always"), "prob": float(data.get("prob", 0.5)),
                        "every_pos": int(data.get("every_pos", 1)), "every_total": int(data.get("every_total", 4))}
                for n in config.get("logic_nodes", []):
                    if n["id"] == lid:
                        for o in n.get("outputs", []):
                            if o["target"] == target:
                                o["condition"] = cond
                                break
                        break
                broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "midi_add_device":
                port_name = data.get("port")
                if port_name:
                    devices = config.get("midi_devices", [])
                    existing_indices = [d["index"] for d in devices]
                    next_idx = max(existing_indices, default=0) + 1
                    devices.append({"index": next_idx, "port": port_name, "enabled": True})
                    config["midi_devices"] = devices
                    broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "midi_remove_device":
                idx = int(data.get("index", 0))
                devices = config.get("midi_devices", [])
                config["midi_devices"] = [d for d in devices if d["index"] != idx]
                broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "set_input_alias":
                key = data.get("key", "")
                alias = data.get("alias", "").strip()
                aliases = config.get("input_aliases", {})
                if alias:
                    aliases[key] = alias
                else:
                    aliases.pop(key, None)
                config["input_aliases"] = aliases
                broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "set_clock_div":
                key = data.get("key", "")
                div_val = int(data.get("div", 24))
                if div_val < 1: div_val = 1
                cs = config.setdefault("clock_settings", {})
                cs[key] = {"div": div_val}
                broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "save_positions":
                config["diagram_positions"] = data.get("positions", {})
            elif cmd == "save_config":
                with open("midi_visual_config.json", "w") as f:
                    json.dump({"scene": config.get("scene", "clouds"),
                               "params": {k: v["value"] for k, v in config["params"].items()},
                               "midi_routes": config.get("midi_routes", []),
                               "midi_inputs": config.get("midi_inputs", []),
                               "next_route_id": config.get("next_route_id", 1),
                               "logic_nodes": config.get("logic_nodes", []),
                               "next_logic_id": config.get("next_logic_id", 1),
                               "midi_devices": config.get("midi_devices", []),
                               "diagram_positions": config.get("diagram_positions", {}),
                               "input_aliases": config.get("input_aliases", {}),
                               "clock_settings": config.get("clock_settings", {}),
                               "display_settings": {"width": DISPLAY["width"], "height": DISPLAY["height"],
                                   "fullscreen": DISPLAY["fullscreen"], "display": DISPLAY.get("display", 0)}}, f, indent=2)
                await ws.send_text(json.dumps({"type": "saved"}))
            elif cmd == "import_config":
                saved = migrate_config(data.get("config", {}))
                for k, v in saved.get("params", {}).items():
                    if k in config["params"]: config["params"][k]["value"] = v
                config["midi_routes"] = saved.get("midi_routes", [])
                config["midi_inputs"] = saved.get("midi_inputs", [])
                config["next_route_id"] = saved.get("next_route_id", 1)
                config["logic_nodes"] = saved.get("logic_nodes", [])
                config["next_logic_id"] = saved.get("next_logic_id", 1)
                config["midi_devices"] = saved.get("midi_devices", [])
                config["diagram_positions"] = saved.get("diagram_positions", {})
                config["input_aliases"] = saved.get("input_aliases", {})
                config["clock_settings"] = saved.get("clock_settings", {})
                ds = saved.get("display_settings", {})
                if ds:
                    if "width" in ds: DISPLAY["width"] = ds["width"]
                    if "height" in ds: DISPLAY["height"] = ds["height"]
                    if "fullscreen" in ds: DISPLAY["fullscreen"] = ds["fullscreen"]
                    if "display" in ds: DISPLAY["display"] = ds["display"]
                    display_change_pending = True
                s = saved.get("scene", "clouds")
                if s in SCENES: config["scene"] = s
                rebuild_route_index()
                broadcast_sync({"type": "config", "config": get_client_config()})
            elif cmd == "load_config":
                if os.path.exists("midi_visual_config.json"):
                    with open("midi_visual_config.json") as f:
                        saved = json.load(f)
                    saved = migrate_config(saved)
                    for k, v in saved.get("params", {}).items():
                        if k in config["params"]: config["params"][k]["value"] = v
                    config["midi_routes"] = saved.get("midi_routes", [])
                    config["midi_inputs"] = saved.get("midi_inputs", [])
                    config["next_route_id"] = saved.get("next_route_id", 1)
                    config["logic_nodes"] = saved.get("logic_nodes", [])
                    config["next_logic_id"] = saved.get("next_logic_id", 1)
                    config["midi_devices"] = saved.get("midi_devices", [])
                    config["diagram_positions"] = saved.get("diagram_positions", {})
                    config["input_aliases"] = saved.get("input_aliases", {})
                    config["clock_settings"] = saved.get("clock_settings", {})
                    ds = saved.get("display_settings", {})
                    if ds:
                        if "width" in ds: DISPLAY["width"] = ds["width"]
                        if "height" in ds: DISPLAY["height"] = ds["height"]
                        if "fullscreen" in ds: DISPLAY["fullscreen"] = ds["fullscreen"]
                        if "display" in ds: DISPLAY["display"] = ds["display"]
                        display_change_pending = True
                    s = saved.get("scene", "clouds")
                    if s in SCENES: config["scene"] = s
                    rebuild_route_index()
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
body{background:#0a0a10;color:#ccc;font-family:'Courier New',monospace;padding:12px;overflow-x:hidden;touch-action:manipulation;-webkit-user-select:none;user-select:none}
h2{font-size:13px;color:#555;text-transform:uppercase;letter-spacing:2px;margin:12px 0 8px;border-bottom:1px solid #1a1a1a;padding-bottom:4px}
.row{display:flex;gap:6px;margin-bottom:6px;flex-wrap:wrap}
.btn{padding:12px 10px;border:1px solid #2a2a2a;border-radius:5px;background:#0e0e18;font-size:13px;color:#888;font-family:inherit;cursor:pointer;text-align:center;flex:1 1 0;min-width:60px;touch-action:manipulation;transition:all .08s}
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
.status{font-size:10px;color:#333;text-align:center;margin-top:8px}
.dev-item{display:flex;align-items:center;gap:6px;padding:4px 8px;background:#0a0a12;border:1px solid #1a1a1a;border-radius:3px;margin:2px 0;font-size:11px;color:#aaa}
.dev-item .dev-badge{background:#1a3a1a;color:#4f4;padding:1px 5px;border-radius:2px;font-size:10px}
.dev-item .del{color:#f44;cursor:pointer;font-weight:bold;margin-left:auto}
.action-row{display:flex;gap:6px;margin-top:10px}
.action-btn{padding:10px;border:1px solid #2a2a2a;border-radius:4px;background:#0e0e18;color:#666;font-size:12px;cursor:pointer;flex:1;text-align:center;font-family:inherit}
.action-btn:active{background:#1a1a2a}
.section{background:#08080e;border:1px solid #151520;border-radius:6px;padding:10px;margin-bottom:10px}
/* Tabs */
.tab-bar{display:flex;gap:0;margin-bottom:10px}
.tab-btn{flex:1;padding:10px;text-align:center;font-size:13px;color:#555;background:#08080e;border:1px solid #1a1a2a;cursor:pointer;font-family:inherit;letter-spacing:1px;text-transform:uppercase;transition:all .15s}
.tab-btn:first-child{border-radius:6px 0 0 6px}
.tab-btn:last-child{border-radius:0 6px 6px 0}
.tab-btn.active{color:#fff;background:#1a1a2a;border-color:#333}
.tab-content{display:none}
.tab-content.active{display:block}
/* Routing header */
.routing-header{display:flex;align-items:center;gap:10px;margin-bottom:4px}
.routing-header h2{margin:0}
.routing-btns{display:flex;gap:6px}
/* Block diagram */
.diagram{position:relative;min-height:400px;border:1px solid #1a1a2a;border-radius:4px;overflow:hidden}
.diagram-inner{position:absolute;top:0;left:0;width:100%;height:100%;transform-origin:0 0}
.diagram-svg{position:absolute;top:0;left:0;width:100%;height:100%;pointer-events:none;z-index:2}
.diagram-svg path{pointer-events:stroke;cursor:pointer}
.block{padding:6px 10px;border:1px solid #2a2a2a;border-radius:4px;background:#0e0e18;font-size:11px;color:#888;cursor:grab;white-space:nowrap;transition:border-color .15s,color .15s,box-shadow .15s;position:absolute;z-index:1;user-select:none}
.block.dragging{cursor:grabbing;z-index:10;opacity:.85}
.block:hover{border-color:#555}
.block.selected{border-color:#ffaa00;color:#ffaa00;box-shadow:0 0 8px rgba(255,170,0,.2)}
.block.input-block .del{position:absolute;top:-4px;right:-4px;width:14px;height:14px;background:#f44;color:#fff;border-radius:50%;font-size:9px;line-height:14px;text-align:center;cursor:pointer;display:none}
.block.input-block:hover .del{display:block}
.block.clock-block{border-color:#2a2a1a;border-left:3px solid #fa0}
.block.flash-green{border-color:#0f0;color:#0f0;box-shadow:0 0 8px rgba(0,255,0,.3)}
.block.output-block.connected{border-color:#444;color:#aaa}
.block.output-block.has-route{border-left:3px solid #4f4}
.dev-badge{background:#1a3a1a;color:#4f4;padding:0 3px;border-radius:2px;font-size:9px;margin-right:3px}
.input-label{display:flex;flex-direction:column;line-height:1.3}
.input-alias{color:#ccc;font-size:11px}
.input-key{color:#555;font-size:9px}
.alias-input{background:#0a0a10;color:#ccc;border:1px solid #ffaa00;padding:2px 4px;font-size:11px;font-family:inherit;border-radius:3px;width:80px;outline:none}
/* Logic nodes */
.logic-block{border:1px solid #444;border-radius:5px;background:#0e0e18;padding:0;cursor:grab;display:flex;flex-direction:row;align-items:stretch;min-width:80px;transition:border-color .15s,color .15s,box-shadow .15s;position:absolute;z-index:1;user-select:none}
.logic-block.dragging{cursor:grabbing;z-index:10;opacity:.85}
.logic-block:hover{border-color:#666}
.logic-block.selected{border-color:#ffaa00;box-shadow:0 0 8px rgba(255,170,0,.2)}
.logic-block .del{position:absolute;top:-5px;right:-5px;width:14px;height:14px;background:#f44;color:#fff;border-radius:50%;font-size:9px;line-height:14px;text-align:center;cursor:pointer;display:none;z-index:2}
.logic-block:hover .del{display:block}
.logic-ports{display:flex;flex-direction:column;justify-content:center;gap:2px;padding:3px 0 3px 4px}
.logic-port{font-size:9px;color:#666;padding:2px 3px;border-radius:2px;cursor:pointer;transition:all .1s}
.logic-port:hover{color:#ffaa00}
.logic-port.connected{color:#4f4}
.logic-body{padding:4px 8px;font-size:11px;color:#aaa;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:1px}
.logic-type{font-weight:bold;color:#ff8800;font-size:12px}
.logic-window{font-size:8px;color:#555}
.logic-out-port{display:flex;align-items:center;padding:2px 4px 2px 0;font-size:9px;color:#666;cursor:pointer}
.logic-out-port:hover{color:#ffaa00}
.logic-out-port.connected{color:#4f4}
.logic-out-port.add-out{color:#444;font-size:11px;justify-content:flex-end}
.learn-input-btn{padding:8px 12px;border:1px dashed #444;border-radius:4px;background:transparent;color:#666;font-size:11px;cursor:pointer;text-align:center;font-family:inherit;transition:all .15s}
.learn-input-btn:hover{border-color:#ffaa00;color:#ffaa00}
.learn-input-btn.waiting{border-color:#ffaa00;color:#ffaa00;animation:blink .5s infinite}
/* Condition popup */
.cond-popup{position:fixed;top:50%;left:50%;transform:translate(-50%,-50%);background:#111;border:1px solid #333;border-radius:6px;padding:14px;z-index:100;min-width:220px;box-shadow:0 4px 20px rgba(0,0,0,.8)}
.cond-popup h3{font-size:12px;color:#888;margin-bottom:10px;text-transform:uppercase;letter-spacing:1px}
.cond-popup select,.cond-popup input{background:#0a0a10;color:#ccc;border:1px solid #333;padding:6px;font-size:12px;font-family:inherit;border-radius:3px;width:100%;margin-bottom:8px}
.cond-popup .cond-row{display:flex;gap:6px;align-items:center;margin-bottom:6px}
.cond-popup .cond-row label{font-size:11px;color:#666;min-width:50px}
.cond-popup .cond-btns{display:flex;gap:6px;margin-top:8px}
.cond-popup .cond-btns div{flex:1;padding:8px;text-align:center;border:1px solid #333;border-radius:4px;cursor:pointer;font-size:11px;color:#888;font-family:inherit}
.cond-popup .cond-btns div:hover{border-color:#666;color:#ccc}
.cond-popup .cond-btns .del-btn{border-color:#f44;color:#f44}
.overlay{position:fixed;top:0;left:0;right:0;bottom:0;background:rgba(0,0,0,.5);z-index:99}
</style>
</head>
<body>
<div class="tab-bar">
  <div class="tab-btn active" data-tab="control">Control</div>
  <div class="tab-btn" data-tab="midi">MIDI</div>
  <div class="tab-btn" data-tab="screen">Screen</div>
</div>

<div id="tab-control" class="tab-content active">
  <div class="section"><h2>Scene</h2><div class="row" id="scenes"></div></div>
  <div class="section"><h2>Triggers <span class="midi-ind" id="midi-light"></span></h2><div class="row" id="triggers"></div></div>
  <div class="section"><h2>Parameters</h2><div id="params"></div></div>
  <div class="action-row"><div class="action-btn" id="save-btn">Save</div><div class="action-btn" id="load-btn">Load</div><div class="action-btn" id="export-btn">Export</div><div class="action-btn" id="import-btn">Import</div></div>
  <input type="file" id="import-file" accept=".json" style="display:none">
</div>

<div id="tab-midi" class="tab-content">
  <div class="section">
    <h2>MIDI Devices</h2>
    <div id="midi-devices"></div>
    <div style="margin-top:6px;display:flex;gap:6px;align-items:center">
      <select id="midi-port-sel" style="flex:1;background:#111;color:#ccc;border:1px solid #333;padding:6px;font-size:11px;font-family:inherit;border-radius:3px"><option value="">-- select port --</option></select>
      <div class="action-btn" id="midi-add-btn" style="flex:0;padding:6px 12px;font-size:11px">+ Add</div>
    </div>
  </div>
  <div class="section">
    <div class="routing-header">
      <h2>MIDI Routing <span class="midi-ind" id="midi-light2"></span></h2>
      <div class="routing-btns">
        <div class="learn-input-btn" id="learn-input-btn">+ Learn</div>
        <div class="learn-input-btn" id="add-manual-btn" style="font-size:10px;padding:5px 10px">+ Manual</div>
        <div class="learn-input-btn" id="add-logic-btn" style="font-size:10px;padding:5px 10px">+ Logic</div>
      </div>
    </div>
    <div id="learn-status" style="font-size:11px;color:#ffaa00;margin-bottom:6px;min-height:16px"></div>
    <div class="diagram" id="diagram">
      <svg class="diagram-svg" id="diagram-svg"></svg>
      <div class="diagram-inner" id="diagram-inner"></div>
    </div>
  </div>
</div>

<div id="tab-screen" class="tab-content">
  <div class="section">
    <h2>Display</h2>
    <div class="sw"><span>Resolution</span><select id="scr-res" style="flex:1;background:#111;color:#ccc;border:1px solid #333;padding:6px;font-size:11px;font-family:inherit;border-radius:3px"></select></div>
    <div class="sw" style="margin-top:8px"><span>Monitor</span><select id="scr-disp" style="flex:1;background:#111;color:#ccc;border:1px solid #333;padding:6px;font-size:11px;font-family:inherit;border-radius:3px"></select></div>
    <div style="margin-top:10px;display:flex;gap:8px">
      <div class="btn" id="scr-fs-btn">Fullscreen</div>
      <div class="action-btn" id="scr-apply-btn">Apply</div>
    </div>
  </div>
</div>

<div class="status" id="status">connecting...</div>

<script>
let ws,cfg={};
let connectingFrom=null; // {type:'input',key:'...'} or {type:'output',key:'...'}
let learnMode=false;

function connect(){
  ws=new WebSocket('ws://'+location.host+'/ws');
  ws.onopen=()=>document.getElementById('status').textContent='connected';
  ws.onclose=()=>{document.getElementById('status').textContent='disconnected';setTimeout(connect,2000)};
  ws.onmessage=e=>{
    const d=JSON.parse(e.data);
    if(d.type==='config'){cfg=d.config;if(cfg.diagram_positions)diagramPositions=cfg.diagram_positions;buildUI();buildDiagram()}
    else if(d.type==='trigger_fire')flashBtn(d.name);
    else if(d.type==='param')updateParam(d.name,d.value);
    else if(d.type==='midi_activity'){flashMidi();flashInput(d.key)}
    else if(d.type==='midi_learn_waiting'){
      learnMode=true;
      document.getElementById('learn-input-btn').classList.add('waiting');
      const s=document.getElementById('learn-status');
      const devInfo=d.device!=null?' (Dev '+d.device+')':' (all)';
      s.textContent=d.output?'Press MIDI key'+devInfo+' to map to '+d.output:'Press MIDI key'+devInfo+' to learn input...';
    }
    else if(d.type==='midi_learned'){
      learnMode=false;connectingFrom=null;
      document.getElementById('learn-input-btn').classList.remove('waiting');
      document.getElementById('learn-status').textContent='Learned: '+shortKey(d.key);
      setTimeout(()=>document.getElementById('learn-status').textContent='',3000);
    }
    else if(d.type==='midi_learn_cancelled'){learnMode=false;document.getElementById('learn-input-btn').classList.remove('waiting');document.getElementById('learn-status').textContent=''}
    else if(d.type==='scene'){cfg.scene=d.name;document.querySelectorAll('[data-scene]').forEach(b=>b.classList.toggle('on',b.dataset.scene===d.name))}
    else if(d.type==='saved'){document.getElementById('status').textContent='saved';setTimeout(()=>document.getElementById('status').textContent='connected',2000)}
  };
}
function send(o){if(ws&&ws.readyState===1)ws.send(JSON.stringify(o))}
function shortKey(k){return k.replace(new RegExp('^dev:\\\\d+:'),'').replace(new RegExp('ch(\\\\d+)'),(m,n)=>'ch'+(parseInt(n)+1))}
function flashBtn(n){const e=document.getElementById('trig-'+n);if(e){e.classList.add('fire');setTimeout(()=>e.classList.remove('fire'),200)}}
function flashMidi(){
  for(const id of['midi-light','midi-light2']){const e=document.getElementById(id);if(e){e.classList.add('active');setTimeout(()=>e.classList.remove('active'),150)}}
}
function flashInput(key){
  const el=document.querySelector('[data-input="'+key+'"]');
  if(el){el.classList.add('flash-green');setTimeout(()=>el.classList.remove('flash-green'),200)}
}
function updateParam(n,v){const e=document.getElementById('par-'+n),vl=document.getElementById('parv-'+n);if(e)e.value=v*100;if(vl)vl.textContent=Math.round(v*100)}

// ---- Tab switching ----
document.querySelectorAll('.tab-btn').forEach(btn=>{
  btn.addEventListener('pointerdown',e=>{
    e.preventDefault();
    document.querySelectorAll('.tab-btn').forEach(b=>b.classList.remove('active'));
    document.querySelectorAll('.tab-content').forEach(c=>c.classList.remove('active'));
    btn.classList.add('active');
    document.getElementById('tab-'+btn.dataset.tab).classList.add('active');
    if(btn.dataset.tab==='midi')setTimeout(()=>{autoLayout();buildDiagram()},50);
  });
});

// ---- Control tab ----
function buildDeviceList(){
  const devices=cfg.midi_devices||[];
  const ports=cfg.midi_ports||[];
  const usedPorts=devices.map(d=>d.port);
  let h='';
  if(devices.length===0)h='<span style="font-size:11px;color:#333">No devices</span>';
  for(const d of devices){
    h+='<div class="dev-item"><span class="dev-badge">Dev '+d.index+'</span><span>'+d.port+'</span><span class="del" data-dri="'+d.index+'">x</span></div>';
  }
  document.getElementById('midi-devices').innerHTML=h;
  document.querySelectorAll('[data-dri]').forEach(el=>{el.addEventListener('pointerdown',e=>{e.preventDefault();send({cmd:'midi_remove_device',index:parseInt(el.dataset.dri)})})});
  const sel=document.getElementById('midi-port-sel');
  sel.innerHTML='<option value="">-- select port --</option>';
  for(const p of ports){
    if(!usedPorts.includes(p))sel.innerHTML+='<option value="'+p+'">'+p+'</option>';
  }
}

function buildUI(){
  let h='';
  for(const s of (cfg.scenes||['clouds'])){
    h+='<div class="btn'+(cfg.scene===s?' on':'')+'" data-scene="'+s+'">'+s+'</div>';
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
  for(const[k,v]of Object.entries(cfg.params||{}))h+='<div class="sw"><span>'+v.label+'</span><input type="range" id="par-'+k+'" min="0" max="100" value="'+Math.round(v.value*100)+'" data-p="'+k+'"><span class="vl" id="parv-'+k+'">'+Math.round(v.value*100)+'</span></div>';
  document.getElementById('params').innerHTML=h;
  document.querySelectorAll('[data-p]').forEach(el=>{el.addEventListener('input',()=>{document.getElementById('parv-'+el.dataset.p).textContent=el.value;send({cmd:'set_param',name:el.dataset.p,value:el.value/100})})});
  buildDeviceList();
  buildScreenTab();
}

function buildScreenTab(){
  const d=cfg.display||{};
  const modes=d.modes||[[1280,720]];
  const curW=d.width||1280, curH=d.height||720;
  const numDisp=d.num_displays||1;
  const curDisp=d.display_index||0;
  const fs=d.fullscreen||false;

  const resSel=document.getElementById('scr-res');
  resSel.innerHTML='';
  for(const m of modes){
    const opt=document.createElement('option');
    opt.value=m[0]+'x'+m[1]; opt.textContent=m[0]+' x '+m[1];
    if(m[0]===curW&&m[1]===curH)opt.selected=true;
    resSel.appendChild(opt);
  }

  const dispSel=document.getElementById('scr-disp');
  dispSel.innerHTML='';
  for(let i=0;i<numDisp;i++){
    const opt=document.createElement('option');
    opt.value=i; opt.textContent='Monitor '+(i+1);
    if(i===curDisp)opt.selected=true;
    dispSel.appendChild(opt);
  }

  const fsBtn=document.getElementById('scr-fs-btn');
  fsBtn.classList.toggle('on',fs);
  fsBtn.onclick=e=>{e.preventDefault();fsBtn.classList.toggle('on');};

  document.getElementById('scr-apply-btn').onclick=e=>{
    e.preventDefault();
    const rv=resSel.value.split('x');
    send({cmd:'set_display',
      width:parseInt(rv[0]),height:parseInt(rv[1]),
      fullscreen:fsBtn.classList.contains('on'),
      display:parseInt(dispSel.value)});
  };
}

function clockDivLabel(dv){
  if(dv===96)return '1/4';
  if(dv===48)return '1/2';
  if(dv===24)return '1x';
  if(dv===12)return '2x';
  if(dv===6)return '4x';
  if(dv===3)return '8x';
  return dv+'t';
}

// ---- MIDI tab: Block Diagram ----
function getAllOutputs(){
  const outs=[];
  for(const[k,v]of Object.entries(cfg.triggers||{}))outs.push({key:'trigger:'+k,label:v.label,type:'trigger'});
  for(const[k,v]of Object.entries(cfg.params||{}))outs.push({key:'param:'+k,label:v.label,type:'param'});
  return outs;
}

function getRoutesForOutput(outKey){
  return (cfg.midi_routes||[]).filter(r=>r.output===outKey);
}

function getOutputLabel(outKey){
  if(!outKey)return '?';
  const parts=outKey.split(':');
  if(parts[0]==='trigger'&&cfg.triggers&&cfg.triggers[parts[1]])return cfg.triggers[parts[1]].label;
  if(parts[0]==='param'&&cfg.params&&cfg.params[parts[1]])return cfg.params[parts[1]].label;
  if(parts[0]==='logic')return 'Logic '+parts[1]+':'+parts[2];
  return outKey;
}

// --- Diagram positions (client-side, saved via save_positions) ---
let diagramPositions={}; // key -> {x,y}
const BLOCK_H=26, BLOCK_GAP=6, COL_PAD=10;

function posKey(type,id){ return type+':'+id; }

function getPos(key){return diagramPositions[key]||null;}
function setPos(key,x,y){diagramPositions[key]={x,y};}

function autoLayout(){
  const diagram=document.getElementById('diagram');
  if(!diagram)return;
  const W=diagram.clientWidth/dZoom, H=diagram.clientHeight/dZoom;
  if(W<100)return; // tab not visible yet
  const inputs=cfg.midi_inputs||[];
  const outputs=getAllOutputs();
  const logicNodes=cfg.logic_nodes||[];

  // Inputs on left
  inputs.forEach((inp,i)=>{
    const k=posKey('input',inp);
    if(!getPos(k)) setPos(k, COL_PAD, COL_PAD + i*(BLOCK_H+BLOCK_GAP));
  });
  // Outputs on right
  outputs.forEach((out,i)=>{
    const k=posKey('output',out.key);
    const p=getPos(k);
    if(!p||p.x<0) setPos(k, W - 140, COL_PAD + i*(BLOCK_H+BLOCK_GAP));
  });
  // Logic in middle
  logicNodes.forEach((ln,i)=>{
    const k=posKey('logic',ln.id);
    const p=getPos(k);
    if(!p||p.x<0) setPos(k, Math.floor(W/2)-40, COL_PAD + i*(BLOCK_H+BLOCK_GAP+8));
  });
}

function buildDiagram(){
  const inputs=cfg.midi_inputs||[];
  const routes=cfg.midi_routes||[];
  const outputs=getAllOutputs();
  const logicNodes=cfg.logic_nodes||[];
  const diagram=document.getElementById('diagram');
  const inner=document.getElementById('diagram-inner');
  if(!diagram||!inner)return;

  // Keep only SVG, remove old blocks
  inner.querySelectorAll('.block,.logic-block').forEach(el=>el.remove());
  applyDiagramTransform();

  autoLayout();

  // Create input blocks
  const aliases=cfg.input_aliases||{};
  const clockSettings=cfg.clock_settings||{};
  for(const inp of inputs){
    const k=posKey('input',inp);
    const p=getPos(k)||{x:0,y:0};
    const alias=aliases[inp];
    const devMatch=inp.match(new RegExp('^dev:(\\\\d+):'));
    const devBadge=devMatch?'<span class="dev-badge">'+devMatch[1]+'</span>':'';
    const isClock=inp.endsWith(':clock');
    let label;
    if(isClock){
      const cs=clockSettings[inp]||{};
      const dv=cs.div||24;
      const dvLabel=clockDivLabel(dv);
      label=alias
        ?'<span class="input-label"><span class="input-alias">'+alias+'</span><span class="input-key">'+devBadge+'CLK '+dvLabel+'</span></span>'
        :'<span class="input-label"><span class="input-alias">CLK '+dvLabel+'</span><span class="input-key">'+devBadge+'clock</span></span>';
    } else {
      label=alias?'<span class="input-label"><span class="input-alias">'+alias+'</span><span class="input-key">'+devBadge+shortKey(inp)+'</span></span>':devBadge+shortKey(inp);
    }
    const el=document.createElement('div');
    el.className='block input-block'+(isClock?' clock-block':'');
    el.dataset.input=inp;
    el.innerHTML=label+'<span class="del" data-input-del="'+inp+'">x</span>';
    el.style.left=p.x+'px';el.style.top=p.y+'px';
    inner.appendChild(el);
  }

  // Create logic blocks
  for(const ln of logicNodes){
    const k=posKey('logic',ln.id);
    const p=getPos(k)||{x:0,y:0};
    const inA=routes.find(r=>r.output==='logic:'+ln.id+':0');
    const inB=routes.find(r=>r.output==='logic:'+ln.id+':1');
    const outs=ln.outputs||[];
    const el=document.createElement('div');
    el.className='logic-block';
    el.dataset.logicId=ln.id;
    let outsHtml='';
    for(let oi=0;oi<outs.length;oi++){
      outsHtml+='<div class="logic-out-port connected" data-logic-out="'+ln.id+'" data-logic-out-idx="'+oi+'">'+getOutputLabel(outs[oi].target)+'</div>';
    }
    outsHtml+='<div class="logic-out-port add-out" data-logic-out="'+ln.id+'" data-logic-out-idx="-1">+</div>';
    el.innerHTML='<div class="logic-ports">'
      +'<div class="logic-port'+(inA?' connected':'')+'" data-logic-in="'+ln.id+':0">A</div>'
      +'<div class="logic-port'+(inB?' connected':'')+'" data-logic-in="'+ln.id+':1">B</div>'
      +'</div>'
      +'<div class="logic-body"><span class="logic-type">'+ln.type+'</span><span class="logic-window">'+ln.window+'ms</span></div>'
      +outsHtml
      +'<span class="del" data-logic-del="'+ln.id+'">x</span>';
    el.style.left=p.x+'px';el.style.top=p.y+'px';
    inner.appendChild(el);
  }

  // Create output blocks
  const routedOutputs=new Set(routes.map(r=>r.output));
  const logicOutputs=new Set();
  for(const ln of logicNodes)for(const o of(ln.outputs||[]))logicOutputs.add(o.target);
  for(const out of outputs){
    const k=posKey('output',out.key);
    const p=getPos(k)||{x:0,y:0};
    const hasRoute=routedOutputs.has(out.key)||logicOutputs.has(out.key);
    const el=document.createElement('div');
    el.className='block output-block'+(hasRoute?' has-route':'');
    el.dataset.output=out.key;
    el.textContent=out.label;
    el.style.left=p.x+'px';el.style.top=p.y+'px';
    inner.appendChild(el);
  }

  // Wire up events
  wireEvents(inputs, logicNodes);

  setTimeout(drawRoutes,10);
}

function wireEvents(inputs, logicNodes){
  // Delete buttons
  document.querySelectorAll('[data-input-del]').forEach(el=>{
    el.addEventListener('pointerdown',e=>{e.stopPropagation();e.preventDefault();send({cmd:'midi_input_delete',key:el.dataset.inputDel})});
  });
  document.querySelectorAll('[data-logic-del]').forEach(el=>{
    el.addEventListener('pointerdown',e=>{e.stopPropagation();e.preventDefault();send({cmd:'logic_delete',id:parseInt(el.dataset.logicDel)})});
  });

  // Drag support for all blocks
  initDrag();

  // Click input block -> start connection (only on pointerup if not dragged)
  document.querySelectorAll('.input-block').forEach(el=>{
    el.addEventListener('click',e=>{
      if(el._wasDragged)return;
      if(e.target.classList.contains('del'))return;
      if(connectingFrom&&connectingFrom.type==='input'&&connectingFrom.key===el.dataset.input){
        connectingFrom=null;clearSelection();return;
      }
      if(connectingFrom&&connectingFrom.type==='output'||connectingFrom&&connectingFrom.type==='logic-in'){
        send({cmd:'route_create',input:el.dataset.input,output:connectingFrom.key});
        connectingFrom=null;clearSelection();return;
      }
      connectingFrom={type:'input',key:el.dataset.input};
      clearSelection();el.classList.add('selected');
    });
    el.addEventListener('dblclick',e=>{
      e.preventDefault();e.stopPropagation();
      connectingFrom=null;clearSelection();
      const key=el.dataset.input;
      if(key.endsWith(':clock'))openClockPopup(key);
      else openMidiInputPopup(key);
    });
  });

  // Click logic node input port (use click so drag can work)
  document.querySelectorAll('[data-logic-in]').forEach(el=>{
    el.addEventListener('click',e=>{
      if(el.closest('.logic-block')._wasDragged)return;
      const logicTarget='logic:'+el.dataset.logicIn;
      if(connectingFrom&&connectingFrom.type==='input'){
        send({cmd:'route_create',input:connectingFrom.key,output:logicTarget});
        connectingFrom=null;clearSelection();return;
      }
      if(connectingFrom&&connectingFrom.type==='logic-out'){
        send({cmd:'logic_add_output',id:connectingFrom.lid,target:logicTarget});
        connectingFrom=null;clearSelection();return;
      }
      connectingFrom={type:'logic-in',key:logicTarget};
      clearSelection();el.style.color='#ffaa00';
    });
  });

  // Click logic node body (use click so drag can work)
  document.querySelectorAll('.logic-body').forEach(el=>{
    el.addEventListener('click',e=>{
      if(el.closest('.logic-block')._wasDragged)return;
      const lid=parseInt(el.parentElement.dataset.logicId);
      const node=(cfg.logic_nodes||[]).find(n=>n.id===lid);
      if(node)openLogicPopup(node);
    });
  });

  // Click logic output port (use click so drag can work)
  document.querySelectorAll('[data-logic-out]').forEach(el=>{
    el.addEventListener('click',e=>{
      if(el.closest('.logic-block')._wasDragged)return;
      const lid=parseInt(el.dataset.logicOut);
      const oidx=parseInt(el.dataset.logicOutIdx);
      if(oidx>=0){
        // Existing output — open condition popup for this specific output
        const node=(cfg.logic_nodes||[]).find(n=>n.id===lid);
        if(node&&node.outputs&&node.outputs[oidx])openLogicCondPopup(node,oidx);
        return;
      }
      // "+" button — start connecting
      if(connectingFrom&&connectingFrom.type==='logic-out'&&connectingFrom.lid===lid){
        connectingFrom=null;clearSelection();return;
      }
      connectingFrom={type:'logic-out',lid:lid};
      clearSelection();el.style.color='#ffaa00';
    });
  });

  // Click output block
  document.querySelectorAll('.output-block').forEach(el=>{
    el.addEventListener('click',e=>{
      if(el._wasDragged)return;
      if(connectingFrom&&connectingFrom.type==='output'&&connectingFrom.key===el.dataset.output){
        connectingFrom=null;clearSelection();return;
      }
      if(connectingFrom&&connectingFrom.type==='input'){
        send({cmd:'route_create',input:connectingFrom.key,output:el.dataset.output});
        connectingFrom=null;clearSelection();return;
      }
      if(connectingFrom&&connectingFrom.type==='logic-out'){
        send({cmd:'logic_add_output',id:connectingFrom.lid,target:el.dataset.output});
        connectingFrom=null;clearSelection();return;
      }
      const hasRoutes=getRoutesForOutput(el.dataset.output).length>0;
      if(!hasRoutes&&(cfg.midi_inputs||[]).length===0){
        send({cmd:'midi_learn',output:el.dataset.output});
        return;
      }
      connectingFrom={type:'output',key:el.dataset.output};
      clearSelection();el.classList.add('selected');
    });
  });
}

// --- Drag engine ---
let dragEl=null, dragStartX=0, dragStartY=0, dragOrigX=0, dragOrigY=0, dragMoved=false, dragTarget=null;
const DRAG_THRESHOLD=4;

function initDrag(){
  const inner=document.getElementById('diagram-inner');
  inner.querySelectorAll('.block,.logic-block').forEach(el=>{
    el._wasDragged=false;
    el.addEventListener('pointerdown',onDragStart);
  });
}

function onDragStart(e){
  if(e.target.classList.contains('del'))return;
  const el=e.currentTarget;
  dragEl=el; dragMoved=false; dragTarget=e.target;
  dragStartX=e.clientX; dragStartY=e.clientY;
  dragOrigX=parseInt(el.style.left)||0; dragOrigY=parseInt(el.style.top)||0;
  el.setPointerCapture(e.pointerId);
  el.addEventListener('pointermove',onDragMove);
  el.addEventListener('pointerup',onDragEnd);
  el.addEventListener('pointercancel',onDragEnd);
  e.preventDefault();
}

function onDragMove(e){
  if(!dragEl)return;
  const dx=e.clientX-dragStartX, dy=e.clientY-dragStartY;
  if(!dragMoved && Math.abs(dx)<DRAG_THRESHOLD && Math.abs(dy)<DRAG_THRESHOLD)return;
  dragMoved=true;
  dragEl.classList.add('dragging');
  const nx=Math.max(0,dragOrigX+dx/dZoom);
  const ny=Math.max(0,dragOrigY+dy/dZoom);
  dragEl.style.left=Math.round(nx)+'px';
  dragEl.style.top=Math.round(ny)+'px';
  drawRoutes();
}

function onDragEnd(e){
  if(!dragEl)return;
  const el=dragEl;
  const target=dragTarget;
  el.removeEventListener('pointermove',onDragMove);
  el.removeEventListener('pointerup',onDragEnd);
  el.removeEventListener('pointercancel',onDragEnd);
  el.classList.remove('dragging');
  if(dragMoved){
    el._wasDragged=true;
    setTimeout(()=>{el._wasDragged=false},0);
    // Save position
    const x=parseInt(el.style.left)||0, y=parseInt(el.style.top)||0;
    let key=null;
    if(el.dataset.input) key=posKey('input',el.dataset.input);
    else if(el.dataset.logicId) key=posKey('logic',el.dataset.logicId);
    else if(el.dataset.output) key=posKey('output',el.dataset.output);
    if(key){setPos(key,x,y);savePositions();}
    drawRoutes();
  } else {
    // No drag — fire synthetic click on original target
    setTimeout(()=>target.dispatchEvent(new MouseEvent('click',{bubbles:true})),0);
  }
  dragEl=null; dragTarget=null;
}

function savePositions(){
  send({cmd:'save_positions',positions:diagramPositions});
}

// --- Zoom & Pan ---
let dZoom=1, dPanX=0, dPanY=0;
let isPanning=false, panStartX=0, panStartY=0, panOrigX=0, panOrigY=0;

function applyDiagramTransform(){
  const inner=document.getElementById('diagram-inner');
  if(inner)inner.style.transform='translate('+dPanX+'px,'+dPanY+'px) scale('+dZoom+')';
}

(function initZoomPan(){
  const diagram=document.getElementById('diagram');
  if(!diagram)return;
  diagram.addEventListener('wheel',e=>{
    e.preventDefault();
    const rect=diagram.getBoundingClientRect();
    const mx=e.clientX-rect.left, my=e.clientY-rect.top;
    const oldZ=dZoom;
    const factor=e.deltaY<0?1.1:1/1.1;
    dZoom=Math.min(3,Math.max(0.2,dZoom*factor));
    // Zoom centered on mouse
    dPanX=mx-(mx-dPanX)*(dZoom/oldZ);
    dPanY=my-(my-dPanY)*(dZoom/oldZ);
    applyDiagramTransform();
    drawRoutes();
  },{passive:false});
  diagram.addEventListener('pointerdown',e=>{
    // Pan on middle-click or on empty area
    const isEmptyArea=e.target===diagram||e.target.id==='diagram-inner'||e.target.tagName==='svg';
    if(e.button===1||(e.button===0&&isEmptyArea)){
      if(connectingFrom){connectingFrom=null;clearSelection();return}
      isPanning=true;panStartX=e.clientX;panStartY=e.clientY;panOrigX=dPanX;panOrigY=dPanY;
      diagram.setPointerCapture(e.pointerId);
      e.preventDefault();
    }
  });
  diagram.addEventListener('pointermove',e=>{
    if(!isPanning)return;
    dPanX=panOrigX+(e.clientX-panStartX);
    dPanY=panOrigY+(e.clientY-panStartY);
    applyDiagramTransform();drawRoutes();
  });
  diagram.addEventListener('pointerup',e=>{if(isPanning){isPanning=false;diagram.releasePointerCapture(e.pointerId)}});
  diagram.addEventListener('pointercancel',e=>{if(isPanning){isPanning=false}});
})();

function clearSelection(){
  document.querySelectorAll('.block.selected,.logic-block.selected').forEach(b=>b.classList.remove('selected'));
  document.querySelectorAll('.logic-port,.logic-out-port').forEach(p=>p.style.color='');
}

let lineClickTimer=null;
function drawLine(svg,R,fromEl,toEl,color,onClick,onDblClick,dash){
  const fr=fromEl.getBoundingClientRect();
  const tr=toEl.getBoundingClientRect();
  const x1=fr.right-R.left, y1=fr.top+fr.height/2-R.top;
  const x2=tr.left-R.left, y2=tr.top+tr.height/2-R.top;
  const dx=Math.abs(x2-x1)*0.45;
  const path=document.createElementNS('http://www.w3.org/2000/svg','path');
  path.setAttribute('d','M'+x1+','+y1+' C'+(x1+dx)+','+y1+' '+(x2-dx)+','+y2+' '+x2+','+y2);
  path.setAttribute('fill','none');path.setAttribute('stroke',color);path.setAttribute('stroke-width','2');
  if(dash)path.setAttribute('stroke-dasharray',dash);
  path.style.pointerEvents='stroke';path.style.cursor='pointer';
  if(onClick||onDblClick){
    path.addEventListener('pointerdown',e=>{
      e.preventDefault();e.stopPropagation();
      if(lineClickTimer){clearTimeout(lineClickTimer);lineClickTimer=null;if(onDblClick)onDblClick();return}
      lineClickTimer=setTimeout(()=>{lineClickTimer=null;if(onClick)onClick()},250);
    });
  }
  svg.appendChild(path);
  return{x1,y1,x2,y2};
}

function drawLabel(svg,pts,text,color,onClick){
  const mx=(pts.x1+pts.x2)/2, my=(pts.y1+pts.y2)/2;
  const txt=document.createElementNS('http://www.w3.org/2000/svg','text');
  txt.setAttribute('x',mx);txt.setAttribute('y',my-6);txt.setAttribute('text-anchor','middle');
  txt.setAttribute('fill',color);txt.setAttribute('font-size','10');txt.setAttribute('font-family','Courier New,monospace');
  txt.textContent=text;txt.style.pointerEvents='auto';txt.style.cursor='pointer';
  if(onClick)txt.addEventListener('pointerdown',e=>{e.preventDefault();e.stopPropagation();onClick()});
  svg.appendChild(txt);
}

function fitDiagramHeight(){
  const diagram=document.getElementById('diagram');
  const inner=document.getElementById('diagram-inner');
  if(!diagram||!inner)return;
  let maxY=300;
  inner.querySelectorAll('.block,.logic-block').forEach(el=>{
    const b=(parseInt(el.style.top)||0)+el.offsetHeight+10;
    if(b>maxY)maxY=b;
  });
  const scaled=Math.max(300,maxY*dZoom+20);
  diagram.style.minHeight=scaled+'px';
}

function drawRoutes(){
  const svg=document.getElementById('diagram-svg');
  const diagram=document.getElementById('diagram');
  if(!svg||!diagram)return;
  fitDiagramHeight();
  const R=diagram.getBoundingClientRect();
  svg.setAttribute('viewBox','0 0 '+R.width+' '+R.height);
  svg.innerHTML='';

  const routes=cfg.midi_routes||[];
  const logicNodes=cfg.logic_nodes||[];

  for(const route of routes){
    const inEl=document.querySelector('[data-input="'+route.input+'"]');
    if(!inEl)continue;
    const cond=route.condition||{};
    const cmode=cond.mode||'always';
    const rmode=route.mode||'trigger';
    const color=rmode==='gate'?'#44cc88':rmode==='value'?'#cc8844':cmode==='always'?'#555':cmode==='prob'?'#aa66ff':'#66aaff';
    const dash=rmode==='gate'?'6,3':rmode==='value'?'2,3':'';
    const rid=route.id;
    const onDbl=()=>openCondPopup(route);

    let toEl;
    if(route.output.startsWith('logic:')){
      toEl=document.querySelector('[data-logic-in="'+route.output.substring(6)+'"]');
    } else {
      toEl=document.querySelector('[data-output="'+route.output+'"]');
    }
    if(!toEl)continue;
    const pts=drawLine(svg,R,inEl,toEl,color,null,onDbl,dash);

    // Mode + condition label
    let label='';
    const mp=rmode==='gate'?'G ':rmode==='value'?'V ':'';
    if(cmode==='prob')label=mp+Math.round((cond.prob||0.5)*100)+'%';
    else if(cmode==='every')label=mp+(cond.every_pos||1)+'/'+(cond.every_total||4);
    else if(mp)label=mp.trim();
    if(label)drawLabel(svg,pts,label,color,onDbl);
  }

  // Logic node outputs -> targets (trigger/param or another logic input)
  for(const ln of logicNodes){
    const outs=ln.outputs||[];
    for(let oi=0;oi<outs.length;oi++){
      const outEntry=outs[oi];
      if(!outEntry.target)continue;
      const outPortEl=document.querySelector('[data-logic-out="'+ln.id+'"][data-logic-out-idx="'+oi+'"]');
      if(!outPortEl)continue;
      let targetEl;
      if(outEntry.target.startsWith('logic:')){
        targetEl=document.querySelector('[data-logic-in="'+outEntry.target.substring(6)+'"]');
      } else {
        targetEl=document.querySelector('[data-output="'+outEntry.target+'"]');
      }
      if(!targetEl)continue;
      const oc=outEntry.condition||{};
      const om=oc.mode||'always';
      const lnColor=om==='always'?'#ff8800':om==='prob'?'#aa66ff':'#66aaff';
      const oiCopy=oi;
      const onDbl=()=>openLogicCondPopup(ln,oiCopy);
      const pts=drawLine(svg,R,outPortEl,targetEl,lnColor,null,onDbl);
      let lbl='';
      if(om==='prob')lbl=Math.round((oc.prob||0.5)*100)+'%';
      else if(om==='every')lbl=(oc.every_pos||1)+'/'+(oc.every_total||4);
      if(lbl)drawLabel(svg,pts,lbl,lnColor,onDbl);
    }
  }
}

// ---- Route condition popup ----
function openCondPopup(route){
  closePopup();
  const cond=route.condition||{};
  const cmode=cond.mode||'always';
  const rmode=route.mode||'trigger';
  const overlay=document.createElement('div');overlay.className='overlay';overlay.id='popup-overlay';
  overlay.addEventListener('pointerdown',e=>{e.preventDefault();closePopup()});
  document.body.appendChild(overlay);

  const popup=document.createElement('div');popup.className='cond-popup';popup.id='popup-box';
  popup.innerHTML=`
    <h3>Route Settings</h3>
    <div class="cond-row"><label>Signal</label><select id="cp-rmode">
      <option value="trigger"${rmode==='trigger'?' selected':''}>Trigger</option>
      <option value="gate"${rmode==='gate'?' selected':''}>Gate</option>
      <option value="value"${rmode==='value'?' selected':''}>Value</option>
    </select></div>
    <div class="cond-row"><label>Cond</label><select id="cp-mode">
      <option value="always"${cmode==='always'?' selected':''}>Always</option>
      <option value="prob"${cmode==='prob'?' selected':''}>Probability</option>
      <option value="every"${cmode==='every'?' selected':''}>Every N</option>
    </select></div>
    <div class="cond-row" id="cp-prob-row" style="display:${cmode==='prob'?'flex':'none'}">
      <label>Prob</label><input id="cp-prob" type="number" min="1" max="100" value="${Math.round((cond.prob||0.5)*100)}" style="width:60px"><span style="font-size:11px;color:#666">%</span>
    </div>
    <div class="cond-row" id="cp-every-row" style="display:${cmode==='every'?'flex':'none'}">
      <label>Fire on</label><input id="cp-epos" type="number" min="1" max="99" value="${cond.every_pos||1}" style="width:40px">
      <span style="font-size:11px;color:#666">of</span><input id="cp-etot" type="number" min="2" max="99" value="${cond.every_total||4}" style="width:40px">
    </div>
    <div class="cond-btns">
      <div id="cp-ok">OK</div>
      <div class="del-btn" id="cp-del">Delete Route</div>
    </div>
  `;
  document.body.appendChild(popup);
  document.getElementById('cp-mode').addEventListener('change',()=>{
    const m=document.getElementById('cp-mode').value;
    document.getElementById('cp-prob-row').style.display=m==='prob'?'flex':'none';
    document.getElementById('cp-every-row').style.display=m==='every'?'flex':'none';
  });
  document.getElementById('cp-ok').addEventListener('pointerdown',e=>{
    e.preventDefault();
    const m=document.getElementById('cp-mode').value;
    send({cmd:'route_set_condition',id:route.id,mode:m,
      route_mode:document.getElementById('cp-rmode').value,
      prob:parseInt(document.getElementById('cp-prob').value||50)/100,
      every_pos:parseInt(document.getElementById('cp-epos').value||1),
      every_total:parseInt(document.getElementById('cp-etot').value||4)});
    closePopup();
  });
  document.getElementById('cp-del').addEventListener('pointerdown',e=>{
    e.preventDefault();send({cmd:'route_delete',id:route.id});closePopup();
  });
}

// ---- Logic output condition popup ----
function openLogicCondPopup(node,outIdx){
  closePopup();
  const outEntry=(node.outputs||[])[outIdx];
  if(!outEntry)return;
  const cond=outEntry.condition||{};
  const mode=cond.mode||'always';
  const overlay=document.createElement('div');overlay.className='overlay';overlay.id='popup-overlay';
  overlay.addEventListener('pointerdown',e=>{e.preventDefault();closePopup()});
  document.body.appendChild(overlay);
  const popup=document.createElement('div');popup.className='cond-popup';popup.id='popup-box';
  popup.innerHTML=`
    <h3>Output: ${getOutputLabel(outEntry.target)}</h3>
    <div class="cond-row"><label>Mode</label><select id="cp-mode">
      <option value="always"${mode==='always'?' selected':''}>Always</option>
      <option value="prob"${mode==='prob'?' selected':''}>Probability</option>
      <option value="every"${mode==='every'?' selected':''}>Every N</option>
    </select></div>
    <div class="cond-row" id="cp-prob-row" style="display:${mode==='prob'?'flex':'none'}">
      <label>Prob</label><input id="cp-prob" type="number" min="1" max="100" value="${Math.round((cond.prob||0.5)*100)}" style="width:60px"><span style="font-size:11px;color:#666">%</span>
    </div>
    <div class="cond-row" id="cp-every-row" style="display:${mode==='every'?'flex':'none'}">
      <label>Fire on</label><input id="cp-epos" type="number" min="1" max="99" value="${cond.every_pos||1}" style="width:40px">
      <span style="font-size:11px;color:#666">of</span><input id="cp-etot" type="number" min="2" max="99" value="${cond.every_total||4}" style="width:40px">
    </div>
    <div class="cond-btns">
      <div id="cp-ok">OK</div>
      <div class="del-btn" id="cp-del">Disconnect</div>
    </div>
  `;
  document.body.appendChild(popup);
  document.getElementById('cp-mode').addEventListener('change',()=>{
    const m=document.getElementById('cp-mode').value;
    document.getElementById('cp-prob-row').style.display=m==='prob'?'flex':'none';
    document.getElementById('cp-every-row').style.display=m==='every'?'flex':'none';
  });
  document.getElementById('cp-ok').addEventListener('pointerdown',e=>{
    e.preventDefault();
    const m=document.getElementById('cp-mode').value;
    send({cmd:'logic_set_output_condition',id:node.id,target:outEntry.target,mode:m,
      prob:parseInt(document.getElementById('cp-prob').value||50)/100,
      every_pos:parseInt(document.getElementById('cp-epos').value||1),
      every_total:parseInt(document.getElementById('cp-etot').value||4)});
    closePopup();
  });
  document.getElementById('cp-del').addEventListener('pointerdown',e=>{
    e.preventDefault();send({cmd:'logic_remove_output',id:node.id,target:outEntry.target});closePopup();
  });
}

// ---- Logic node popup ----
function openLogicPopup(node){
  closePopup();
  const overlay=document.createElement('div');overlay.className='overlay';overlay.id='popup-overlay';
  overlay.addEventListener('pointerdown',e=>{e.preventDefault();closePopup()});
  document.body.appendChild(overlay);

  const popup=document.createElement('div');popup.className='cond-popup';popup.id='popup-box';
  popup.innerHTML=`
    <h3>Logic Node</h3>
    <div class="cond-row"><label>Type</label><select id="lp-type">
      <option value="AND"${node.type==='AND'?' selected':''}>AND</option>
      <option value="OR"${node.type==='OR'?' selected':''}>OR</option>
      <option value="XOR"${node.type==='XOR'?' selected':''}>XOR</option>
    </select></div>
    <div class="cond-row"><label>Window</label><input id="lp-window" type="number" min="10" max="5000" value="${node.window||100}" style="width:70px"><span style="font-size:11px;color:#666">ms</span></div>
    <div class="cond-btns">
      <div id="lp-ok">OK</div>
      <div class="del-btn" id="lp-del">Delete</div>
    </div>
  `;
  document.body.appendChild(popup);
  document.getElementById('lp-ok').addEventListener('pointerdown',e=>{
    e.preventDefault();
    send({cmd:'logic_set',id:node.id,
      type:document.getElementById('lp-type').value,
      window:parseInt(document.getElementById('lp-window').value||100)});
    closePopup();
  });
  document.getElementById('lp-del').addEventListener('pointerdown',e=>{
    e.preventDefault();send({cmd:'logic_delete',id:node.id});closePopup();
  });
}

function openMidiInputPopup(key){
  closePopup();
  const alias=(cfg.input_aliases||{})[key]||'';
  // Parse key: dev:X:chY:note:Z or dev:X:chY:cc:Z or dev:X:chY:note:Z-W (range)
  const m=key.match(new RegExp('^dev:(\\\\d+):ch(\\\\d+):(note|cc):(\\\\d+)(?:-(\\\\d+))?$'));
  const dev=m?m[1]:'1', ch=m?parseInt(m[2]):'0', tp=m?m[3]:'note', numLow=m?m[4]:'36', numHigh=m?m[5]||'':'';
  const chDisplay=parseInt(ch)+1;
  const overlay=document.createElement('div');overlay.className='overlay';overlay.id='popup-overlay';
  overlay.addEventListener('pointerdown',e=>{e.preventDefault();closePopup()});
  document.body.appendChild(overlay);
  const popup=document.createElement('div');popup.className='cond-popup';popup.id='popup-box';
  popup.innerHTML=`
    <h3>MIDI Input</h3>
    <div class="cond-row"><label>Alias</label><input id="mie-alias" type="text" value="${alias}" placeholder="${tp}:${numLow}" style="width:80px"></div>
    <div class="cond-row"><label>Device</label><input id="mie-dev" type="number" min="1" max="99" value="${dev}" style="width:50px"></div>
    <div class="cond-row"><label>Channel</label><input id="mie-ch" type="number" min="1" max="16" value="${chDisplay}" style="width:50px"></div>
    <div class="cond-row"><label>Type</label><select id="mie-type"><option value="note"${tp==='note'?' selected':''}>Note</option><option value="cc"${tp==='cc'?' selected':''}>CC</option></select></div>
    <div class="cond-row"><label>From</label><input id="mie-num" type="number" min="0" max="127" value="${numLow}" style="width:50px"></div>
    <div class="cond-row"><label>To</label><input id="mie-num2" type="number" min="0" max="127" value="${numHigh}" placeholder="empty=single" style="width:50px"></div>
    <div class="cond-btns"><div id="mie-ok">OK</div></div>
  `;
  document.body.appendChild(popup);
  document.getElementById('mie-ok').addEventListener('pointerdown',e=>{
    e.preventDefault();
    const nDev=document.getElementById('mie-dev').value;
    const nCh=parseInt(document.getElementById('mie-ch').value)-1;
    const nTp=document.getElementById('mie-type').value;
    const nLow=document.getElementById('mie-num').value;
    const nHigh=document.getElementById('mie-num2').value.trim();
    const numPart=nHigh?nLow+'-'+nHigh:nLow;
    const newKey='dev:'+nDev+':ch'+nCh+':'+nTp+':'+numPart;
    const al=document.getElementById('mie-alias').value.trim();
    if(newKey!==key)send({cmd:'midi_input_edit',old_key:key,new_key:newKey});
    send({cmd:'set_input_alias',key:newKey!==key?newKey:key,alias:al});
    closePopup();
  });
}

function openClockPopup(key){
  closePopup();
  const cs=(cfg.clock_settings||{})[key]||{};
  const curDiv=cs.div||24;
  const alias=(cfg.input_aliases||{})[key]||'';
  const overlay=document.createElement('div');overlay.className='overlay';overlay.id='popup-overlay';
  overlay.addEventListener('pointerdown',e=>{e.preventDefault();closePopup()});
  document.body.appendChild(overlay);
  const popup=document.createElement('div');popup.className='cond-popup';popup.id='popup-box';
  popup.innerHTML=`
    <h3>MIDI Clock</h3>
    <div class="cond-row"><label>Alias</label><input id="clk-alias" type="text" value="${alias}" placeholder="CLK" style="width:80px"></div>
    <div class="cond-row"><label>Beat div</label><select id="clk-div">
      <option value="96"${curDiv===96?' selected':''}>1/4 beat</option>
      <option value="48"${curDiv===48?' selected':''}>1/2 beat</option>
      <option value="24"${curDiv===24?' selected':''}>1 beat</option>
      <option value="12"${curDiv===12?' selected':''}>2x</option>
      <option value="6"${curDiv===6?' selected':''}>4x</option>
      <option value="3"${curDiv===3?' selected':''}>8x</option>
    </select></div>
    <div class="cond-btns"><div id="clk-ok">OK</div></div>
  `;
  document.body.appendChild(popup);
  document.getElementById('clk-ok').addEventListener('pointerdown',e=>{
    e.preventDefault();
    const dv=parseInt(document.getElementById('clk-div').value)||24;
    const al=document.getElementById('clk-alias').value.trim();
    send({cmd:'set_clock_div',key:key,div:dv});
    send({cmd:'set_input_alias',key:key,alias:al});
    closePopup();
  });
}

function closePopup(){
  const o=document.getElementById('popup-overlay');if(o)o.remove();
  const p=document.getElementById('popup-box');if(p)p.remove();
}

// ---- Init ----
document.getElementById('midi-add-btn').addEventListener('pointerdown',e=>{e.preventDefault();const sel=document.getElementById('midi-port-sel');if(sel.value)send({cmd:'midi_add_device',port:sel.value})});
document.getElementById('save-btn').addEventListener('pointerdown',e=>{e.preventDefault();send({cmd:'save_config'})});
document.getElementById('load-btn').addEventListener('pointerdown',e=>{e.preventDefault();send({cmd:'load_config'})});
document.getElementById('export-btn').addEventListener('pointerdown',e=>{
  e.preventDefault();
  const exp={scene:cfg.scene,
    params:Object.fromEntries(Object.entries(cfg.params||{}).map(([k,v])=>[k,v.value])),
    midi_routes:cfg.midi_routes||[],midi_inputs:cfg.midi_inputs||[],
    logic_nodes:cfg.logic_nodes||[],next_route_id:cfg.next_route_id||1,next_logic_id:cfg.next_logic_id||1,
    midi_devices:cfg.midi_devices||[],diagram_positions:diagramPositions,
    input_aliases:cfg.input_aliases||{},clock_settings:cfg.clock_settings||{}};
  const blob=new Blob([JSON.stringify(exp,null,2)],{type:'application/json'});
  const a=document.createElement('a');a.href=URL.createObjectURL(blob);
  a.download='midi_visual_config.json';a.click();URL.revokeObjectURL(a.href);
});
document.getElementById('import-btn').addEventListener('pointerdown',e=>{e.preventDefault();document.getElementById('import-file').click()});
document.getElementById('import-file').addEventListener('change',e=>{
  const f=e.target.files[0];if(!f)return;
  const r=new FileReader();
  r.onload=ev=>{try{const c=JSON.parse(ev.target.result);send({cmd:'import_config',config:c})}catch(ex){alert('Invalid JSON')}};
  r.readAsText(f);e.target.value='';
});
document.getElementById('learn-input-btn').addEventListener('pointerdown',e=>{
  e.preventDefault();
  if(learnMode){send({cmd:'midi_learn_cancel'});learnMode=false;e.target.classList.remove('waiting');document.getElementById('learn-status').textContent='';return}
  // Show device picker popup
  openLearnPopup();
});
function openLearnPopup(){
  closePopup();
  const devices=cfg.midi_devices||[];
  const overlay=document.createElement('div');overlay.className='overlay';overlay.id='popup-overlay';
  overlay.addEventListener('pointerdown',e=>{e.preventDefault();closePopup()});
  document.body.appendChild(overlay);
  const popup=document.createElement('div');popup.className='cond-popup';popup.id='popup-box';
  let devOpts='<option value="">All devices</option>';
  for(const d of devices)devOpts+='<option value="'+d.index+'">Dev '+d.index+' ('+d.port+')</option>';
  popup.innerHTML=`
    <h3>Learn MIDI Input</h3>
    <div class="cond-row"><label>Device</label><select id="lrn-dev">${devOpts}</select></div>
    <div class="cond-btns"><div id="lrn-go">Start Learn</div></div>
  `;
  document.body.appendChild(popup);
  document.getElementById('lrn-go').addEventListener('pointerdown',e=>{
    e.preventDefault();
    const dv=document.getElementById('lrn-dev').value;
    send({cmd:'midi_learn',device:dv?parseInt(dv):null});
    closePopup();
  });
}
document.getElementById('add-manual-btn').addEventListener('pointerdown',e=>{
  e.preventDefault();openManualInputPopup();
});
function openManualInputPopup(){
  closePopup();
  const overlay=document.createElement('div');overlay.className='overlay';overlay.id='popup-overlay';
  overlay.addEventListener('pointerdown',e=>{e.preventDefault();closePopup()});
  document.body.appendChild(overlay);
  const popup=document.createElement('div');popup.className='cond-popup';popup.id='popup-box';
  popup.innerHTML=`
    <h3>Add MIDI Input</h3>
    <div class="cond-row"><label>Device</label><input id="mi-dev" type="number" min="1" max="99" value="1" style="width:50px"></div>
    <div class="cond-row"><label>Type</label><select id="mi-type"><option value="note">Note</option><option value="cc">CC</option><option value="clock">Clock</option></select></div>
    <div class="cond-row" id="mi-ch-row"><label>Channel</label><input id="mi-ch" type="number" min="1" max="16" value="1" style="width:50px"></div>
    <div class="cond-row" id="mi-num-row"><label>From</label><input id="mi-num" type="number" min="0" max="127" value="36" style="width:50px"></div>
    <div class="cond-row" id="mi-num2-row"><label>To</label><input id="mi-num2" type="number" min="0" max="127" value="" placeholder="empty=single" style="width:50px"></div>
    <div class="cond-row" id="mi-div-row" style="display:none"><label>Beat div</label><select id="mi-div">
      <option value="96">1/4 beat</option><option value="48">1/2 beat</option>
      <option value="24" selected>1 beat</option><option value="12">2x</option>
      <option value="6">4x</option><option value="3">8x</option>
    </select></div>
    <div class="cond-btns"><div id="mi-ok">Add</div></div>
  `;
  document.body.appendChild(popup);
  document.getElementById('mi-type').addEventListener('change',()=>{
    const isClock=document.getElementById('mi-type').value==='clock';
    document.getElementById('mi-ch-row').style.display=isClock?'none':'flex';
    document.getElementById('mi-num-row').style.display=isClock?'none':'flex';
    document.getElementById('mi-num2-row').style.display=isClock?'none':'flex';
    document.getElementById('mi-div-row').style.display=isClock?'flex':'none';
  });
  document.getElementById('mi-ok').addEventListener('pointerdown',e=>{
    e.preventDefault();
    const dev=document.getElementById('mi-dev').value;
    const tp=document.getElementById('mi-type').value;
    if(tp==='clock'){
      const key='dev:'+dev+':clock';
      const div=parseInt(document.getElementById('mi-div').value)||24;
      send({cmd:'midi_input_add',key:key});
      send({cmd:'set_clock_div',key:key,div:div});
    } else {
      const ch=parseInt(document.getElementById('mi-ch').value)-1;
      const numLow=document.getElementById('mi-num').value;
      const numHigh=document.getElementById('mi-num2').value.trim();
      const numPart=numHigh?numLow+'-'+numHigh:numLow;
      const key='dev:'+dev+':ch'+ch+':'+tp+':'+numPart;
      send({cmd:'midi_input_add',key:key});
    }
    closePopup();
  });
}
document.getElementById('add-logic-btn').addEventListener('pointerdown',e=>{
  e.preventDefault();send({cmd:'logic_create',type:'AND'});
});
window.addEventListener('resize',()=>{autoLayout();buildDiagram();});
connect();

// Keyboard shortcuts
document.addEventListener('keydown',e=>{
  if(e.repeat)return;
  if(e.target.tagName==='INPUT'||e.target.tagName==='SELECT')return;
  const triggerKeys={
    '1':'pulse','2':'flash','3':'quake',
    '4':'tear','5':'corrupt','6':'displace',
    '7':'noise','8':'edgepulse','9':'orbs','0':'rays'
  };
  if(e.key==='Tab'){
    e.preventDefault();
    const scenes=cfg.scenes||['clouds'];
    const idx=(scenes.indexOf(cfg.scene||'clouds')+1)%scenes.length;
    send({cmd:'set_scene',name:scenes[idx]});cfg.scene=scenes[idx];
    document.querySelectorAll('[data-scene]').forEach(b=>b.classList.toggle('on',b.dataset.scene===cfg.scene));
    return;
  }
  if(e.key==='Escape'){
    if(learnMode){send({cmd:'midi_learn_cancel'});learnMode=false}
    if(connectingFrom){connectingFrom=null;clearSelection()}
    closePopup();return;
  }
  if(triggerKeys[e.key]){
    send({cmd:'fire_trigger',name:triggerKeys[e.key]});
    flashBtn(triggerKeys[e.key]);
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
            saved = migrate_config(saved)
            for k, v in saved.get("params", {}).items():
                if k in config["params"]: config["params"][k]["value"] = v
            config["midi_routes"] = saved.get("midi_routes", [])
            config["midi_inputs"] = saved.get("midi_inputs", [])
            config["next_route_id"] = saved.get("next_route_id", 1)
            config["logic_nodes"] = saved.get("logic_nodes", [])
            config["next_logic_id"] = saved.get("next_logic_id", 1)
            config["midi_devices"] = saved.get("midi_devices", [])
            config["diagram_positions"] = saved.get("diagram_positions", {})
            config["input_aliases"] = saved.get("input_aliases", {})
            config["clock_settings"] = saved.get("clock_settings", {})
            ds = saved.get("display_settings", {})
            if ds:
                if "width" in ds: DISPLAY["width"] = ds["width"]
                if "height" in ds: DISPLAY["height"] = ds["height"]
                # Always start windowed
                DISPLAY["fullscreen"] = False
                if "display" in ds: DISPLAY["display"] = ds["display"]
            s = saved.get("scene", "clouds")
            if s in SCENES: config["scene"] = s
            rebuild_route_index()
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