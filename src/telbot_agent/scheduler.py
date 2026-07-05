from __future__ import annotations

from dataclasses import dataclass
import logging
import time
from typing import Any, Protocol


class RunnablePipeline(Protocol):
    def run(self) -> Any:
        ...


@dataclass(frozen=True)
class SchedulerConfig:
    interval_hours: int = 3

    def __post_init__(self) -> None:
        if self.interval_hours <= 0:
            raise ValueError("interval_hours must be positive")


def interval_seconds(hours: int) -> int:
    if hours <= 0:
        raise ValueError("hours must be positive")
    return hours * 60 * 60


def run_scheduler_once(pipeline: RunnablePipeline) -> Any:
    return pipeline.run()


def run_forever(
    pipeline: RunnablePipeline,
    *,
    config: SchedulerConfig,
    logger: logging.Logger | None = None,
) -> None:
    log = logger or logging.getLogger(__name__)
    delay = interval_seconds(config.interval_hours)
    while True:
        try:
            result = run_scheduler_once(pipeline)
            log.info("article pipeline completed", extra={"result": str(result)})
        except Exception:  # noqa: BLE001
            log.exception("article pipeline failed")
        time.sleep(delay)
