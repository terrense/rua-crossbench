# XPolicyLab client checks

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
