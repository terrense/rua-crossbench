"""Offline task census. Verify it against RoboCasa v1.0.1 without creating any Gym environments."""

import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

UPSTREAM = "8471065f52d088a0070d310c0d6ed599d099089e"
TABLE = Path(__file__).with_name("tasks.csv")
_FIELDS = ("task", "kind", "mobile", "subtasks", "horizon", "datasets", "sets")
_ATTR_SHA = "06b9ae8011ee7a6fba86c5138fbc3c8b35f46269907d39453f85c4da81aefc3e"
_REG_SHA = "23e8e31bb56bae80de86c34eafadfe32dd1e1eba6608376152ba9fdda5532a4b"


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def native_rows(attributes):
    """Join the public task index to the installed Gym and dataset registries."""
    import gymnasium as gym
    import robocasa
    from robocasa.utils import dataset_registry as reg
    from robocasa.utils.dataset_registry_utils import get_task_horizon

    if (
        robocasa.__version__ != "1.0.1"
        or _digest(attributes) != _ATTR_SHA
        or _digest(reg.__file__) != _REG_SHA
    ):
        raise ValueError("wrong RoboCasa release, registry or task index")
    entries = json.loads(Path(attributes).read_bytes())["tasks"]
    names = {x["name"] for x in entries}
    grouped = {k: set(v) for k, v in reg.TASK_SET_REGISTRY.items()}
    registry = reg.ATOMIC_TASK_DATASETS | reg.COMPOSITE_TASK_DATASETS
    if (
        len(entries) != len(names)
        or len(names) != 365
        or set(registry) != grouped["all_tasks"]
        or not names.issuperset(registry)
        or not names.issubset(robocasa.ALL_KITCHEN_ENVIRONMENTS)
        or any(ids - names for ids in grouped.values())
    ):
        raise ValueError("inconsistent public kitchen registries")
    for entry in entries:
        task = entry["name"]
        spec = gym.spec("robocasa/" + task)
        if spec.entry_point != "robocasa.wrappers.gym_wrapper:" + task:
            raise ValueError(f"unexpected Gym entry point for {task}")
        data = registry.get(task, {})
        horizon = get_task_horizon(task) if data else None
        if data and (type(horizon) is not int or horizon <= 0):
            raise ValueError(f"invalid registered horizon for {task}")
        yield {
            "task": task,
            "kind": "atomic" if entry["activity"] == "Atomic" else "composite",
            "mobile": {"Yes": True, "No": False}[entry["moma_required"]],
            "subtasks": entry["num_subtasks"],
            "horizon": horizon,
            "datasets": [s for s in ("pretrain", "target", "real") if s in data],
            "sets": [name for name, ids in grouped.items() if task in ids],
        }


def write_table(rows, path):
    with Path(path).open("x", encoding="utf8", newline="") as stream:
        writer = csv.DictWriter(stream, _FIELDS, lineterminator="\n")
        writer.writeheader()
        for r in rows:
            writer.writerow(
                dict(
                    r,
                    mobile=int(r["mobile"]),
                    datasets=" ".join(r["datasets"]),
                    sets=" ".join(r["sets"]),
                )
            )


def read_table(path=TABLE):
    with Path(path).open(encoding="utf8", newline="") as stream:
        rows = [
            dict(
                r,
                mobile={"1": True, "0": False}[r["mobile"]],
                subtasks=int(r["subtasks"]),
                horizon=int(r["horizon"]) if r["horizon"] else None,
                datasets=r["datasets"].split(),
                sets=r["sets"].split(),
            )
            for r in csv.DictReader(stream)
        ]
    if len(rows) != 365 or len({r["task"] for r in rows}) != len(rows):
        raise ValueError("incomplete or duplicate public tasks")
    return rows


def select(rows, task_set):
    """Task sets select names. Scene splits are an independent axis."""
    if task_set in ("all", "documented"):
        return rows
    if task_set == "without_horizon":
        return [r for r in rows if r["horizon"] is None]
    filtered = [r for r in rows if task_set in r["sets"]]
    if not filtered:
        raise ValueError(f"unknown task set: {task_set}")
    return filtered


def distribution(rows):
    return {
        "tasks": len(rows),
        "kind": dict(Counter(r["kind"] for r in rows)),
        "mobile_required": sum(r["mobile"] for r in rows),
        "registered_horizon": sum(r["horizon"] is not None for r in rows),
        "without_horizon": sum(r["horizon"] is None for r in rows),
        "dataset_memberships": dict(Counter(s for r in rows for s in r["datasets"])),
        "task_sets": dict(Counter(s for r in rows for s in r["sets"])),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", type=Path, metavar="UPSTREAM_TASK_ATTRIBUTES_JSON")
    parser.add_argument(
        "--write", type=Path, help="export a new table during verification"
    )
    parser.add_argument("--task-set", default="documented")
    args = parser.parse_args(argv)
    if args.write and not args.verify:
        parser.error("--write requires --verify")
    if args.verify:
        live = list(native_rows(args.verify))
        if args.write:
            write_table(live, args.write)
        if live != read_table(args.write or TABLE):
            raise ValueError("snapshot differs from native registries")
    rows = select(read_table(args.write or TABLE), args.task_set)
    print(
        json.dumps(
            dict(
                upstream=UPSTREAM,
                native_verified=bool(args.verify),
                **distribution(rows),
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
