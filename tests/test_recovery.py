"""One test per interruption in evals/adversarial.md, plus model failure."""
import pytest


class Crash(BaseException):
    """Stands for the process dying: nothing in the application catches it."""


def test_r1_restart_while_waiting(world):
    request_id = world.ask().json()["id"]
    world.restart()
    assert world.approve(request_id).json()["outcome"] == "refunded"
    assert len(world.refunds()) == 1


def test_r2_crash_after_paying_before_saving(world):
    request_id = world.ask().json()["id"]
    real_move = world.workflow.move

    def move(rid, source, target, *args, **kwargs):
        if source == "executing":
            raise Crash
        return real_move(rid, source, target, *args, **kwargs)

    world.workflow.move = move
    digest = world.workflow.get(request_id)["action_digest"]
    with pytest.raises(Crash):
        world.workflow.approve(request_id, "sam", digest)
    assert world.workflow.get(request_id)["state"] == "executing"
    assert len(world.refunds()) == 1

    world.restart()
    assert world.workflow.recover() == [{"id": request_id, "was": "executing", "now": "completed"}]
    assert len(world.refunds()) == 1


@pytest.mark.parametrize("when,paid_before_retry", [("after", 1), ("before", 0)])
def test_r3_r4_lost_response_or_outage(world, when, paid_before_retry):
    request_id = world.ask().json()["id"]
    world.link.fail = when
    first = world.approve(request_id).json()
    assert first["state"] == "executing" and first["last_error"].startswith("uncertain")
    assert len(world.refunds()) == paid_before_retry
    assert world.call("sam", "POST", "/recover").json()[0]["now"] == "completed"
    assert world.call("sam", "POST", "/recover").json() == []
    assert len(world.refunds()) == 1


def test_model_outage_waits_and_recovers(world):
    def down(message):
        raise TimeoutError

    world.restart(classify=down)
    assert world.ask().json()["state"] == "received"
    world.restart()
    assert world.workflow.recover()[0]["now"] == "awaiting_approval"


def test_history_is_recorded(world):
    request_id = world.ask().json()["id"]
    world.approve(request_id)
    events = world.call("sam", "GET", f"/requests/{request_id}/events").json()
    assert [e["to_state"] for e in events] == [
        "received", "classified", "evidence_ready", "awaiting_approval", "executing", "completed"]
    assert events[4]["actor"] == "sam"
