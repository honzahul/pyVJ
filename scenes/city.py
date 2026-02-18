SCENE_DEF = {
    "name": "city",
    "label": "City",
    "shader": "city.glsl",
    "desat": 1.0,
    "params": {
        "cloudcover": {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Wet/Clouds",  "uniform": "u_p0"},
        "cloudspeed": {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Fly Speed",   "uniform": "u_p1"},
        "edgeglow":   {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Edge Glow",   "uniform": "u_p2"},
        "orbspeed":   {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Ember Speed",  "uniform": "u_p3"},
    },
    "triggers": {
        "edgepulse": {"label": "Edge Pulse",    "uniform": "u_t0"},
        "orbs":      {"label": "Embers",        "uniform": "u_t1"},
        "rays":      {"label": "Searchlights",  "uniform": "u_t2"},
    },
}
