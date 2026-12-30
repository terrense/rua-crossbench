"""One callable per episode for a local XPolicyLab server with an injected RUA Session."""

from .interface import Bridge


class Policy:
    """Wrap Session without giving the planner access to the environment or scorer."""

    def __init__(
        self,
        *,
        rig,
        side,
        session_factory,
        configure_public,
        horizon,
        estimator=None,
        allow_rgb_estimate=False,
    ):
        if type(horizon) is not int or horizon <= 0:
            raise ValueError("positive control budget required")
        self.rig = rig
        self.session_factory = session_factory
        self.configure_public = configure_public
        self.horizon = horizon
        self.bridge = Bridge(
            rig, side, estimator=estimator, allow_rgb_estimate=allow_rgb_estimate
        )
        self.session = None
        self.instruction = None
        self.closed = False
        self.count = 0

    def reset(self):
        self.close()
        self.bridge.clear()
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
            # XPolicyLab may switch worker threads across requests.
            self.configure_public(**self.rig.calibration())
            sensors = self.bridge.observe(obs)
            if self.session is None:
                self.instruction = instruction
                self.session = self.session_factory(
                    instruction=instruction, horizon=self.horizon
                )
                if hasattr(self.session, "log"):
                    self.session.log(
                        "public_adapter",
                        robot="X5",
                        active_arm=self.bridge.side,
                        opening_source=sensors["opening_source"],
                        measured_opening=False,
                    )
            osc = self.session.step(sensors)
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


def make_rua_policy(
    *, root, side, horizon, allow_rgb_estimate=False, **session_options
):
    """Bind the original Session in the policy environment without importing Kit."""
    from functools import partial

    from agent_harness.manipulation.rig import configure_public
    from agent_harness.manipulation.session import Session

    from .aperture import Aperture
    from .interface import X5Rig

    rig = X5Rig(root)
    return Policy(
        rig=rig,
        side=side,
        session_factory=partial(Session, **session_options),
        configure_public=configure_public,
        horizon=horizon,
        estimator=Aperture(rig) if allow_rgb_estimate else None,
        allow_rgb_estimate=allow_rgb_estimate,
    )
