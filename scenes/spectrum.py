SCENE_DEF = {
    "name": "spectrum",
    "label": "Spectrum",
    "shader": "spectrum.glsl",
    "desat": 0.2,
    "params": {
        "bar_width":  {"value": 0.5, "min": 0.0, "max": 1.0, "label": "Bar Width",  "uniform": "u_p0"},
        "glow":       {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Glow",       "uniform": "u_p1"},
        "mirror":     {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Mirror",     "uniform": "u_p2"},
        "color_shift":{"value": 0.0, "min": 0.0, "max": 1.0, "label": "Color Shift","uniform": "u_p3"},
        "smoothing":  {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Smoothing",  "uniform": "u_p4"},
    },
    "triggers": {
        "bass_pulse": {"label": "Bass Pulse", "uniform": "u_t0"},
        "strobe":     {"label": "Strobe",     "uniform": "u_t1"},
    },
}
