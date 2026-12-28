"""Public observer and disposable policy client.

Imported as bench.guest on the host ONLY for deterministic memory reconstruction.
The two policies receive the same package. Neither can call a model directly.
"""
import json
import sys
import time
import uuid
from pathlib import Path

MAX_LINE = 262144


def _readings(frame):
    data = frame["data"]
    xyz = data.get("xyz_mm")
    opening = data.get("opening_mm")
    if not (isinstance(xyz, list) and len(xyz) == 3 and all(type(v) is int for v in xyz)):
        xyz = None
    return {"xyz_mm": xyz, "opening_mm": opening if type(opening) is int else None}


def memory(history, view):
    """Reconstruct only measured pairs. Silence or missing data never implies success.

    history is the complete sequence of prior public {frame, action} pairs for
    this episode. view is the latest public frame. The final after-reading is
    taken from view. The raw image digests do not enter the motion comparison.
    """
    experience = []
    recent = []
    for i, record in enumerate(history):
        frame = record["frame"]
        following = history[i + 1]["frame"] if i + 1 < len(history) else view
        if frame["seq"] != i or following["seq"] != i + 1:
            raise ValueError("nonconsecutive observations")
        before = _readings(frame)
        after = _readings(following)
        experience.append(dict(seq=i, action=record["action"], before=before, after=after))
        if i < len(history) - 2:
            continue
        a, b = before["xyz_mm"], after["xyz_mm"]
        c, d = before["opening_mm"], after["opening_mm"]
        xyz = None if a is None or b is None else [y - x for x, y in zip(a, b)]
        opening = None if c is None or d is None else d - c
        unchanged = None if xyz is None or opening is None else not any(xyz) and opening == 0
        recent.append(dict(seq=i, delta_xyz_mm=xyz, delta_opening_mm=opening, unchanged=unchanged))
    return dict(experience=experience, recent=recent)


def _canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def send(obj):
    print(_canonical(obj), flush=True)


class End(Exception):
    """Normal termination from the broker, without an outcome or success flag."""


def receive():
    def unique(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError("duplicate key")
        return obj

    def refused(_):
        raise ValueError("invalid numeric type")

    line = sys.stdin.buffer.readline(MAX_LINE + 1)
    if not line.endswith(b"\n") or len(line) > MAX_LINE:
        raise ValueError("invalid frame")
    msg = json.loads(line, object_pairs_hook=unique, parse_constant=refused, parse_float=refused)
    if not isinstance(msg, dict):
        raise ValueError("object required")
    if set(msg) == {"end"} and msg["end"] is True:
        raise End
    return msg


def next_frame(seq, budget):
    msg = receive()
    if (seq >= budget or set(msg) != {"seq", "data"} or type(msg["seq"]) is not int
            or msg["seq"] != seq or type(msg["data"]) is not dict):
        raise ValueError("unexpected observation")
    return msg


def ask(payload):
    from protocol import interpret
    send(dict(op="ask", **payload))
    reply = receive()
    if set(reply) != {"raw"} or type(reply["raw"]) is not str:
        raise ValueError("unexpected model reply")
    return interpret(reply["raw"])


def bare(budget):
    history = []
    for seq in range(budget + 1):
        frame = next_frame(seq, budget)
        action = ask(dict(view=frame, history=history))
        send(dict(op="act", action=action))
        history = (history + [dict(frame=frame, action=action)])[-2:]


class BrokerBackend:
    """An action receipt confirms the local send only. No privileged feedback."""

    def __init__(self, budget):
        from agent_harness.runtime import SnapshotBuilder
        self.builder = SnapshotBuilder(sensor_id="public", calibration_version="1",
                                       frame_id="map", clock=time.monotonic)
        self.budget = budget
        self.history = []
        self.current = None
        self.pending = None

    def payload(self):
        if 'hand_pixels' in self.current['data']:
            from reason import public
            return public(self.history,self.current,True)
        return dict(view=self.current, history=self.history[-2:],
                    memory=memory(self.history, self.current))

    def observe(self):
        if self.pending is not None:
            raise RuntimeError("uncommitted decision")
        seq = len(self.history)
        self.current = next_frame(seq, self.budget)
        return self.builder.build(self.payload(), state_version=seq)

    def chat(self, prompt, **kwargs):
        payload = json.loads(prompt)["view"]["payload"]
        # Internal receipt, command IDs, local timestamps and harness state stay local.
        payload.pop("receipt", None)
        if _canonical(payload) != _canonical(self.payload()):
            raise ValueError("invalid policy view")
        self.options = None
        if 'hand_pixels' in self.current['data']:
            from reason import deliberate
            def transact(stage,data):
                send(dict(op=stage,**data))
                reply=receive()
                if set(reply)!={"raw"} or type(reply["raw"])!=str:raise ValueError("invalid answer")
                return reply["raw"]
            self.pending,self.options=deliberate(payload,self.history,self.current,transact)
        else:
            self.pending = ask(payload)
        return _canonical(dict(capability="robot." + self.pending["skill"],
                               arguments=self.pending["args"]))

    def execute(self, request):
        from agent_harness.contracts import ExecutionReceipt, ExecutionStatus
        action = dict(skill=request.capability.removeprefix("robot."), args=request.arguments)
        if _canonical(action) != _canonical(self.pending):
            raise ValueError("action mismatch")
        send(dict(op="act", action=action))
        entry=dict(frame=self.current, action=action)
        if self.options is not None:entry["options"]=self.options
        self.history.append(entry)
        self.pending = None
        return ExecutionReceipt(episode_id=request.episode_id, command_id=request.command_id,
                                execution_status=ExecutionStatus.COMPLETED, call_ok=True,
                                physical_effect_verified=None, result={"sent": True},
                                resource_key=request.resource_key)

    def close(self):
        pass


def rua(budget):
    from agent_harness.agent import Budgets, ClosedLoop, hosted_model
    from agent_harness.agent.conditions import LOOP_RECEIPTS_RECOVERY
    from agent_harness.agent.policies import HostedModelPolicy
    from agent_harness.contracts import CapabilityDescriptor, CapabilityRegistry
    from agent_harness.runtime import ExecutionLedger, ToolClient
    from protocol import SKILLS

    backend = BrokerBackend(budget)
    # Only the transport is redirected. HostedModelPolicy still parses the
    # normalized answer and validates it against the registered capabilities.
    hosted_model.chat = backend.chat
    capabilities = ["robot." + name for name in SKILLS]
    registry = CapabilityRegistry(
        CapabilityDescriptor(name=name, resource_key="robot", available_in=frozenset({"l1"}),
                             risk="simulation", mutates_world=True, timeout_s=30.)
        for name in capabilities
    )
    ledger = ExecutionLedger(Path("/tmp/local.sqlite"))
    client = ToolClient(backend, registry, platform="l1", max_workers=1, ledger=ledger)
    try:
        policy = HostedModelPolicy(capabilities, provider="deepseek",
                                   system_prompt="Use the public observation broker.")
        loop = ClosedLoop(policy=policy, registry=registry, client=client,
                          observe=backend.observe, episode_id=uuid.uuid4().hex,
                          platform="l1", condition=LOOP_RECEIPTS_RECOVERY,
                          budgets=Budgets(max_turns=budget), now=time.monotonic, wait_poll_s=.001)
        send({"listening": True})
        loop.run()
        # Both clients normally end on the explicit end message, even at budget.
        raise RuntimeError("RUA terminated before broker")
    finally:
        client.shutdown()
        ledger.close()


def main():
    try:
        hello = receive()
        if (set(hello) != {"policy", "budget"} or hello["policy"] not in ("bare", "rua")
                or type(hello["budget"]) is not int or hello["budget"] <= 0):
            raise ValueError("invalid policy config")
        if hello["policy"] == "bare":
            send({"listening": True})
            bare(hello["budget"])
        else:
            rua(hello["budget"])
    except End:
        return
