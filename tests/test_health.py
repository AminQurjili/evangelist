from fastapi.testclient import TestClient

from telbot_agent.health import create_app


def test_healthz_reports_alive():
    client = TestClient(create_app(readiness_check=lambda: (True, "ready")))

    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readyz_reports_ready_when_check_passes():
    client = TestClient(create_app(readiness_check=lambda: (True, "database reachable")))

    response = client.get("/readyz")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "detail": "database reachable"}


def test_readyz_reports_503_when_check_fails():
    client = TestClient(create_app(readiness_check=lambda: (False, "missing config")))

    response = client.get("/readyz")

    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "detail": "missing config"}


def test_check_database_disposes_engine_after_each_probe(monkeypatch):
    from telbot_agent import db

    disposed = []

    class FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return None

        def execute(self, statement):
            return None

    class FakeEngine:
        def connect(self):
            return FakeConnection()

        def dispose(self):
            disposed.append(True)

    monkeypatch.setattr(db, "create_db_engine", lambda url: FakeEngine())

    ok, detail = db.check_database("postgresql://example")

    assert ok is True
    assert disposed == [True]
