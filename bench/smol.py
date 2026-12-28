"""Optional offline LeRobot comparator. Load in an isolated policy worker ONLY.

Pinned assets under ROOT/model (lerobot/smolvla_libero) and ROOT/vlm
(HuggingFaceTB/SmolVLM2-500M-Video-Instruct, tokenizer/config only).
Requires LeRobot 0.4.4 with smolvla and transformers 4.57.6. There is no
simulator import, planner, credential, network fetch or reward channel here.
The host must drop all additional fields and isolate the worker before import.
"""
from hashlib import file_digest
from pathlib import Path

import numpy as np

REVISION = "1611e7bf8e0769ca05e39c7604fdee32a96dd82d"
VLM_REVISION = "4cde9d208e19519c36917aa170fffc7e381aa0ad"
STATS = "b0cdde6e8a6f49a8e19eefb376728e47c09d3b3cc20ce3a97c45619fe7a732d9"
HASHES = {
    "model/model.safetensors": "9a9f6413e42c0f332fccbce9a0dc796af2790f82cf002f791cdbf7e01e1afca8",
    "model/config.json": "44ad85cc2dd848a2bfa57fbc827bf28947dd0b9fe77f2676ff69c688bc259084",
    "model/policy_postprocessor.json": "3b51f092c70c710ce0213ee1b63bf51b4878ec67828dd2d67daf9ef51081a41a",
    "model/policy_preprocessor.json": "7beef33479fc22c9a45670154b3c7b909fb6d51dac3cd6db6f23376638b4ac11",
    "model/policy_postprocessor_step_0_unnormalizer_processor.safetensors": STATS,
    "model/policy_preprocessor_step_5_normalizer_processor.safetensors": STATS,
    "vlm/preprocessor_config.json": "149e315d9410368e5491455bb06e0f763426e9e56cca731c13b24404a29b6374",
    "vlm/processor_config.json": "f3ad45028447b3562b4752be0d5916d6806c1ef589091a469608dcf0faa1737c",
    "vlm/special_tokens_map.json": "2dfea2a426162316ff1567c82bc6d36d9690cd9f90455f075c77daca78b45c60",
    "vlm/added_tokens.json": "74135b8664b56088c0006f1c8e848d79a8eba003411f72ebf1dc2ee96227be3a",
    "vlm/vocab.json": "82b84012e3add4d01d12ba14442026e49b8cbbaead1f79ecf3d919784f82dc79",
    "vlm/merges.txt": "0b54e8aa4e53d5383e2e4bc635a56b43f9647f7b13832d5d9ecd8f82dac4f510",
    "vlm/config.json": "ea6bc1237e96247f6258de3e202e2e62b93d6f386dc47e7b36b5588bf3a15e17",
    "vlm/tokenizer.json": "5ece781dc8d2b2f3e2f289ca0ae50b17cfc27dd27bfe7971bb8241e0b964331a",
    "vlm/tokenizer_config.json": "8b262ec2acb7773caac7b1e59edf921671cdb4c7c815a9c714242540d3fcb531",
}


def verify(root):
    for name, expected in HASHES.items():
        with (Path(root) / name).open("rb") as fp:
            if file_digest(fp, "sha256").hexdigest() != expected:
                raise ValueError("wrong checkpoint file: " + name)


def observation(*, images, pos, quat, gripper_qpos, instruction):
    """Only named public fields. Both RGB views arrive already rotated by 180°."""
    if type(instruction) is not str or not instruction.strip() or len(images) != 2:
        raise ValueError("expected an instruction and a public RGB pair")
    if any(type(x) is not np.ndarray or x.dtype != np.uint8 or x.shape != (256,256,3) for x in images):
        raise ValueError("expected 256-square RGB8")
    p, q, g = [np.asarray(a, dtype=np.float32) for a in (pos, quat, gripper_qpos)]
    if p.shape != (3,) or q.shape != (4,) or g.shape != (2,) or not np.isfinite(np.r_[p,q,g]).all():
        raise ValueError("invalid proprioception")
    if abs(float(np.dot(q, q)) - 1.) > .001:
        raise ValueError("expected a unit XYZW quaternion")
    # Match LiberoProcessorStep._quat2axisangle. Never reconstruct the two
    # measured positions from their difference, or change quaternion sign.
    w = q[3].clip(np.float32(-1), np.float32(1))
    den = np.sqrt(max(np.float32(0), np.float32(1) - w*w))
    aa = q[:3] / den * (np.float32(2)*np.arccos(w)) if den > 1e-10 else np.zeros(3, np.float32)
    result = {"task": instruction, "observation.state": np.r_[p,aa,g]}
    for key, im in zip(("image", "image2"), images, strict=True):
        result["observation.images."+key] = np.ascontiguousarray(im.transpose(2,0,1), np.float32) / 255
    return result


class SmolVLA:
    """One fresh instance per isolated episode. Seven OSC outputs, no wrappers."""
    def __init__(self, root, *, seed=0, device="cpu"):
        root = Path(root).resolve()
        verify(root)
        import torch
        from lerobot.configs.policies import PreTrainedConfig
        from lerobot.policies.smolvla.modeling_smolvla import SmolVLAPolicy
        from lerobot.policies.smolvla import processor_smolvla  # noqa: F401 — register steps
        from lerobot.processor import PolicyProcessorPipeline
        from lerobot.processor.converters import (
            batch_to_transition, transition_to_batch,
            policy_action_to_transition, transition_to_policy_action,
        )

        model, vlm = str(root / "model"), str(root / "vlm")
        cfg = PreTrainedConfig.from_pretrained(model, local_files_only=True)
        cfg.device, cfg.vlm_model_name = device, vlm
        # No separate base checkpoint or random fallback. Require a full
        # exact state dict, including the fine-tuned vision/language backbone.
        cfg.load_vlm_weights = False
        self.policy = SmolVLAPolicy.from_pretrained(
            model, config=cfg, local_files_only=True, strict=True
        )
        self.pre = PolicyProcessorPipeline.from_pretrained(
            pretrained_model_name_or_path=model, config_filename="policy_preprocessor.json",
            to_transition=batch_to_transition, to_output=transition_to_batch,
            overrides={
                "device_processor": {"device":device},
                "tokenizer_processor": {"tokenizer_name":vlm},
            }
        )
        self.post = PolicyProcessorPipeline.from_pretrained(
            pretrained_model_name_or_path=model, config_filename="policy_postprocessor.json",
            to_transition=policy_action_to_transition, to_output=transition_to_policy_action,
        )
        self.policy.eval()
        self.policy.reset()
        torch.manual_seed(seed)

    def act(self, **public):
        import torch
        batch = {k: torch.from_numpy(v) if isinstance(v, np.ndarray) else v
                 for k, v in observation(**public).items()}
        with torch.inference_mode():
            action = self.post(self.policy.select_action(self.pre(batch)))
        if tuple(action.shape) != (1,7) or not torch.isfinite(action).all():
            raise ValueError("invalid action from SmolVLA")
        return action[0].detach().cpu().numpy().copy()
