"""Read-only host readiness check. No imports from simulators or policy code."""

import importlib.metadata as md
import json
from ctypes.util import find_library
from importlib.util import find_spec
from pathlib import Path


def inspect():
    checks = {}
    for name in ("robocasa", "robosuite", "mujoco", "numpy", "gymnasium"):
        try:
            checks[name] = md.version(name)
        except md.PackageNotFoundError:
            checks[name] = None
    assets = {}
    spec = find_spec("robocasa")
    if spec is not None and spec.origin:
        root = Path(spec.origin).parent / "models/assets"
        for folder in (
            "textures",
            "fixtures",
            "objects/objaverse",
            "objects/lightwheel",
            "objects/aigen_objs",
        ):
            p = root / folder
            assets[folder] = p.is_dir() and any(p.iterdir())
    return {
        "installed": checks,
        "assets_present_in_distribution": assets,
        "osmesa": find_library("OSMesa"),
        "required": {
            "robocasa": "1.0.1",
            "robosuite": ">=1.5.2, upstream master recommended",
            "mujoco": "3.3.1",
            "numpy": "2.2.5",
            "gymnasium": "required",
        },
    }


if __name__ == "__main__":
    print(json.dumps(inspect(), indent=2))
