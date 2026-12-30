# Local Qwen3 manipulation experiments

[LIBERO Spatial, all 10 tasks](spatial.md)

At one matched initialization per task, one task passed in each ten-task sweep. The [comparison](spatial.md#paired-retest) includes independent post-run contact checks for all 20 trials. Four selected follow-up trials are reported separately. See the [moving-object check](spatial.md#moving-object-check-on-ruabench) for measured wrist and entity displacement.

[Episode index](episodes.csv) · [Native summaries](episodes/) · [Lift audit](lift-audit.json) · [Earlier Qwen2.5 series](../live-rua/README.md)

These are local development runs. No submission, hosted evaluation or aggregate leaderboard estimate is implied. The trial unit is one task, initial condition, policy revision and execution mode. A repeated seed across revisions is a paired diagnostic, not additional coverage.

## Earlier paired retests

[Matched outcomes, contact checks and failures](retest.md) · [Full RUA change set](https://github.com/terrense/ros2-multimodal-robot-collab/pull/15)

LIBERO spatial 0, trial 0 first reached native success in this series after 130 control ticks on revision `c3ebe9f`. A second task and a different initialization both failed on that revision. Read the retest table for the additional conditions and revisions. The episode index covers both series.

## Initial paired development runs

These 24 episodes cover two RUABench conditions, two LIBERO conditions and three robosuite initializations. Columns change the RUA revision. A dash means no run. Entries for Lift give the tick of native success in seed order. Other cells report the native score or success flag.

| Environment and condition | 5d0ddc4 | e0f7d9c | 3b83939 | e385795 | 65ec3f3 | 7fdaf06 |
| --- | --- | --- | --- | --- | --- | --- |
| RUABench C-TR-01, seed 0 | [0/100](episodes/rua07.json) | [0/100](episodes/rua08.json) | — | [0/100](episodes/rua11.json) | — | [0/100](episodes/rua13.json) |
| RUABench W-U02, seed 0 | — | — | [0/100](episodes/rua10.json) | — | [0/100](episodes/rua12.json) | — |
| LIBERO spatial 0, trial 0 | [fail](episodes/lib09.json) | — | [fail](episodes/lib10.json) | — | [fail](episodes/lib11.json) | [fail](episodes/lib14.json) |
| LIBERO spatial 1, trial 0 | [fail](episodes/lib12.json) | — | — | — | [fail](episodes/lib13.json) | [fail](episodes/lib15.json) |
| robosuite Lift, seed 0 or seeds 0/1/2 | [54](episodes/suite10.json) / [51](episodes/suite14.json) / [50](episodes/suite16.json) | — | [54](episodes/suite11.json) | [54](episodes/suite12.json) | [54](episodes/suite13.json) / [51](episodes/suite15.json) / [50](episodes/suite17.json) | [54](episodes/suite18.json) / [51](episodes/suite19.json) / [50](episodes/suite20.json) |

The paired rows show no general performance gain. Fixed seeds, a six-decision limit and different drivers restrict what can be inferred. Some changes affect only calibrated depth or joint-space execution. RGB-only environments do not exercise those paths.

## System under test

The full RUA Session owns the planner, comparison, memory, CLIP grounding, actuator loop and stop decisions. The evaluation driver provides sensor and control conversion. Trials through `e385795` use driver [875dc9f](https://github.com/terrense/rua-crossbench/tree/875dc9f8a5e58bd3864813b02609e7ea997ffa5b). Driver [96cc0a3](https://github.com/terrense/rua-crossbench/tree/96cc0a35882e4a84cfe2059e5aaf1c0cfd4ffbc2) connects the new RUA joint allocator to the Panda. The optional `RUA_CAPTURE_PUBLIC=1` samples registered camera and proprioception data every ten calls for local debugging. Calibration and images remain local. Neither the judge nor post-run analysis supplies data to the policy.

| RUA revision | Change |
| --- | --- |
| [5d0ddc4](https://github.com/terrense/ros2-multimodal-robot-collab/tree/5d0ddc47e14b842f0877ab36abbbee5a57bb695d) | Merged main, new model baseline |
| [e0f7d9c](https://github.com/terrense/ros2-multimodal-robot-collab/tree/e0f7d9cbdeb65519a167dc20d7f1becb4ded91d7) | Separate gap loss during lift from empty closure in recovery. Exclude distinct receiving regions |
| [3b83939](https://github.com/terrense/ros2-multimodal-robot-collab/tree/3b83939f2c8393f401c844628d7a1a6d2ece8f85) | Track selected depth contacts during approach. Expand conflict checks when only a receiving region is matched |
| [e385795](https://github.com/terrense/ros2-multimodal-robot-collab/tree/e385795d23fd0c2571f9e89fa16006b677bd901c) | Check finger clearance and interrupt repeated free moves when the observed aperture is shrinking |
| [65ec3f3](https://github.com/terrense/ros2-multimodal-robot-collab/tree/65ec3f3958241ab84f31936e592a9852dd22c71e) | Allocate corrections within the available joint and command-rate window |
| [7fdaf06](https://github.com/terrense/ros2-multimodal-robot-collab/tree/7fdaf065c2ce19ad1581f8ef7e08db274523c50b) | Recheck jaw settling before launch, distinguish uncertain transport retention and include XY tolerance in the proposal bounds |
| [efc66ab](https://github.com/terrense/ros2-multimodal-robot-collab/tree/efc66abe58faf133dad939f0ccd83ff74db3ca83) | Withhold unsupported silhouette substitutes after an obstructed depth pinch. Offline observation checks only |

### Local model

[Qwen3-1.7B](https://huggingface.co/Qwen/Qwen3-1.7B/tree/70d244cc86ccca08cf5af4e1e306ecf908b1ad5e) served on the CPU through llama.cpp, reasoning disabled. The two local BF16 source shards were checked against their cached metadata. We used gguf 0.17.1 to pack Q8_0 matrices and float32 norms with the supplied tokenizer and chat template. Both copies of the tied embedding table had identical hashes. The resulting file is specific to this conversion. Its SHA-256 is `0fad595ab9c88f3e99395ba9ef904266aa375b3e098357d7ff366e0f187105e1`. Model files are excluded from Git.

```sh
llama-server -m "$GGUF" --device none -ngl 0 -t 5 -tb 6 -c 8192 -np 1 \
  --host 127.0.0.1 --port 18876 --alias Qwen3-1.7B-Q8_0 --no-webui --reasoning off
export RUA_MODEL_URL=http://127.0.0.1:18876/v1/chat/completions
export RUA_MODEL_NAME=Qwen3-1.7B-Q8_0
export RUA_MAX_TURNS=6
```

The Linux clients used a loopback relay to that same Windows service. Use the [live runner conventions](../../bench/live/) for CLIP and per-episode directories. The RUABench driver takes the model name and URL as command-line arguments. The first RoboCasa365 arm run follows the registered 450-tick horizon and the same six-decision limit. The standard local protocol allows six high-level choices (ten for the separate lib20 budget diagnostic), a 600-tick control ceiling on RUABench and LIBERO, and 200 ticks on robosuite. The full native RUABench clock runs independently after the policy stops. Native token coverage is reported as recorded and can be partial.

## Failure analysis

![Measured hand rise, maximum centre rise and aperture change](lift-audit.svg)

In the earlier [rua06](../live-rua/episodes/rua06.json), both wrist views at closure show opposite handles on the receiving basket. The hand rose 47 and 54 mm. Among ten logged entity centres, the largest simultaneous upward excursions were 0.15 and 0.00 mm respectively. The aperture collapsed from 34 or 33 mm to 4 mm. A stable gap at closure alone therefore overstates picking performance. The offline calculation bounds upward translation among logged centres only. It cannot identify contact forces or rule out rotation.

The Qwen3 baseline `rua07` and first revision `rua08` both scored zero on the same C-TR-01 condition. The first guard never activated on the latter run. The receiving region was frequently identified while the subject was uncertain. Its fifth action again lost aperture after 55 mm of hand travel with zero observed centre rise. No improvement is established.

Run `rua09` was interrupted after the policy returned and before the simulator completed its native clock. It has **no score** and is excluded from the index. Its public depth samples show a cap moving about 45 mm in 40 ticks. The tracker measured about 1.1 mm/tick. One descent hit the 95 mm tracking bound. A subsequent approach was obstructed. A wrist view showed adjacent geometry on one side of the jaw. The new finger-strip check on these saved frames flags ticks 160–220 at ten-tick intervals, while 110 and 140 remain clear of this signal. This is retrospective diagnostic evidence.

### RUABench follow-up

The finger obstruction check stopped the final transit of `rua11`. It did not produce a lift. On W-U02 both `rua10` and `rua12` missed the native window after 55.9 seconds. In the first run a blocked descent was followed by four blocked raises. The elbow was at its upper stop. Fourteen joint-limit notices were within about 2.2e-8 radians of the float32 boundary. The updated driver intersects precision limits and uses the bounded RUA allocator. Notices fell to zero, but control steps rose from 158 to 324. Five phases timed out and the last transit was blocked. The two changes are coupled and the tiny bound difference does not explain the pose errors.

In `rua13` the language query identified both roles. The fifth choice followed an obstructed transit. At proposal time both visual matches were uncertain. The wrist observation at tick 240 showed a handle of the receiving container between the fingers. Aperture had plateaued at 33 mm, then fell to 2 mm as the hand rose 49 mm. Maximum rise among the 10 logged entity centres was 0.00 mm.

A follow-up check held the language roles distinct and the subject unresolved on four saved public frames. The new veto removed zero of seven grasp proposals at each of ticks 100 and 150. It removed nine of nine at 160 and six of six at 170, including the handle pinch. This can defer a valid grasp if another region is obstructed. These four checks were offline. The [native follow-up](retest.md) evaluates the merged guard, with no isolated attribution to the veto.

### LIBERO contact replay

Each [contact replay](../../tools/audit_libero_contacts.py) runs after the episode with the original controls, simulator initialization and native termination checks. Six measured motion endpoints per replay matched recorded positions and apertures within 1 mm. Bilateral means both fingers contacted the same movable body seen at closure. The counts include closure. The rise column is the greatest vertical excursion of any body touched at closure. These measurements cannot identify the requested object.

| Trace and action | Hand rise (mm) | Maximum body rise (mm) | Bilateral samples | Contact at lift end |
| --- | ---: | ---: | ---: | --- |
| [lib09](lib09-contacts.json) / 1 | 42.19 | 3.6 | 1 / 5 | no |
| [lib09](lib09-contacts.json) / 3 | 195.57 | 193.01 | 18 / 18 | yes |
| [lib11](lib11-contacts.json) / 1 | 42.19 | 3.6 | 1 / 5 | no |
| [lib11](lib11-contacts.json) / 6 | 193.41 | 191.99 | 18 / 18 | yes |
| [lib14](lib14-contacts.json) / 1 | 15.66 | 3.78 | 2 / 3 | yes |

The first launch in `lib09` lost bilateral contact almost immediately. Its third grasp retained contact through the lift. After another 33 control ticks the aperture guard fired at 5 mm while both fingers still touched the same body, which remained 186.93 mm above its initial position. A threshold crossing can therefore coexist with retention. In `lib11` the last decision lifted a body but left no decision for placement. Neither trial achieved the task.

The last three baseline closing samples were 29, 25 and 22 mm. In `lib14`, five extra ticks reduced this to 7 mm, and the guard fired at 5 mm after two lift ticks. Contact was bilateral at closure and again at stop, but was interrupted in between. A hand rise of 15.66 mm produced only 3.78 mm of body rise. This short, inconsistent motion establishes neither a stable pickup nor a complete drop. Five subsequent descents were blocked. Delaying launch alone did not solve the task.

On spatial task 1, `lib12` and `lib13` each spent four decisions on out-of-bounds guards after closure drift took the hand outside the lateral workspace. The next revision checks the full proposed XY tolerance disk. The repeat [lib15](episodes/lib15.json) recorded 0 out-of-bounds receipts over 6 choices. It still failed with five blocked descents and one interrupted launch. Control use increased from 120 to 388 ticks.

On robosuite, native success can terminate a skill before the next observation. The unfinished receipt remains unverified. Repeated seed 0 did not expand coverage.
