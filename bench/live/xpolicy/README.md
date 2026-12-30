# XPolicyLab client checks

## Local RUA endpoint

Run one endpoint per evaluator. Place CrossBench, the full RUA root, and the matching upstream XPolicyLab checkout on the policy process's Python path. Configure RUA_RUN_DIR for a fresh local run, RUA_CLIP_DIR for the local encoder, and RUA_MODEL_URL and RUA_MODEL_NAME for the running local model. Use a separate process for the simulator.

```sh
python -m bench.live.xpolicy.server --platform robodojo --root "$ROBODOJO_ROOT" --side left --horizon 500 --port 19274 --allow-rgb-estimate
python -m bench.live.xpolicy.server --platform robotwin --root "$ROBOTWIN_ROOT" --side right --horizon 500 --port 19275 --allow-rgb-estimate
```

Each server listens only on loopback. Choose the arm explicitly. The Session controls **one arm at a time**. Every response includes the other arm's observed end-effector pose and previous gripper drive. Both poses are checked against a conservative geometric bound. This does not certify IK feasibility or collision avoidance. These endpoints cannot perform independent simultaneous bimanual actions.

The default refuses commands because neither public state includes measured jaw separation. The experimental flag accepts supported RGB estimates. Missing evidence on either jaw stops that episode before dispatch. Commands, refusals and transport boundaries go to commands.jsonl. A server response is not evidence of a simulator step or score.

RoboTwin requires absolute ee action mode. Its official client splits update_obs and get_action. RoboDojo uses the native single-environment get_action call with an observation. Place a copy of bench/live/robodojo/deploy.py at XPolicyLab/policy/RUA_X5/deploy.py in a disposable evaluation checkout with CrossBench on the simulator's Python path. Select RUA_X5 as policy_name. Keep the policy process on the original static assets, including the X5 mesh directory.

[RoboTwin](https://github.com/RoboTwin-Platform/RoboTwin/tree/11702113eb0ef07d57222e2de88770d020b925c5) and
[RoboDojo](https://github.com/RoboDojo-Benchmark/RoboDojo/tree/c178b386181aba4caeed02c4b64d7df7d8401a38)
pin the same [XPolicyLab revision](https://github.com/XPolicyLab/XPolicyLab/tree/e17e8b0934d193374a1aa16d90c9f0c64ca46d2e).
The CPU checks exercise that client's call ordering, reset behavior, RGB serialization,
invalid payload rejection and single-arm and dual-arm state formats. Network calls
are mocked. These tests produce no policy evaluation or benchmark score.

Run from the CrossBench root on Linux with a fresh Python 3.10 environment.
Keep the upstream checkout in a sibling directory.

```sh
git clone --filter=blob:none --no-checkout https://github.com/XPolicyLab/XPolicyLab.git ../XPolicyLab
git -C ../XPolicyLab sparse-checkout set client_server utils tests
git -C ../XPolicyLab checkout --detach e17e8b0934d193374a1aa16d90c9f0c64ca46d2e
python -m pip install -r bench/live/xpolicy/requirements.txt
export PYTHONPATH=..:../XPolicyLab:../XPolicyLab/tests
python -m bench.live.xpolicy.check
python -m unittest test_ws_sessions.ReplayTests
```

The last command runs upstream's in-memory replay tests. Neither command needs
simulator assets, model weights, a GPU or a running server. Client steps count
action requests. A physical evaluation must count the applied controls separately.
