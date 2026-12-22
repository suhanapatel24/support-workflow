"""The rules, in ordinary code. The model never decides amounts or eligibility."""
import json
from datetime import date
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "policies" / "refund_policy.json"


def load(path: str | Path = DEFAULT_PATH) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def to_person(reply: str) -> dict:
    return {"propose": None, "outcome": "needs_human", "reply": reply}


def decide(policy: dict, order: dict, intent: str, claims_fault: bool, today: date) -> dict:
    delivered = date.fromisoformat(order["delivered_on"]) if order["delivered_on"] else None
    if intent == "order_status":
        where = f"was delivered on {delivered}" if delivered else "has not been delivered yet"
        return {"propose": None, "outcome": "status_sent", "reply": f"Your {order['item']} {where}."}
    if intent != "refund":
        return to_person("A member of staff will answer this.")
    if order["refunded"]:
        return to_person("This order already has a refund. A member of staff will check.")
    if delivered is None:
        return to_person("This order is not delivered yet. A member of staff will help.")
    window = policy["fault_window_days" if claims_fault else "return_window_days"]
    if (today - delivered).days > window:
        return to_person("This is outside the refund period. A member of staff will review it.")
    amount = order["amount_cents"] - (0 if claims_fault else policy["change_of_mind_fee_cents"])
    if amount <= 0:
        return to_person("A member of staff will review this.")
    action = {"type": "refund", "order_id": order["id"], "amount_cents": amount, "currency": "USD",
              "basis": ("model read a reported fault; check the message" if claims_fault
                        else "change of mind, fee deducted"),
              "policy_version": policy["version"]}
    return {"propose": action, "outcome": None, "reply": "Your refund request is waiting for staff approval."}
