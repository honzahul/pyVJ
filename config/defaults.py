"""Default configuration and display settings."""

DEFAULT_CONFIG = {
    "scene": "clouds",

    # Global params (shared across all scenes)
    "params": {
        "speed":   {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Speed"},
        "fog":     {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Fog"},
        "zoom":    {"value": 0.5, "min": 0.0, "max": 1.0, "label": "Zoom"},
        "grain":   {"value": 0.25, "min": 0.0, "max": 1.0, "label": "Grain"},
        "quality": {"value": 0.5, "min": 0.25, "max": 1.0, "label": "Quality"},
        "desat":   {"value": 0.8, "min": 0.0, "max": 1.0, "label": "Desaturate"},
        "kaleido":      {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Kaleido"},
        "kaleido_segs": {"value": 0.3, "min": 0.0, "max": 1.0, "label": "K-Segments"},
        "kaleido_rot":  {"value": 0.0, "min": 0.0, "max": 1.0, "label": "K-Rotate"},
        "chromatic":    {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Chromatic"},
        "hue_shift":    {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Hue Shift"},
        "pixelate":     {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Pixelate"},
        "bloom":        {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Bloom"},
        "tunnel":       {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Tunnel"},
        "mirror":       {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Mirror"},
        "spin":         {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Spin"},
        "feedback":     {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Feedback"},
        "quake_amt":    {"value": 1.0, "min": 0.0, "max": 1.0, "label": "Quake Amt"},
        "tear_amt":     {"value": 1.0, "min": 0.0, "max": 1.0, "label": "Tear Amt"},
        "corrupt_amt":  {"value": 1.0, "min": 0.0, "max": 1.0, "label": "Corrupt Amt"},
        "displace_amt": {"value": 1.0, "min": 0.0, "max": 1.0, "label": "Displace Amt"},
        "noise_amt":    {"value": 1.0, "min": 0.0, "max": 1.0, "label": "Static Amt"},
    },

    # Global triggers (glitch effects — shared across all scenes)
    "triggers": {
        "pulse":     {"label": "\u26a1 Pulse",    "value": 0.0},
        "flash":     {"label": "\U0001f480 Flash",    "value": 0.0},
        "quake":     {"label": "\U0001f311 Quake",    "value": 0.0},
        "tear":      {"label": "\u25a6 Tear",      "value": 0.0},
        "corrupt":   {"label": "\u25a8 Corrupt",   "value": 0.0},
        "displace":  {"label": "\u25f0 Displace",  "value": 0.0},
        "noise":     {"label": "\u2593 Static",    "value": 0.0},
        "slow":      {"label": "\u25f7 Slow",      "value": 0.0},
        "wireframe": {"label": "\u2b21 Wire",      "value": 0.0},
        "kflip":     {"label": "\u25c7 K-Flip",    "value": 0.0},
    },

    # Per-scene data — populated at startup from scene registry
    "scene_data": {},

    # Global (shared across scenes)
    "midi_inputs": [],
    "midi_devices": [],
    "input_aliases": {},
    "clock_settings": {},
    "audio_devices": [],
    "midi_learn": False,
    "midi_learn_target": None,
}

DISPLAY = {
    "width": 1280,
    "height": 720,
    "fullscreen": False,
    "fps": 60,
    "display": 0,
}
