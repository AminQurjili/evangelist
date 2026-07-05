from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
import logging
import threading
from typing import Protocol

from telbot_agent.observability import log_event


COUNTER_KEYS = (
    "articles_fetched",
    "articles_sent_to_llm",
    "articles_dropped",
    "articles_published",
    "failures",
)


@dataclass(frozen=True)
class BasicAuthCredentials:
    username: str
    password: str


@dataclass(frozen=True)
class AdminLogEntry:
    timestamp: str
    level: str
    message: str


@dataclass(frozen=True)
class AdminDatabaseMetrics:
    articles_total: int
    articles_rejected: int
    articles_published: int
    articles_publish_failed: int
    summaries_total: int
    telegram_posts_total: int
    latest_article_created_at: str | None
    articles_by_status: dict[str, int]


@dataclass(frozen=True)
class AdminStatus:
    running: bool
    totals: dict[str, int]
    last_run: dict[str, object] | None = None
    database: AdminDatabaseMetrics | None = None


class PipelineAlreadyRunning(RuntimeError):
    pass


class RunnablePipeline(Protocol):
    def run(self) -> object:
        ...


class ManualArticlePublisher(Protocol):
    def publish_article(self, *, title: str, content: str, url: str, source: str) -> dict[str, object]:
        ...


class AdminMetricsProvider(Protocol):
    def database_metrics(self) -> AdminDatabaseMetrics:
        ...


@dataclass
class PipelineAdminService:
    pipeline: RunnablePipeline
    manual_publisher: ManualArticlePublisher
    metrics_provider: AdminMetricsProvider | None = None
    log_limit: int = 200
    _running: bool = field(default=False, init=False)
    _last_run: dict[str, object] | None = field(default=None, init=False)

    def __post_init__(self) -> None:
        self._run_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._totals = {key: 0 for key in COUNTER_KEYS}
        self._logs: list[AdminLogEntry] = []

    def run(self) -> str:
        try:
            return str(self.trigger_pipeline(trigger="scheduler")["result"])
        except PipelineAlreadyRunning:
            self._append_log("WARNING", "scheduler pipeline skipped: already running")
            return "pipeline_already_running"

    def status(self) -> AdminStatus:
        database_metrics = None
        if self.metrics_provider is not None:
            try:
                database_metrics = self.metrics_provider.database_metrics()
            except Exception as exc:  # noqa: BLE001
                log_event("admin.database_metrics.failed", level=logging.ERROR, error=str(exc))
        with self._state_lock:
            return AdminStatus(
                running=self._running,
                totals=dict(self._totals),
                last_run=dict(self._last_run) if self._last_run is not None else None,
                database=database_metrics,
            )

    def logs(self) -> list[AdminLogEntry]:
        with self._state_lock:
            return list(self._logs)

    def trigger_pipeline(self, trigger: str = "manual") -> dict[str, object]:
        if not self._run_lock.acquire(blocking=False):
            raise PipelineAlreadyRunning("pipeline is already running")

        started_at = _now_iso()
        with self._state_lock:
            self._running = True
        self._append_log("INFO", f"{trigger} pipeline started")
        log_event("admin.pipeline.started", trigger=trigger, started_at=started_at)

        try:
            result = self.pipeline.run()
            result_text = _result_text(result)
            finished_at = _now_iso()
            self._merge_result(result)
            run_record: dict[str, object] = {
                "trigger": trigger,
                "started_at": started_at,
                "finished_at": finished_at,
                "result": result_text,
            }
            with self._state_lock:
                self._last_run = run_record
            self._append_log("INFO", f"{trigger} pipeline completed: {result_text}")
            log_event(
                "admin.pipeline.completed",
                trigger=trigger,
                started_at=started_at,
                finished_at=finished_at,
                result=result_text,
            )
            return run_record
        except Exception as exc:
            self._increment("failures", 1)
            self._append_log("ERROR", f"{trigger} pipeline failed: {exc}")
            log_event("admin.pipeline.failed", level=logging.ERROR, trigger=trigger, error=str(exc))
            raise
        finally:
            with self._state_lock:
                self._running = False
            self._run_lock.release()

    def publish_article(self, *, title: str, content: str, url: str, source: str) -> dict[str, object]:
        self._append_log("INFO", f"manual article publish started: {title}")
        log_event("admin.manual_publish.started", title=title, url=url, source=source)
        try:
            result = self.manual_publisher.publish_article(title=title, content=content, url=url, source=source)
        except Exception as exc:
            self._increment("failures", 1)
            self._append_log("ERROR", f"manual article publish failed: {exc}")
            log_event("admin.manual_publish.failed", level=logging.ERROR, title=title, url=url, error=str(exc))
            raise
        self._increment("articles_sent_to_llm", 1)
        self._increment("articles_published", 1)
        self._append_log("INFO", f"manual article published: message_id={result.get('message_id')}")
        log_event("admin.manual_publish.completed", title=title, url=url, message_id=result.get("message_id"))
        return result

    def _merge_result(self, result: object) -> None:
        self._increment("articles_fetched", _int_attr(result, "fetched_count"))
        self._increment("articles_sent_to_llm", _int_attr(result, "llm_count"))
        self._increment("articles_dropped", _int_attr(result, "dropped_count"))
        self._increment("articles_published", _int_attr(result, "published_count"))
        self._increment("failures", _int_attr(result, "failure_count"))

    def _increment(self, key: str, value: int) -> None:
        with self._state_lock:
            self._totals[key] = self._totals.get(key, 0) + value

    def _append_log(self, level: str, message: str) -> None:
        entry = AdminLogEntry(timestamp=_now_iso(), level=level, message=message)
        with self._state_lock:
            self._logs.append(entry)
            if len(self._logs) > self.log_limit:
                del self._logs[: len(self._logs) - self.log_limit]


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _int_attr(result: object, name: str) -> int:
    value = getattr(result, name, 0)
    if callable(value):
        value = value()
    return int(value or 0)


def _result_text(result: object) -> str:
    if isinstance(result, str):
        return result
    return (
        f"published={_int_attr(result, 'published_count')} "
        f"rejected={_int_attr(result, 'rejected_count')} "
        f"failures={_int_attr(result, 'failure_count')} "
        f"fetched={_int_attr(result, 'fetched_count')} "
        f"llm={_int_attr(result, 'llm_count')}"
    )
