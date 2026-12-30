"""AMKA 2.0 entrypoint, intentionally separate from the legacy Flask sandbox."""

import asyncio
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
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from amka.application.capture import AnswerInput, EditInput, ReviewInput
from amka.application.contracts import AdjustmentInput, ProposalInput
from amka.application.exports import ExportInput, ExportLimited, ExportUnavailable
from amka.application.identity import (
    AI_PURPOSE,
    PURPOSE,
    WHATSAPP_PURPOSE,
    AcknowledgeInput,
    AuthenticationRequired,
    BusinessInput,
    ConsentRequired,
    EnrollmentClosed,
    EnrollmentInput,
    EnrollmentRequired,
    InviteInput,
    MemberRoleInput,
    PrivacyPolicy,
    RedeemInput,
    WhatsAppConsentInput,
)
from amka.application.messaging import (
    ContextInput,
    LinkInput,
    MessagingRateLimited,
    MessagingUnavailable,
    WebhookMalformed,
    WebhookRejected,
    WebhookTooLarge,
)
from amka.application.ports import Conflict, Forbidden, NotFound
from amka.application.reporting import Period
from amka.domain.ledger import DomainError
from amka.infrastructure.auth.tokens import (
    AuthSettings,
    InvalidToken,
    KeyServiceUnavailable,
    Principal,
    TokenVerifier,
)
from amka.infrastructure.database.capture import PostgresCapture
from amka.infrastructure.database.exports import ExportSettings, PostgresExports
from amka.infrastructure.database.identity import PostgresIdentity
from amka.infrastructure.database.ledger import PostgresLedger
from amka.infrastructure.database.messaging import PostgresMessaging
from amka.infrastructure.database.session import make_sessions
from amka.infrastructure.messaging.twilio import (
    MAX_WEBHOOK_BYTES,
    WEBHOOK_PATH,
    TwilioGateway,
    TwilioSettings,
)

REVISION = "0006_amka_exports"
logger = logging.getLogger("amka.requests")
ActorResolver = Callable[[Request], UUID | None]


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
    time_precision: Literal["timestamp", "date"]
    description: str
    expires_at: datetime


class EffectiveView(BaseModel):
    id: UUID
    direction: Literal["income", "expense"]
    amount: str
    currency: Literal["ZAR"]
    occurred_at: datetime
    time_precision: Literal["timestamp", "date"]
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


class DailyReportView(BaseModel):
    day: date
    confirmed_count: int
    has_records: bool
    recorded_income: str | None
    recorded_expenses: str | None
    net_recorded_movement: str | None


class OverviewView(BaseModel):
    period: Period
    as_of: date
    summary: SummaryView
    daily: list[DailyReportView]


class ExportView(BaseModel):
    id: UUID
    state: Literal["pending", "ready", "failed", "cancelled", "expired"]
    start: date
    end: date
    created_at: datetime
    expires_at: datetime
    generated_at: datetime | None
    failure_code: Literal["too_large", "scope_changed"] | None


class ReconciliationView(BaseModel):
    original: TransactionView
    effective: TransactionView | None
    state: Literal["original", "corrected", "voided"]
    revision: int
    adjustments: list[AdjustmentView]


def create_app(
    sessions=None,
    actor_resolver: ActorResolver | None = None,
    *,
    clock=None,
    verifier: TokenVerifier | None = None,
    privacy_policy: PrivacyPolicy | None = None,
    twilio_gateway: TwilioGateway | None = None,
    export_settings: ExportSettings | None = None,
):
    # A trusted test-only actor resolver may be injected by Python callers, never via HTTP/env.
    # Deployed API accepts only the verified external access-token adapter.
    if actor_resolver is None and verifier is None:
        settings = AuthSettings.from_environment()
        if settings is not None:
            verifier = TokenVerifier(settings)
    if actor_resolver is not None and verifier is not None:
        raise ValueError("Choose exactly one actor adapter.")
    if privacy_policy is None and actor_resolver is None:
        privacy_policy = PrivacyPolicy.from_environment()
    identity = None
    if sessions is None and os.environ.get("AMKA_DATABASE_URL"):
        sessions = make_sessions()
    ledger = (
        PostgresLedger(sessions, **({"clock": clock} if clock else {}))
        if sessions is not None
        else None
    )
    if sessions is not None and verifier is not None and privacy_policy is not None:
        identity = PostgresIdentity(sessions, privacy_policy, clock=clock)
    if twilio_gateway is None:
        twilio_settings = TwilioSettings.from_environment()
        if twilio_settings is not None:
            twilio_gateway = TwilioGateway(twilio_settings)
    messaging = (
        PostgresMessaging(sessions, privacy_policy, twilio_gateway, clock=clock)
        if identity is not None
        else None
    )
    capture = (
        PostgresCapture(sessions, messaging, clock=clock)
        if messaging is not None
        else None
    )
    if export_settings is None:
        export_settings = ExportSettings.from_environment()
    exports = (
        PostgresExports(sessions, privacy_policy, export_settings, clock=clock)
        if identity is not None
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

    @app.exception_handler(AuthenticationRequired)
    @app.exception_handler(InvalidToken)
    async def auth_error(request, exc):
        response = error(
            request, 401, "authentication_required", "Authentication is required."
        )
        response.headers["WWW-Authenticate"] = "Bearer"
        return response

    @app.exception_handler(EnrollmentRequired)
    async def enrollment_required(request, exc):
        return error(
            request, 403, "enrollment_required", "Complete AMKA enrollment first."
        )

    @app.exception_handler(ConsentRequired)
    async def consent_required(request, exc):
        return error(
            request,
            403,
            "notice_required",
            "Review and acknowledge the current privacy notice.",
        )

    @app.exception_handler(EnrollmentClosed)
    async def enrollment_closed(request, exc):
        return error(
            request, 403, "enrollment_closed", "AMKA enrollment is not currently open."
        )

    @app.exception_handler(NotFound)
    async def not_found(request, exc):
        return error(request, 404, "not_found", "Resource not found.")

    @app.exception_handler(Forbidden)
    async def forbidden(request, exc):
        return error(request, 403, "forbidden", "Access is not permitted.")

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

    @app.exception_handler(ExportUnavailable)
    async def export_unavailable(request, exc):
        return error(
            request,
            503,
            "exports_unavailable",
            "Private exports are not available in this deployment.",
        )

    @app.exception_handler(ExportLimited)
    async def export_limited(request, exc):
        response = error(
            request,
            429,
            "export_limit",
            "Export queue limit reached. Wait or cancel a pending export.",
        )
        response.headers["Retry-After"] = "60"
        return response

    @app.exception_handler(MessagingUnavailable)
    @app.exception_handler(KeyServiceUnavailable)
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

    @app.exception_handler(WebhookRejected)
    async def webhook_rejected(request, exc):
        return error(request, 403, "webhook_rejected", "Webhook verification failed.")

    @app.exception_handler(WebhookMalformed)
    async def webhook_malformed(request, exc):
        return error(request, 400, "invalid_webhook", "Webhook envelope is invalid.")

    @app.exception_handler(WebhookTooLarge)
    async def webhook_too_large(request, exc):
        return error(
            request, 413, "webhook_too_large", "Webhook exceeds the allowed size."
        )

    @app.exception_handler(MessagingRateLimited)
    async def messaging_rate_limited(request, exc):
        response = error(
            request, 429, "rate_limited", "Wait before requesting another link."
        )
        response.headers["Retry-After"] = "60"
        return response

    def require_principal(request: Request) -> Principal:
        headers = request.headers.getlist("authorization")
        if len(headers) != 1 or verifier is None:
            raise AuthenticationRequired()
        scheme, _, token = headers[0].partition(" ")
        if scheme.lower() != "bearer" or not token or any(c.isspace() for c in token):
            raise AuthenticationRequired()
        principal = verifier.verify(token)
        if identity is None:
            raise ServiceUnavailable()
        return principal

    def require_actor(request: Request) -> UUID:
        if verifier is not None:
            principal = require_principal(request)
            return identity.resolve(principal, request.state.correlation_id).user_id
        result = actor_resolver(request) if actor_resolver else None
        if not isinstance(result, UUID):
            raise AuthenticationRequired()
        if ledger is None:
            raise ServiceUnavailable()
        return result

    def identity_actor(request: Request) -> UUID:
        principal = require_principal(request)
        return identity.resolve(principal, request.state.correlation_id).user_id

    def messaging_actor(request: Request):
        principal = require_principal(request)
        if messaging is None:
            raise ServiceUnavailable()
        # Revocation and status stay available after notice or contact consent withdrawal.
        return identity.resolve(
            principal, request.state.correlation_id, require_notice=False
        )

    @app.post("/api/v1/me/whatsapp/challenges")
    def start_whatsapp_link(
        command: LinkInput,
        request: Request,
        principal: Annotated[Principal, Depends(require_principal)],
    ):
        if messaging is None:
            raise ServiceUnavailable()
        actor = identity.resolve(principal, request.state.correlation_id)
        return messaging.begin_link(actor, command, request.state.correlation_id)

    @app.get("/api/v1/me/whatsapp/challenges/{challenge_id}")
    def whatsapp_challenge(challenge_id: UUID, request: Request):
        actor = messaging_actor(request)
        return messaging.challenge(actor.user_id, challenge_id)

    @app.get("/api/v1/me/whatsapp/channels")
    def whatsapp_channels(request: Request):
        actor = messaging_actor(request)
        return messaging.channels(actor.user_id)

    @app.put("/api/v1/me/whatsapp/channels/{link_id}/business")
    def whatsapp_business(link_id: UUID, command: ContextInput, request: Request):
        actor = messaging_actor(request)
        return messaging.select_business(
            actor.user_id, link_id, command.business_id, request.state.correlation_id
        )

    @app.post("/api/v1/me/whatsapp/channels/{link_id}/unlink")
    def whatsapp_unlink(link_id: UUID, request: Request):
        actor = messaging_actor(request)
        return messaging.unlink(actor.user_id, link_id, request.state.correlation_id)

    @app.post(WEBHOOK_PATH)
    async def twilio_webhook(request: Request):
        # Signature binds the exact externally configured URL (not a caller-controlled Host
        # or X-Forwarded-* header). Only the registered form POST route, no query string.
        if messaging is None or not messaging.enabled:
            raise MessagingUnavailable()
        signatures = request.headers.getlist("x-twilio-signature")
        if len(signatures) != 1:
            raise WebhookRejected()
        if request.scope.get("query_string"):
            raise WebhookMalformed()
        media = request.headers.getlist("content-type")
        if (
            len(media) != 1
            or media[0].split(";", 1)[0].strip().lower()
            != "application/x-www-form-urlencoded"
        ):
            raise WebhookMalformed()
        encodings = request.headers.getlist("content-encoding")
        if encodings and encodings != ["identity"]:
            raise WebhookMalformed()
        lengths = request.headers.getlist("content-length")
        if len(lengths) > 1:
            raise WebhookMalformed()
        if lengths:
            if not lengths[0].isdigit() or len(lengths[0]) > 10:
                raise WebhookMalformed()
            if int(lengths[0]) > MAX_WEBHOOK_BYTES:
                raise WebhookTooLarge()
        body = bytearray()
        try:
            async with asyncio.timeout(5):
                async for chunk in request.stream():
                    if len(body) + len(chunk) > MAX_WEBHOOK_BYTES:
                        raise WebhookTooLarge()
                    body.extend(chunk)
        except (TimeoutError, ClientDisconnect):
            raise WebhookMalformed() from None
        verified = twilio_gateway.verify_form(bytes(body), signatures[0])
        # DB operations on a worker thread; acknowledge only after committed durable acceptance.
        outcome = await run_in_threadpool(
            messaging.accept, verified, request.state.correlation_id
        )
        logger.info(
            json.dumps(
                {
                    "module": "whatsapp_ingress",
                    "correlation_id": str(request.state.correlation_id),
                    "outcome": outcome,
                }
            )
        )
        return Response("<Response/>", status_code=200, media_type="application/xml")

    def capture_actor(request):
        principal = require_principal(request)
        if capture is None:
            raise ServiceUnavailable()
        return identity.resolve(principal, request.state.correlation_id)

    @app.get("/api/v1/businesses/{business_id}/capture/drafts")
    def capture_list(business_id: UUID, request: Request):
        actor = capture_actor(request)
        return capture.list(actor, business_id)

    @app.get("/api/v1/businesses/{business_id}/capture/drafts/{draft_id}")
    def capture_get(business_id: UUID, draft_id: UUID, request: Request):
        actor = capture_actor(request)
        return capture.get(actor, business_id, draft_id)

    @app.put("/api/v1/businesses/{business_id}/capture/drafts/{draft_id}")
    def capture_edit(
        business_id: UUID, draft_id: UUID, command: EditInput, request: Request
    ):
        actor = capture_actor(request)
        return capture.edit(
            actor, business_id, draft_id, command, request.state.correlation_id
        )

    @app.post("/api/v1/businesses/{business_id}/capture/drafts/{draft_id}/answer")
    def capture_answer(
        business_id: UUID, draft_id: UUID, command: AnswerInput, request: Request
    ):
        actor = capture_actor(request)
        return capture.action(
            actor,
            business_id,
            draft_id,
            command,
            request.state.correlation_id,
            "answer",
        )

    @app.post("/api/v1/businesses/{business_id}/capture/drafts/{draft_id}/confirm")
    def capture_confirm(
        business_id: UUID, draft_id: UUID, command: ReviewInput, request: Request
    ):
        actor = capture_actor(request)
        return capture.action(
            actor,
            business_id,
            draft_id,
            command,
            request.state.correlation_id,
            "confirm",
        )

    @app.post("/api/v1/businesses/{business_id}/capture/drafts/{draft_id}/reject")
    def capture_reject(
        business_id: UUID, draft_id: UUID, command: ReviewInput, request: Request
    ):
        actor = capture_actor(request)
        return capture.action(
            actor,
            business_id,
            draft_id,
            command,
            request.state.correlation_id,
            "reject",
        )

    @app.get("/api/v1/privacy/notice")
    def notice():
        if privacy_policy is None:
            raise ServiceUnavailable()
        return {
            "purpose": PURPOSE,
            "notice_version": privacy_policy.version,
            "notice_url": privacy_policy.notice_url,
            "enrollment_enabled": privacy_policy.enrollment_enabled,
            "optional_whatsapp_purpose": WHATSAPP_PURPOSE,
            "whatsapp_opt_in_enabled": privacy_policy.whatsapp_opt_in_enabled,
            "optional_ai_purpose": AI_PURPOSE,
            "ai_opt_in_enabled": privacy_policy.ai_opt_in_enabled,
        }

    @app.post("/api/v1/onboarding")
    def onboarding(
        command: EnrollmentInput,
        request: Request,
        principal: Annotated[Principal, Depends(require_principal)],
    ):
        return identity.enroll(principal, command, request.state.correlation_id)

    @app.get("/api/v1/me/consents")
    def consents(
        request: Request, principal: Annotated[Principal, Depends(require_principal)]
    ):
        return identity.consents(principal, request.state.correlation_id)

    @app.post("/api/v1/me/consents")
    def acknowledge(
        command: AcknowledgeInput,
        request: Request,
        principal: Annotated[Principal, Depends(require_principal)],
    ):
        return identity.acknowledge(principal, command, request.state.correlation_id)

    @app.post("/api/v1/me/consents/whatsapp")
    def whatsapp_consent(
        command: WhatsAppConsentInput,
        request: Request,
        principal: Annotated[Principal, Depends(require_principal)],
    ):
        return identity.grant_whatsapp_consent(
            principal, command, request.state.correlation_id
        )

    @app.post("/api/v1/me/consents/ai")
    def ai_consent(
        command: WhatsAppConsentInput,
        request: Request,
        principal: Annotated[Principal, Depends(require_principal)],
    ):
        return identity.grant_ai_consent(
            principal, command, request.state.correlation_id
        )

    @app.post("/api/v1/me/consents/{record_id}/withdraw")
    def withdraw(
        record_id: UUID,
        request: Request,
        principal: Annotated[Principal, Depends(require_principal)],
    ):
        return identity.withdraw(principal, record_id, request.state.correlation_id)

    @app.post("/api/v1/me/logout")
    def logout(
        request: Request, principal: Annotated[Principal, Depends(require_principal)]
    ):
        return identity.logout(principal, request.state.correlation_id)

    @app.post("/api/v1/businesses", response_model=BusinessView)
    def create_business(
        command: BusinessInput,
        request: Request,
        actor: Annotated[UUID, Depends(identity_actor)],
        key: Annotated[UUID, Header(alias="Idempotency-Key")],
    ):
        return identity.create_business(
            actor, command, key, request.state.correlation_id
        )

    @app.put("/api/v1/businesses/{business_id}", response_model=BusinessView)
    def update_business(
        business_id: UUID,
        command: BusinessInput,
        request: Request,
        actor: Annotated[UUID, Depends(identity_actor)],
    ):
        return identity.update_business(
            actor, business_id, command, request.state.correlation_id
        )

    @app.get("/api/v1/businesses/{business_id}/members")
    def members(business_id: UUID, actor: Annotated[UUID, Depends(identity_actor)]):
        return identity.members(actor, business_id)

    @app.post("/api/v1/businesses/{business_id}/invitations")
    def invite(
        business_id: UUID,
        command: InviteInput,
        request: Request,
        actor: Annotated[UUID, Depends(identity_actor)],
    ):
        return identity.invite(
            actor, business_id, command, request.state.correlation_id
        )

    @app.post("/api/v1/invitations/redeem", response_model=BusinessView)
    def redeem(
        command: RedeemInput,
        request: Request,
        actor: Annotated[UUID, Depends(identity_actor)],
    ):
        return identity.redeem(actor, command, request.state.correlation_id)

    @app.post("/api/v1/businesses/{business_id}/invitations/{invite_id}/revoke")
    def revoke_invitation(
        business_id: UUID,
        invite_id: UUID,
        request: Request,
        actor: Annotated[UUID, Depends(identity_actor)],
    ):
        return identity.revoke_invitation(
            actor, business_id, invite_id, request.state.correlation_id
        )

    @app.put("/api/v1/businesses/{business_id}/members/{member_id}/role")
    def member_role(
        business_id: UUID,
        member_id: UUID,
        command: MemberRoleInput,
        request: Request,
        actor: Annotated[UUID, Depends(identity_actor)],
    ):
        return identity.change_role(
            actor, business_id, member_id, command, request.state.correlation_id
        )

    @app.post("/api/v1/businesses/{business_id}/members/{member_id}/disable")
    def disable_member(
        business_id: UUID,
        member_id: UUID,
        request: Request,
        actor: Annotated[UUID, Depends(identity_actor)],
    ):
        return identity.disable_member(
            actor, business_id, member_id, request.state.correlation_id
        )

    @app.get("/health")
    def health():
        return {"status": "alive", "service": "amka-2"}

    @app.get("/ready")
    def ready():
        if ledger is None or (actor_resolver is None and identity is None):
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

    @app.get(
        "/api/v1/businesses/{business_id}/reports/overview", response_model=OverviewView
    )
    def overview(
        business_id: UUID,
        actor: Annotated[UUID, Depends(require_actor)],
        period: Period = "month",
        as_of: date | None = None,
    ):
        return ledger.overview(actor, business_id, period, as_of)

    def export_actor(request: Request):
        # Deliberately excludes the legacy/test-only delegated actor adapter.
        principal = require_principal(request)
        if exports is None:
            raise ExportUnavailable()
        exports.require_enabled()
        return identity.resolve(principal, request.state.correlation_id).user_id

    @app.post(
        "/api/v1/businesses/{business_id}/exports",
        response_model=ExportView,
        status_code=202,
    )
    def request_export(
        business_id: UUID,
        command: ExportInput,
        request: Request,
        actor: Annotated[UUID, Depends(export_actor)],
        key: Annotated[UUID, Header(alias="Idempotency-Key")],
    ):
        return exports.create(
            actor, business_id, command, key, request.state.correlation_id
        )

    @app.get(
        "/api/v1/businesses/{business_id}/exports", response_model=list[ExportView]
    )
    def list_exports(business_id: UUID, actor: Annotated[UUID, Depends(export_actor)]):
        return exports.list(actor, business_id)

    @app.get(
        "/api/v1/businesses/{business_id}/exports/{job_id}", response_model=ExportView
    )
    def export_status(
        business_id: UUID, job_id: UUID, actor: Annotated[UUID, Depends(export_actor)]
    ):
        return exports.status(actor, business_id, job_id)

    @app.post(
        "/api/v1/businesses/{business_id}/exports/{job_id}/cancel",
        response_model=ExportView,
    )
    def cancel_export(
        business_id: UUID,
        job_id: UUID,
        request: Request,
        actor: Annotated[UUID, Depends(export_actor)],
    ):
        return exports.cancel(actor, business_id, job_id, request.state.correlation_id)

    @app.post(
        "/api/v1/businesses/{business_id}/exports/{job_id}/download",
        response_class=Response,
    )
    def download_export(
        business_id: UUID,
        job_id: UUID,
        request: Request,
        actor: Annotated[UUID, Depends(export_actor)],
    ):
        data = exports.download(
            actor, business_id, job_id, request.state.correlation_id
        )
        return Response(
            data,
            media_type="text/csv",
            headers={
                "Content-Disposition": f'attachment; filename="amka-report-{job_id}.csv"',
                "Cache-Control": "private, no-store",
            },
        )

    @app.get(
        "/api/v1/transactions/{transaction_id}/reconciliation",
        response_model=ReconciliationView,
    )
    def reconciliation(
        transaction_id: UUID,
        actor: Annotated[UUID, Depends(require_actor)],
    ):
        return ledger.reconciliation(actor, transaction_id)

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
