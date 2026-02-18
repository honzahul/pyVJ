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


# Auto-import all .py modules in scenes/ (except _*)
for _, name, _ in pkgutil.iter_modules([str(Path(__file__).parent)]):
    if not name.startswith("_"):
        mod = importlib.import_module(f"scenes.{name}")
        if hasattr(mod, "SCENE_DEF"):
            register(mod.SCENE_DEF)
