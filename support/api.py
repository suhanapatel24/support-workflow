"""HTTP API. Run: uvicorn support.api:create_app --factory"""
import logging
import os
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from opentelemetry import trace
from pydantic import BaseModel, ConfigDict, Field

from . import policy, tracing
from .auth import Principal, find, parse_tokens
from .classify import ollama_classify
from .payments_client import Payments, Uncertain
from .workflow import Conflict, NotFound, TooMany, Workflow

log = logging.getLogger("support")


class NewRequest(BaseModel):
    # Unknown fields are refused, so a caller cannot slip in an amount or an approval.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    order_id: str = Field(pattern=r"^[A-Z]-\d{1,8}$")
    message: str = Field(min_length=1, max_length=1000)


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_digest: str = Field(min_length=64, max_length=64)


def customer_view(row: dict) -> dict:
    return {k: row[k] for k in ("id", "order_id", "state", "outcome", "reply")}


def build_workflow() -> Workflow:
    http = httpx.Client(base_url=os.environ["PAYMENTS_URL"], timeout=5)
    return Workflow(os.environ["DATABASE_URL"], Payments(http, os.environ["SERVICE_TOKEN"]),
                    ollama_classify, policy.load())


def create_app(workflow: Workflow | None = None, tokens: str | None = None) -> FastAPI:
    known = parse_tokens(tokens or os.environ.get("API_TOKENS", ""))
    if workflow is None:
        tracing.setup()
        workflow = build_workflow()

    @asynccontextmanager
    async def lifespan(app):
        try:
            for item in workflow.recover():
                log.warning("recovered %s: %s -> %s", item["id"], item["was"], item["now"])
        except Exception:
            log.exception("recovery failed; POST /recover to retry")
        yield

    app = FastAPI(title="Support workflow", lifespan=lifespan)
    tracer = trace.get_tracer("support")

    @app.middleware("http")
    async def traced(request: Request, call_next):
        with tracer.start_as_current_span("http") as span:
            response = await call_next(request)
            route = request.scope.get("route")
            span.update_name(f"{request.method} {route.path if route else 'unknown'}")
            span.set_attribute("http.status_code", response.status_code)
            return response

    for error, status in ((NotFound, 404), (Conflict, 409), (TooMany, 429), (Uncertain, 503)):
        app.add_exception_handler(
            error, lambda request, exc, status=status: JSONResponse({"detail": str(exc)}, status))

    def who(x_api_token: Annotated[str, Header()] = "") -> Principal:
        principal = find(known, x_api_token)
        if principal is None:
            raise HTTPException(401, "Missing or invalid token")
        return principal

    def only(role: str):
        def check(principal: Principal = Depends(who)) -> Principal:
            if principal.role != role:
                raise HTTPException(403, "Not allowed")
            return principal
        return check

    Customer = Annotated[Principal, Depends(only("customer"))]
    Approver = Annotated[Principal, Depends(only("approver"))]

    @app.get("/health")
    def health():
        try:
            with workflow._db() as db:
                db.execute("SELECT 1")
        except Exception:
            raise HTTPException(503, "Database unavailable") from None
        return {"ok": True}

    @app.post("/requests", status_code=201)
    def submit(body: NewRequest, me: Customer):
        return customer_view(workflow.submit(me.user, body.order_id, body.message))

    @app.get("/requests/{request_id}")
    def read(request_id: str, me: Annotated[Principal, Depends(who)]):
        row = workflow.get(request_id)
        if me.role == "approver":
            return row
        if row["user_id"] != me.user:
            raise HTTPException(404, "No such request")
        return customer_view(row)

    @app.get("/approvals")
    def approvals(me: Approver):
        return workflow.waiting()

    @app.post("/requests/{request_id}/approve")
    def approve(request_id: str, body: Approval, me: Approver):
        return workflow.approve(request_id, me.user, body.action_digest)

    @app.post("/requests/{request_id}/reject")
    def reject(request_id: str, me: Approver):
        return workflow.reject(request_id, me.user)

    @app.get("/requests/{request_id}/events")
    def history(request_id: str, me: Approver):
        workflow.get(request_id)
        return workflow.events(request_id)

    @app.post("/recover")
    def recover(me: Approver):
        return workflow.recover()

    return app
