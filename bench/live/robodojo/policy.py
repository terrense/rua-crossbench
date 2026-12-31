"""One callable per episode for a local XPolicyLab server with an injected RUA Session."""

from bench.live.xpolicy.bridge import SessionPolicy

from .interface import Bridge


class Policy(SessionPolicy):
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
        allow_arm_selection=False,
    ):
        super().__init__(
            bridge=Bridge(
                rig,
                side,
                estimator=estimator,
                allow_rgb_estimate=allow_rgb_estimate,
                allow_arm_selection=allow_arm_selection,
            ),
            robot="X5",
            session_factory=session_factory,
            configure_public=configure_public,
            horizon=horizon,
        )


def make_rua_policy(
    *,
    root,
    side,
    horizon,
    allow_rgb_estimate=False,
    allow_arm_selection=False,
    **session_options,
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
        allow_arm_selection=allow_arm_selection,
    )
