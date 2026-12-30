# RoboCasa365 Gym adapter

## Local evaluation

Point `PYTHONPATH` at RUA and set the [local model and CLIP variables](../../../docs/qwen3/README.md).
Use a fresh output directory and one or more registered task names and seeds.

```sh
python -m bench.live.robocasa365.runner --tasks "$TASK" --seeds 0 1 --split pretrain --directory "$OUTPUT"
```

Without `--max-steps`, each task uses its registered horizon. Shorter runs
are marked as capped development runs. Gym owns the success flag. Only six
public fields reach the policy. Control and close errors receive no score.

Create one `adapter.Policy(horizon=..., directory=...)` per Gym reset. Pass only
the returned observation to `policy.step(obs)`. Send its action dictionary to
Gym, stop on `None`, and call `policy.close()` in a `finally` block. The caller
owns episode limits, termination and all scoring. Each policy uses RUA's
`agent_harness.manipulation.session.Session` and its configured local models.

## Public task coverage and resumable sweeps

The [public task index](https://github.com/robocasa/robocasa/blob/8471065f52d088a0070d310c0d6ed599d099089e/docs/composite_tasks/task_attributes.json)
describes 65 atomic and 300 composite tasks. [The v1.0.1 registry](https://github.com/robocasa/robocasa/blob/8471065f52d088a0070d310c0d6ed599d099089e/robocasa/utils/dataset_registry.py)
supplies horizons for 317. The other 48 remain unscored unless a development
budget is given explicitly. Rows with that budget have a null
`registry_horizon` and `development_cap=true`. Keep them separate. The
upstream mobile flag covers 232 tasks. RUA currently holds base and torso
fixed. Use `--arm-only` to select the remaining 133 tasks.

```sh
python -m bench.live.robocasa365.catalog
python -m bench.live.robocasa365.sweep --task-set all --splits pretrain target --plan-only
python -m bench.live.robocasa365.probe --audit-assets
python -m bench.live.robocasa365.catalog --verify "$ROBOCASA/docs/composite_tasks/task_attributes.json"
```

The first two commands require only Python. The probe counts files and
models in all six asset trees. The last command verifies the table against
the installed Gym entries and the pinned official task and dataset metadata.
The full public selector is `all`. Upstream `all_tasks` selects the 317
tasks with registered horizons. A task set selects names independently of the
scene split. For example, `target50` selects 18 atomic seen, 16 composite
seen and 16 composite unseen tasks. Use pretrain scenes for multitask
experiments and target scenes for foundation model experiments.

```sh
python -m bench.live.robocasa365.sweep --task-set target50 --splits target \
    --samples 50 --sample-seed 0 --directory "$OUTPUT" --revision "$RUA_SHA" --limit 2
```

This example launches only two local episodes. Repeat with `--resume` and
omit `--limit 2` to finish. Use `--seeds 0 1` for a small explicit panel.
The [upstream evaluation protocol](https://github.com/robocasa/robocasa/blob/8471065f52d088a0070d310c0d6ed599d099089e/docs/benchmarking/benchmarking_overview.md)
uses 50 random scenarios. Each seed runs across the task selection before
the next seed starts. `--fallback-horizon N` applies only where the registry
has no budget. `--timeout` sets wall seconds per worker.

Each attempt runs in a fresh process. The frozen plan, `episodes.jsonl`,
`coverage.json`, per-attempt logs and Session traces remain under the output
directory. Resume skips completed rows. Add `--retry-errors` to rerun only
unscored errors among prior attempts. Errors and blocked rows make the
command exit nonzero. A pending row is not a failed trial. These runs are
local diagnostics and do not constitute leaderboard submissions.

## CPU contract tests

Use Python 3.11 and the adjacent RUA checkout with `rig.configure_public` and
`Session`. Run from the CrossBench root in an isolated environment.

```sh
python -m pip install -r ../RUA/requirements-core.txt
PYTHONPATH=../RUA python -B -m unittest bench.live.robocasa365.test_adapter -v
python -B -m bench.live.robocasa365.probe
```

On PowerShell, set `$env:PYTHONPATH = (Resolve-Path ../RUA).Path` before
the unittest command. The probe lists installed versions, asset directories
and OSMesa availability. It does not import the simulator.

Synthetic tests cover input isolation, image orientation, projection, binary
gripper memory, invalid commands and twelve RUA arm control ticks. Four OSC
commands were also checked against the [official PandaOmron converter](https://github.com/robocasa/robocasa/blob/8471065f52d088a0070d310c0d6ed599d099089e/robocasa/wrappers/gym_wrapper.py#L33-L140).
The [first native kitchen trial](../../../docs/qwen3/retest.md#first-native-robocasa365-run)
used a separate RoboCasa 1.0.1 environment and the registered horizon. The
trial stopped after 72 commands without success. The fixed-base policy
offered no arm translation from the high initial pose. More scenes and
camera configurations still need validation.

## Native requirements and limits

Use a separate environment for [RoboCasa 1.0.1](https://github.com/robocasa/robocasa/blob/8471065f52d088a0070d310c0d6ed599d099089e/setup.py),
Gymnasium, robosuite 1.5.2 or newer, MuJoCo 3.3.1, NumPy 2.2.5, the RUA
runtime, and [kitchen assets](https://github.com/robocasa/robocasa/tree/8471065f52d088a0070d310c0d6ed599d099089e#installation)
of about 10 GB. The CPU test environment uses NumPy 1.26.4 and cannot host
that release unchanged.

The adapter assumes the [default fixed camera mounts](https://github.com/robocasa/robocasa/blob/8471065f52d088a0070d310c0d6ed599d099089e/robocasa/utils/camera_utils.py#L66-L109),
256-square left and wrist RGB, measured finger positions and the
[base-relative hand pose](https://github.com/ARISE-Initiative/robosuite/blob/5ce6643f3092639d08f7b0f90ed1c6a84f50552c/robosuite/robots/mobile_robot.py#L325-L376).
It holds the mobile base and torso stationary. Its nominal work plane is at
the robot support height, with origin 0.45 m forward. Countertop height,
reachability and grasp accuracy remain unverified in native scenes.

### Neutral jaw at reset

The stock Panda model initializes the two finger positions at +0.020833 m and −0.020833 m. Its reference starts at zero and integrates a signed 0.2 per control step. The Gym wrapper maps every action to one of two signs, including a request for zero. A fresh `Policy` therefore enables a limited approximation only when the first public aperture lies within 3 mm of the nominal reset aperture. For a hold, the adapter sends opposite pulses in pairs, choosing the first direction from the observed aperture. The reference returns to neutral after a complete pair. An odd-length hold may leave one pulse outstanding. This can move the fingers. It is not an exact hold.

An explicit close or open supersedes the pulse sequence immediately. Subsequent hold commands preserve the last explicit binary drive. Direct `CasaAdapter()` clients and ambiguous resets outside the window retain the previous refusal. No extra simulation steps, hidden measurements, object identities or task-specific branches are used.
