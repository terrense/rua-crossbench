# Full task coverage on LIBERO Spatial

A local development pass covers all ten tasks with **one initialization each**. The environment makes the success decision. Tasks are indexed by the upstream order from 0 through 9. The unit is one task at initialization 0, seed 0, per revision. Native termination can interrupt the last skill before the final arm receipt. A stopped policy is a failure. An environment or policy exception invalidates the comparison.

Every policy uses the same [local Qwen3-1.7B Q8_0](README.md#local-model), CLIP and [CrossBench driver](https://github.com/terrense/rua-crossbench/tree/0cd7a0c6cc4df257cb6748569387642dd257505d). Each policy gets six high-level choices and up to 600 control commands after five zero controls. An extra contact proposal incurs model time. Equal decision limits do not ensure equal tokens or wall time. These results do not cover the official distribution of initial states or represent a leaderboard submission.

## Baseline findings

[Main after PR 15](https://github.com/terrense/ros2-multimodal-robot-collab/tree/5ad342e6e587907ad2a5cd55cddac35113779794) passed one of ten tasks. The [decision audit](spatial19-options.json) counts 57 high-level decisions. In the 39 decisions that offered a grasp, the model proposed and selected a grasp every time. The counts alone cannot establish whether the intended object, pose or orientation was present.

| Last recorded phase of each grasp attempt | Attempts |
| --- | ---: |
| Horizontal transit blocked | 7 |
| Descent blocked | 22 |
| Descent timeout | 1 |
| Empty closure before lift | 3 |
| Gap lost during lift | 1 |
| Lift endpoint reached | 5 |

Thirty attempts ended before closing. A reached lift is an arm receipt and cannot identify the lifted object. On tasks 2 and 3 the hand reached lift height, then made four translations without a release. On task 6 all six attempts stopped in descent. These observations motivated testing new local contact parameters, motion damping, independent surface recognition and repeated-move checks. A combined retest cannot attribute a change to one component.

Each entry shows the native termination and the number of control commands.

| Spatial task | Main |
| --- | --- |
| 0 | [success · 130](episodes/lib24.json) |
| 1 | [stopped · 207](episodes/lib25.json) |
| 2 | [stopped · 153](episodes/lib26.json) |
| 3 | [stopped · 165](episodes/lib27.json) |
| 4 | [stopped · 192](episodes/lib28.json) |
| 5 | [stopped · 159](episodes/lib29.json) |
| 6 | [stopped · 280](episodes/lib30.json) |
| 7 | [stopped · 326](episodes/lib31.json) |
| 8 | [stopped · 300](episodes/lib32.json) |
| 9 | [stopped · 276](episodes/lib33.json) |

## What the fingers actually touched

The [offline replay tool](../../tools/audit_libero_contacts.py) checks the ledger, trace and control hashes, native termination and measured motion endpoints before reporting diagnostics for a uniquely resolved binary goal. No goal predicate or contact data is available to the running policy. The replay uses the same initialization and original controls in a separate process. Matching endpoints cannot prove every intermediate simulator state was identical.

In the main pass all ten goals resolved. Of **22 blocked descents**, fingers touched a different free body in 16 and no free body in 6. None recorded a target touch on descent. Fixed obstacles and missed samples are possible. Of nine final closing samples, three contacted the target and two did so bilaterally. These are snapshots at the end of the controller's closing phase.

- [Task 0](lib24-contacts.json) had bilateral target contact throughout all 17 lift samples. Target rise peaked at 191.73 mm. It was the only success.
- [Task 1](lib25-contacts.json) contacted both the target and another free body at closure. The target rose 187.19 mm, with no bilateral target contact during lift.
- [Task 2](lib26-contacts.json) and [task 3](lib27-contacts.json) each lifted with a different body at closure. Neither touched the target during the lift. Both target rises measured 0 mm.
- [Task 8](lib32-contacts.json) contacted the target bilaterally at closure. Its rise peaked at 15.02 mm before the aperture guard interrupted the lift. A small measured gap cannot establish a drop by itself.

## Moving-object check on RUABench

[Six decisions](episodes/rua17.json) on C-TR-01, warehouse, seed 0, with [RUA 3f21570](https://github.com/terrense/ros2-multimodal-robot-collab/tree/3f21570a0b73e6728bd054576005509c8c970d8f) and a 600-command policy limit. The earlier [interruption](episodes/rua16.json) occurred after 94 mm of tracked lateral correction. Here the sixth choice began following at skill tick 12, re-established the reference at tick 49 with a one-tick-old measurement and completed descent with 101 mm of correction along the motion axis. The gap stayed at 64 mm while the hand rose 200 mm. In [24 synchronized samples](lift-audit.json) the largest rise among ten logged centres was 199.64 mm.

The requested number was **5**. A manual review of the public wrist view at control tick 130 shows **3** on the object under the hand. The native evaluator awarded no interception credit. The run stopped dispatching after 189 commands and the environment reached its 160 s limit. Score **0/100**. Gripper closure and co-motion cannot establish correct identity. The evaluator's private entity mapping is neither reconstructed nor used as an input.

![Motion and vertical displacement during checked lifts](lift-audit.svg)

## Additional native checks

[RoboCasa365](episodes/casa02.json) ran PickPlaceCounterToCabinet on the pretrain split with all six asset packages verified. Initial seed 0, 750 registered ticks, six decisions, 121 commands, native failure. The open hand entered the workspace from a height of 621 mm and reached 385 mm. The first descent was blocked and subsequent recovery failed. The gripper never received a close command. The earlier [kitchen run](episodes/casa01.json) used another task, so the two outcomes cannot measure improvement.

RoboTwin's three archives passed integrity checks. Native visual evaluation still needs cuRobo and an NVIDIA Vulkan ray-tracing device. RoboDojo passed 17 CPU protocol tests with isolated dependencies. Its asset cache remains partial and the X5 jaw state needs independent measurement. Neither environment has a new score.

## Reproduce a pass

Check out the desired RUA revision and the pinned driver in separate directories. Use the [local model settings](README.md#local-model) and an empty output directory. The policy receives language, two RGB images and proprioception. All settings outside the policy, including the seed, are set by the evaluation driver.

```sh
export PYTHONPATH="$DRIVER:$RUA"
export RUA_MAX_TURNS=6
export RUA_RUN_DIR="$NEW_RUN"
python -m bench.live.libero --suite libero_spatial --tasks 0 1 2 3 4 5 6 7 8 9 --trials 0 --seed 0 --horizon 600
```

The batch ledger is immutable once exported. Use [export_live.py](../../tools/export_live.py) with `--row N` to bind each summary to both the original row bytes and the full batch. [audit_proposals.py](../../tools/audit_proposals.py) binds the decision counts to the local event stream by SHA-256. Public summaries omit raw images, commands, model outputs and host paths. Checks against public records alone cannot independently replay the robot.
