"""Native factory. Translate public sensor/actuator values, never select a skill."""

import json
import os

import numpy as np

from agent_harness.manipulation.session import Session

from .panda import PandaAdapter


def capture(folder, tick, sensors, calibration):
    """Optional local diagnostics. Never serialize the native request or reward."""
    sample = {
        k: sensors[k]
        for k in ("pos", "quat", "opening", "images", "depth_m")
        if k in sensors
    }
    with (folder / f"public-{tick:05d}.npz").open("xb") as stream:
        np.savez(stream, calibration=json.dumps(calibration), **sample)


class Policy:
    def __init__(self):
        self.session = None
        self.adapter = PandaAdapter()
        self.previous_time = None
        self.usage = []
        self.tick = 0

    def _usage(self, **entry):
        self.usage.append(entry)

    def __call__(self, request):
        from ruabench.runner.evaluation.metrics.usage import record_model_usage

        now = float(request["sim_time_s"])
        if self.previous_time is not None and now < self.previous_time:
            self.close()
            self.adapter = PandaAdapter()
        self.previous_time = now
        sensors = self.adapter.observe(request)
        if self.session is None:
            self.tick = 0
            self.session = Session(
                instruction=self.adapter.instruction,
                horizon=int(os.getenv("RUA_CONTROL_HORIZON", "600")),
                usage=self._usage,
            )
        if os.getenv("RUA_CAPTURE_PUBLIC") == "1" and self.tick % 10 == 0:
            capture(self.session.path, self.tick, sensors, self.adapter.calibration)
        self.tick += 1
        try:
            osc = self.session.step(sensors)
        finally:
            # RUABench's usage context belongs to this sensor callback. Report
            # each completed inference here even when it ran on the loop thread.
            while self.usage:
                record_model_usage(**self.usage.pop(0))
        if osc is None:
            return {"finish": True}
        return self.adapter.action(osc)

    def close(self):
        if self.session is not None:
            self.session.close()
            self.session = None


def build(env_index):
    return Policy()
