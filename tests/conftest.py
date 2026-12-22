"""Tests need a throwaway Postgres database (see README). Each test starts from empty tables."""
import os

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from payments.app import create_app as create_payments
from payments.seed import seed
from support import policy
from support.api import create_app
from support.classify import Label
from support.payments_client import Payments
from support.workflow import Workflow

DB = os.environ.get("TEST_DATABASE_URL", "postgresql://support@127.0.0.1:54329/support_test")
SERVICE = "test-service-token-0001"
TOKENS = ("test-alice-token-0001:alice:customer,test-bob-token-000001:bob:customer,"
          "test-staff-token-0001:sam:approver")


def keyword_classify(message: str) -> Label:
    """Stands in for the model, so these tests are repeatable."""
    text = message.lower()
    intent = "refund" if "refund" in text else "order_status" if "where" in text else "other"
    return Label(intent=intent, claims_fault="broke" in text)


class Flaky:
    """Wraps the refund service connection to lose a response or refuse to connect."""

    def __init__(self, http):
        self.http, self.fail = http, None

    def request(self, method, path, **kwargs):
        if method == "POST" and self.fail:
            when, self.fail = self.fail, None
            if when == "after":  # the service does the work, the answer never arrives
                self.http.request(method, path, **kwargs)
            raise httpx.ConnectError("injected")
        return self.http.request(method, path, **kwargs)


class World:
    def __init__(self):
        self.service = TestClient(create_payments(DB, SERVICE))
        self.link = Flaky(self.service)
        self.restart()

    def restart(self, classify=keyword_classify, rules=None):
        """A new workflow and API over the same database, as after a process restart."""
        self.workflow = Workflow(DB, Payments(self.link, SERVICE), classify, rules or policy.load())
        self.api = TestClient(create_app(self.workflow, TOKENS))

    def call(self, who, method, path, **kwargs):
        token = next((e.split(":")[0] for e in TOKENS.split(",") if e.split(":")[1] == who), who)
        return self.api.request(method, path, headers={"X-API-Token": token}, **kwargs)

    def ask(self, who="alice", order="A-1002", message="It broke, I want a refund"):
        return self.call(who, "POST", "/requests", json={"order_id": order, "message": message})

    def approve(self, request_id, who="sam", digest=None):
        digest = digest or self.workflow.get(request_id)["action_digest"]
        return self.call(who, "POST", f"/requests/{request_id}/approve", json={"action_digest": digest})

    def sql(self, query, *args):
        with psycopg.connect(DB) as db:
            return db.execute(query, args).fetchall()

    def refunds(self):
        return self.sql("SELECT order_id, amount_cents FROM refunds ORDER BY order_id")


@pytest.fixture
def world():
    with psycopg.connect(DB) as db:
        db.execute("DROP TABLE IF EXISTS events, requests, refunds, orders CASCADE")
    seed(DB)
    return World()
