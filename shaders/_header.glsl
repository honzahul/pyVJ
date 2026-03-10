#version 330
// Global uniforms
uniform float t, fogA, zm, grn;
uniform float pulse, flash, quake;
uniform float tear, corrupt, displace;
uniform float noi;
uniform vec2 R;
uniform float u_kaleido, u_kaleido_segs, u_kaleido_rot, u_kflip;
uniform float u_chromatic, u_hue_shift, u_pixelate, u_bloom;
uniform float u_tunnel, u_mirror, u_spin;
uniform float u_feedback;
uniform sampler2D u_feedback_tex;

// Audio data textures (updated every frame by render engine)
uniform sampler2D u_fft;          // 64x1 — FFT spectrum bands (0-1)
uniform sampler2D u_wave;         // 512x1 — raw waveform samples (0=silence, 0.5=zero crossing, 1=max)
uniform sampler2D u_spectrogram;  // 64x64 — FFT history (bottom=newest row)

out vec4 fragColor;

// Utility functions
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

// Audio helper functions
float fftAt(float freq){return texture(u_fft,vec2(clamp(freq,0.,1.),0.5)).r;}
float waveAt(float pos){return texture(u_wave,vec2(clamp(pos,0.,1.),0.5)).r*2.0-1.0;}
float spectAt(vec2 ft){return texture(u_spectrogram,clamp(ft,0.,1.)).r;}
float bass(){return fftAt(0.05);}
float mid(){return fftAt(0.35);}
float high(){return fftAt(0.75);}
