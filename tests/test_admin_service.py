from telbot_agent.admin import AdminDatabaseMetrics, PipelineAdminService
from telbot_agent.agent import AgentRunResult


class FakePipeline:
    def __init__(self) -> None:
        self.runs = 0

    def run(self) -> AgentRunResult:
        self.runs += 1
        return AgentRunResult(
            fetched_count=5,
            llm_count=3,
            rejected_count=2,
            published_count=1,
            failure_count=1,
            failures=["telegram failed"],
        )


class FakeManualPublisher:
    def publish_article(self, *, title: str, content: str, url: str, source: str) -> dict[str, object]:
        return {"summary": f"Summary for {title}", "message_id": 9}


class FakeMetricsProvider:
    def database_metrics(self) -> AdminDatabaseMetrics:
        return AdminDatabaseMetrics(
            articles_total=24000,
            articles_rejected=23000,
            articles_published=900,
            articles_publish_failed=100,
            summaries_total=910,
            telegram_posts_total=900,
            latest_article_created_at="2026-07-04T16:56:41+00:00",
            articles_by_status={"rejected": 23000, "published": 900, "publish_failed": 100},
        )


def test_pipeline_admin_service_records_run_counters_and_logs():
    service = PipelineAdminService(pipeline=FakePipeline(), manual_publisher=FakeManualPublisher())

    result = service.trigger_pipeline(trigger="manual")
    status = service.status()

    assert result["result"] == "published=1 rejected=2 failures=1 fetched=5 llm=3"
    assert status.running is False
    assert status.totals["articles_fetched"] == 5
    assert status.totals["articles_sent_to_llm"] == 3
    assert status.totals["articles_dropped"] == 3
    assert status.totals["articles_published"] == 1
    assert status.totals["failures"] == 1
    assert service.logs()[-1].message == "manual pipeline completed: published=1 rejected=2 failures=1 fetched=5 llm=3"


def test_pipeline_admin_service_reports_database_metrics_separately_from_runtime_totals():
    service = PipelineAdminService(
        pipeline=FakePipeline(),
        manual_publisher=FakeManualPublisher(),
        metrics_provider=FakeMetricsProvider(),
    )

    status = service.status()

    assert status.totals["articles_fetched"] == 0
    assert status.database is not None
    assert status.database.articles_total == 24000
    assert status.database.articles_rejected == 23000
    assert status.database.articles_published == 900
    assert status.database.articles_by_status["publish_failed"] == 100


def test_pipeline_admin_service_records_manual_article_publish():
    service = PipelineAdminService(pipeline=FakePipeline(), manual_publisher=FakeManualPublisher())

    result = service.publish_article(
        title="Agent Ops",
        content="Article body",
        url="https://example.com/agent-ops",
        source="manual",
    )

    assert result == {"summary": "Summary for Agent Ops", "message_id": 9}
    status = service.status()
    assert status.totals["articles_sent_to_llm"] == 1
    assert status.totals["articles_published"] == 1
