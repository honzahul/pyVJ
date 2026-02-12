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
