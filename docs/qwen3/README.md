# Local Qwen3 manipulation experiments

[Episode index](episodes.csv) · [Native summaries](episodes/) · [Lift audit](lift-audit.json) · [Earlier Qwen2.5 series](../live-rua/README.md)

These are local development runs. No submission, hosted evaluation or aggregate leaderboard estimate is implied. The trial unit is one task, initial condition, policy revision and execution mode. A repeated seed across revisions is a paired diagnostic, not additional coverage.

## System under test

The full RUA Session owns the planner, comparison, memory, CLIP grounding, actuator loop and stop decisions. The evaluation driver provides sensor and control conversion. Trials through `e385795` use driver [875dc9f](https://github.com/terrense/rua-crossbench/tree/875dc9f8a5e58bd3864813b02609e7ea997ffa5b). Driver [96cc0a3](https://github.com/terrense/rua-crossbench/tree/96cc0a35882e4a84cfe2059e5aaf1c0cfd4ffbc2) connects the new RUA joint allocator to the Panda. The optional `RUA_CAPTURE_PUBLIC=1` samples registered camera and proprioception data every ten calls for local debugging. Calibration and images remain local. Neither the judge nor post-run analysis supplies data to the policy.

| RUA revision | Change |
| --- | --- |
| [5d0ddc4](https://github.com/terrense/ros2-multimodal-robot-collab/tree/5d0ddc47e14b842f0877ab36abbbee5a57bb695d) | Merged main, new model baseline |
| [e0f7d9c](https://github.com/terrense/ros2-multimodal-robot-collab/tree/e0f7d9cbdeb65519a167dc20d7f1becb4ded91d7) | Separate gap loss during lift from empty closure in recovery. Exclude distinct receiving regions |
| [3b83939](https://github.com/terrense/ros2-multimodal-robot-collab/tree/3b83939f2c8393f401c844628d7a1a6d2ece8f85) | Track selected depth contacts during approach. Expand conflict checks when only a receiving region is matched |
| [e385795](https://github.com/terrense/ros2-multimodal-robot-collab/tree/e385795d23fd0c2571f9e89fa16006b677bd901c) | Check finger clearance and interrupt repeated free moves when the observed aperture is shrinking |
| [65ec3f3](https://github.com/terrense/ros2-multimodal-robot-collab/tree/65ec3f3958241ab84f31936e592a9852dd22c71e) | Allocate corrections within the available joint and command-rate window |

### Local model

[Qwen3-1.7B](https://huggingface.co/Qwen/Qwen3-1.7B/tree/70d244cc86ccca08cf5af4e1e306ecf908b1ad5e) served on the CPU through llama.cpp, reasoning disabled. The two local BF16 source shards were checked against their cached metadata. We used gguf 0.17.1 to pack Q8_0 matrices and float32 norms with the supplied tokenizer and chat template. Both copies of the tied embedding table had identical hashes. The resulting file is specific to this conversion. Its SHA-256 is `0fad595ab9c88f3e99395ba9ef904266aa375b3e098357d7ff366e0f187105e1`. Model files are excluded from Git.

```sh
llama-server -m "$GGUF" --device none -ngl 0 -t 5 -tb 6 -c 8192 -np 1 \
  --host 127.0.0.1 --port 18876 --alias Qwen3-1.7B-Q8_0 --no-webui --reasoning off
export RUA_MODEL_URL=http://127.0.0.1:18876/v1/chat/completions
export RUA_MODEL_NAME=Qwen3-1.7B-Q8_0
export RUA_MAX_TURNS=6
```

The Linux clients used a loopback relay to that same Windows service. Use the [live runner conventions](../../bench/live/) for CLIP and per-episode directories. The RUABench driver takes the model name and URL as command-line arguments. Each trial gets six high-level choices, a 600-tick control ceiling on RUABench and LIBERO, and 200 ticks on robosuite. The full native RUABench clock runs independently after the policy stops. Native token coverage is reported as recorded and can be partial.

## Failure analysis

![Measured hand rise, maximum centre rise and aperture change](lift-audit.svg)

In the earlier [rua06](../live-rua/episodes/rua06.json), both wrist views at closure show opposite handles on the receiving basket. The hand rose 47 and 54 mm. Among ten logged entity centres, the largest simultaneous upward excursions were 0.15 and 0.00 mm respectively. The aperture collapsed from 34 or 33 mm to 4 mm. A stable gap at closure alone therefore overstates picking performance. The offline calculation bounds upward translation among logged centres only. It cannot identify contact forces or rule out rotation.

The Qwen3 baseline `rua07` and first revision `rua08` both scored zero on the same C-TR-01 condition. The first guard never activated on the latter run. The receiving region was frequently identified while the subject was uncertain. Its fifth action again lost aperture after 55 mm of hand travel with zero observed centre rise. No improvement is established.

Run `rua09` was interrupted after the policy returned and before the simulator completed its native clock. It has **no score** and is excluded from the index. Its public depth samples show a cap moving about 45 mm in 40 ticks. The tracker measured about 1.1 mm/tick. One descent hit the 95 mm tracking bound. A subsequent approach was obstructed. A wrist view showed adjacent geometry on one side of the jaw. The new finger-strip check on these saved frames flags ticks 160–220 at ten-tick intervals, while 110 and 140 remain clear of this signal. This is retrospective diagnostic evidence.

For LIBERO spatial task 0 trial 0, `lib09` reached an intermediate 7 mm aperture after a lift, then lost the gap on a third relative translation. `lib10` did not reproduce that lift. Both stopped without native success. On robosuite Lift seed 0, `suite10` and `suite11` reached native success on tick 54. The simulator ended mid-skill, so the unfinished receipt remains unverified. No single cause can be inferred from the paired trial because both the selected actions and simulated observations varied.

On W-U02, `rua10` ended with the native reason `missed_window` after 55.9 seconds. A blocked descent was followed by four blocked raises. The elbow was at its upper stop and the second joint command saturated. Fourteen limit notices were only about 0.000000022 radians outside the float32 bound. This precision difference does not explain the much larger pose errors. The next adapter intersects precision limits and delegates constrained redistribution to the reusable RUA solver.

## Audit

```sh
python tools/check_live.py
python tools/check_live.py --qwen3
python tools/plot_lift_audit.py
python tools/inspect_lifts.py "$RUABENCH_RUN_ROOT" rua08
```

The first two commands verify separate local record indexes. The last requires the original completed, rechecked run on the evaluation machine. Exporting an episode requires the policy and driver revisions, model identifier and locally computed weight digest. The checker verifies the call model names and internal consistency of recorded steps. It cannot independently attest a remote machine’s weights or reproduce its physics.

## Other environments

* [RoboCasa365](../../bench/live/robocasa365/) has a Gym runner and separate public sensor conversion. Native success comes from the Gym wrapper. Errors are excluded from scoring.
* [RoboTwin](../../bench/live/robotwin/) has a dual-arm XPolicyLab transport adapter and an optional reset probe. Its command fields do not establish physical jaw separation.
* RoboDojo passed the local 54-task inventory check. The basic set includes 197 unique verified objects and 29 loadable USD layers. Its previous finger command cannot serve as a measured aperture. Full assets and a scored native policy integration are outstanding.

No score is assigned to imports, packet tests, asset checks or environment resets.
