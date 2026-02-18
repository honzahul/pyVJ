SCENE_DEF = {
    "name": "planet",
    "label": "Planet",
    "shader": "planet.glsl",
    "desat": 1.0,
    "params": {
        "morph":      {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Morph",       "uniform": "u_p0"},
        "cloudcover": {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Continents",  "uniform": "u_p1"},
        "cloudspeed": {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Orbit Speed", "uniform": "u_p2"},
        "edgeglow":   {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Edge Glow",   "uniform": "u_p3"},
        "edgespeed":  {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Edge Speed",  "uniform": "u_p4"},
        "orbspeed":   {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Debris Speed","uniform": "u_p5"},
    },
    "triggers": {
        "edgepulse": {"label": "Edge Pulse", "uniform": "u_t0"},
        "orbs":      {"label": "Debris",     "uniform": "u_t1"},
        "rays":      {"label": "Ring",        "uniform": "u_t2"},
    },
}
