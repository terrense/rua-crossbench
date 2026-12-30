"""Isolated Windows process environment for the complete local RUA project."""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
HERE = Path(os.environ.get("RUABENCH_RUN_ROOT", Path.cwd() / "runs/ruabench")).resolve()


def setting(name):
    value = os.environ.get(name)
    return Path(value).resolve() if value else None


UPSTREAM = setting("RUABENCH_HOME")
LAB = setting("ISAACLAB_HOME")
RUA = setting("RUA_HOME")
ASSETS = setting("RUABENCH_USD_ASSETS")
DEPS = tuple(
    Path(v).resolve()
    for v in os.environ.get("RUABENCH_KIT_DEPS", "").split(os.pathsep)
    if v
)
FACTORY = "bench.live.ruabench.policy:build"
NATIVE_REV = "136e2f3a9f2f96f3555da96b5bf4e19ed114d116"
LAB_REV = "37ddf626871758333d6ed89cf64ad702aef127d0"
ASSETS_REV = "8a20b85ab5f0bf491f92fe5078cc918b5c186738"
ASSET_LOCK = "cbae0a1f1402d8cc0a5126faf80e1a01ffba997f62c6d7959b19a46556e7e684"
SUBSET_TASKS = frozenset(("C-TR-01", "C-TR-02", "W-U02"))
CATALOGUE_HASH = "9c54c68653a4bc4e8e29a1c978abb90905f193a1fe184312a85dfc34e2aaffd5"
FULL_ASSET_COUNT = 9591
FULL_ASSET_LOCK = "e4b63c0f9ae5612f8e5a021ec79a9a7576cb57aa0c94dc34000bb4052b28c56b"
PATCH_HASH = "39d7d9ab13caae9cb1eaa660853a19a1d4f4246745a68ca96da9268095808e5d"
DEFAULT_URL = "http://127.0.0.1:18875/v1/chat/completions"


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def load(path):
    return json.loads(path.read_bytes())


def save(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, sort_keys=True, indent=2, allow_nan=False)
        f.write("\n")


def digest(path):
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def fingerprint(data):
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def tree(root):
    files = {}
    for path in sorted(root.rglob("*")):
        require(not path.is_symlink(), "Unexpected symbolic link in source")
        if path.is_file() and path.suffix != ".pyc" and "__pycache__" not in path.parts:
            files[path.relative_to(root).as_posix()] = digest(path)
    return files


def run_dir(name):
    require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,31}", name), "Invalid run name")
    path = HERE / "runs" / name
    require(path.resolve() == path, "Run path must be local")
    return path


def system_env():
    # A whitelist avoids forwarding ambient API keys, proxies, alternate controllers,
    # Python packages, Kit settings and caller-specific CUDA or EULA choices.
    keys = [
        "ALLUSERSPROFILE",
        "APPDATA",
        "COMMONPROGRAMFILES",
        "COMMONPROGRAMFILES(X86)",
        "COMMONPROGRAMW6432",
        "COMSPEC",
        "HOMEDRIVE",
        "HOMEPATH",
        "LOCALAPPDATA",
        "NUMBER_OF_PROCESSORS",
        "OS",
        "PATH",
        "PATHEXT",
        "PROCESSOR_ARCHITECTURE",
        "PROCESSOR_IDENTIFIER",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "PROGRAMW6432",
        "PUBLIC",
        "SYSTEMDRIVE",
        "SYSTEMROOT",
        "USERNAME",
        "USERPROFILE",
        "WINDIR",
        "CUDA_PATH",
    ]
    env = {k: os.environ[k] for k in keys if k in os.environ}
    env.update(
        CUDA_VISIBLE_DEVICES="",
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONUTF8="1",
        GIT_OPTIONAL_LOCKS="0",
        GIT_CONFIG_GLOBAL="NUL",
        GIT_CONFIG_NOSYSTEM="1",
        GIT_TERMINAL_PROMPT="0",
        NO_PROXY="*",
        HF_HUB_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
        TRANSFORMERS_OFFLINE="1",
        WANDB_MODE="offline",
    )
    return env


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, env=system_env()).decode(
        "utf-8"
    )


def check_sources():
    require(
        UPSTREAM and LAB, "Set RUABENCH_HOME and ISAACLAB_HOME to their Git worktrees"
    )
    for path, revision in ((UPSTREAM, NATIVE_REV), (LAB, LAB_REV)):
        require(
            git(path, "rev-parse", "HEAD").strip() == revision
            and not git(path, "status", "--porcelain", "-uall"),
            "Simulator dependency revision or working tree mismatch",
        )


def catalogue(upstream):
    """Read the pinned native IDs, never aliases, paths or replacement tasks."""
    require(upstream is not None, "Set RUABENCH_HOME to the native checkout")
    rows = load(upstream / "ruabench/task/catalogue.json")
    require(fingerprint(rows) == CATALOGUE_HASH, "Native catalogue changed")
    return {row["task_id"]: row for row in rows}


def panda_row(task, upstream):
    row = catalogue(upstream).get(task)
    require(row is not None, "Unknown native task ID")
    # Pinned registry: 1-32 atomic, 33-42 composite. 43-65 require two
    # arms and 66-73 require a dexterous hand even though they are single-arm.
    require(
        1 <= row["number"] <= 42
        and row.get("embodiment", "panda_gripper") == "panda_gripper",
        "Expected a single-arm Panda gripper task",
    )
    return row


def asset_files(task, root=None):
    if task not in SUBSET_TASKS:
        panda_row(task, UPSTREAM)
        root = ASSETS if root is None else root
        require(root is not None, "Set RUABENCH_USD_ASSETS to the full asset root")
        manifest = root.parent / (root.name + ".sha256.json")
        require(
            manifest.is_file() and not manifest.is_symlink(),
            "Missing full asset manifest",
        )
        files = load(manifest)
        require(
            isinstance(files, dict)
            and len(files) == FULL_ASSET_COUNT
            and fingerprint(files) == FULL_ASSET_LOCK,
            "Full asset manifest differs from the pinned dataset",
        )
        return files
    lock = load(PACKAGE / "assets.lock.json")
    canonical = json.dumps(lock, sort_keys=True, indent=2) + "\n"
    require(
        hashlib.sha256(canonical.encode()).hexdigest() == ASSET_LOCK
        and lock["revision"] == ASSETS_REV,
        "Asset lock changed",
    )
    files = dict(lock["base"])
    if task != "C-TR-01":
        files.update(lock["additional"])
    return files


def asset_summary(task):
    require(
        ASSETS and ASSETS.is_dir(), "Set RUABENCH_USD_ASSETS to the pinned asset root"
    )
    files = asset_files(task)
    verify_files(ASSETS, files)
    return {
        "revision": ASSETS_REV,
        "files": len(files),
        "subset_sha256": fingerprint(files),
        "lock_sha256": ASSET_LOCK if task in SUBSET_TASKS else FULL_ASSET_LOCK,
    }


def verify_files(root, files):
    """The lock authenticates the inventory; verify the materialized bytes too."""
    for name, expected in files.items():
        path = (root / name).resolve()
        require(
            path.is_relative_to(root) and path.is_file() and digest(path) == expected,
            f"Missing or altered public dataset file: {name}",
        )


def prepare_driver(path):
    # Copy just this evaluation adapter. The RUA code is independently snapshotted.
    package = path / "bench/live/ruabench"
    package.mkdir(parents=True)
    for dest in (path / "bench", path / "bench/live"):
        (dest / "__init__.py").write_text("", encoding="utf-8")
    for name in (
        "__init__.py",
        "run.py",
        "native_env.py",
        "verify.py",
        "kit_check.py",
        "policy.py",
        "panda.py",
        "assets.lock.json",
    ):
        shutil.copyfile(PACKAGE / name, package / name)


def adapter_digest(driver):
    folder = driver / "bench/live/ruabench"
    return fingerprint(
        {name: digest(folder / name) for name in ("policy.py", "panda.py")}
    )


def snapshot(project, dest):
    """Include tracked and new files without copying Git config, caches or weights."""
    project = project.resolve(strict=True)
    require(
        Path(git(project, "rev-parse", "--show-toplevel").strip()).resolve() == project,
        "RUA project must be the worktree root",
    )
    revision = git(project, "rev-parse", "HEAD").strip()
    names = git(project, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    dest.mkdir(parents=True, exist_ok=False)
    for name in sorted(set(names.split("\0")) - {""}):
        path = project / name
        if not path.exists():  # locally deleted tracked file
            continue
        require(
            path.resolve().is_relative_to(project)
            and not path.is_symlink()
            and path.is_file()
            and path.stat().st_size < 32 * 1024**2,
            "Project snapshot contains an external link, directory or large binary",
        )
        require(
            path.suffix.lower()
            in {
                ".py",
                ".json",
                ".md",
                ".txt",
                ".human",
                ".toml",
                ".yml",
                ".yaml",
                ".ini",
                ".sh",
                ".ps1",
                ".cfg",
                ".csv",
            }
            or path.name in {"LICENSE", ".gitattributes", ".gitignore"},
            "Unexpected project file type, inspect before making a snapshot",
        )
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        require(digest(target) == digest(path), "Project file changed while copying")
    files = tree(dest)
    require(
        "agent_harness/agent/loop.py" in files and "requirements-core.txt" in files,
        "Missing complete RUA project",
    )
    return {
        "revision": revision,
        "dirty": bool(git(project, "status", "--porcelain", "-uall")),
        "files": files,
        "sha256": fingerprint(files),
    }


def compat(dest):
    """Only guard unavailable Unix diagnostics and the Unix UID in a cache path."""
    dest.mkdir()
    for name in ("ruabench", "policy"):
        shutil.copytree(
            UPSTREAM / name,
            dest / name,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
    diff = []
    for filename, old, new in [
        (
            "camera/render/worker.py",
            "faulthandler.register(signal.SIGUSR2, file=log)",
            'if hasattr(faulthandler, "register") and hasattr(signal, "SIGUSR2"):\n    faulthandler.register(signal.SIGUSR2, file=log)',
        ),
        (
            "camera/render/process.py",
            "os.kill(self.pid, signal.SIGUSR2)",
            'if hasattr(signal, "SIGUSR2"):\n    os.kill(self.pid, signal.SIGUSR2)',
        ),
        (
            "scene/assets/loader.py",
            'else Path(tempfile.gettempdir()) / f"ruabench-visual-only-{os.getuid()}"',
            '''else Path(tempfile.gettempdir()) / f"ruabench-visual-only-{os.getuid() if hasattr(os, 'getuid') else 'default'}"''',
        ),
    ]:
        path = dest / "ruabench/env" / filename
        source = path.read_text(encoding="utf-8")
        require(source.count(old) == 1, "Unexpected Windows compatibility source")
        line = next(x for x in source.splitlines() if x.strip() == old)
        revised = source.replace(
            line, "\n".join(line[: line.index(old)] + s for s in new.splitlines())
        )
        compile(revised, filename, "exec")
        path.write_text(revised, encoding="utf-8", newline="\n")
        rel = path.relative_to(dest).as_posix()
        diff.extend(
            difflib.unified_diff(
                source.splitlines(True),
                revised.splitlines(True),
                "a/" + rel,
                "b/" + rel,
            )
        )
    patch = dest / "windows-diagnostics.diff"
    patch.write_text("".join(diff), encoding="utf-8", newline="\n")
    require(digest(patch) == PATCH_HASH, "Unexpected compatibility change")
    return fingerprint(tree(dest))


def local_model(url, name, max_turns, horizon=600, empty_view_hold_steps=0):
    endpoint = re.fullmatch(
        r"http://127\.0\.0\.1:([1-9][0-9]{0,4})/v1/chat/completions", url
    )
    require(
        endpoint and int(endpoint[1]) <= 65535, "Only numeric IPv4 loopback is allowed"
    )
    require(
        re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:-]{0,127}", name), "Invalid model name"
    )
    require(type(max_turns) is int and max_turns > 0, "Invalid turn limit")
    require(type(horizon) is int and horizon > 0, "Invalid control horizon")
    require(
        type(empty_view_hold_steps) is int and 0 <= empty_view_hold_steps < horizon,
        "Invalid empty-view budget",
    )
    return {
        "url": url,
        "name": name,
        "max_turns": max_turns,
        "control_horizon": horizon,
        **({"empty_view_hold_steps": empty_view_hold_steps} if empty_view_hold_steps else {}),
    }


def child_env(root, model, clip):
    env = system_env()
    project = HERE / "projects" / root.name
    trace = HERE / "agent" / root.name
    trace.mkdir(parents=True, exist_ok=False)
    modules = [
        LAB / "source" / n
        for n in (
            "isaaclab",
            "isaaclab_assets",
            "isaaclab_tasks",
            "isaaclab_mimic",
            "isaaclab_rl",
        )
    ]
    require(
        DEPS and all(dep.is_dir() for dep in DEPS),
        "Set RUABENCH_KIT_DEPS to the isolated Kit dependencies",
    )
    modules.extend([*DEPS, root / "win", root / "driver", project])
    env.update(
        PYTHONPATH=os.pathsep.join(map(str, modules)),
        RUABENCH_USD_ASSETS=str(ASSETS),
        RUA_PROJECT_ROOT=str(project),
        RUA_RUN_DIR=str(trace),
        RUA_MODEL_URL=model["url"],
        RUA_MODEL_NAME=model["name"],
        RUA_MAX_TURNS=str(model["max_turns"]),
        RUA_CONTROL_HORIZON=str(model["control_horizon"]),
        RUA_EMPTY_VIEW_HOLD_STEPS=str(model.get("empty_view_hold_steps", 0)),
    )
    if clip is not None:
        env["RUA_CLIP_DIR"] = str(clip.resolve(strict=True))
    if os.getenv("RUA_CAPTURE_PUBLIC") == "1":
        env["RUA_CAPTURE_PUBLIC"] = "1"
    for key, folder in {
        "RUABENCH_KIT_ROOT": "portable",
        "RUABENCH_KIT_CACHE": "kitcache",
        "RUABENCH_TEXTURE_CACHE": "textures",
        "WARP_CACHE_PATH": "warp",
        "HF_HOME": "hf",
        "TORCH_HOME": "torch",
        "CUDA_CACHE_PATH": "cuda",
        "NUMBA_CACHE_DIR": "numba",
        "TEMP": "tmp",
        "TMP": "tmp",
    }.items():
        path = (root if folder == "tmp" else HERE / "cache") / folder
        path.mkdir(exist_ok=True, parents=True)
        env[key] = str(path)
    return env
