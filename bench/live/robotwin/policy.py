"""A public RGB and end-effector bridge for the ALOHA AgileX embodiment."""

from pathlib import Path
from xml.etree import ElementTree as ET

import cv2
import numpy as np
import yaml
from scipy.spatial.transform import Rotation

from bench.live.xpolicy.bridge import SessionPolicy, guard_pose

from .interface import command, observe

SIDES = ("left", "right")
WORK = np.array([[0.0, -1, 0], [1, 0, 0], [0, 0, 1]])
TCP = np.array([[0.0, 0, 1], [0, 1, 0], [-1, 0, 0]])
GL_FROM_CV = np.diag([1.0, -1, -1])
LINK_FROM_GL = np.array([[0.0, 0, -1], [-1, 0, 0], [0, 1, 0]])
TIP = np.array([0.12, 0.0, 0.0])


def rot(q):
    return Rotation.from_quat(np.roll(q, -1)).as_matrix()


def quat(m):
    return np.roll(Rotation.from_matrix(m).as_quat(), 1)


def camera(view):
    k, e = view.intrinsic, view.camera_from_world
    if k is None or e is None:
        raise ValueError("public camera matrices required")
    r = e[:3, :3]
    if not np.allclose(r @ r.T, np.eye(3), atol=1e-4) or np.linalg.det(r) < 0:
        raise ValueError("invalid camera rotation")
    if not np.allclose(k[2], [0, 0, 1]) or not np.isclose(k[0, 1], 0):
        raise ValueError("pinhole calibration required")
    if e.shape == (4, 4) and not np.allclose(e[3], [0, 0, 0, 1]):
        raise ValueError("invalid camera transform")
    return -r.T @ e[:3, 3], r.T @ GL_FROM_CV


def square(view, span):
    k = view.intrinsic
    uv = (0.5 - (np.arange(256) + 0.5) / 256) * span
    maps = np.meshgrid(k[0, 2] + uv * k[0, 0], k[1, 2] - uv * k[1, 1])
    return cv2.remap(
        view.rgb,
        *(m.astype("f") for m in maps),
        cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(192, 192, 192),
    )


def numbers(el, attr):
    a = np.fromstring(el.get(attr, "0 0 0"), sep=" ")
    if a.shape != (3,) or not np.isfinite(a).all():
        raise ValueError("bad robot transform")
    return a


class AlohaRig:
    """Static limits come from the published embodiment. Cameras are public telemetry."""

    tcp_offset = TIP
    pad_tcp = None

    def __init__(self, root, *, use_pad_tcp=False):
        if type(use_pad_tcp) is not bool:
            raise ValueError("explicit boolean required for pad calibration")
        folder = Path(root) / "assets/embodiments/aloha-agilex"
        cfg = yaml.safe_load((folder / "config.yml").read_bytes())
        path = (folder / cfg["urdf_path"]).resolve()
        if (
            not path.is_relative_to(folder.resolve())
            or not cfg["dual_arm"]
            or cfg["gripper_bias"] != 0.12
        ):
            raise ValueError("unsupported embodiment")
        self.urdf = ET.parse(path).getroot()
        self.folder = path.parent
        self.base = np.array(cfg["robot_pose"][0][:3], dtype=float)
        self.mounts = {}
        self.reach = {}
        self.jaws = {}
        parents = {
            j.find("child").get("link"): j
            for j in self.urdf.findall("joint")
            if j.find("child") is not None
        }
        for i, side in enumerate(SIDES):
            joint = parents[side + "_camera"]
            origin = joint.find("origin")
            if joint.get("type") != "fixed":
                raise ValueError("fixed camera required")
            self.mounts[side] = (
                numbers(origin, "xyz"),
                Rotation.from_euler("xyz", numbers(origin, "rpy")).as_matrix()
                @ LINK_FROM_GL,
            )
            link = joint.find("parent").get("link")
            radius = 0.0
            seen = set()
            while link in parents:
                if link in seen:
                    raise ValueError("cyclic robot description")
                seen.add(link)
                parent = parents[link]
                if parent.find("origin") is not None:
                    radius += np.linalg.norm(numbers(parent.find("origin"), "xyz"))
                link = parent.find("parent").get("link")
            self.reach[side] = radius
            g = cfg["gripper_name"][i]
            self.jaws[side] = (g["base"], g["mimic"][0][0])
        self.origin = np.array([0.0, 0.0, 0.74])
        if use_pad_tcp:
            from .pad_tcp import PadTCP

            self.pad_tcp = PadTCP.calibrate(self, cfg["gripper_bias"])
            self.tcp_offset = self.pad_tcp.offset
        self._calibration = None

    def calibration(self):
        if self._calibration is None:
            raise RuntimeError("fresh calibration required")
        return self._calibration

    def flange_target(self, pose, cmd):
        """Convert an OSC increment about the chosen work point to native EE."""
        initial = rot(pose[3:])
        delta = 0.3 * cmd[3:6]
        target = WORK.T @ Rotation.from_rotvec(delta).as_matrix() @ WORK @ initial
        position = pose[:3] + (
            0.05 * WORK.T @ cmd[:3] + (initial - target) @ self.tcp_offset
        )
        if self.pad_tcp is not None:
            self.pad_tcp.guard(
                pose[:3], position, initial, target, np.linalg.norm(delta), self.origin[2]
            )
        return np.r_[position, quat(target)]

    def observation_target(self, frame, side, pads, tcp):
        """First lateral pose covering both fingers over their full public travel."""
        if tcp[2] < 0.18 or abs(tcp[1]) <= 0.05:
            return None
        view = frame.head
        h, w = view.rgb.shape[:2]
        margin = min(h, w) / 12
        motion = -np.sign(tcp[1])
        pose = getattr(frame, side).ee_pose_wxyz
        other = frame.right if side == "left" else frame.left
        other_tcp = WORK @ (
            other.ee_pose_wxyz[:3]
            + rot(other.ee_pose_wxyz[3:]) @ self.tcp_offset
            - self.origin
        )
        cloud = np.vstack(
            [tip + axis * end for tip, axis, _, limit in pads for end in (0.0, limit)]
        )
        world = cloud @ rot(pose[3:]).T + pose[:3]
        e = view.camera_from_world
        for distance in np.arange(0.0, 0.241, 0.005):
            delta = np.array([0.0, motion * distance, 0.0])
            target = tcp + delta
            if (
                target[1] * np.sign(tcp[1]) < 0.05
                or np.linalg.norm(target - other_tcp) < 0.2
            ):
                return None
            points = (world + WORK.T @ delta) @ e[:3, :3].T + e[:3, 3]
            if np.any(points[:, 2] <= 0.1):
                continue
            uv = points @ view.intrinsic.T
            xy = uv[:, :2] / uv[:, 2:]
            if np.all(xy >= margin) and np.all(xy <= [w - margin, h - margin]):
                return target if distance > 0 else None
        return None

    def prepare(self, frame, side):
        for name in SIDES:
            arm = getattr(frame, name)
            guard_pose(arm.ee_pose_wxyz, self.base, self.reach[name])
        head = frame.head
        wrist = getattr(frame, side + "_wrist")
        eye, axes = camera(head)
        center, wrist_axes = camera(wrist)
        pose = getattr(frame, side).ee_pose_wxyz
        ee = rot(pose[3:])
        mount, rotation = self.mounts[side]
        if not np.allclose(
            center, pose[:3] + ee @ mount, atol=0.003
        ) or not np.allclose(wrist_axes, ee @ rotation, atol=0.01):
            raise ValueError("wrist calibration and reported pose disagree")
        # The square camera shares the head's optical axis. Enclose every
        # native ray, including for an off-centre principal point. square()
        # pads the short axis with neutral RGB, without stretching the image.
        h, w = head.rgb.shape[:2]
        k = head.intrinsic
        cx, cy = k[:2, 2]
        span = 2 * max(max(cx, w - cx) / k[0, 0], max(cy, h - cy) / k[1, 1])
        self._calibration = {
            "origin": [0.0, 0.0, 0.0],
            "camera": (WORK @ (eye - self.origin)).tolist(),
            "wxyz": quat(WORK @ axes).tolist(),
            "span": float(span),
            "wrist_offset": (TCP.T @ (mount - self.tcp_offset)).tolist(),
            "wrist_wxyz": quat(TCP.T @ rotation).tolist(),
        }
        return {
            "pos": WORK @ (pose[:3] + ee @ self.tcp_offset - self.origin),
            "quat": Rotation.from_matrix(WORK @ ee @ TCP).as_quat(),
            "images": (square(head, span), square(wrist, 2 * np.tan(np.deg2rad(37.5)))),
        }


class ApertureUnavailable(RuntimeError):
    pass


class Bridge:
    def __init__(
        self,
        rig,
        side,
        *,
        estimator=None,
        allow_rgb_estimate=False,
        allow_unobserved_start=False,
        allow_camera_recovery=False,
    ):
        if (
            side not in SIDES
            or type(allow_rgb_estimate) is not bool
            or type(allow_unobserved_start) is not bool
            or type(allow_camera_recovery) is not bool
            or (allow_camera_recovery and not allow_rgb_estimate)
            or (allow_unobserved_start and not allow_rgb_estimate)
        ):
            raise ValueError("explicit arm and boolean visual opt-in required")
        self.rig, self.side = rig, side
        self.estimator = estimator if allow_rgb_estimate else None
        self.allow_unobserved_start = allow_unobserved_start
        self.allow_camera_recovery = allow_camera_recovery
        self.clear()

    def clear(self):
        self.frame = None
        self.last_estimate = None
        self._observed = False
        self._start = self._target = self._position = None
        self._probe_steps = 0
        self._settling = False
        self._candidate = None
        self._holds = 0
        self._anchor = self._recovery_pose = None
        self._trail = []
        self._origin = None
        self._extra = False
        self._travel = np.zeros(2)
        self._measured = np.zeros(2)
        self._last_recovery = None
        self._lost_ticks = 0
        self._pending = None
        self._drive = 0
        self.recovery_audit = None

    def observe(self, packet):
        self.frame = self.last_estimate = None
        self.recovery_audit = None
        frame = observe(packet)
        if self.estimator is None:
            raise ApertureUnavailable("no measured gap in public state")
        sensors = self.rig.prepare(frame, self.side)
        if self.allow_camera_recovery:
            sensors["absolute_pose_servo"] = True
        gap = self.estimator.estimate(frame)
        if gap is not None and (
            gap.source != "two_view_rgb_estimate" or not 0 <= gap.gap_m <= 0.096
        ):
            raise ApertureUnavailable("invalid visual aperture")
        if (
            self.allow_unobserved_start
            and not self._observed
            and (gap is None or self._start is not None)
        ):
            pos = sensors["pos"]
            if self._start is None:
                self._start = pos.copy()
                self._target = self.rig.observation_target(
                    frame, self.side, self.estimator.pads, pos
                )
            if (
                self._target is None
                or pos[2] < 0.18
                or np.any(np.abs((pos - self._start)[[0, 2]]) > 0.008)
                or abs(pos[1] - self._start[1]) > 0.24
            ):
                raise ApertureUnavailable("safe finger observation pose unavailable")
            self._position = pos.copy()
            # A single partial silhouette at the image boundary can score
            # well before both fingers are safely inside the calibrated view.
            # Only hand off after two consistent frames at the requested pose.
            # Session uses an explicit boolean for the stationary command.
            # NumPy comparison scalars do not satisfy the Python flag contract.
            near = bool(abs(pos[1] - self._target[1]) <= 0.006)
            if self._settling and not near:
                raise ApertureUnavailable("drift during visual confirmation")
            self._settling = near
            candidate = gap.jaw_extensions_m if near and gap is not None else None
            confirmed = (
                self._candidate is not None
                and candidate is not None
                and np.allclose(self._candidate, candidate, rtol=0, atol=0.003)
            )
            self._candidate = candidate
            if not confirmed:
                if self._probe_steps >= 20 or self._holds >= 3:
                    raise ApertureUnavailable("two consecutive finger views required")
                self.frame = frame
                return dict(
                    sensors,
                    opening=None,
                    opening_source="unobserved",
                    observation_target=self._target.copy(),
                    observation_hold=near,
                )
        if self.allow_camera_recovery and self._observed:
            position = sensors["pos"].copy()
            rotation = Rotation.from_quat(sensors["quat"])
            if gap is None:
                self._pending = None
                if self._anchor is None or self._lost_ticks >= 7:
                    raise ApertureUnavailable("occlusion exceeded observation budget")
                if not self._lost_ticks:
                    self._origin = position
                    self._extra = False
                    self._travel = np.zeros(2)
                    self._measured = np.zeros(2)
                    self._last_recovery = None
                self._recovery_pose = position, rotation
                self.frame = frame
                return dict(sensors, opening=None, opening_source="occluded")
            if self._lost_ticks:
                if self._pending is None or abs(self._pending - gap.gap_m) > 0.003:
                    self._pending = gap.gap_m
                    self._recovery_pose = position, rotation
                else:
                    first, rot = self._recovery_pose
                    start, initial, _ = self._anchor
                    path = self._origin - start
                    progress = np.clip(np.dot(position - start, path) / max(np.dot(path, path), 1e-12), 0, 1)
                    if (
                        np.linalg.norm(position - start - progress * path) > 0.001
                        or (initial * rotation.inv()).magnitude() > 0.008
                    ):
                        self._trail.clear()
                    if (
                        self._travel.any() and not self._extra
                        and min(self._pending, gap.gap_m) >= 0.070
                        and min(first[2], position[2]) >= 0.18
                        and np.linalg.norm(first - position) <= 0.001
                        and (rot * rotation.inv()).magnitude() <= 0.008
                    ):
                        self._trail = self._trail[-2:] + [
                            (position, rotation, gap.gap_m, self._origin)
                        ]
                    else:
                        self._trail.clear()
                    self._lost_ticks = 0
                    self._pending = self._recovery_pose = None
            else:
                self._trail.clear()
        if gap is None:
            raise ApertureUnavailable("insufficient visual evidence for both fingers")
        self._observed = True
        self.last_estimate = gap
        if self.allow_camera_recovery and self._recovery_pose is None:
            self._anchor = sensors["pos"].copy(), Rotation.from_quat(sensors["quat"]), gap.gap_m
        self.frame = frame
        return dict(sensors, opening=gap.gap_m, opening_source=gap.source)

    def _guard_recovery(self, cmd):
        if self._lost_ticks >= 7 or cmd[6] != 0:
            raise ApertureUnavailable("recovery may only retain the drive")
        here, attitude = self._recovery_pose
        anchor, rotation, gap = self._anchor
        if self._last_recovery is not None:
            prev, rot = self._last_recovery
            self._measured += (np.linalg.norm(here - prev), (attitude * rot.inv()).magnitude())
        self._last_recovery = self._recovery_pose
        path = self._origin - anchor
        progress = np.clip(np.dot(here - anchor, path) / max(np.dot(path, path), 1e-12), 0, 1)
        if (
            self._drive > 0 or gap < 0.070 or min(anchor[2], here[2]) < 0.18
            or np.linalg.norm(here - anchor - progress * path) > 0.001
            or (rotation * attitude.inv()).magnitude() > 0.008
        ):
            self._trail.clear()
        if np.any(cmd):
            dp = anchor - here
            dr = (rotation * attitude.inv()).as_rotvec()
            d, a = np.linalg.norm(dp), np.linalg.norm(dr)
            extension = d <= 0.001 and a <= 0.008
            if extension:
                # Independently reconstruct the one allowed earlier segment.
                # Both endpoints require a stationary, two-frame restoration.
                if len(self._trail) < 2 or not self._travel.any() or self._lost_ticks > 4:
                    raise ApertureUnavailable("no earlier verified segment")
                before, via = self._trail[-2:]
                if len(self._trail) == 3 and np.linalg.norm(before[0] - anchor) <= 0.001:
                    before, via = self._trail[:2]
                point, pose, opening, _ = before
                joint, middle, _, origin = via
                if (
                    max(np.linalg.norm(joint - here), np.linalg.norm(joint - anchor)) > 0.001
                    or abs(opening - gap) > 0.003
                    or max((r * attitude.inv()).magnitude() for r in (rotation, middle, pose)) > 0.008
                    or np.linalg.norm(point - here) > 0.010
                ):
                    raise ApertureUnavailable("unverified waypoint or rotation")
                for segment, path in ((joint - point, origin - point), (anchor - point, self._origin - anchor)):
                    distance = np.linalg.norm(path)
                    if not 0.004 <= distance <= 0.030:
                        raise ApertureUnavailable("unverified recovery path length")
                    projection = np.dot(segment, path) / distance
                    if (
                        not 0.004 <= projection <= distance
                        or np.linalg.norm(segment - path * (projection / distance)) > 0.001
                    ):
                        raise ApertureUnavailable("cannot cut a corner on recovery")
                dp = point - here
                dr = (pose * attitude.inv()).as_rotvec()
                d, a = np.linalg.norm(dp), np.linalg.norm(dr)
            scale = min(1, 0.010 / max(d, 1e-8), 0.055 / max(a, 1e-8))
            delta = np.array([d, a]) * scale
            total = np.maximum(self._travel, self._measured) + delta
            if (
                self._lost_ticks == 0
                or self._extra
                or total[0] > 0.03000001
                or total[1] > 0.15000001
                or self._pending is not None
                or self._drive > 0
                or gap < 0.070
                or min(anchor[2], here[2]) < 0.18
                or d > 0.030
                or a > 0.15
                or not np.allclose(cmd[:3] * 0.05, scale * dp, rtol=0, atol=1e-7)
                or not np.allclose(cmd[3:6] * 0.3, scale * dr, rtol=0, atol=1e-7)
            ):
                raise ApertureUnavailable("only retracing the last verified pose is allowed")
            self._travel += delta
            self._extra = extension
        self._lost_ticks += 1
        self.recovery_audit = {"tick": self._lost_ticks, "osc": cmd.tolist()}

    def action(self, osc):
        frame, self.frame = self.frame, None
        if frame is None:
            raise RuntimeError("fresh observation required")
        cmd = np.asarray(osc)
        if (
            cmd.shape != (7,)
            or cmd.dtype.kind not in "fiu"
            or not np.isfinite(cmd).all()
            or np.max(np.abs(cmd)) > 1
            or cmd[6] not in (-1, 0, 1)
        ):
            raise ValueError("invalid normalized OSC command")
        if self._recovery_pose is not None:
            self._guard_recovery(cmd)
        elif self.last_estimate is None:
            dy = 0.05 * cmd[1]
            remaining = self._target[1] - self._position[1]
            if (
                not self.allow_unobserved_start
                or self._observed
                or (self._settling and dy != 0)
                or np.any(cmd[[0, 2, 3, 4, 5, 6]] != 0)
                or abs(dy) > 0.025
                or dy * self._position[1] > 0
                or dy * remaining < 0
                or abs(dy) > abs(remaining) + 1e-7
                or abs(self._position[1] + dy - self._start[1]) > 0.2400001
            ):
                raise ApertureUnavailable("only bounded lateral observation is allowed")
            self._probe_steps += 1
            self._holds += int(self._settling)
        else:
            self._drive = int(cmd[-1])
        targets = {}
        for name in SIDES:
            arm = getattr(frame, name)
            pose = arm.ee_pose_wxyz.copy()
            drive = arm.gripper_command
            if name == self.side:
                pose = self.rig.flange_target(pose, cmd)
                if cmd[6]:
                    drive = float(cmd[6] < 0)
            guard_pose(pose, self.rig.base, self.rig.reach[name])
            targets[name] = pose
            targets[name + "_grip"] = drive
        return command(frame, mode="ee", **targets)


class InstructionPolicy(SessionPolicy):
    """Bind an explicitly requested arm before any probe or other control."""

    def __init__(self, *, select, alternative, **options):
        self.select = select
        self.default = options["bridge"]
        self.bridges = {b.side: b for b in (self.default, alternative)}
        super().__init__(**options)

    def reset(self):
        super().reset()
        self.bridge = self.default
        self.rig = self.bridge.rig
        for bridge in self.bridges.values():
            bridge.clear()

    def step(self, obs):
        if self.session is None and not self.closed:
            text = obs.get("instruction")
            if isinstance(text, str):
                side = self.select(text)
                if side in self.bridges:
                    self.bridge = self.bridges[side]
                    self.rig = self.bridge.rig
        return super().step(obs)

    get_action = step


def make_rua_policy(
    *,
    root,
    side,
    horizon,
    allow_rgb_estimate=False,
    allow_unobserved_start=False,
    allow_camera_recovery=False,
    allow_instruction_arm=False,
    use_pad_tcp=False,
    **session_options,
):
    from functools import partial

    from agent_harness.manipulation.rig import configure_public
    from agent_harness.manipulation.session import Session

    from .aperture import Aperture

    rig = AlohaRig(root, use_pad_tcp=use_pad_tcp)
    bridge = Bridge(
        rig,
        side,
        estimator=Aperture(rig, side) if allow_rgb_estimate else None,
        allow_rgb_estimate=allow_rgb_estimate,
        allow_unobserved_start=allow_unobserved_start,
        allow_camera_recovery=allow_camera_recovery,
    )
    factory = SessionPolicy
    if type(allow_instruction_arm) is not bool:
        raise ValueError("invalid arm selection option")
    if allow_instruction_arm:
        from agent_harness.manipulation.arm_choice import instruction_arm

        other = "left" if side == "right" else "right"
        alternative = Bridge(
            rig,
            other,
            estimator=Aperture(rig, other) if allow_rgb_estimate else None,
            allow_rgb_estimate=allow_rgb_estimate,
            allow_unobserved_start=allow_unobserved_start,
            allow_camera_recovery=allow_camera_recovery,
        )
        factory = partial(
            InstructionPolicy, select=instruction_arm, alternative=alternative
        )
    return factory(
        bridge=bridge,
        robot="ALOHA AgileX",
        session_factory=partial(
            Session,
            allow_visibility_probe=allow_unobserved_start,
            allow_camera_recovery=allow_camera_recovery,
            **session_options,
        ),
        configure_public=configure_public,
        horizon=horizon,
    )
