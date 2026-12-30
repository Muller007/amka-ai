"""AMKA 2.0 entrypoint, intentionally separate from the legacy Flask sandbox."""

import json
import logging
import os
import time
from collections.abc import Callable
from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from amka.application.contracts import AdjustmentInput, ProposalInput
from amka.application.ports import Conflict, Forbidden, NotFound
from amka.domain.ledger import DomainError
from amka.infrastructure.database.ledger import PostgresLedger
from amka.infrastructure.database.session import make_sessions

REVISION = "0001_amka_core"
logger = logging.getLogger("amka.requests")
ActorResolver = Callable[[Request], UUID | None]


class ActorRequired(Exception):
    pass


class ServiceUnavailable(Exception):
    pass


class MeView(BaseModel):
    id: UUID
    preferred_locale: str
    status: str


class BusinessView(BaseModel):
    id: UUID
    display_name: str
    business_type: str
    currency: Literal["ZAR"]
    timezone: str
    role: Literal["owner", "editor", "viewer"]


class ProposalView(BaseModel):
    id: UUID
    business_id: UUID
    state: Literal["pending", "confirmed", "rejected"]
    direction: Literal["income", "expense"]
    amount: str
    currency: Literal["ZAR"]
    occurred_at: datetime
    description: str
    expires_at: datetime


class EffectiveView(BaseModel):
    id: UUID
    direction: Literal["income", "expense"]
    amount: str
    currency: Literal["ZAR"]
    occurred_at: datetime
    recorded_at: datetime
    source: Literal["web", "whatsapp"]
    description: str


class TransactionView(EffectiveView):
    business_id: UUID
    proposal_id: UUID


class AdjustmentView(BaseModel):
    id: UUID
    transaction_id: UUID
    sequence: int
    kind: Literal["correct", "void"]
    reason: str
    actor_id: UUID
    direction: str | None
    amount: str | None
    currency: str | None
    occurred_at: datetime | None
    description: str | None
    recorded_at: datetime


class SummaryView(BaseModel):
    period_start: date
    period_end_exclusive: date
    timezone: str
    currency: Literal["ZAR"]
    confirmed_count: int
    has_records: bool
    recorded_income: str | None
    recorded_expenses: str | None
    net_recorded_movement: str | None
    caveat: str


def create_app(
    sessions=None, actor_resolver: ActorResolver | None = None, *, clock=None
):
    # No default authentication mechanism; a trusted identity adapter must be supplied.
    # Never read a browser-controlled user ID/header as an authenticated actor.
    if sessions is None and os.environ.get("AMKA_DATABASE_URL"):
        sessions = make_sessions()
    ledger = (
        PostgresLedger(sessions, **({"clock": clock} if clock else {}))
        if sessions is not None
        else None
    )
    app = FastAPI(
        title="AMKA 2.0",
        version="2.0.0-dev",
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/v1/openapi.json",
    )

    @app.middleware("http")
    async def request_metadata(request, call_next):
        request.state.correlation_id = uuid4()
        start = time.monotonic()
        response = await call_next(request)
        response.headers["X-Request-ID"] = str(request.state.correlation_id)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        route = getattr(request.scope.get("route"), "path", "unmatched")
        logger.info(
            json.dumps(
                {
                    "timestamp": datetime.now().astimezone().isoformat(),
                    "severity": "INFO",
                    "module": "api",
                    "correlation_id": str(request.state.correlation_id),
                    "route": route,
                    "method": request.method,
                    "status": response.status_code,
                    "duration_ms": round((time.monotonic() - start) * 1000, 2),
                }
            )
        )
        return response

    def error(request, code, label, message):
        return JSONResponse(
            status_code=code,
            content={
                "error": {
                    "code": label,
                    "message": message,
                    "request_id": str(request.state.correlation_id),
                }
            },
        )

    @app.exception_handler(ActorRequired)
    async def auth_error(request, exc):
        return error(
            request, 401, "authentication_required", "Authentication is required."
        )

    @app.exception_handler(NotFound)
    async def not_found(request, exc):
        return error(request, 404, "not_found", "Resource not found.")

    @app.exception_handler(Forbidden)
    async def forbidden(request, exc):
        return error(request, 403, "forbidden", "Write access is not permitted.")

    @app.exception_handler(Conflict)
    async def conflict(request, exc):
        return error(request, 409, "conflict", str(exc))

    @app.exception_handler(DomainError)
    async def domain_error(request, exc):
        return error(request, 422, "invalid_financial_input", str(exc))

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        # Do not echo arbitrary submitted content into responses or telemetry.
        return error(
            request, 422, "invalid_request", "Request does not match the contract."
        )

    @app.exception_handler(ServiceUnavailable)
    @app.exception_handler(SQLAlchemyError)
    async def unavailable(request, exc):
        logger.warning(
            json.dumps(
                {
                    "severity": "WARNING",
                    "module": "api",
                    "correlation_id": str(request.state.correlation_id),
                    "outcome": "unavailable",
                }
            )
        )
        return error(request, 503, "unavailable", "Service temporarily unavailable.")

    def require_actor(request: Request) -> UUID:
        result = actor_resolver(request) if actor_resolver else None
        if not isinstance(result, UUID):
            raise ActorRequired()
        if ledger is None:
            raise ServiceUnavailable()
        return result

    @app.get("/health")
    def health():
        return {"status": "alive", "service": "amka-2"}

    @app.get("/ready")
    def ready():
        if ledger is None or actor_resolver is None:
            return JSONResponse(status_code=503, content={"status": "not_ready"})
        try:
            with sessions.begin() as session:
                revision = (
                    session.execute(text("select version_num from alembic_version"))
                    .scalars()
                    .all()
                )
                if revision != [REVISION]:
                    return JSONResponse(
                        status_code=503, content={"status": "not_ready"}
                    )
        except SQLAlchemyError:
            return JSONResponse(status_code=503, content={"status": "not_ready"})
        return {"status": "ready"}

    @app.get("/api/v1/me", response_model=MeView)
    def me(actor: Annotated[UUID, Depends(require_actor)]):
        return ledger.me(actor)

    @app.get("/api/v1/businesses", response_model=list[BusinessView])
    def businesses(actor: Annotated[UUID, Depends(require_actor)]):
        return ledger.businesses(actor)

    @app.post("/api/v1/businesses/{business_id}/proposals", response_model=ProposalView)
    def propose(
        business_id: UUID,
        command: ProposalInput,
        request: Request,
        actor: Annotated[UUID, Depends(require_actor)],
        key: Annotated[UUID, Header(alias="Idempotency-Key")],
    ):
        return ledger.propose(
            actor, business_id, key, command, request.state.correlation_id
        )

    @app.post("/api/v1/proposals/{proposal_id}/confirm", response_model=TransactionView)
    def confirm(
        proposal_id: UUID,
        request: Request,
        actor: Annotated[UUID, Depends(require_actor)],
    ):
        return ledger.confirm(actor, proposal_id, request.state.correlation_id)

    @app.post("/api/v1/proposals/{proposal_id}/reject", response_model=ProposalView)
    def reject(
        proposal_id: UUID,
        request: Request,
        actor: Annotated[UUID, Depends(require_actor)],
    ):
        return ledger.reject(actor, proposal_id, request.state.correlation_id)

    @app.get(
        "/api/v1/businesses/{business_id}/transactions",
        response_model=list[EffectiveView],
    )
    def transactions(
        business_id: UUID,
        start: date,
        end: date,
        actor: Annotated[UUID, Depends(require_actor)],
        limit: Annotated[int, Query(ge=1, le=100)] = 50,
        offset: Annotated[int, Query(ge=0, le=10000)] = 0,
    ):
        return ledger.transactions(actor, business_id, start, end, limit, offset)

    @app.get("/api/v1/businesses/{business_id}/summary", response_model=SummaryView)
    def summary(
        business_id: UUID,
        start: date,
        end: date,
        actor: Annotated[UUID, Depends(require_actor)],
    ):
        return ledger.summary(actor, business_id, start, end)

    @app.post(
        "/api/v1/transactions/{transaction_id}/adjustments",
        response_model=AdjustmentView,
    )
    def adjust(
        transaction_id: UUID,
        command: AdjustmentInput,
        request: Request,
        actor: Annotated[UUID, Depends(require_actor)],
        key: Annotated[UUID, Header(alias="Idempotency-Key")],
    ):
        return ledger.adjust(
            actor, transaction_id, key, command, request.state.correlation_id
        )

    @app.get(
        "/api/v1/transactions/{transaction_id}/adjustments",
        response_model=list[AdjustmentView],
    )
    def adjustments(
        transaction_id: UUID, actor: Annotated[UUID, Depends(require_actor)]
    ):
        return ledger.adjustments(actor, transaction_id)

    return app


app = create_app()
