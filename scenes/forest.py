SCENE_DEF = {
    "name": "forest",
    "label": "Forest",
    "shader": "forest.glsl",
    "desat": 1.0,
    "params": {
        "cloudcover": {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Mist/Clouds",    "uniform": "u_p0"},
        "cloudspeed": {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Fly Speed",      "uniform": "u_p1"},
        "edgeglow":   {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Vein Glow",      "uniform": "u_p2"},
        "orbspeed":   {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Firefly Speed",  "uniform": "u_p3"},
        "doorvis":    {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Door Visible",   "uniform": "u_p4"},
        "doorlightint":{"value": 0.5,"min": 0.0, "max": 1.0, "label": "Door Light Int",  "uniform": "u_p5"},
        "veinred":    {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Vein Poison",   "uniform": "u_p6"},
        "doorapproach":{"value": 0.0,"min": 0.0, "max": 1.0, "label": "Door Approach", "uniform": "u_p7"},
    },
    "triggers": {
        "edgepulse": {"label": "Vein Pulse",  "uniform": "u_t0"},
        "orbs":      {"label": "Fireflies",   "uniform": "u_t1"},
        "rays":      {"label": "Eyes",         "uniform": "u_t2"},
        "doorlight": {"label": "Door Light",   "uniform": "u_t3"},
    },
}
