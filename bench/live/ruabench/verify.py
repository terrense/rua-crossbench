"""Revalidate a local development run against a clean upstream scorer, without Kit."""

from __future__ import annotations

import argparse
import json
import math
import sys

from .native_env import (
    FACTORY,
    HERE,
    LAB_REV,
    NATIVE_REV,
    PATCH_HASH,
    UPSTREAM,
    adapter_digest,
    asset_summary,
    check_sources,
    digest,
    fingerprint,
    load,
    require,
    run_dir,
    save,
    tree,
)
from .run import artifact_paths, flags, plan, resolve_tier


def inputs(root):
    state = load(root / "receipt.json")
    require(
        state.get("simulated") is True
        and state.get("submitted") is False
        and state.get("sources_unchanged") is True,
        "Missing or modified simulator execution",
    )
    require(
        digest(root / "preflight.json") == state["preflight_sha256"],
        "Preflight changed",
    )
    pre = load(root / "preflight.json")
    require(
        pre["upstream_revision"] == NATIVE_REV
        and pre["isaaclab_revision"] == LAB_REV
        and pre["compatibility_sha256"]
        == digest(root / "win/windows-diagnostics.diff")
        == PATCH_HASH
        and fingerprint(tree(root / "win")) == pre["simulator_sha256"]
        and fingerprint(tree(root / "driver")) == pre["driver_sha256"],
        "Driver or upstream snapshot changed",
    )
    require(
        set(pre["inputs"]) == {"project.json", "manifest.json", "config.json"}
        and all(digest(root / name) == value for name, value in pre["inputs"].items()),
        "Preflight input hash mismatch",
    )
    project = load(root / "project.json")
    require(
        project["files"] == tree(HERE / "projects" / root.name)
        and project["sha256"] == fingerprint(project["files"]) == pre["project_sha256"]
        and project["revision"] == pre["project_revision"]
        and project["dirty"] == pre["project_dirty"],
        "Project snapshot changed",
    )
    req = pre["request"]
    require(
        pre["assets"] == asset_summary(req["task"]),
        "Materialized asset inventory differs from preflight",
    )
    checkpoint = (
        "rua-"
        + fingerprint(
            {
                "project": project["sha256"],
                "model": req["model"],
                "clip": req["clip"],
                "adapter": adapter_digest(root / "driver"),
            }
        )[:20]
    )
    require(
        req["checkpoint"] == checkpoint
        and req["factory"] == FACTORY
        and pre["kit"]["factory_ready"] is True
        and pre["kit"]["legacy_entry"] is False
        and pre["kit"]["factory_file"] == "bench/live/ruabench/policy.py"
        and flags(req) == pre["args"]
        and resolve_tier(req["tier"]["difficulty"]) == req["tier"],
        "Agent identity or native flags differ",
    )
    trial = plan(load(root / "config.json"), req)
    require(
        load(root / "manifest.json") == {"trials": [trial]},
        "Predeclared trial mismatch",
    )
    require(state["artifacts"] == artifact_paths(root), "Native output hashes differ")
    return state, pre, trial


def invalid_reason(raw, slot):
    why = slot.get("infrastructure_reason") or raw.get("infrastructure_reason")
    if why in {
        "realtime_clock_overrun",
        "realtime_image_timeout",
        "renderer_error",
        "worker_error",
        "worker_startup_failed",
        "policy_initialization_failed",
    }:
        return why
    if raw.get("cleanup_errors") or slot.get("cleanup_errors"):
        return "cleanup_error"
    if why or raw.get("infrastructure_error") or slot.get("infrastructure_error"):
        return "native_infrastructure_error"
    return None


def recheck(root, state, pre, trial):
    from ruabench.runner.evaluation.metrics.anytime import verify_progress
    from ruabench.runner.evaluation.metrics.usage import imported_usage
    from ruabench.runner.evaluation.report.summary import summarize
    from ruabench.runner.evaluation.report.validation import validate_trial_result

    req = pre["request"]
    info = {
        "scope": "local_diagnostic"
        if req["diagnostic_steps"] is not None
        else "local_development",
        "submitted": False,
        "upstream_revision": NATIVE_REV,
        "windows_compatibility": True,
        "project_revision": pre["project_revision"],
        "project_dirty": pre["project_dirty"],
        "project_sha256": pre["project_sha256"],
        "factory": FACTORY,
        "trial": trial,
        "tier": req["tier"],
        "valid": False,
        "status": "unscored",
        "infrastructure_reason": None,
        "score": None,
        "at_score": None,
        "native_suite_validation": False,
        "official_summary_rechecked": False,
        "returncode": state["returncode"],
        "metrics_exit": state["metrics_exit"],
        "process_wall_s": state["process_wall_s"],
        "preflight_sha256": state["preflight_sha256"],
        "receipt_sha256": digest(root / "receipt.json"),
        "artifacts": state["artifacts"],
    }
    ep = root / "environment"
    raw = load(ep / "result.json") if (ep / "result.json").is_file() else {}
    slot = (
        load(ep / "env_0/result.json") if (ep / "env_0/result.json").is_file() else {}
    )
    info.update(
        physics_steps=raw.get("physics_steps"),
        sim_time_s=slot.get("sim_time_s"),
        episode_wall_s=slot.get("wall_time_s"),
    )
    reason = invalid_reason(raw, slot)
    if reason or not raw or not slot:
        info.update(
            status="infra_invalid",
            infrastructure_reason=reason or "missing_native_output",
        )
        return info
    if state["metrics_exit"] != 0:
        info.update(
            status="unscored", infrastructure_reason="native_summary_unavailable"
        )
        return info
    row = dict(trial, layout_id=None)
    metrics = validate_trial_result(
        root, row, tier=req["tier"], method=trial["method"], method_kind="agent"
    )
    require(
        metrics["checkpoint"] == trial["checkpoint"]
        and metrics["manual_intervention"] is False,
        "Checkpoint or human intervention differs",
    )
    certified = metrics["verdict_source"] == "RUABench.method_failure"
    require(
        certified
        or (
            state["returncode"] == 0
            and raw["valid"] is True
            and slot["valid"] is True
            and metrics["verdict_source"] == "RUABench.TaskResult.status"
        ),
        "Uncertified terminal result",
    )
    require(
        raw["max_env_steps"] == trial["budget"]["max_env_steps"]
        and 0 <= raw["physics_steps"] <= raw["max_env_steps"]
        and math.isclose(
            raw["physics_steps"] / trial["execution"]["physics_hz"],
            slot["sim_time_s"],
            abs_tol=1e-6,
        ),
        "Time or step count disagrees with the declared budget",
    )
    report = summarize([trial], [metrics])
    require(report == load(root / "metrics.json"), "Independent native summary differs")
    (cell,) = report["cells"]
    total = cell["task_scores"]["total"]["mean"]
    require(
        cell["valid"] == 1
        and cell["successes"] == int(metrics["status"] == "success")
        and total == metrics["task_score"]["total"],
        "Native task score mismatch",
    )
    if not certified:
        require(
            total == slot["task_result"]["score"], "Native result differs from summary"
        )
    if metrics.get("anytime_progress") or req["tier"]["mode"] == "realtime":
        verify_progress(metrics, req["tier"])
        info["at_score"] = metrics["anytime_progress"]["at_score"]
    renderer = load(ep / "renderer/result.json")
    require(
        renderer["sent"] == renderer["received"] > 0
        and renderer["exitcode"] == 0
        and not renderer["cleanup_error"],
        "Incomplete rendering",
    )
    entries, coverage = imported_usage(metrics["token_ledger"])

    def token_count(field):
        values = [entry[field] for entry in entries if entry.get(field) is not None]
        return sum(values) if values else None

    info.update(
        valid=True,
        native_suite_validation=True,
        official_summary_rechecked=True,
        score=total,
        status=metrics["status"],
        native_verdict=metrics["native_verdict"],
        verdict_source=metrics["verdict_source"],
        points=metrics["task_score"]["points"],
        rendered=renderer["received"],
        token_coverage=coverage,
        token_entries=len(entries),
        observed_input_tokens=token_count("input_tokens"),
        observed_output_tokens=token_count("output_tokens"),
    )
    return info


def verify(name):
    root = run_dir(name)
    check_sources()
    sys.path.insert(0, str(UPSTREAM))
    state, pre, trial = inputs(root)
    result = recheck(root, state, pre, trial)
    path = root / "checked.json"
    if path.is_file():
        require(load(path) == result, "Existing independent verification differs")
    else:
        save(path, result)
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("name")
    result = verify(p.parse_args().name)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["valid"] else 2)
