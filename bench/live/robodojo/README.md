# RoboDojo X5 public adapter

This experimental bridge targets the default dual-X5 configuration in
[RoboDojo c178b38](https://github.com/RoboDojo-Benchmark/RoboDojo/tree/c178b386181aba4caeed02c4b64d7df7d8401a38).
It accepts an instruction, RGB cameras, both public end-effector poses and the previous
gripper commands. The [observation manager](https://github.com/RoboDojo-Benchmark/RoboDojo/blob/c178b386181aba4caeed02c4b64d7df7d8401a38/env/observation_manager/obs_manager.py#L189-L211)
copies `*_ee_joint_state` from `prev_control`. A command provides no evidence of jaw position or contact.

`policy.make_rua_policy(root=..., side=..., horizon=...)` binds a RUA Session to an
explicitly selected left or right arm. Pass a local upstream checkout as `root`.
Keep the RUA package on the policy process's import path. The other arm receives
its last observed pose and prior gripper command as targets. Each accepted frame
authorizes one absolute dual-arm pose command. The translation and rotation scales
are 50 mm and 0.30 rad per unit OSC input. Native IK and tracking still require testing.

**The default raises ApertureUnavailable before starting the Session.** For offline
experiments, `allow_rgb_estimate=True` enables a silhouette fit using wrist RGB and
the published static X5 meshes and camera settings. Estimates carry
`opening_source="wrist_rgb_estimate"`. Ambiguous edges can stop the episode.
Clutter, occlusion, camera randomization and dynamic mounting errors remain unvalidated.
No measured opening, live simulation, successful grasp or benchmark score is claimed.

## CPU checks

Run from the repository root with Python 3.11, NumPy, SciPy, OpenCV and PyYAML.

```sh
python -m unittest bench.live.robodojo.test_interface
```

For the optional static projection tests, install `usd-core` and set
`ROBODOJO_ROOT` to a checkout containing the upstream X5 assets and configs.
The tests compare URDF calibration to static USD transforms and exercise synthetic
images rasterized from the same CAD geometry. They cannot establish real sensor accuracy.

```sh
python -m unittest bench.live.robodojo.test_calibration
```

See [local RUA Session service](../xpolicy/README.md) for the one-arm deployment and its feedback restrictions.

### Optional first-frame arm selection

Use `allow_arm_selection=True` together with `allow_rgb_estimate=True` on
the Python factory. When both wrist views independently support an open
gripper, the first Session step receives both public sensor samples and static
link bounds. RUA may select a side once, before issuing its first command.
The callback expires at the end of that step. The active side persists until
reset. The command audit records the actual side. A reset record describes
the default side. This only supports one moving arm per episode and the
extension bounds cannot guarantee a feasible path.
