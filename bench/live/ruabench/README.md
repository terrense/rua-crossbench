# Native RUABench development runs on Windows

Driver `96cc0a3` and later require [RUA with bounded joint allocation](https://github.com/terrense/ros2-multimodal-robot-collab/tree/65ec3f3958241ab84f31936e592a9852dd22c71e).
For earlier controls use the exact driver and RUA revisions in the
[episode records](../../../docs/qwen3/episodes/). The optional process
variable `RUA_CAPTURE_PUBLIC=1` records every tenth public observation
alongside the local session trace. Keep these images out of Git.

The entry point `bench.live.ruabench.policy:build` receives RUABench's public observation. It sends calibrated RGB-D and measured robot state through the Panda adapter to the separate RUA project's `agent_harness.manipulation.session.Session`. RUA selects actions. The adapter returns native commands and reports the model's token counters on the current worker call. The policy receives no layout files, evaluator records or scoring feedback through this interface.

These commands create local development runs. They do not upload results. The native transport is `vla` because upstream uses that transport for policy factories. The declared evaluation method kind is `agent`. The default tier is offline, using the upstream task budget. A policy finish request hands control back to the native environment until its verdict or deadline.

## Local dependencies

Use Windows x64, PowerShell, Git, Python 3.11 for the driver, and a separate Python 3.11 with Isaac Sim 5.1.0 for Kit. Run the commands from the crossbench repository root. Each environment variable below points to an existing local prerequisite except the run directory, which the driver creates.

| Variable | Local location |
|---|---|
| `RUA_HOME` | Root of the separate [RUA](https://github.com/terrense/ros2-multimodal-robot-collab) Git worktree with the public Session API |
| `RUABENCH_HOME` | Clean [RUABench](https://github.com/RLinf/RUABench/tree/136e2f3a9f2f96f3555da96b5bf4e19ed114d116) Git checkout at `136e2f3a9f2f96f3555da96b5bf4e19ed114d116` |
| `ISAACLAB_HOME` | Clean [Isaac Lab v2.3.2](https://github.com/isaac-sim/IsaacLab/tree/37ddf626871758333d6ed89cf64ad702aef127d0) Git checkout at `37ddf626871758333d6ed89cf64ad702aef127d0` |
| `RUABENCH_USD_ASSETS` | Root containing `ASSET_VERSION.json` and the public dataset subset |
| `RUABENCH_KIT_DEPS` | Isolated Kit dependency directory, or multiple directories separated by the OS path separator |
| `RUABENCH_RUN_ROOT` | Short writable path outside the source trees, defaults to `runs/ruabench` under the working directory |

Keep the RUA source tree free of private settings. The driver snapshots tracked files plus all new files visible to Git, records the worktree revision and hashes, and loads the complete copied project. It separately snapshots the crossbench policy and Panda adapter. The checkpoint identifies the actual source, adapter, model settings, and local visual encoder hashes. It cannot attest to weights served by a separate HTTP process. Retain that server's model digest and startup configuration independently.

The driver Python needs the dependencies in the pinned upstream project's `pyproject.toml`. The following example uses an isolated environment and stages build inputs outside the clean checkouts. Assign `$kit` to the Kit Python executable, `$clip` to the verified local RUA visual encoder directory and `$stage` to a new local staging directory. Use one target directory for `RUABENCH_KIT_DEPS` during setup.

```powershell
New-Item -ItemType Directory -Path $stage
uv venv --python 3.11 "$stage/driver"
$cpu = "$stage/driver/Scripts/python.exe"
uv pip install --python $cpu --requirements "$env:RUABENCH_HOME/pyproject.toml"
Copy-Item -LiteralPath "$env:ISAACLAB_HOME/source/isaaclab" -Destination "$stage/isaaclab" -Recurse
uv pip install --python $cpu --target $env:RUABENCH_KIT_DEPS --no-deps "$stage/isaaclab" -r bench/live/ruabench/kit-overlay.txt
```

The Kit base environment must also satisfy RUA's runtime imports. The checked combination used NumPy 1.26.0, SciPy 1.15.3, OpenCV 4.11.0, Pillow 11.3.0, requests 2.32.3, tokenizers 0.21.4 and ONNX Runtime 1.21.1 with its CPU provider. Isaac Lab's installed extension metadata is 0.54.2. No global Python installation is modified by the driver. RUA supplies the expected CLIP hashes in `agent_harness/manipulation/semantic.py`. Provide `tokenizer.json`, `vision_model_quantized.onnx`, and `text_model_quantized.onnx` separately.

## Public assets

`assets.lock.json` contains filenames and SHA-256 hashes from [the pinned dataset](https://huggingface.co/datasets/RLinf/RUABench/tree/8a20b85ab5f0bf491f92fe5078cc918b5c186738/asset). Respect its upstream terms and third-party notices. The base subset contains 498 files, about 661 MB. Either additional task selects the shared expanded subset of 586 files, about 840 MB in total. The driver only reads local assets. To verify an existing dataset, omit `--download`. Adding the flag explicitly fetches missing public files without credentials.

```powershell
& $cpu -B -m bench.live.ruabench.fetch $env:RUABENCH_USD_ASSETS --task C-TR-01 --download
& $cpu -B -m bench.live.ruabench.fetch $env:RUABENCH_USD_ASSETS --task W-U02 --download
```

## Preflight, run and verify

Use a new name for each attempt. This example targets a local OpenAI-compatible server on port 18876. The driver accepts only an explicit IPv4 loopback endpoint. Keep the server running for the simulation. The default CPU preflight checks project snapshots, dependencies, asset hashes, the native single-agent worker factory and the official `--check-config` result. It sends no model prompt and starts no Kit session. Add `--config-only` to skip factory initialization.

```powershell
$settings = @(
    '--kit-python', $kit, '--clip-dir', $clip,
    '--model-name', 'Qwen2.5-3B-Instruct-Q4',
    '--model-url', 'http://127.0.0.1:18876/v1/chat/completions',
    '--control-horizon', '600', '--max-turns', '6',
    '--task', 'C-TR-01', '--scene', 'warehouse', '--seed', '0'
)
& $cpu -B -m bench.live.ruabench.run --name check01 @settings
& $cpu -B -m unittest bench.live.ruabench.test_live -v
```

Only proceed with GPU execution after accepting the applicable Isaac Sim license. The explicit opt-in sets `OMNI_KIT_ACCEPT_EULA=YES` only for the simulation child and its descendants.

```powershell
& $cpu -B -m bench.live.ruabench.run --name run01 @settings --execute --accept-kit-eula
& $cpu -B -m bench.live.ruabench.verify run01
```

| Seed 0, warehouse, single Panda | Native physics steps | Simulated seconds |
|---|---:|---:|
| C-TR-01 | 32,000 | 160 |
| C-TR-02 | 32,000 | 160 |
| W-U02 | 22,000 | 110 |

Use `--diagnostic-steps N` for a separately labelled short diagnostic. The control horizon limits decisions inside RUA. It does not shorten the native physics budget. The driver also accepts the native `low`, `medium` and `realtime` tiers without changing clock tolerances. Configuration support alone does not establish a valid timed score.

## Evidence and isolation

For each attempt the run root contains a separate `projects/<name>` source snapshot, `agent/<name>` policy log area and `runs/<name>` evaluator directory. The latter contains the predeclared manifest, config and driver hashes, the full compatibility diff, native files under `environment/`, and the independent `checked.json` summary after execution. Treat raw logs, copied source, paths, camera data and native artifacts as local. This is a trusted local process setup, without an OS sandbox for hostile policies.

The three Windows compatibility edits guard POSIX-only diagnostic signals and cache naming in a per-run copy. The original checkout supplies the scorer. The verifier compares artifact and source hashes, validates the original trial, recomputes the native summary and checks AT-Score when applicable. An invalid or missing native result has no local score. A certified policy failure can still have a native partial score. For a memory-constrained machine, run one simulator at a time and inspect `run.log` and `environment/renderer/worker.log` if startup stalls.

## Local offline Panda panel

`python -m bench.live.ruabench.panel --prefix p25` emits the local task,
scene and seed matrix from the pinned registry. This uses all 42 Panda
configurations in warehouse, laboratory and home with seeds 0 through 4.
It does not replay the organizers' sealed layouts. Supply each row's
`name`, `task`, `scene` and `seed` to the existing native runner with
the same frozen project, clip, model and adapter. The original subset is
insufficient for most conditions. Use `catalog_assets` to verify the full
public tree before execution.

To audit existing runs, pass `--plan PATH --runs RUN_DIRECTORY` with the
same prefix. The JSON plan includes `jobs` from the matrix plus `revision`,
`tier` (offline), `model`, `turns` and `horizon`. The auditor compares
completed native checks, project and model identities, preflight and receipt
digests and the observation budgets. It refuses mixed checkpoints and reports
a local aggregate only for a complete, balanced panel. Use the native
`verify` command for independent artifact verification.
