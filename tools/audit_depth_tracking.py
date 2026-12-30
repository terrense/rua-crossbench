"""Count tracker starts on public RGB-D snapshots. No actions or scores.

Run in a fresh process for each clean RUA checkout. The input folder may
contain several recording directories. Pixel arrays stay local.
"""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np


def audit(paths, rig, depth, tracking):
    rows = []
    frames = starts = picks = pinches = 0
    paths = sorted(paths)
    if not paths:
        raise ValueError("missing public observations")
    for path in paths:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        with np.load(path, allow_pickle=False) as f:
            rig.configure_public(**json.loads(f["calibration"].item()))
            sensors = {k: f[k] for k in ("pos", "depth_m")}
        points = [r["depth_contact"] for _, r in depth._caps(sensors)]
        frames += int(bool(points))
        rows.append([digest, points])
        for point in points:
            starts += 1
            picks += int(tracking.MovingContactTrack.start(sensors, point) is not None)
            pinch = dict(point, lift=0)
            pinches += int(tracking.MovingContactTrack.start(sensors, pinch) is not None)
    # Fold an order-independent multiset so renamed recording directories do
    # not change the pairing. Duplicated frames retain their multiplicity.
    def encode(obj):
        return json.dumps(obj, sort_keys=True, separators=(",", ":"))

    paired = sorted(encode(row) for row in rows)
    return {
        "frames": len(rows),
        "frames_with_contacts": frames,
        "contacts": starts,
        "pick_starts": picks,
        "pinch_starts": pinches,
        "frames_and_contacts_sha256": hashlib.sha256(encode(paired).encode()).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rua", type=Path)
    parser.add_argument("recordings", type=Path)
    args = parser.parse_args()
    root = args.rua.resolve(strict=True)

    def git(*command):
        return subprocess.check_output(["git", "-C", str(root), *command], text=True).strip()

    if git("status", "--porcelain"):
        raise ValueError("dirty RUA checkout")
    sys.path.insert(0, str(root))
    from agent_harness.manipulation import depth, rig, tracking

    for module in (depth, rig, tracking):
        Path(module.__file__).resolve().relative_to(root)
    report = audit(args.recordings.rglob("public-*.npz"), rig, depth, tracking)
    print(json.dumps(dict(rua=git("rev-parse", "HEAD"), **report)))


if __name__ == "__main__":
    main()
