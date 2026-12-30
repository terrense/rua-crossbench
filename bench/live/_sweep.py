"""Simulator-independent, sequential sweeps with a frozen plan and resumable episode ledger."""

import hashlib
import json
import os
import uuid
from collections import Counter, deque
from contextlib import contextmanager
from pathlib import Path


def key(row):
    return row["suite"], row["task_id"], row.get("split"), row["trial"], row["seed"]


def outcome(row):
    if row is None:
        return "pending"
    if row["success"] is None:
        return row["end"]
    return "success" if row["success"] else "failure"


def with_prior_coverage(header, source):
    """Reorder an entire new campaign without importing scores or skipping jobs.

    Alternate three previously unseen tasks with one matched repeat. Visit
    every task once before another initial condition of the same task. Keep
    per-task seed and split order, and bind the input bytes to the plan.
    """
    if source is None:
        return header
    raw = Path(source).read_bytes()
    coverage = json.loads(raw)
    if set(coverage) != {"schema", "scored_tasks"} or coverage["schema"] != 1:
        raise ValueError("invalid prior coverage snapshot")
    prior = set()
    for pair in coverage["scored_tasks"]:
        if (
            type(pair) is not list
            or len(pair) != 2
            or type(pair[0]) is not str
            or type(pair[1]) not in (int, str)
            or tuple(pair) in prior
        ):
            raise ValueError("invalid or duplicate task in coverage")
        prior.add(tuple(pair))
    buckets = {}
    for job in header["jobs"]:
        buckets.setdefault((job["suite"], job["task_id"]), deque()).append(job)
    if prior and not prior.intersection(buckets):
        raise ValueError("prior coverage has no tasks in this plan")
    fresh = deque(k for k in buckets if k not in prior)
    seen = deque(k for k in reversed(buckets) if k in prior)
    order = []
    while fresh or seen:
        for _ in range(min(3, len(fresh))):
            order.append(fresh.popleft())
        if seen:
            order.append(seen.popleft())
    jobs = []
    while order:
        for k in order:
            jobs.append(buckets[k].popleft())
        order = [k for k in order if buckets[k]]
    return dict(
        header,
        jobs=jobs,
        ordering="three_new_one_matched",
        prior_coverage_sha256=hashlib.sha256(raw).hexdigest(),
    )


def coverage(header, rows):
    jobs = header["jobs"]
    return {
        "requested": len(jobs),
        "counts": Counter(outcome(rows.get(key(job))) for job in jobs),
    }


def _save(path, text):
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf8") as stream:
        stream.write(text)
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)


@contextmanager
def _lock(root):
    """An interrupted parent releases its lock when the OS closes the file."""
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".sweep.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def _check(job, row):
    if any(k not in row or row[k] != value for k, value in job.items()):
        raise ValueError("inconsistent checkpoint identity")
    if row["success"] is None:
        if row["end"] not in ("blocked", "error", "unsupported", "incompatible"):
            raise ValueError("unrecognized unscored episode")
    elif type(row["success"]) is not bool or row["success"] != (
        row["end"] == "success"
    ):
        raise ValueError("invalid checkpoint outcome")


def _read(path, jobs):
    if not path.exists():
        return {}
    raw = path.read_bytes()
    if raw and not raw.endswith(b"\n"):
        # Only a torn final append may be discarded. Keep complete rows even
        # when the process was interrupted between writing JSON and newline.
        tail = raw.rsplit(b"\n", 1)[-1]
        try:
            json.loads(tail)
        except (ValueError, UnicodeDecodeError):
            (path.parent / f"interrupted-{uuid.uuid4().hex}.partial").write_bytes(tail)
            with path.open("r+b") as stream:
                stream.truncate(len(raw) - len(tail))
            raw = raw[: -len(tail)]
        else:
            with path.open("ab") as stream:
                stream.write(b"\n")
    rows = {}
    for line in raw.splitlines():
        row = json.loads(line)
        index = key(row)
        if index in rows or index not in jobs:
            raise ValueError("duplicate or unplanned checkpoint")
        _check(jobs[index], row)
        rows[index] = row
    return rows


def execute(args, header, worker, report=coverage):
    """Run worker(job, root, timeout) once per outstanding job.

    args supplies directory, resume, retry_errors and limit. A job with a
    nonempty 'blocked' reason is recorded without launching an episode.
    Workers return the job fields plus end and success. Simulator exceptions
    belong in worker logs; orchestration errors stop the sweep before scoring.
    """
    root = Path(args.directory).resolve()
    plan_path = root / "plan.json"
    ledger = root / "episodes.jsonl"
    jobs = {key(job): job for job in header["jobs"]}
    if not jobs or len(jobs) != len(header["jobs"]):
        raise ValueError("expected unique, nonempty jobs")
    if args.retry_errors and not args.resume:
        raise ValueError("retry_errors requires resume")
    if args.limit is not None and args.limit < 1:
        raise ValueError("expected a positive launch limit")
    with _lock(root):
        if args.resume:
            if not plan_path.exists() or json.loads(plan_path.read_bytes()) != header:
                raise ValueError(
                    "resume requires the same frozen plan, model and revision"
                )
        else:
            if any(p.name != ".sweep.lock" for p in root.iterdir()):
                raise FileExistsError("use an empty directory or --resume")
            _save(plan_path, json.dumps(header, allow_nan=False))
        rows = _read(ledger, jobs)
        launched = 0
        for index, job in jobs.items():
            prior = rows.get(index)
            if prior and not (args.retry_errors and prior["end"] == "error"):
                continue
            if job.get("blocked"):
                row = dict(job, end="blocked", error=job["blocked"], success=None)
            elif args.limit is not None and launched >= args.limit:
                continue
            else:
                row = worker(job.copy(), root, header["timeout"])
                launched += 1
            _check(job, row)
            rows[index] = row
            line = json.dumps(row, allow_nan=False)
            if prior:
                # Prior worker logs stay in the original attempt directory.
                _save(
                    ledger,
                    "".join(
                        json.dumps(r, allow_nan=False) + "\n" for r in rows.values()
                    ),
                )
            else:
                with ledger.open("a", encoding="utf8") as stream:
                    print(line, file=stream, flush=True)
                    os.fsync(stream.fileno())
            print(line, flush=True)
        result = report(header, rows)
        _save(root / "coverage.json", json.dumps(result, indent=2, allow_nan=False))
        return result
