"""Native factory. Translate public sensor/actuator values, never select a skill."""

import os

from agent_harness.manipulation.session import Session

from .panda import PandaAdapter


class Policy:
    def __init__(self):
        self.session = None
        self.adapter = PandaAdapter()
        self.previous_time = None
        self.usage = []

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
            self.session = Session(
                instruction=self.adapter.instruction,
                horizon=int(os.getenv("RUA_CONTROL_HORIZON", "600")),
                usage=self._usage,
            )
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
