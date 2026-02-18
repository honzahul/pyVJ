// Shared post-processing
uniform float u_desat;

// Scene MUST define: vec3 sceneRender(vec2 uv);

void main(){
  vec2 uv=(gl_FragCoord.xy - 0.5*R) / R.y;
  vec2 origUv=uv;

  // Pre-render UV glitches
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

  vec3 col = sceneRender(uv);

  // Post-render glitch effects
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

  // Desaturate (per-scene amount)
  float lum=dot(col, vec3(0.3,0.59,0.11));
  col=mix(col, vec3(lum), u_desat);

  // Scanlines
  col *= 0.97+0.03*sin(gl_FragCoord.y*2.0);

  col=clamp(col, 0.0, 1.0);
  fragColor=vec4(col, 1.0);
}
