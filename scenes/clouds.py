SCENE_DEF = {
    "name": "clouds",
    "label": "Clouds",
    "shader": "clouds.glsl",
    "desat": 0.8,
    "params": {
        "cloudcover": {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Cloud Cover", "uniform": "u_p0"},
        "cloudspeed": {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Cloud Speed", "uniform": "u_p1"},
        "edgeglow":   {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Edge Glow",   "uniform": "u_p2"},
        "edgespeed":  {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Edge Speed",  "uniform": "u_p3"},
        "orbspeed":   {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Orb Speed",   "uniform": "u_p4"},
    },
    "triggers": {
        "edgepulse": {"label": "Edge Pulse", "uniform": "u_t0"},
        "orbs":      {"label": "Orbs",       "uniform": "u_t1"},
        "rays":      {"label": "Rays",       "uniform": "u_t2"},
    },
}
