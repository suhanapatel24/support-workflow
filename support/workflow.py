r"""An explicit state machine stored in Postgres.

received -> classified -> evidence_ready -> awaiting_approval -> executing -> completed | failed
                                        \-> completed (nothing to approve)
"""
import hashlib
import json
import secrets
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timezone

import psycopg
from opentelemetry import trace
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .payments_client import Refused, Uncertain
from .policy import decide

# The CHECK constraints hold even if the code above them is wrong.
SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    id TEXT PRIMARY KEY, user_id TEXT NOT NULL, order_id TEXT NOT NULL, message TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('received','classified','evidence_ready',
        'awaiting_approval','executing','completed','failed')),
    outcome TEXT, reply TEXT, intent TEXT, claims_fault BOOLEAN, policy_version TEXT, evidence JSONB,
    action JSONB, action_digest TEXT, operation_id TEXT UNIQUE, approver TEXT, decided_at TIMESTAMPTZ,
    attempts INT NOT NULL DEFAULT 0, last_error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(), updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT approval_before_execution CHECK (state <> 'executing' OR approver IS NOT NULL),
    CONSTRAINT approval_before_refund CHECK (outcome IS DISTINCT FROM 'refunded' OR approver IS NOT NULL));
CREATE UNIQUE INDEX IF NOT EXISTS one_open_request_per_order ON requests (order_id)
    WHERE state NOT IN ('completed','failed');
CREATE TABLE IF NOT EXISTS events (
    id BIGSERIAL PRIMARY KEY, request_id TEXT NOT NULL REFERENCES requests(id),
    at TIMESTAMPTZ NOT NULL DEFAULT now(), actor TEXT NOT NULL, from_state TEXT, to_state TEXT NOT NULL,
    note TEXT);
"""


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


class TooMany(Exception):
    pass


def digest(action: dict) -> str:
    return hashlib.sha256(json.dumps(action, sort_keys=True).encode()).hexdigest()


class Workflow:
    def __init__(self, database_url: str, payments, classify, policy: dict, *, connect=None,
                 today=date.today, hourly_limit: int = 10):
        self.url, self.payments, self.classify, self.policy = database_url, payments, classify, policy
        self.today, self.hourly_limit = today, hourly_limit
        self.tracer = trace.get_tracer("support")
        self._connect = connect or (lambda: psycopg.connect(self.url, row_factory=dict_row, connect_timeout=5))
        with self._db() as db:
            db.execute(SCHEMA)

    @contextmanager
    def _db(self):
        """One transaction: committed on success, rolled back on error."""
        with self.tracer.start_as_current_span("db"):
            with self._connect() as db:
                yield db

    def _span(self, name: str, request_id: str):
        # Spans carry identifiers only: never message text, names or tokens.
        return self.tracer.start_as_current_span(name, attributes={"request.id": request_id})

    def get(self, request_id: str) -> dict:
        with self._db() as db:
            row = db.execute("SELECT * FROM requests WHERE id = %s", (request_id,)).fetchone()
        if row is None:
            raise NotFound("No such request")
        return row

    def events(self, request_id: str) -> list[dict]:
        with self._db() as db:
            return db.execute("SELECT * FROM events WHERE request_id = %s ORDER BY id", (request_id,)).fetchall()

    def waiting(self) -> list[dict]:
        with self._db() as db:
            return db.execute("SELECT * FROM requests WHERE state = 'awaiting_approval' "
                              "ORDER BY created_at LIMIT 50").fetchall()

    def move(self, request_id: str, source: str, target: str, actor: str, note: str = "", **fields) -> dict | None:
        """Change state only if it is still `source`. Returns None if someone else got there first."""
        fields = {"state": target, **{k: Jsonb(v) if isinstance(v, dict) else v for k, v in fields.items()}}
        query = sql.SQL("UPDATE requests SET {}, updated_at = now() WHERE id = %s AND state = %s RETURNING *").format(
            sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(k)) for k in fields))
        with self._db() as db:
            row = db.execute(query, [*fields.values(), request_id, source]).fetchone()
            if row is not None:
                db.execute("INSERT INTO events (request_id, actor, from_state, to_state, note) "
                           "VALUES (%s, %s, %s, %s, %s)", (request_id, actor, source, target, note))
        return row

    def _record_error(self, request_id: str, message: str) -> dict:
        with self._db() as db:
            db.execute("UPDATE requests SET last_error = %s, attempts = attempts + 1, updated_at = now() "
                       "WHERE id = %s", (message[:200], request_id))
        return self.get(request_id)

    def submit(self, user: str, order_id: str, message: str) -> dict:
        try:
            order = self.payments.order(order_id)
        except Uncertain as error:
            raise Uncertain("The order service is not available") from error
        # Someone else's order looks exactly like one that does not exist.
        if order is None or order["user_id"] != user:
            raise NotFound("No such order")
        request_id = uuid.uuid4().hex
        try:
            with self._db() as db:
                db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (user,))
                recent = db.execute("SELECT count(*) AS n FROM requests WHERE user_id = %s "
                                    "AND created_at > now() - interval '1 hour'", (user,)).fetchone()["n"]
                if recent >= self.hourly_limit:
                    raise TooMany("Too many requests; try again later")
                db.execute("INSERT INTO requests (id, user_id, order_id, message, state) "
                           "VALUES (%s, %s, %s, %s, 'received')", (request_id, user, order_id, message))
                db.execute("INSERT INTO events (request_id, actor, to_state) VALUES (%s, %s, 'received')",
                           (request_id, user))
        except psycopg.errors.UniqueViolation:
            raise Conflict("There is already an open request for this order") from None
        return self.advance(request_id)

    def advance(self, request_id: str) -> dict:
        """Run the automatic steps. Safe to call again after a crash or an outage."""
        row = self.get(request_id)
        while row["state"] in ("received", "classified", "evidence_ready"):
            if row["state"] == "received":
                try:
                    with self._span("classify", request_id):
                        label = self.classify(row["message"])
                except Exception as error:  # model down or bad output: stay here and retry later
                    return self._record_error(request_id, f"classify: {type(error).__name__}")
                moved = self.move(request_id, "received", "classified", "system",
                                  intent=label.intent, claims_fault=label.claims_fault)
            elif row["state"] == "classified":
                try:
                    with self._span("order_lookup", request_id):
                        order = self.payments.order(row["order_id"])
                except Uncertain as error:
                    return self._record_error(request_id, f"order lookup: {error}")
                if order is None:
                    return self.move(request_id, "classified", "failed", "system", "order disappeared") or self.get(request_id)
                moved = self.move(request_id, "classified", "evidence_ready", "system",
                                  policy_version=self.policy["version"],
                                  evidence={"order": order, "policy": self.policy["text"]})
            else:
                result = decide(self.policy, row["evidence"]["order"], row["intent"], row["claims_fault"], self.today())
                if result["propose"]:
                    moved = self.move(request_id, "evidence_ready", "awaiting_approval", "system",
                                      action=result["propose"], action_digest=digest(result["propose"]),
                                      operation_id=f"op-{secrets.token_hex(16)}", reply=result["reply"])
                else:
                    moved = self.move(request_id, "evidence_ready", "completed", "system",
                                      outcome=result["outcome"], reply=result["reply"])
            row = moved or self.get(request_id)
        return row

    def approve(self, request_id: str, approver: str, action_digest: str) -> dict:
        row = self.get(request_id)
        if row["state"] != "awaiting_approval":
            raise Conflict(f"Request is {row['state']}, not awaiting approval")
        if not secrets.compare_digest(action_digest.encode(), row["action_digest"].encode()):
            raise Conflict("The approval does not match the proposed action")
        if row["policy_version"] != self.policy["version"]:
            raise Conflict("The policy changed after this action was proposed; reject and resubmit")
        # The approval and the intent to pay are saved before the payment is attempted.
        if self.move(request_id, "awaiting_approval", "executing", approver, "approved",
                     approver=approver, decided_at=datetime.now(timezone.utc)) is None:
            raise Conflict("Someone else already decided this request")
        return self.execute(request_id)

    def reject(self, request_id: str, approver: str) -> dict:
        row = self.move(request_id, "awaiting_approval", "completed", approver, "rejected", outcome="rejected",
                        approver=approver, decided_at=datetime.now(timezone.utc),
                        reply="Staff did not approve this refund. They will contact you.")
        if row is None:
            self.get(request_id)
            raise Conflict("Request is not awaiting approval")
        return row

    def execute(self, request_id: str) -> dict:
        """Pay an approved action at most once, however often this is called."""
        row = self.get(request_id)
        if row["state"] != "executing":
            return row
        action, operation = row["action"], row["operation_id"]
        try:
            with self._span("refund", request_id):
                # Ask first: an earlier attempt may have succeeded without us hearing.
                if self.payments.lookup(operation) is None:
                    self.payments.refund(operation, action["order_id"], action["amount_cents"])
        except Uncertain as error:
            return self._record_error(request_id, f"uncertain: {error}")
        except Refused as error:
            return self.move(request_id, "executing", "failed", "system", str(error),
                             reply="The refund could not be made. Staff will contact you.") or self.get(request_id)
        return self.move(request_id, "executing", "completed", "system", outcome="refunded",
                         reply="Your refund has been made.") or self.get(request_id)

    def recover(self) -> list[dict]:
        """Finish anything left half done by a crash or outage."""
        with self._db() as db:
            rows = db.execute("SELECT id, state FROM requests WHERE state IN "
                              "('received','classified','evidence_ready','executing') ORDER BY created_at").fetchall()
        done = []
        for row in rows:
            step = self.execute if row["state"] == "executing" else self.advance
            done.append({"id": row["id"], "was": row["state"], "now": step(row["id"])["state"]})
        return done

