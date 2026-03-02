SCENE_DEF = {
    "name": "audio_landscape",
    "label": "Audio Landscape",
    "shader": "audio_landscape.glsl",
    "desat": 0.4,
    "params": {
        "terrain_h":  {"value": 0.5, "min": 0.0, "max": 1.0, "label": "Terrain Height", "uniform": "u_p0"},
        "fly_speed":  {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Fly Speed",      "uniform": "u_p1"},
        "color_mode": {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Color Mode",     "uniform": "u_p2"},
        "cam_height": {"value": 0.5, "min": 0.0, "max": 1.0, "label": "Camera Height",  "uniform": "u_p3"},
        "glow_amt":   {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Glow",           "uniform": "u_p4"},
    },
    "triggers": {
        "flash_beat": {"label": "Beat Flash", "uniform": "u_t0"},
        "invert":     {"label": "Invert",     "uniform": "u_t1"},
    },
}
