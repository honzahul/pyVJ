"""Scene registry — auto-discovers scene modules in this package."""

import importlib
import pkgutil
from pathlib import Path

SCENE_REGISTRY = {}


def register(scene_def):
    SCENE_REGISTRY[scene_def["name"]] = scene_def


def get_scene(name):
    return SCENE_REGISTRY[name]


def get_all_scenes():
    return list(SCENE_REGISTRY.keys())


# Auto-import all scene modules in this package.
# pkgutil.iter_modules doesn't work in PyInstaller frozen apps,
# so we fall back to importing known modules explicitly.
import sys

def _discover_scenes():
    if getattr(sys, 'frozen', False):
        # Frozen: import known scene modules directly
        _names = ["clouds", "city", "forest", "planet"]
    else:
        # Normal: auto-discover from filesystem
        _names = [
            name for _, name, _ in pkgutil.iter_modules([str(Path(__file__).parent)])
            if not name.startswith("_")
        ]
    for name in _names:
        try:
            mod = importlib.import_module(f"scenes.{name}")
            if hasattr(mod, "SCENE_DEF"):
                register(mod.SCENE_DEF)
        except Exception as e:
            print(f"Scene import error ({name}): {e}")

_discover_scenes()
