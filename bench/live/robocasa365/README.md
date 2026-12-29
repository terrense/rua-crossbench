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
