SCENE_DEF = {
    "name": "city",
    "label": "City",
    "shader": "city.glsl",
    "desat": 0.7,
    "params": {
        "speed":      {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Speed",       "uniform": "u_p0"},
        "lampglow":   {"value": 0.5, "min": 0.0, "max": 1.0, "label": "Lamp Glow",   "uniform": "u_p1"},
        "streetfog":  {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Fog",         "uniform": "u_p2"},
        "rift":       {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Rift",        "uniform": "u_p3"},
        "wavepos":    {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Wave Pos",    "uniform": "u_p4"},
        "wavewidth":  {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Wave Width",  "uniform": "u_p5"},
        "decay":      {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Decay",       "uniform": "u_p6"},
        "riftpulse":  {"value": 0.2, "min": 0.0, "max": 1.0, "label": "Rift Pulse",  "uniform": "u_p7"},
        "approach":   {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Approach",    "uniform": "u_p8"},
    },
    "triggers": {
        "blackout":     {"label": "Blackout",      "uniform": "u_t0"},
        "lightning":    {"label": "Lightning",      "uniform": "u_t1"},
        "riftmove":     {"label": "Rift Move",      "uniform": "u_t2"},
        "wavetrig":     {"label": "Wave Trigger",   "uniform": "u_t3"},
        "flickerburst": {"label": "Flicker Burst",  "uniform": "u_t4"},
    },
}
