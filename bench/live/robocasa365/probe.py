"""Read-only host readiness check. No imports from simulators or policy code."""

import argparse
import importlib.metadata as md
import json
import os
from ctypes.util import find_library
from importlib.util import find_spec
from pathlib import Path

# Minimum counts from v1.0.1 official pack central directories. This is a
# consistency check on installed trees, not a replacement for archive CRCs.
_PACKS = {
    "fixtures": (6047, 677),
    "textures": (225, 0),
    "generative_textures": (900, 0),
    "objects/objaverse": (39936, 914),
    "objects/lightwheel": (17393, 968),
    "objects/aigen_objs": (58733, 1594),
}


def inventory(root):
    result = {}
    for name, (min_files, min_models) in _PACKS.items():
        files = models = 0
        errors = []
        for _, _, entries in os.walk(root / name, onerror=errors.append):
            files += len(entries)
            models += int("model.xml" in entries)
        result[name] = {
            "files": files,
            "models": models,
            "minimum_files": min_files,
            "minimum_models": min_models,
            "unreadable": len(errors),
            "ready": not errors and files >= min_files and models >= min_models,
        }
    return result


def inspect(*, audit=False):
    checks = {}
    for name in ("robocasa", "robosuite", "mujoco", "numpy", "gymnasium"):
        try:
            checks[name] = md.version(name)
        except md.PackageNotFoundError:
            checks[name] = None
    assets = {}
    spec = find_spec("robocasa")
    audit_report = {}
    if spec is not None and spec.origin:
        root = Path(spec.origin).parent / "models/assets"
        for folder in _PACKS:
            p = root / folder
            assets[folder] = p.is_dir() and any(p.iterdir())
        if audit:
            audit_report = inventory(root)
    return {
        "installed": checks,
        "assets_present_in_distribution": assets,
        "asset_inventory": audit_report,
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit-assets", action="store_true")
    options = parser.parse_args()
    report = inspect(audit=options.audit_assets)
    print(json.dumps(report, indent=2))
    if options.audit_assets and (
        not report["asset_inventory"]
        or not all(row["ready"] for row in report["asset_inventory"].values())
    ):
        raise SystemExit(1)
