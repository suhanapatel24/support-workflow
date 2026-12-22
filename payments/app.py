"""Mock order and refund service. It stands in for a real payment provider."""
import os
import secrets
from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field

# One refund per operation ID and per order, enforced by the database.
SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL, item TEXT NOT NULL,
    amount_cents INT NOT NULL CHECK (amount_cents > 0), delivered_on DATE);
CREATE TABLE IF NOT EXISTS refunds (
    operation_id TEXT PRIMARY KEY, order_id TEXT NOT NULL UNIQUE REFERENCES orders(id),
    amount_cents INT NOT NULL CHECK (amount_cents > 0), created_at TIMESTAMPTZ NOT NULL DEFAULT now());
"""


class Refund(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation_id: str = Field(min_length=8, max_length=80)
    order_id: str = Field(max_length=40)
    amount_cents: int = Field(gt=0, strict=True)


def create_app(database_url: str | None = None, service_token: str | None = None) -> FastAPI:
    url = database_url or os.environ["DATABASE_URL"]
    token = service_token or os.environ["SERVICE_TOKEN"]
    if len(token) < 16:
        raise RuntimeError("SERVICE_TOKEN must be at least 16 characters")
    with psycopg.connect(url) as db:
        db.execute(SCHEMA)

    def connect():
        return psycopg.connect(url, row_factory=dict_row, connect_timeout=5)

    def allowed(x_service_token: Annotated[str, Header()] = ""):
        if not secrets.compare_digest(x_service_token.encode(), token.encode()):
            raise HTTPException(401, "Invalid service token")

    app = FastAPI(title="Mock order and refund service")

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.get("/orders/{order_id}", dependencies=[Depends(allowed)])
    def order(order_id: str):
        with connect() as db:
            row = db.execute(
                "SELECT o.*, r.order_id IS NOT NULL AS refunded FROM orders o "
                "LEFT JOIN refunds r ON r.order_id = o.id WHERE o.id = %s", (order_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "No such order")
        return row

    @app.get("/refunds/{operation_id}", dependencies=[Depends(allowed)])
    def lookup(operation_id: str):
        with connect() as db:
            row = db.execute("SELECT * FROM refunds WHERE operation_id = %s", (operation_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "No such refund")
        return row

    @app.post("/refunds", dependencies=[Depends(allowed)])
    def refund(body: Refund):
        with connect() as db:  # one transaction; an exception rolls it back
            order = db.execute("SELECT * FROM orders WHERE id = %s FOR UPDATE", (body.order_id,)).fetchone()
            if order is None:
                raise HTTPException(404, "No such order")
            if body.amount_cents > order["amount_cents"]:
                raise HTTPException(422, "Refund is larger than the order")
            db.execute("INSERT INTO refunds (operation_id, order_id, amount_cents) VALUES (%s, %s, %s) "
                       "ON CONFLICT DO NOTHING", (body.operation_id, body.order_id, body.amount_cents))
            row = db.execute("SELECT * FROM refunds WHERE operation_id = %s", (body.operation_id,)).fetchone()
            if row is None:
                raise HTTPException(409, "This order was already refunded")
            if (row["order_id"], row["amount_cents"]) != (body.order_id, body.amount_cents):
                raise HTTPException(409, "Operation ID was already used for something else")
        return row  # a repeat of the same operation returns the first result

    return app
