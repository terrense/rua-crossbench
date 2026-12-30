"""Materialize the public asset subtree from a local pinned Git object database."""

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .native_env import (
    ASSETS_REV,
    FULL_ASSET_COUNT,
    FULL_ASSET_LOCK,
    digest,
    fingerprint,
    require,
)


def entries(repo):
    def git(*args):
        return subprocess.check_output(
            ["git", "-C", str(repo), *args],
            env=dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1"),
        )

    tree = git("ls-tree", "-rz", ASSETS_REV + ":asset")
    by_oid = {}
    for line in tree.split(b"\0"):
        if not line:
            continue
        meta, name = line.split(b"\t", 1)
        mode, kind, oid = meta.split()
        require(
            mode in {b"100644", b"100755"} and kind == b"blob", "non-file in asset tree"
        )
        by_oid.setdefault(oid, []).append(name.decode())
    proc = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "--batch"],
        input=b"".join(k + b"\n" for k in by_oid),
        env=dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1"),
        stdout=subprocess.PIPE,
        check=True,
    )
    stream = io.BytesIO(proc.stdout)
    for oid, paths in by_oid.items():
        header = stream.readline().split()
        require(
            len(header) == 3 and header[:2] == [oid, b"blob"],
            "fetch all Git pointers first",
        )
        raw = stream.read(int(header[2]))
        require(stream.read(1) == b"\n", "unexpected Git body")
        pointer = re.fullmatch(
            rb"version https://git-lfs.github.com/spec/v1\noid sha256:([a-f0-9]{64})\nsize (\d+)\n?",
            raw,
        )
        if pointer:
            yield paths, pointer[1].decode(), int(pointer[2]), None
        else:
            require(
                not raw.startswith(b"version https://git-lfs"), "unknown LFS version"
            )
            yield paths, hashlib.sha256(raw).hexdigest(), len(raw), raw


def materialize(repo, root, reuse, workers):
    from .fetch import download

    root.mkdir(parents=True, exist_ok=True)
    root = root.resolve()
    items = list(entries(repo))
    files = {n: sha for names, sha, _, _ in items for n in names}
    require(
        len(files) == FULL_ASSET_COUNT and fingerprint(files) == FULL_ASSET_LOCK,
        "asset inventory does not match the pinned revision",
    )
    print(
        len(files),
        fingerprint(files),
        sum(len(k) * s for k, _, s, _ in items),
        flush=True,
    )
    manifest = root.parent / (root.name + ".sha256.json")
    if manifest.exists():
        require(
            json.loads(manifest.read_bytes()) == files, "incompatible existing manifest"
        )
    else:
        with manifest.open("x", encoding="utf8") as f:
            json.dump(files, f, sort_keys=True)

    def fetch(item):
        names, sha, size, raw = item
        first = None
        for name in names:
            dest = (root / name).resolve()
            require(
                dest.is_relative_to(root) and "\\" not in name and ":" not in name,
                "bad path",
            )
            if not dest.exists():
                dest.parent.mkdir(exist_ok=True, parents=True)
                existing = (reuse / name).resolve() if reuse and raw is None else None
                if (
                    existing
                    and existing.is_relative_to(reuse)
                    and existing.is_file()
                    and digest(existing) == sha
                ):
                    shutil.copyfile(existing, dest)
                elif first:
                    shutil.copyfile(first, dest)
                elif raw is not None:
                    dest.write_bytes(raw)
                else:
                    download(root, name, sha)
            require(
                dest.stat().st_size == size and digest(dest) == sha,
                f"asset mismatch {name}",
            )
            first = dest
        return len(names), size * len(names)

    total = verified = errors = 0

    with ThreadPoolExecutor(workers) as pool:
        work = {
            pool.submit(fetch, item): item[0][0]
            for item in sorted(items, key=lambda r: (r[3] is None, r[2]))
        }
        for i, future in enumerate(as_completed(work), 1):
            try:
                n, count = future.result()
                total += count
                verified += n
            except (OSError, ValueError, RuntimeError) as error:
                detail = str(error)[:150] if isinstance(error, ValueError) else ""
                print("failed", work[future], type(error).__name__, detail, flush=True)
                errors += 1
            if i % 100 == 0 or i == len(items):
                print(
                    "verified", verified, "bytes", total, "errors", errors, flush=True
                )
    require(
        not errors and verified == len(files), "incomplete asset cache, rerun to resume"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repo", type=Path)
    p.add_argument("root", type=Path)
    p.add_argument("--reuse", type=Path)
    p.add_argument("--workers", type=int, default=4, choices=range(1, 13))
    args = p.parse_args()
    materialize(
        args.repo, args.root, args.reuse.resolve() if args.reuse else None, args.workers
    )
