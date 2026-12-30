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

| Spatial task | Main | Retest |
| --- | --- | --- |
| 0 | [success · 130](episodes/lib24.json) | [success · 130](episodes/lib34.json) |
| 1 | [stopped · 207](episodes/lib25.json) | [stopped · 213](episodes/lib35.json) |
| 2 | [stopped · 153](episodes/lib26.json) | [stopped · 199](episodes/lib36.json) |
| 3 | [stopped · 165](episodes/lib27.json) | [stopped · 176](episodes/lib37.json) |
| 4 | [stopped · 192](episodes/lib28.json) | [stopped · 192](episodes/lib38.json) |
| 5 | [stopped · 159](episodes/lib29.json) | [stopped · 184](episodes/lib39.json) |
| 6 | [stopped · 280](episodes/lib30.json) | [stopped · 280](episodes/lib40.json) |
| 7 | [stopped · 326](episodes/lib31.json) | [stopped · 336](episodes/lib41.json) |
| 8 | [stopped · 300](episodes/lib32.json) | [stopped · 300](episodes/lib42.json) |
| 9 | [stopped · 276](episodes/lib33.json) | [stopped · 351](episodes/lib43.json) |

## What the fingers actually touched

The [offline replay tool](../../tools/audit_libero_contacts.py) checks the ledger, trace and control hashes, native termination and measured motion endpoints before reporting diagnostics for a uniquely resolved binary goal. No goal predicate or contact data is available to the running policy. The replay uses the same initialization and original controls in a separate process. Matching endpoints cannot prove every intermediate simulator state was identical.

In the main pass all ten goals resolved. Of **22 blocked descents**, fingers touched a different free body in 16 and no free body in 6. None recorded a target touch on descent. Fixed obstacles and missed samples are possible. Of nine final closing samples, three contacted the target and two did so bilaterally. These are snapshots at the end of the controller's closing phase.

- [Task 0](lib24-contacts.json) had bilateral target contact throughout all 17 lift samples. Target rise peaked at 191.73 mm. It was the only success.
- [Task 1](lib25-contacts.json) contacted both the target and another free body at closure. The target rose 187.19 mm, with no bilateral target contact during lift.
- [Task 2](lib26-contacts.json) and [task 3](lib27-contacts.json) each lifted with a different body at closure. Neither touched the target during the lift. Both target rises measured 0 mm.
- [Task 8](lib32-contacts.json) contacted the target bilaterally at closure. Its rise peaked at 15.02 mm before the aperture guard interrupted the lift. A small measured gap cannot establish a drop by itself.

## Paired retest

[RUA 3f21570](https://github.com/terrense/ros2-multimodal-robot-collab/tree/3f21570a0b73e6728bd054576005509c8c970d8f) also passed **1/10**. The same task succeeded at the same tick. Both passes had zero environment or policy errors. There was no gain in task completion. Every trial, including every early stop, appears in the [episode index](episodes.csv).

| Evidence | Main | Retest |
| --- | ---: | ---: |
| [Decisions](spatial19-options.json) / grasp requests | 57 / 39 | [57 / 39](spatial20-options.json) |
| Newly parameterized points requested / admitted / dispatched | 0 / 0 / 0 | 9 / 7 / 0 |
| Blocked before closing during transit / descent | 7 / 22 | 6 / 22 |
| Descent timeout | 1 | 1 |
| Blocked descents touching another free body only | 16 | 17 |
| Blocked descents touching the target | 0 | 0 |
| Final closing samples / touching target / bilateral target | 9 / 3 / 2 | 10 / 3 / 2 |
| Lift attempts / arm reached lift endpoint | 6 / 5 | 7 / 4 |
| End of recorded lift phase with target contact | 3 | 3 |

The retest never dispatched a newly generated contact. Two failed the finger-clearance check. Seven reached final comparison and lost. No claim about their physical effectiveness follows from these runs. On [task 2](lib36-contacts.json), a release was now attempted but no target rise was recorded during the lift.

Both passes have an independent post-run replay for every recorded episode. Replay reports use the episode ID and the suffix `-contacts.json`. Each recorded control stream and the matching final batch row were checked again before publication.

```sh
python tools/check_live.py --qwen3
python -m tools.compare_sweeps --tasks 10 --contacts docs/qwen3/spatial19-options.json docs/qwen3/spatial20-options.json
```

## Follow-up diagnostics

These subsets were selected after inspecting failures. Each reuses trial 0 and seed 0. Do not pool them with the two ten-task passes.

| RUA | Tasks · native outcome | Contact requests | Admitted to comparison | Selected |
| --- | --- | ---: | ---: | ---: |
| [93d2da6](https://github.com/terrense/ros2-multimodal-robot-collab/tree/93d2da657f2c8e18d494268070a3ea6a0d7089bc) | [1 failed](episodes/lib44.json), [8 failed](episodes/lib45.json) | [5 + 4 retries](diagnostic21-options.json) | 5 | 0 |
| [aba079a](https://github.com/terrense/ros2-multimodal-robot-collab/tree/aba079ada71c7423a738da8a41cd4813bdd086dd) | [2 failed](episodes/lib46.json), [8 failed](episodes/lib47.json) | [3 + 2 retries](diagnostic22-options.json) | 3 | 0 |

The first change returned geometric rejection feedback to Qwen for one revision, compared the corrected contact with the requested site, enabled retry after a measured empty closure and allowed rim proposals for round shapes beyond the jaw allowance. In task 1 both initially rejected proposals now passed inspection. The control stream still matched the previous retest byte for byte.

The next revision added a comparison cue when a weak grasp was on a different region from a plausible subject grasp. A central qualifier could also be evaluated without a visible receiving surface. The first picks in tasks 2 and 8 were unchanged. Task 2 had the same control digest as the ten-task retest. Task 8 had the same digest as the preceding two-task diagnostic. There is no success improvement here.

A useful control is to keep public images, metric points and action budgets fixed, change only presentation order and names, and compare physical contacts. In the baseline, eight first choices on tasks 2 through 9 were the first ordinary grasp in a menu also offering rim contacts. That association cannot establish order bias. A new point on the wrong region cannot repair missing object identification.

## Moving-object check on RUABench

[Six decisions](episodes/rua17.json) on C-TR-01, warehouse, seed 0, with [RUA 3f21570](https://github.com/terrense/ros2-multimodal-robot-collab/tree/3f21570a0b73e6728bd054576005509c8c970d8f) and a 600-command policy limit. The earlier [interruption](episodes/rua16.json) occurred after 94 mm of tracked lateral correction. Here the sixth choice began following at skill tick 12, re-established the reference at tick 49 with a one-tick-old measurement and completed descent with 101 mm of correction along the motion axis. The gap stayed at 64 mm while the hand rose 200 mm. In [24 synchronized samples](lift-audit.json) the largest rise among ten logged centres was 199.64 mm.

The requested number was **5**. A manual review of the public wrist view at control tick 130 shows **3** on the object under the hand. The native evaluator awarded no interception credit. The run stopped dispatching after 189 commands and the environment reached its 160 s limit. Score **0/100**. Gripper closure and co-motion cannot establish correct identity. The evaluator's private entity mapping is neither reconstructed nor used as an input.

![Motion and vertical displacement during checked lifts](lift-audit.svg)

### Extending only the decision limit

The following C-TR-01 runs use the same warehouse scene, seed 0, local Qwen3-1.7B, offline evaluator, 600-command agent limit and 160-second environment budget. They allow **14** high-level decisions. These are separate diagnostics from the six-decision test. The conditions were reused to study failures and are unsuitable for estimating generalization.

| RUA | Controller commands | Native score | Observation |
| --- | ---: | ---: | --- |
| [3f21570](episodes/rua18.json) | 396 | 0/100 | Lifted the wrong package. Transport timed out before opening. |
| [93d2da6](episodes/rua19.json) | 205 | 0/100 | Three pairs of conflicting wrist reads interrupted approaches before closure. |
| [dad6e30](episodes/rua20.json) | 232 | 0/100 | Empty closure on another region. No printed-label conflict was observed. |

In the [first long run](episodes/rua18.json) the first six public motion summaries match the short run. The measured gap stayed at 64 mm. The ninth decision tried a release, but the transit timed out after 60 commands. The remaining error was approximately 52 mm. No opening command followed. Five more movements exhausted the decision limit.

In the [second long run](episodes/rua19.json) the sixth choice again established the moving reference at tick 49. At tick 66, two consecutive wrist readings contradicted the requested label. This stopped descent with an 80 mm gap. Decisions 7 and 8 tried again and were stopped after seven commands each. The next descent hit the finger obstruction guard. No lift occurred. The label check prevented the observed wrong closure in this trial. It cannot establish the identity of a hidden object.

The [last run](episodes/rua20.json) added a short exclusion for a uniquely tracked, previously rejected depth contact. On choice six the visual match changed. The same initial model proposal for a measured contact was followed by selection of a different rim pinch. It closed empty. The exclusion mechanism did not fire, so there is **no live evidence of an improvement** from this memory. In the saved samples at control tick 60, hand poses and depth arrays matched across the second and third long runs, while the RGB arrays differed. Same seed does not guarantee identical visual input. These revisions also differ in the way the planner compares grasps.

An independent [offline check](../../tools/inspect_exclusions.py) paired each conflicting receipt in the second long run with the most recent public sensor sample. The three receipts at ticks 131, 138 and 145 used **two distinct frames**, 130 and 140. Both showed a 3. Probing the new exclusion on each pair removed one of four geometric contact hypotheses. The inputs are up to eight ticks apart here. They cannot verify continuous tracking or show what the model would have selected. Run `python -m tools.inspect_exclusions RUN_ROOT docs/qwen3/episodes/rua19.json` in the original sensor archive environment with [RUA dad6e30](https://github.com/terrense/ros2-multimodal-robot-collab/tree/dad6e30fbf1eac45f657ecd19c6493eb87d5a1e9) on the Python path.

## Additional native checks

[robosuite Lift](episodes/suite23.json) succeeded at tick 54 with [aba079a](https://github.com/terrense/ros2-multimodal-robot-collab/tree/aba079ada71c7423a738da8a41cd4813bdd086dd) on seed 0 with a 200-tick local horizon and six decisions. [The final revision](episodes/suite24.json) repeated that success at tick 54 on the same seed. These are regression checks on one initial condition.

[RoboCasa365](episodes/casa02.json) ran PickPlaceCounterToCabinet on the pretrain split with all six asset packages verified. Initial seed 0, 750 registered ticks, six decisions, 121 commands, native failure. The open hand entered the workspace from a height of 621 mm and reached 385 mm. The first descent was blocked and subsequent recovery failed. The gripper never received a close command. The earlier [kitchen run](episodes/casa01.json) used another task, so the two outcomes cannot measure improvement.

RoboTwin's three archives passed integrity checks. The object indices and five robot configurations were verified after extraction. Background extraction was still in progress. Native visual evaluation still needs cuRobo and an NVIDIA Vulkan ray-tracing device. RoboDojo passed 17 CPU protocol tests with isolated dependencies. Its asset cache remains partial and the X5 jaw state needs independent measurement. Neither environment has a new score.

## Reproduce a pass

Check out the desired RUA revision and the pinned driver in separate directories. Use the [local model settings](README.md#local-model) and an empty output directory. The policy receives language, two RGB images and proprioception. All settings outside the policy, including the seed, are set by the evaluation driver.

```sh
export PYTHONPATH="$DRIVER:$RUA"
export RUA_MAX_TURNS=6
export RUA_RUN_DIR="$NEW_RUN"
python -m bench.live.libero --suite libero_spatial --tasks 0 1 2 3 4 5 6 7 8 9 --trials 0 --seed 0 --horizon 600
```

The batch ledger is immutable once exported. Use [export_live.py](../../tools/export_live.py) with `--row N` to bind each summary to both the original row bytes and the full batch. [audit_proposals.py](../../tools/audit_proposals.py) binds the decision counts to the local event stream by SHA-256. Public summaries omit raw images, commands, model outputs and host paths. Checks against public records alone cannot independently replay the robot.
