from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
import secrets
from typing import Protocol

from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field

from telbot_agent.admin import BasicAuthCredentials, PipelineAlreadyRunning


ReadinessCheck = Callable[[], tuple[bool, str]]


class AdminService(Protocol):
    def status(self):
        ...

    def logs(self):
        ...

    def trigger_pipeline(self, trigger: str = "manual") -> dict[str, object]:
        ...

    def publish_article(self, *, title: str, content: str, url: str, source: str) -> dict[str, object]:
        ...


class ManualArticlePayload(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=1)
    url: str = ""
    source: str = "manual"


def create_app(
    *,
    readiness_check: ReadinessCheck,
    admin_service: AdminService | None = None,
    admin_credentials: BasicAuthCredentials | None = None,
) -> FastAPI:
    app = FastAPI(title="Telegram Channel Agent")
    security = HTTPBasic(auto_error=False)

    def require_admin(credentials: HTTPBasicCredentials | None = Depends(security)) -> None:
        if admin_credentials is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Admin API is not configured")
        if credentials is None:
            raise _auth_error()
        username_ok = secrets.compare_digest(credentials.username, admin_credentials.username)
        password_ok = secrets.compare_digest(credentials.password, admin_credentials.password)
        if not (username_ok and password_ok):
            raise _auth_error()

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz", response_model=None)
    def readyz():
        ready, detail = readiness_check()
        if not ready:
            return JSONResponse(
                status_code=503,
                content={"status": "not_ready", "detail": detail},
            )
        return {"status": "ready", "detail": detail}

    if admin_service is not None:

        @app.get("/admin/status", dependencies=[Depends(require_admin)])
        def admin_status() -> dict[str, object]:
            ready, detail = readiness_check()
            status_body = asdict(admin_service.status())
            status_body["logs"] = [asdict(entry) for entry in admin_service.logs()]
            return {
                "service": {
                    "status": "running",
                    "ready": ready,
                    "detail": detail,
                },
                "pipeline": status_body,
            }

        @app.get("/admin/logs", dependencies=[Depends(require_admin)])
        def admin_logs() -> dict[str, object]:
            return {"logs": [asdict(entry) for entry in admin_service.logs()]}

        @app.post("/admin/pipeline/run", dependencies=[Depends(require_admin)])
        def admin_run_pipeline() -> dict[str, object]:
            try:
                return admin_service.trigger_pipeline(trigger="manual")
            except PipelineAlreadyRunning as exc:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

        @app.post("/admin/articles/publish", dependencies=[Depends(require_admin)])
        def admin_publish_article(payload: ManualArticlePayload) -> dict[str, object]:
            return admin_service.publish_article(
                title=payload.title,
                content=payload.content,
                url=payload.url,
                source=payload.source,
            )

    return app


def _auth_error() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid admin credentials",
        headers={"WWW-Authenticate": "Basic"},
    )
