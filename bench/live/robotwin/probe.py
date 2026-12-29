"""Optional local reset and command transport check. No policy and no score."""

import argparse
import json
import os
from pathlib import Path

from .interface import native_control, observe_native


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", required=True)
    parser.add_argument("--instruction", required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--apply-hold", action="store_true")
    opts = parser.parse_args(argv)
    if (
        not opts.task.isidentifier()
        or not opts.instruction.strip()
        or not 0 <= opts.seed < 2**32
    ):
        parser.error("invalid environment, public instruction or seed")
    root = Path(os.environ["ROBOTWIN_ROOT"]).resolve(strict=True)
    os.chdir(root)
    from scripts import eval_policy_xpolicylab as evaluator

    if Path(evaluator.__file__).resolve().parent != root / "scripts":
        raise RuntimeError("RoboTwin import path mismatch")
    config, embodiment = evaluator.load_task_args(
        {
            "task_name": opts.task,
            "policy_name": "transport_probe",
            "task_config": "demo_clean",
        }
    )
    config.update(eval_mode=True, eval_video_log=False)
    env = evaluator.class_decorator(opts.task)
    try:
        env.setup_demo(now_ep_num=0, seed=opts.seed, is_test=True, **config)
        env.set_instruction(instruction=opts.instruction)
        item = observe_native(env.get_obs(), instruction=opts.instruction)
        vector, kind = native_control(
            item,
            mode="joint",
            left=item.left.joint_command,
            left_grip=item.left.gripper_command,
            right=item.right.joint_command,
            right_grip=item.right.gripper_command,
        )
        if opts.apply_hold:
            before = env.take_action_cnt
            env.take_action(vector, action_type=kind)
            if env.take_action_cnt != before + 1:
                raise RuntimeError("native evaluator did not consume the command")
            item = observe_native(env.get_obs(), instruction=opts.instruction)
        print(
            json.dumps(
                {
                    "scope": "local_transport_probe",
                    "embodiment": embodiment,
                    "control_width": int(vector.size),
                    "camera_shapes": [
                        view.rgb.shape
                        for view in (item.head, item.left_wrist, item.right_wrist)
                    ],
                    "hold_command_consumed": opts.apply_hold,
                }
            )
        )
    finally:
        evaluator.safe_close_env(env)


if __name__ == "__main__":
    main()
