// Spectrum visualizer — per-scene uniforms
uniform float u_p0, u_p1, u_p2, u_p3, u_p4; // bar_width, glow, mirror, color_shift, smoothing
uniform float u_t0, u_t1;                     // bass_pulse, strobe

vec3 freqColor(float f, float shift){
    // Rainbow: bass=red, mid=green, high=blue, with hue shift
    float h = f * 0.8 + shift;
    vec3 c = clamp(abs(mod(h * 6.0 + vec3(0, 4, 2), 6.0) - 3.0) - 1.0, 0.0, 1.0);
    return c;
}

vec3 sceneRender(vec2 uv){
    vec2 suv = uv;
    // Normalize uv to 0-1 range for bar placement
    float aspect = R.x / R.y;
    vec2 nuv = vec2(uv.x / aspect + 0.5, uv.y + 0.5);

    // Mirror mode: work with absolute y, render both halves
    float barY = nuv.y;
    if(u_p2 > 0.5){
        barY = abs(uv.y) * 2.0; // 0 at center, 1 at edges
    }

    // Number of bars (8 to 48 based on bar_width)
    float nBars = mix(8.0, 48.0, u_p0);
    float barIdx = floor(nuv.x * nBars);
    float barFrac = fract(nuv.x * nBars);
    float freq = (barIdx + 0.5) / nBars;

    // Get FFT value for this bar
    float val = fftAt(freq);

    // Bar shape
    float barGap = mix(0.3, 0.05, u_p0);
    float inBar = smoothstep(barGap, barGap + 0.05, barFrac) * smoothstep(barGap, barGap + 0.05, 1.0 - barFrac);
    float barH = val;
    float inHeight = step(barY, barH);

    // Color
    vec3 barColor = freqColor(freq, u_p3);
    barColor *= 0.6 + val * 0.8; // brighter when louder
    barColor += u_t0 * vec3(0.5, 0.1, 0.1) * bass(); // bass pulse tint

    // Glow effect: soft additive light above bar tops
    float glowDist = max(barY - barH, 0.0);
    float glowAmt = exp(-glowDist * (8.0 - u_p1 * 6.0)) * val * u_p1;
    vec3 glowCol = barColor * glowAmt;

    // Waveform line in the middle
    float wPos = nuv.x;
    float wVal = waveAt(wPos) * 0.15;
    float wCenter = u_p2 > 0.5 ? 0.0 : 0.5;
    float wY = uv.y - wCenter;
    float wLine = exp(-abs(wY - wVal) * R.y * 0.15) * 0.3;
    vec3 wCol = vec3(0.5, 0.7, 1.0) * wLine;

    // Combine
    vec3 col = vec3(0.01, 0.01, 0.02); // dark background
    col += barColor * inBar * inHeight;
    col += glowCol;
    col += wCol;

    // Strobe
    col += u_t1 * 0.8;

    // Bass pulse screen shake is handled by the global quake, but add brightness
    col *= 1.0 + u_t0 * 0.3;

    return col;
}
