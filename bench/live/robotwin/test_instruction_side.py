"""Bind the active manipulator before the first camera measurement only."""

from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from .policy import InstructionPolicy
from .test_policy import bridge, packet


def test_instruction_is_bound_once_and_cleared_at_reset():
    session = SimpleNamespace(step=lambda s: np.zeros(7), close=Mock(), log=Mock())
    select = Mock(return_value="left")
    policy = InstructionPolicy(
        select=select,
        alternative=bridge("left"),
        bridge=bridge("right"),
        robot="Aloha",
        session_factory=lambda **kwargs: session,
        configure_public=lambda **kwargs: None,
        horizon=5,
    )
    obs = dict(packet(), instruction="Pick using the left arm.")
    policy.step(obs)
    assert policy.bridge.side == "left"
    assert session.log.call_args.kwargs["active_arm"] == "left"
    policy.get_action(obs)
    select.assert_called_once_with(obs["instruction"])
    with pytest.raises(ValueError, match="changed instruction"):
        policy.step(dict(obs, instruction="Swap arms."))
    policy.reset()
    assert policy.bridge.side == "right"
    select.return_value = None
    policy.step(dict(obs, instruction="Lift the item"))
    assert policy.bridge.side == "right"
    policy.close()
