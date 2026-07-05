from fastapi.testclient import TestClient

from telbot_agent.admin import AdminDatabaseMetrics, AdminLogEntry, AdminStatus, BasicAuthCredentials
from telbot_agent.health import create_app


class FakeAdminService:
    def __init__(self) -> None:
        self.run_count = 0
        self.publish_requests = []

    def status(self) -> AdminStatus:
        return AdminStatus(
            running=False,
            totals={
                "articles_fetched": 12,
                "articles_sent_to_llm": 7,
                "articles_dropped": 4,
                "articles_published": 3,
                "failures": 1,
            },
            last_run={
                "trigger": "scheduler",
                "started_at": "2026-07-03T09:00:00+00:00",
                "finished_at": "2026-07-03T09:01:00+00:00",
                "result": "published=3 rejected=4 failures=1 fetched=12 llm=7",
            },
            database=AdminDatabaseMetrics(
                articles_total=7529,
                articles_rejected=7527,
                articles_published=2,
                articles_publish_failed=0,
                summaries_total=14,
                telegram_posts_total=14,
                latest_article_created_at="2026-07-04T16:56:41+00:00",
                articles_by_status={"rejected": 7527, "published": 2},
            ),
        )

    def logs(self) -> list[AdminLogEntry]:
        return [
            AdminLogEntry(
                timestamp="2026-07-03T09:01:00+00:00",
                level="INFO",
                message="article pipeline completed",
            )
        ]

    def trigger_pipeline(self, trigger: str = "manual") -> dict[str, object]:
        self.run_count += 1
        return {"trigger": trigger, "result": "published=1 rejected=0 failures=0 fetched=1 llm=1"}

    def publish_article(self, *, title: str, content: str, url: str, source: str) -> dict[str, object]:
        self.publish_requests.append({"title": title, "content": content, "url": url, "source": source})
        return {"summary": "Short technical summary.", "message_id": 42}


def _client() -> TestClient:
    app = create_app(
        readiness_check=lambda: (True, "database reachable"),
        admin_service=FakeAdminService(),
        admin_credentials=BasicAuthCredentials(username="admin", password="secret"),
    )
    return TestClient(app)


def test_admin_status_requires_basic_auth():
    response = _client().get("/admin/status")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Basic"


def test_admin_status_reports_service_state_counters_and_logs():
    response = _client().get("/admin/status", auth=("admin", "secret"))

    assert response.status_code == 200
    body = response.json()
    assert body["service"] == {"status": "running", "ready": True, "detail": "database reachable"}
    assert body["pipeline"]["running"] is False
    assert body["pipeline"]["totals"]["articles_fetched"] == 12
    assert body["pipeline"]["totals"]["articles_sent_to_llm"] == 7
    assert body["pipeline"]["totals"]["articles_dropped"] == 4
    assert body["pipeline"]["totals"]["articles_published"] == 3
    assert body["pipeline"]["database"]["articles_total"] == 7529
    assert body["pipeline"]["database"]["articles_rejected"] == 7527
    assert body["pipeline"]["database"]["articles_published"] == 2
    assert body["pipeline"]["database"]["summaries_total"] == 14
    assert body["pipeline"]["logs"][0]["message"] == "article pipeline completed"


def test_manual_pipeline_trigger_uses_admin_service():
    response = _client().post("/admin/pipeline/run", auth=("admin", "secret"))

    assert response.status_code == 200
    assert response.json() == {
        "trigger": "manual",
        "result": "published=1 rejected=0 failures=0 fetched=1 llm=1",
    }


def test_manual_article_publish_posts_summary_to_channel():
    response = _client().post(
        "/admin/articles/publish",
        auth=("admin", "secret"),
        json={
            "title": "Agentic AI Reliability",
            "content": "Long article content about production agents, evals, and incident handling.",
            "url": "https://example.com/agents",
            "source": "manual",
        },
    )

    assert response.status_code == 200
    assert response.json() == {"summary": "Short technical summary.", "message_id": 42}
