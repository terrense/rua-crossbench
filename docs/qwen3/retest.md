# Does RUA pick the right object and hold it?

These are local development trials with the full [RUA Session](https://github.com/terrense/ros2-multimodal-robot-collab/pull/15), the [same CPU Qwen3-1.7B Q8_0 weights](README.md#local-model), CLIP and [driver c5c9567](https://github.com/terrense/rua-crossbench/tree/c5c95674b0c3975e1749c04ca5adbf786ce1a27a). The policy receives instructions, public camera data, calibration and proprioception. Analysis of contacts and evaluator state takes place after execution. None of these runs was submitted to a hosted leaderboard.

## Matched comparisons

All rows use seed 0 and six decisions. The command ceiling is 600 ticks for RUABench and LIBERO and 200 for robosuite. Entries give the native result and commands sent. RUABench continues to its own native stop. A dash indicates an untested combination. The same initial condition tested across revisions still counts as one condition.

| Condition | [a55319c](https://github.com/terrense/ros2-multimodal-robot-collab/tree/a55319c261c7146a6e3356d3a511250a4e7271d3) | [c3ebe9f](https://github.com/terrense/ros2-multimodal-robot-collab/tree/c3ebe9f90071390bef6df31183903336a3b414a3) | [1bddfbc](https://github.com/terrense/ros2-multimodal-robot-collab/tree/1bddfbcf18adff4910520213c32643b902379a76) | [97907d5](https://github.com/terrense/ros2-multimodal-robot-collab/tree/97907d5e06ec4400c38e6471c63bf6edabfd1abf) |
| --- | --- | --- | --- | --- |
| RUABench C-TR-01, warehouse | [0/100 · 124](episodes/rua14.json) | [0/100 · 185](episodes/rua15.json) | — | [0/100 · 148](episodes/rua16.json) |
| LIBERO spatial 0, trial 0 | [fail · 324](episodes/lib16.json) | [success · 130](episodes/lib17.json) | [success · 130](episodes/lib23.json) | — |
| LIBERO spatial 0, trial 1 | — | [fail · 127](episodes/lib19.json) | [success · 179](episodes/lib22.json) | — |
| LIBERO spatial 1, trial 0 | — | [fail · 343](episodes/lib18.json) | [fail · 207](episodes/lib21.json) | — |
| robosuite Lift | — | [success · 54](episodes/suite21.json) | [success · 54](episodes/suite22.json) | — |

## What changed on LIBERO

The [baseline](episodes/lib16.json) repeated the earlier failure. Its control digest matches [lib14](episodes/lib14.json). When similar objects share a frame, visual similarity alone can rank the wrong instance first. The next revision used spatial qualifiers copied from the instruction, relative crop scores and object geometry. After a supported edge lift, it also compensated for the offset between the grasp and the object centre. This comparison does not isolate the effect of a single change.

* **Spatial 0, trial 0.** [lib17](episodes/lib17.json) achieved native success during release. In the [post-run replay](lib17-contacts.json), the hand rose 193.91 mm. A body touched at closure rose 191.73 mm. Both fingers contacted the same movable body on 18 of 18 samples including closure. Bilateral contact remained 47 ticks later before opening at a 6 mm gap. Two completed motion endpoints matched within 1 mm. The final skill receipt remains unverified because the environment ended first.
* **Spatial 1, trial 0.** In the first four launches of [lib18](episodes/lib18.json), the jaw narrowed from 10–12 mm to 5 mm. The [replay](lib18-contacts.json) found bilateral contact in 3/4, 1/4, 2/4 and 3/4 samples, with maximum touched-body rise of 14.15, 3.41, 10.87 and 9.31 mm. Three attempts still had contact at the stop. On decision six, a body rose 183.09 mm with 18/19 bilateral samples. No choices remained for placement.
* **Budget diagnostic.** [lib20](episodes/lib20.json) allowed ten decisions on spatial 1, trial 0. Three further translations and a release still failed after 436 commands. The receiving region was uncertain in several observations. Extra decisions alone did not fix placement. This run is excluded from the six-decision comparison.
* **New initialization.** [lib19](episodes/lib19.json) opened with a 41 mm jaw and an ambiguous carried silhouette. The first two choices tried to release and were blocked. The next revision defers early jaw changes, checks room for both open fingers and re-identifies a previously observed static destination only with fresh evidence.

A small gap alone cannot distinguish a slipped object from a thin retained edge. Finger contact by itself cannot identify the requested object. The [replay tool](../../tools/audit_libero_contacts.py) verifies recorded controls and termination before reporting contacts. Native success is evaluated separately.

## What changed on RUABench

* **Merged guard.** In [rua13](episodes/rua13.json), the wrist image showed a basket handle between the fingers. In [rua14](episodes/rua14.json), five open-jaw translations preceded a 52-tick approach timeout. The sixth action stopped with a residual of 7, −3, 4 mm before descent. No closure occurred. The trace cannot attribute that difference to the new veto.
* **Early tracking.** [rua15](episodes/rua15.json) made a different error. Distinct phrases selected the same region without an independent pinch. The jaw closed from 80 to 0 mm. On the next attempt tracking started at tick 21 of the action and used eight samples for a 74 mm correction. A finger obstacle stopped descent with 125 mm of height remaining. Three further free motions used the remaining decisions.
* **Offline menu check.** On saved public frames at ticks 30 and 90, paired with recorded role matches at ticks 29 and 89, the next guard withheld three unsupported proposals including the empty grasp. It withheld zero proposals in the second view. These are adjacent frames sampled every ten ticks, so this check cannot establish how a live trajectory would unfold.
* **Live retest.** In [rua16](episodes/rua16.json), the two noun phrases selected the same region after decisions three and four. Each view excluded three unsupported candidates. After five free moves, the sixth decision selected a depth pinch. Tracking began on tick 12 of this action. During descent, the final accepted XY correction was 2 and 94 mm. The arm stopped 35 mm above the requested height with the jaws still at 80 mm. Public frames sampled every ten ticks showed a moving patch through tick 140. The recorded stop flag combined two limits, more than 18 ticks since the last usable motion estimate or a total requested shift over 95 mm. The failed request itself was not logged. The flags are separate in [the follow-up telemetry change](https://github.com/terrense/ros2-multimodal-robot-collab/commit/0fc1f2008d0f31e9df07a41c27f0bbcec4370bca), without changing either limit. Differences between the first views prevent an isolated causal claim for this guard.

## Repeat after the pickup and placement changes

* [Spatial 0, trial 0](episodes/lib23.json) repeated the 130-tick success. Its control digest equals that of lib17. This checks for a regression and adds no new initial condition.
* [Spatial 0, trial 1](episodes/lib22.json) went from failure to native success during release at tick 179. The [replay](lib22-contacts.json) matched four completed motion endpoints. On choice three, both fingers contacted the same free body in 18 of 18 lift samples. Hand rise was 194.91 mm and peak touched-body rise was 191.73 mm. Contact persisted for another 51 ticks until opening.
* [Spatial 1, trial 0](episodes/lib21.json) failed after 207 ticks. Two blocked descents preceded a lift on choice three. The [replay](lib21-contacts.json) matched all six endpoints. At closure the fingers touched different bodies, so the strict same-body-at-closure metric has no reference and reads zero. Among the bodies touched at closure, peak rise was 199.87 mm and terminal rise was 193.81 mm. During the release attempt the hand stopped 12, 3 and 11 mm from the transit target along the three axes with a 14 mm jaw gap. It did not open. This points to an unsettled transport and does not establish a drop or the identity of the raised body.
* [Lift](episodes/suite22.json) repeated the 54-tick native success on seed 0.

Two of three tested LIBERO conditions succeeded on `1bddfbc`. Both successes were initializations of the same task. The sample is too narrow for a suite success estimate.

## First native RoboCasa365 run

[OpenToasterOvenDoor](episodes/casa01.json) used RoboCasa 1.0.1, pretrain split, seed 0, [RUA 97907d5](https://github.com/terrense/ros2-multimodal-robot-collab/tree/97907d5e06ec4400c38e6471c63bf6edabfd1abf) and the registered horizon of 450. The Session stopped after six decisions and 72 commands. None of the Gym success flags was true. No extra horizon cap was applied.

All seven observations had zero detected regions. Every proposal menu contained only open, close and wait. All six selections opened the gripper. Neither the arm nor the base received a nonzero motion command. The normalized starting hand height of 578 mm exceeded the 400 mm upper bound on desktop motion goals. This is a separate constraint on reaching, with no attempted arm command in this trace.

The [adapter](../../bench/live/robocasa365/) uses a nominal work plane and keeps the base fixed. Gym issued an observation-space warning for the base position field, which the policy never sees. The arm task and a navigation reset used original assets. Other scenes may require additional assets. The navigation reset has no score.

## Other environments

* [RoboTwin](../../bench/live/robotwin/) reached 480 dual-arm SAPIEN physics steps in a CPU diagnostic. The native visual evaluator still needs a working Vulkan ray-tracing device and the cuRobo CUDA extension. No task score.
* [RoboDojo](../../bench/live/robodojo/) exposes a previous gripper command in the public X5 joint field. The experimental adapter abstains unless RGB estimation is explicitly enabled. Synthetic geometry and transport tests do not establish live calibration. No task score.
