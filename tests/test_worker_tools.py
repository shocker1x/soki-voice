"""Exercise the voice worker's tool wrapper without LiveKit running.

Regression: _run(self, name, **args) clashed with the caller's `name` argument and
crashed verify_caller on every live call, while text-mode evals stayed green.
Skipped if the LiveKit packages aren't installed.
"""
from types import SimpleNamespace

import pytest

worker = pytest.importorskip("app.livekit_worker")
from app import tools  # noqa: E402


def _fake_agent():
    return SimpleNamespace(state=SimpleNamespace(call_id="test-worker", turn_index=0),
                           support=tools.SupportSession())


def test_verify_with_name_and_null_phone():
    agent = _fake_agent()
    r = worker.SokiSupportAgent._run(agent, "verify_caller", order_id="four seven one zero five",
                                     name="Anita Rao", phone_last4=None)
    assert r["verified"] is True


def test_numeric_ids_and_phone_lookup_by_name():
    agent = _fake_agent()
    r = worker.SokiSupportAgent._run(agent, "find_orders_by_phone", phone_last4=3321, name="Priya Sharma")
    assert r["found"] is True
    assert worker.SokiSupportAgent._run(agent, "lookup_order", order_id=48213)["found"] is True
