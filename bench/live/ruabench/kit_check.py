"""Executed by Kit's Python under a CPU-only environment without importing Isaac."""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import json
import os
import sys
from importlib import metadata
from pathlib import Path


def ensure(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def verify():
    ensure(sys.version_info[:2] == (3, 11), "Expected Python 3.11")
    ensure(
        os.environ["CUDA_VISIBLE_DEVICES"] == ""
        and "OMNI_KIT_ACCEPT_EULA" not in os.environ,
        "CPU preflight must not activate a Kit session",
    )
    project = Path(os.environ["RUA_PROJECT_ROOT"])
    found = importlib.util.find_spec("agent_harness")
    ensure(
        [Path(p).resolve() for p in found.submodule_search_locations]
        == [project / "agent_harness"],
        "Unexpected RUA package path",
    )
    for name in ("ruabench", "policy"):
        spec = importlib.util.find_spec(name)
        ensure(
            Path(spec.origin).resolve().is_relative_to(Path.cwd() / name),
            "Upstream package origin differs",
        )
    ensure(
        importlib.util.find_spec("rua_agent") is None,
        "Standalone legacy entry point is visible",
    )
    versions = {key: metadata.version(key) for key in ("isaacsim", "isaaclab", "torch")}
    for key in (
        "numpy",
        "scipy",
        "cv2",
        "PIL",
        "requests",
        "onnxruntime",
        "tokenizers",
    ):
        versions[key] = importlib.import_module(key).__version__
    ensure(
        "CPUExecutionProvider" in sys.modules["onnxruntime"].get_available_providers(),
        "Missing ONNX Runtime CPU provider",
    )
    ensure(
        versions["isaacsim"].startswith("5.1.0") and versions["isaaclab"] == "0.54.2",
        "Unexpected Kit or Isaac Lab version",
    )
    result = {
        "python": sys.version.split()[0],
        "versions": versions,
        "complete_project": True,
        "cpu_provider": True,
        "legacy_entry": False,
        "factory_ready": False,
        "kit_session": False,
    }
    if "--factory" in sys.argv:
        from agent_harness.manipulation.semantic import FILES

        from ruabench.runner.policy_client import AgentProcess

        for filename, expected in FILES.items():
            with (Path(os.environ["RUA_CLIP_DIR"]) / filename).open("rb") as model:
                ensure(
                    hashlib.file_digest(model, "sha256").hexdigest() == expected,
                    "Local visual encoder differs from RUA",
                )
        name = "bench.live.ruabench.policy"
        origin = Path(importlib.util.find_spec(name).origin).resolve()
        ensure(
            origin == Path(__file__).resolve().with_name("policy.py"),
            "Factory origin differs",
        )
        session = importlib.util.find_spec("agent_harness.manipulation.session")
        ensure(
            session
            and Path(session.origin)
            .resolve()
            .is_relative_to(project / "agent_harness"),
            "Missing or unexpected RUA Session implementation",
        )
        worker = AgentProcess(1, name + ":build")
        try:
            ready = worker.ready
            ensure(
                ready["type"] == "ready"
                and not ready["initialization_errors"]
                and not ready["isaac_loaded"],
                "Unexpected agent worker readiness",
            )
            result.update(
                factory_ready=True,
                factory_file=origin.relative_to(
                    Path(__file__).resolve().parents[3]
                ).as_posix(),
                worker_torch_loaded=ready["torch_loaded"],
            )
        finally:
            worker.close()
    print("RUA_CHECK " + json.dumps(result), flush=True)


if __name__ == "__main__":
    verify()
