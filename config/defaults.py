"""Default configuration, scene definitions, and display settings."""

SCENES = ["clouds", "city", "forest", "planet"]

DEFAULT_CONFIG = {
    "scene": "clouds",
    "params": {
        "speed":     {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Speed"},
        "fog":       {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Fog"},
        "zoom":      {"value": 0.5, "min": 0.0, "max": 1.0, "label": "Zoom"},
        "grain":     {"value": 0.25,"min": 0.0, "max": 1.0, "label": "Grain"},
        "cloudcover": {"value": 0.3, "min": 0.0, "max": 1.0, "label": "Cloud Cover"},
        "cloudspeed": {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Cloud Speed"},
        "edgeglow":  {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Edge Glow"},
        "edgespeed": {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Edge Speed"},
        "orbspeed":  {"value": 0.4, "min": 0.0, "max": 1.0, "label": "Orb Speed"},
        "morph":     {"value": 0.0, "min": 0.0, "max": 1.0, "label": "Morph"},
        "quality":   {"value": 0.5, "min": 0.25, "max": 1.0, "label": "Quality"},
    },
    "triggers": {
        "pulse":     {"label": "\u26a1 Pulse",     "value": 0.0},
        "flash":     {"label": "\U0001f480 Flash",     "value": 0.0},
        "quake":     {"label": "\U0001f311 Quake",     "value": 0.0},
        "tear":      {"label": "\u25a6 Tear",       "value": 0.0},
        "corrupt":   {"label": "\u25a8 Corrupt",    "value": 0.0},
        "displace":  {"label": "\u25f0 Displace",   "value": 0.0},
        "noise":     {"label": "\u2593 Static",     "value": 0.0},
        "edgepulse": {"label": "\u25c8 Edge Pulse", "value": 0.0},
        "orbs":      {"label": "\u2726 Orbs",       "value": 0.0},
        "rays":      {"label": "\u2600 Rays",       "value": 0.0},
        "slow":      {"label": "\u25f7 Slow",       "value": 0.0},
        "wireframe": {"label": "\u2b21 Wire",       "value": 0.0},
    },
    "toggles": {},
    "midi_routes": [],
    "midi_inputs": [],
    "next_route_id": 1,
    "logic_nodes": [],
    "next_logic_id": 1,
    "envelope_nodes": [],
    "next_env_id": 1,
    "lfo_nodes": [],
    "next_lfo_id": 1,
    "midi_devices": [],
    "diagram_positions": {},
    "input_aliases": {},
    "clock_settings": {},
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
