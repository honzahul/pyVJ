// Shared post-processing
uniform float u_desat;

// Scene MUST define: vec3 sceneRender(vec2 uv);

// ---- HSV conversion for hue shift ----
vec3 rgb2hsv(vec3 c){
  vec4 K=vec4(0.,-1./3.,2./3.,-1.);
  vec4 p=mix(vec4(c.bg,K.wz),vec4(c.gb,K.xy),step(c.b,c.g));
  vec4 q=mix(vec4(p.xyw,c.r),vec4(c.r,p.yzx),step(p.x,c.r));
  float d=q.x-min(q.w,q.y);
  float e=1.0e-10;
  return vec3(abs(q.z+(q.w-q.y)/(6.0*d+e)),d/(q.x+e),q.x);
}

vec3 hsv2rgb(vec3 c){
  vec4 K=vec4(1.,2./3.,1./3.,3.);
  vec3 p=abs(fract(c.xxx+K.xyz)*6.0-K.www);
  return c.z*mix(K.xxx,clamp(p-K.xxx,0.,1.),c.y);
}

// ---- Kaleidoscope ----
vec2 globalKaleido(vec2 uv, float amt, float segs, float krot, float flipAmt) {
  if(amt < 0.01) return uv;
  float segments = 2.0 + segs * 14.0;
  float a = atan(uv.y, uv.x) + krot * 6.28318;
  float r = length(uv);
  float segAngle = 6.28318 / max(2.0, segments);
  a = mod(a, segAngle);
  float mirrorMix = step(0.5, fract(a / segAngle * 0.5));
  a = mix(a, segAngle - a, mirrorMix);
  a = mix(a, -a, flipAmt * 0.5);
  vec2 kuv = vec2(cos(a), sin(a)) * r;
  return mix(uv, kuv, amt);
}

void main(){
  vec2 uv=(gl_FragCoord.xy - 0.5*R) / R.y;
  vec2 origUv=uv;
  vec2 screenUV = gl_FragCoord.xy / R; // 0-1 for texture lookups

  // ---- Pre-render UV transforms ----

  // Glitches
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

  // Kaleidoscope
  uv = globalKaleido(uv, u_kaleido, u_kaleido_segs, u_kaleido_rot, u_kflip);

  // Tunnel — radial UV distortion (fisheye/barrel)
  if(u_tunnel > 0.01){
    float r = length(uv);
    float power = 1.0 + u_tunnel * 3.0;
    float newR = pow(r, power) / pow(0.8, power - 1.0);
    uv = normalize(uv + 0.0001) * newR;
  }

  // Mirror — horizontal fold
  if(u_mirror > 0.01){
    uv.x = mix(uv.x, abs(uv.x), u_mirror);
  }

  // Spin — rotate entire image
  if(u_spin > 0.01){
    float angle = u_spin * 6.28318;
    uv = rot(angle) * uv;
  }

  // Pixelate — snap UV to grid (before scene render)
  if(u_pixelate > 0.01){
    float cells = mix(200.0, 8.0, u_pixelate);
    uv = floor(uv * cells) / cells;
  }

  // ---- Scene render (single call only — heavy scenes can't afford multiple) ----
  vec3 col = sceneRender(uv);

  // ---- Post-render effects ----

  // Chromatic aberration — screen-space RGB split (no extra sceneRender calls)
  if(u_chromatic > 0.01){
    float offset = u_chromatic * 0.015;
    vec2 dir = normalize(screenUV - 0.5 + 0.0001);
    // Shift screen UV for R and B, sample from feedback texture if available
    // Otherwise use color shift approximation
    float rShift = dot(dir, vec2(1.0, 0.5)) * offset;
    float bShift = -rShift;
    // Approximate by shifting the color channels based on screen position
    col.r *= 1.0 + rShift * 8.0;
    col.b *= 1.0 - rShift * 8.0;
    // Add fringing at edges
    float edgeDist = length(screenUV - 0.5) * 2.0;
    col.r += edgeDist * u_chromatic * 0.15;
    col.b += edgeDist * u_chromatic * 0.1;
  }

  // Bloom — glow on bright areas (screen-space approximation, no extra sceneRender)
  if(u_bloom > 0.01){
    float lum = dot(col, vec3(0.3, 0.59, 0.11));
    float bloomMask = smoothstep(0.3, 0.8, lum);
    vec3 bloomCol = col * bloomMask;
    // Soft glow by brightening based on luminance
    col += bloomCol * u_bloom * 0.8;
  }

  // Feedback — blend with previous frame (zoom + rotate + drift)
  if(u_feedback > 0.01){
    vec2 fbUV = screenUV - 0.5;
    // Slow zoom toward center — creates trailing / tunnel effect
    float zoomAmt = 1.0 - u_feedback * 0.015;
    fbUV *= zoomAmt;
    // Gentle rotation for swirl
    float rotAmt = u_feedback * 0.003 * sin(t * 0.7);
    fbUV = vec2(fbUV.x*cos(rotAmt)-fbUV.y*sin(rotAmt),
                fbUV.x*sin(rotAmt)+fbUV.y*cos(rotAmt));
    // Small drift so trails breathe
    fbUV += vec2(sin(t*0.3)*0.001, cos(t*0.2)*0.001);
    fbUV += 0.5;
    vec3 prev = texture(u_feedback_tex, clamp(fbUV, 0.0, 1.0)).rgb;
    // Decay: trails fade over time — stronger feedback = slower fade
    float decay = mix(0.7, 0.97, u_feedback);
    prev *= decay;
    // Blend: additive-ish mix — current frame on top of faded trails
    col = max(col, prev);
  }

  // Glitch color effects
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

  // Hue shift
  if(u_hue_shift > 0.01){
    vec3 hsv = rgb2hsv(max(col, 0.0));
    hsv.x = fract(hsv.x + u_hue_shift);
    col = hsv2rgb(hsv);
  }

  // Vignette
  vec2 vig=gl_FragCoord.xy/R - 0.5;
  col *= 1.0-dot(vig,vig)*1.2;

  // Desaturate (per-scene amount)
  float lum=dot(col, vec3(0.3,0.59,0.11));
  col=mix(col, vec3(lum), u_desat);

  // Scanlines
  col *= 0.97+0.03*sin(gl_FragCoord.y*2.0);

  col=clamp(col, 0.0, 1.0);
  fragColor=vec4(col, 1.0);
}
