"""Optionally obtain the hash-locked public asset subset without credentials."""

from __future__ import annotations

import argparse
import hashlib
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote
from urllib.request import ProxyHandler, build_opener

from .native_env import ASSETS_REV, asset_files, digest, require

DATASET = "https://huggingface.co/datasets/RLinf/RUABench"


def download(root, name, expected):
    path = (root / name).resolve()
    require(path.is_relative_to(root), "Unsafe dataset path")
    if path.exists():
        require(digest(path) == expected, f"Existing file differs: {name}")
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    url = f"{DATASET}/resolve/{ASSETS_REV}/asset/{quote(name)}"
    opener = build_opener(ProxyHandler({}))
    for attempt in range(3):
        tmp = None
        try:
            hasher = hashlib.sha256()
            with (
                opener.open(url, timeout=90) as response,
                NamedTemporaryFile(dir=path.parent, delete=False) as target,
            ):
                tmp = Path(target.name)
                while block := response.read(1024 * 1024):
                    target.write(block)
                    hasher.update(block)
                    require(target.tell() <= 512 * 1024**2, "Unexpected asset size")
            require(hasher.hexdigest() == expected, f"SHA-256 mismatch: {name}")
            tmp.rename(path)
            return path.stat().st_size
        except OSError as exc:
            if attempt == 2:
                raise RuntimeError(
                    f"Download failed for {name} ({type(exc).__name__})"
                ) from None
            time.sleep(2 + attempt)
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument(
        "--task", choices=("C-TR-01", "C-TR-02", "W-U02"), default="C-TR-01"
    )
    parser.add_argument(
        "--download", action="store_true", help="Explicitly fetch missing files"
    )
    args = parser.parse_args()
    root = args.destination.resolve()
    files = asset_files(args.task)
    if args.download:
        with ThreadPoolExecutor(4) as pool:
            downloaded = sum(
                pool.map(lambda item: download(root, *item), files.items())
            )
        print(f"Downloaded {downloaded} bytes")
    for name, expected in files.items():
        path = (root / name).resolve()
        require(
            path.is_relative_to(root) and path.is_file() and digest(path) == expected,
            f"Missing or altered file: {name}",
        )
    print(f"Verified {len(files)} public assets from revision {ASSETS_REV}")


if __name__ == "__main__":
    main()
