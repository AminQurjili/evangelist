from telbot_agent.scheduler import SchedulerConfig, interval_seconds, run_scheduler_once


class FakePipeline:
    def __init__(self):
        self.calls = 0

    def run(self):
        self.calls += 1
        return "ok"


def test_interval_seconds_converts_hours():
    assert interval_seconds(3) == 10_800


def test_scheduler_config_rejects_invalid_interval():
    try:
        SchedulerConfig(interval_hours=0)
    except ValueError as exc:
        assert "interval_hours" in str(exc)
    else:
        raise AssertionError("expected invalid interval to raise")


def test_run_scheduler_once_invokes_pipeline_and_returns_result():
    pipeline = FakePipeline()

    result = run_scheduler_once(pipeline)

    assert result == "ok"
    assert pipeline.calls == 1
