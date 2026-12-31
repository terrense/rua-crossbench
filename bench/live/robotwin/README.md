# RoboTwin public dual-arm interface

The [shared Session endpoint](../xpolicy/README.md) supports the ALOHA AgileX embodiment with the nominal 0.74 m tabletop. It requires public calibrated RGB views and poses. It drives one selected arm and holds the other. The experimental estimator projects each finger's published distal geometry into the wrist and head images independently. Missing, ambiguous or conflicting edge support can abort a request. The other jaw can leave the narrow wrist view when the hand opens. The estimator does not mirror the visible finger or use the commanded aperture. Its accuracy on contact and clutter remains unvalidated. No native scored run is implied.

The adapter targets [RoboTwin](https://github.com/RoboTwin-Platform/RoboTwin/tree/11702113eb0ef07d57222e2de88770d020b925c5)
and its [XPolicyLab](https://github.com/XPolicyLab/XPolicyLab/tree/e17e8b0934d193374a1aa16d90c9f0c64ca46d2e)
client. Run the CPU tests from the CrossBench root with NumPy and pytest.

### Acquiring a view of the fingers

The optional `--allow-unobserved-start` flag requires `--platform robotwin` and
`--allow-rgb-estimate`. The default refuses action without independent visual
evidence for both fingers. With both flags enabled, a Session may initially
receive `opening=None`, `opening_source="unobserved"` and an
`observation_target` in workspace metres. The target projects both public
finger models over their full travel into the calibrated head camera.

Before the first estimate, only lateral motion towards the centre is allowed,
above 0.18 m with orientation and gripper targets held. The guard limits each
step to 25 mm, travel to 240 mm and the probe to 20 steps. X or Z drift above
8 mm aborts the probe. An observed opening remains a visual estimate. Losing
either finger after an estimate ends the trial. The endpoint logs null for
an unknown gap and always records `measured_opening=false`.

### Optional movement recovery

The Python factory accepts `allow_camera_recovery=True` along with
`allow_rgb_estimate=True` for a compatible RUA Session. This overrides the
default stop on a missing estimate during motion. Each recovery control costs
one native step. The bridge checks an unchanged jaw drive and limits any
high, open-hand retreat to an observed segment. The limits are 10 mm and
0.055 rad per command and 30 mm and 0.15 rad overall. Two fresh consistent
estimates must confirm the gap. The bridge refuses further recovery after
seven controls. A possible payload or low pose permits only a hold.

The planner receives a calibrated square view containing the entire head
camera image with neutral padding. Estimation uses the original camera images.
With `allow_instruction_arm=True`, an unambiguous arm name in the public
instruction determines the active arm before its first observation. Otherwise
the configured side is used. The first command and Session log identify the
actual side, which remains fixed until reset. These options are off by default.

[Development evidence](../../../docs/qwen3/coverage.md) distinguishes interruption
from a completed episode.

```sh
python -m pytest -q bench/live/robotwin
```

To include the official converters, use the installed RoboTwin environment
and set `ROBOTWIN_ROOT` to the pinned checkout.

```sh
export PYTHONPATH="$ROBOTWIN_ROOT:$ROBOTWIN_ROOT/XPolicyLab"
RUN_ROBOTWIN_CONVERTERS=1 python -m pytest -q bench/live/robotwin
```

`observe(packet)` consumes one decoded XPolicyLab observation. It copies
the public instruction, three RGB views, available camera matrices, and
both arms' end-effector poses and commands. It drops task IDs, seeds, flags
and other simulator data. For a local evaluator, call
`observe_native(raw, instruction=text)` on the result of `env.get_obs()`.

**Feedback limits.** In the [pinned robot implementation](https://github.com/RoboTwin-Platform/RoboTwin/blob/11702113eb0ef07d57222e2de88770d020b925c5/envs/robot/robot.py#L508-L550),
joint fields report drive targets and the normalized gripper fields report
commands. Neither can verify finger opening, contact or a retained grasp.
End-effector poses are XYZ in metres followed by a WXYZ quaternion. The
end-effector origin can differ from the fingertip centre.

`command(obs, mode=..., left=..., left_grip=..., right=..., right_grip=...)`
returns one complete XPolicyLab command. Both arms use absolute joint
targets (`joint`) or absolute poses (`ee`). Gripper commands lie in [0, 1].
`native_control` takes the same arguments and returns a flat vector and
the action type for `env.take_action(vector, action_type=kind)`. It never
dispatches actions or fills in missing targets. The caller must enforce
robot-specific limits and own the control budget.

These interface tests use synthetic data. They do not run a policy, validate
native task completion or produce a benchmark score.

For a separate native reset probe, use the full RoboTwin runtime with its
assets and graphics support. Keep CrossBench on the module search path and
provide a public task and its instruction.

```sh
python -m bench.live.robotwin.probe --task "$TASK" --instruction "$INSTRUCTION" --seed 0
```

The default probe validates the three views and converts both command vectors.
Add `--apply-hold` to send the current setpoints once and read a second frame.
The counter confirms command consumption only. This diagnostic skips episode
selection and expert feasibility checks and never records a task outcome.

### Starting with fingers outside the image

The simulated bridge accepts `allow_unobserved_start=True` only with
`allow_rgb_estimate=True`. If the initial gap is missing, a calibrated
target brings both projected finger meshes into the head view. An early
silhouette at the border is insufficient. Within 6 mm of the target, the
bridge requires two consecutive RGB estimates agreeing within 3 mm per
finger. Up to three stationary commands may be used for confirmation.
These count toward the 20-command startup limit and the episode budget.
The pose, orientation and both gripper targets remain unchanged during
confirmation. The gap remains null until both estimates agree. Once the
planner takes over, a missing estimate interrupts execution.

If exactly one fingertip is missing, the estimator may check a second
contour on the same rigid moving finger. It projects the slider geometry
from the published prismatic link into the current images. It retains the
same support and score thresholds as the pad detector, rejects conflicting
views, and never copies the other finger extension or a previous gap.
This remains an RGB estimate without independent physical ground truth.

### Moving under partial occlusion

The estimator checks whether the calibrated wrist camera housing itself
occludes the projected finger. Only visible contour segments with enough
independent two-dimensional support can contribute to a fresh measurement.
It keeps the existing two-finger and agreement checks.

For a simulated policy, `allow_camera_recovery=True` with RGB estimation
enables bounded camera recovery. Before the first verified observation the
startup protocol still applies. Later missing openings are logged as
`occluded` and null. The adapter independently checks each recovery
command against the last verified pose. It disallows a blind change of
the gripper, any motion with a possible load, or a move into an unknown
pose. The native step count includes every recovery control. The first
new visible gap must be confirmed before regular motion can resume.
