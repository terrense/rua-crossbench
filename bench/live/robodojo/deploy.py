"""Native XPolicyLab deploy module for the public RUA endpoint."""

from bench.live.robodojo.interface import make_native_packet


def eval_one_episode(TASK_ENV, model_client):
    if TASK_ENV.num_envs != 1:
        raise ValueError("one environment per Session required")
    try:
        for _ in range(TASK_ENV.step_lim):
            if not TASK_ENV.get_running_env_idx_list():
                break
            packet = make_native_packet(TASK_ENV.get_obs())
            command = model_client.call(func_name="get_action", obs=packet)
            if command is None:
                return
            TASK_ENV.take_action(command)
    finally:
        model_client.call(func_name="close")
