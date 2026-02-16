// City scene — per-scene uniforms
uniform float u_p0, u_p1, u_p2, u_p3;  // cloudcover, cloudspeed, edgeglow, orbspeed
uniform float u_t0, u_t1, u_t2;         // edgepulse, orbs, rays

float cityMap(vec3 p){
  float ground = p.y;
  float block = 6.0;
  float road = 2.0;
  vec2 cellID = floor(p.xz / block);
  vec2 cellP = mod(p.xz, block) - block*0.5;
  float roadDist = min(abs(cellP.x), abs(cellP.y));
  bool isRoad = roadDist > (block - road)*0.5;
  float d = ground;
  if(!isRoad){
    float bH = 1.0 + hash(cellID) * 8.0;
    float bW = 1.2 + hash(cellID+0.5) * 0.8;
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

vec3 sceneRender(vec2 uv){
  // Camera: fly straight down a street
  float flySpd = 2.0 + u_p1 * 5.0;
  float camZ = t * flySpd;
  float camX = sin(t*0.04)*0.4;
  float camH = 2.2 + zm*4.0 + sin(t*0.11)*0.3;
  vec3 ro = vec3(camX, camH + quake*2.0*sin(t*30.0), camZ);
  vec3 ta = vec3(camX*0.3, camH - 0.8, camZ + 25.0);
  float zmF = 0.8 + zm * 1.0;

  vec3 fwd=normalize(ta-ro);
  vec3 right=normalize(cross(fwd,vec3(0,1,0)));
  vec3 up=cross(right,fwd);
  vec3 rd=normalize(fwd*zmF + uv.x*right + uv.y*up);

  // Raymarch
  float d2=0.0, md=0.0;
  for(int i=0;i<48;i++){
    md=cityMap(ro+rd*d2);
    if(md<0.01 || d2>60.0) break;
    d2+=md*0.8;
  }

  // Sky
  vec3 skyCol = mix(vec3(0.008,0.008,0.012), vec3(0.02,0.018,0.025), max(rd.y,0.0));
  if(u_p0 > 0.01 && rd.y > 0.0){
    float ct = (20.0-ro.y)/rd.y;
    if(ct > 0.0){
      vec2 cp = (ro.xz+rd.xz*ct)*0.05;
      float cn = nse(cp + t*u_p1*0.02)*nse(cp*2.1+t*u_p1*0.01);
      skyCol += vec3(0.02,0.02,0.025) * cn * u_p0;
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

    vec3 lDir = normalize(vec3(0.2,0.6,-0.3));
    float diff = max(dot(n,lDir),0.0)*0.15;
    float amb = 0.04;

    if(isGround){
      col = vec3(0.025,0.025,0.03) * (diff + amb);
      float roadDist = min(abs(cellP.x), abs(cellP.y));
      float lineM = abs(roadDist - 2.0);
      col += vec3(0.03,0.03,0.02) * (1.0 - smoothstep(0.0, 0.06, lineM));

      float spd = 0.4 + pulse * 1.5;
      float roadX = abs(cellP.x);
      float roadZ = abs(cellP.y);
      if(roadX > 2.0 && hash(cellID) > 0.7){
        float carBase = t*spd*(0.15+hash(cellID)*0.1) + hash(cellID*3.0);
        float carZ = fract(carBase) * block - block*0.5;
        float carWZ = cellID.y*block + block*0.5 + carZ;
        float dzC = p.z - carWZ;
        float dxC = abs(cellP.x) - 2.5;
        float dd = length(vec2(dzC, dxC));
        col += vec3(0.8) * exp(-dd*dd*25.0) * 0.4;
        float behind = max(-dzC, 0.0);
        float trailF = exp(-behind*0.35);
        float trailW = exp(-dxC*dxC*25.0);
        float trailMask = smoothstep(0.0, 0.15, -dzC);
        col += vec3(0.7) * trailF * trailW * trailMask * 0.5;
      }
      if(roadZ > 2.0 && hash(cellID+7.0) > 0.8){
        float carBase = t*spd*(0.12+hash(cellID+20.0)*0.1) + hash(cellID*4.0);
        float carX = fract(carBase) * block - block*0.5;
        float carWX = cellID.x*block + block*0.5 + carX;
        float dxC = p.x - carWX;
        float dzC = abs(cellP.y) - 2.5;
        float dd = length(vec2(dxC, dzC));
        col += vec3(0.8) * exp(-dd*dd*25.0) * 0.4;
        float behind = max(-dxC, 0.0);
        float trailF = exp(-behind*0.35);
        float trailW = exp(-dzC*dzC*25.0);
        float trailMask = smoothstep(0.0, 0.15, -dxC);
        col += vec3(0.7) * trailF * trailW * trailMask * 0.5;
      }

      if(roadX > 2.0 && roadZ > 2.0){
        float tlHash = hash(cellID*17.0);
        float cycle = mod(t*0.3 + tlHash*20.0, 3.0);
        vec3 tlCol;
        if(cycle < 1.0) tlCol = vec3(0.8,0.08,0.05);
        else if(cycle < 1.5) tlCol = vec3(0.8,0.5,0.05);
        else tlCol = vec3(0.08,0.7,0.1);
        if(tlHash > 0.35){
          vec2 tlP = vec2(abs(cellP.x)-2.3, abs(cellP.y)-2.3);
          float tlD = length(tlP);
          float glow = exp(-tlD*tlD*1.5) * 0.18;
          float haze = exp(-tlD*0.6) * 0.04;
          col += tlCol * (glow + haze);
        }
      }

      if(u_p0 > 0.01){
        float wet = nse(p.xz*2.0+t*0.05) * u_p0;
        col += col * wet * 1.2;
      }

    } else {
      col = vec3(0.0);
      bool wallX = abs(n.x) > 0.5;
      bool wallZ = abs(n.z) > 0.5;
      if(wallX || wallZ){
        vec2 wUV;
        if(wallX) wUV = vec2(p.z, p.y);
        else wUV = vec2(p.x, p.y);
        vec2 wGrid = fract(wUV * vec2(1.5, 2.0));
        vec2 wID = floor(wUV*vec2(1.5,2.0));
        float flicker = hash(wID + cellID*13.0 + floor(t*0.3 + pulse*3.0));
        float winThresh = 0.82 - pulse*0.5 - flash*0.3;
        float winOn = step(winThresh, flicker);
        float brightHash = hash(wID + cellID*29.0);
        float brightness = mix(0.12, 0.5, step(0.92, brightHash));
        float winShape = smoothstep(0.1,0.2,wGrid.x) * (1.0-smoothstep(0.8,0.9,wGrid.x))
                       * smoothstep(0.1,0.2,wGrid.y) * (1.0-smoothstep(0.8,0.9,wGrid.y));
        vec3 winCol = vec3(0.5,0.45,0.3);
        col += winCol * winShape * winOn * brightness * (1.0 + flash * 2.0);
      }

      if(n.y > 0.5){
        col = vec3(0.0);
        if(bID > 0.7){
          float beacon = pow(sin(t*2.0+bID*10.0)*0.5+0.5, 3.0);
          float dd = length(cellP);
          col += vec3(0.8,0.05,0.02) * exp(-dd*dd*3.0) * beacon * 0.4;
        }
      }

      if(u_p2 > 0.01){
        float bW = 1.2 + hash(cellID+0.5)*0.8;
        float edgeD = 100.0;
        if(abs(n.x) > 0.5){
          float ey = abs(abs(cellP.y) - bW);
          edgeD = min(ey, min(abs(p.y - bH), p.y));
        } else if(abs(n.z) > 0.5){
          float ex = abs(abs(cellP.x) - bW);
          edgeD = min(ex, min(abs(p.y - bH), p.y));
        } else if(n.y > 0.5){
          edgeD = min(abs(abs(cellP.x)-bW), abs(abs(cellP.y)-bW));
        }
        float em = 1.0 - smoothstep(0.0, 0.06, edgeD);
        float lt = 1.0 + u_t0*3.0;
        col += vec3(0.7) * em * lt * u_p2 * 0.4;
      }
    }

    float fogD = 1.0 - exp(-d2*d2*0.0006*(1.0+fogA*4.0));
    col = mix(col, skyCol, fogD);
  }

  col += flash * 0.2;
  col *= 1.0 + pulse * 0.3;

  // Orbs: dim red floating embers
  if(u_t1 > 0.01){
    float ospd = u_p3*2.0+0.3;
    for(int i=0;i<5;i++){
      float fi=float(i);
      vec3 oP = vec3(sin(t*ospd*0.2+fi*1.3)*8.0, 4.0+sin(t*ospd*0.3+fi)*2.0, ro.z+cos(t*ospd*0.15+fi*1.7)*8.0);
      vec3 v = oP - ro;
      float tR = max(dot(v,rd),0.0);
      float rpD = length(v - rd*tR);
      col += vec3(0.6,0.08,0.03) * exp(-rpD*rpD*4.0) * u_t1 * 0.4;
    }
  }

  // Rays: dim red searchlights
  if(u_t2 > 0.01){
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
        float beam = exp(-perp*perp*2.0) * u_t2 * 0.08;
        col += vec3(0.6,0.06,0.03) * beam;
      }
    }
  }

  return col;
}
