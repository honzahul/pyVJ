SCENE_DEF = {
    "name": "blob",
    "label": "Blob",
    "shader": "blob.glsl",
    "desat": 0.7,
    "params": {
        "spikes":    {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Spikes",       "uniform": "u_p0"},
        "veins":     {"value": 0.5, "min": 0.0, "max": 1.0, "label": "Vein Vis",     "uniform": "u_p1"},
        "veinspeed": {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Vein Speed",   "uniform": "u_p2"},
        "fftmorph":  {"value": 0.0, "min": 0.0, "max": 1.0, "label": "FFT Morph",    "uniform": "u_p3"},
        "wavemorph": {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Wave Morph",   "uniform": "u_p4"},
        "skincolor": {"value": 0.5, "min": 0.0, "max": 1.0, "label": "Skin Tone",    "uniform": "u_p5"},
        "mucus":     {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Mucus",        "uniform": "u_p6"},
    },
    "triggers": {
        "throb":     {"label": "Throb",      "uniform": "u_t0"},
        "burst":     {"label": "Burst",      "uniform": "u_t1"},
        "spasm":     {"label": "Spasm",      "uniform": "u_t2"},
        "veinpulse": {"label": "Vein Pulse", "uniform": "u_t3"},
    },
}
