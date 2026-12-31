"""A single RUA Session origin for the two public XPolicyLab transports."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import numpy as np


def guard_pose(pose, origin, reach):
    p = np.asarray(pose)
    if p.shape != (7,) or p.dtype.kind not in "fiu" or not np.isfinite(p).all():
        raise ValueError("invalid absolute target")
    if abs(np.linalg.norm(p[3:]) - 1) > 1e-4:
        raise ValueError("nonunit quaternion")
    if not np.linalg.norm(p[:3] - origin) <= reach + 1e-5:
        raise ValueError("pose outside the robot link-length bound")


class SessionPolicy:
    """One explicit active arm. Never substitute a gripper target for feedback."""

    def __init__(self, *, bridge, robot, session_factory, configure_public, horizon):
        if type(horizon) is not int or horizon <= 0:
            raise ValueError("positive control budget required")
        self.bridge = bridge
        self.robot = robot
        self.rig = bridge.rig
        self.session_factory = session_factory
        self.configure_public = configure_public
        self.horizon = horizon
        self.closed = True
        self.reset()

    def reset(self):
        self.close()
        getattr(self.bridge, "reset_episode", self.bridge.clear)()
        self.session = None
        self.instruction = None
        self.count = 0
        self.closed = False

    def step(self, obs):
        if self.closed:
            raise RuntimeError("episode ended")
        if self.count >= self.horizon:
            self.close()
            return None
        try:
            instruction = obs["instruction"]
            if not isinstance(instruction, str) or not instruction.strip():
                raise ValueError("public instruction required")
            if self.instruction is not None and self.instruction != instruction:
                raise ValueError("changed instruction requires a new episode")
            sensors = self.bridge.observe(obs)
            self.configure_public(**self.rig.calibration())
            if self.session is None:
                self.instruction = instruction
                self.session = self.session_factory(
                    instruction=instruction, horizon=self.horizon
                )
                if hasattr(self.session, "log"):
                    self.session.log(
                        "public_adapter",
                        robot=self.robot,
                        active_arm=self.bridge.side,
                        opening_source=sensors["opening_source"],
                        measured_opening=False,
                    )
            try:
                osc = self.session.step(sensors)
            finally:
                if getattr(self.bridge, "allow_arm_selection", False):
                    self.bridge.lock_arm()
            action = None if osc is None else self.bridge.action(osc)
        except Exception:
            self.close()
            raise
        finally:
            self.bridge.frame = None
        if action is None:
            self.close()
        else:
            self.count += 1
        return action

    get_action = step

    def close(self):
        if not self.closed:
            self.closed = True
            self.bridge.clear()
            if self.session is not None:
                self.session.close()


class Endpoint:
    """Accept direct requests and split update_obs/get_action. No case metadata hooks."""

    def __init__(self, policy, audit):
        self._policy = policy
        self._lock = threading.Lock()
        self._pending = None
        self._audit = Path(audit)
        self._episode = 0
        self._ready = False

    def _record(self, event, **extra):
        with self._audit.open("a", encoding="utf-8") as stream:
            print(
                json.dumps(
                    dict(
                        event=event,
                        episode=self._episode,
                        active_arm=self._policy.bridge.side,
                        commands=self._policy.count,
                        **extra,
                    ),
                    allow_nan=False,
                ),
                file=stream,
            )

    def reset(self):
        with self._lock:
            self._pending = None
            self._policy.reset()
            self._episode += 1
            self._ready = True
            self._record("reset")

    def update_obs(self, obs):
        with self._lock:
            if not self._ready or self._pending is not None or obs is None:
                self._pending = None
                raise RuntimeError("reset or consume the pending observation first")
            self._pending = {k: obs[k] for k in ("instruction", "state", "vision")}

    def get_action(self, obs=None):
        with self._lock:
            pending, self._pending = self._pending, None
            if not self._ready or (obs is None) == (pending is None):
                raise RuntimeError("one fresh observation required")
            try:
                action = self._policy.step(pending if obs is None else obs)
                estimate = self._policy.bridge.last_estimate
                recovery = getattr(self._policy.bridge, "recovery_audit", None)
                if action is None:
                    self._ready = False
                    self._record("session_end")
                    return None
                if estimate is None and recovery is None and not getattr(
                    self._policy.bridge, "allow_unobserved_start", False
                ):
                    raise RuntimeError(
                        "missing aperture estimate outside observation mode"
                    )
                self._record(
                    "command",
                    opening_source=estimate.source
                    if estimate is not None
                    else ("occluded" if recovery is not None else "unobserved"),
                    estimated_gap_m=float(estimate.gap_m)
                    if estimate is not None
                    else None,
                    measured_opening=False,
                    **({"recovery": recovery} if recovery is not None else {}),
                )
                return action
            except Exception as error:
                self._ready = False
                self._policy.close()
                self._record("refusal", reason=type(error).__name__)
                raise

    def close(self):
        with self._lock:
            self._pending = None
            active = self._ready
            self._ready = False
            self._policy.close()
            if active:
                self._record("close")
