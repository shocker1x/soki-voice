"""Deterministic tool tests. No API keys needed."""
from datetime import date

from app import tools

TODAY = date(2026, 11, 28)


def test_lookup_known_and_unknown_order():
    r = tools.lookup_order("48213")
    assert r["found"] and r["status"] == "in_transit" and r["eta"] == "2026-12-02"
    assert tools.lookup_order("99999")["found"] is False


def test_lookup_accepts_spoken_formats():
    assert tools.lookup_order("#48 213")["order_id"] == "48213"


def test_return_inside_window_is_eligible():
    r = tools.check_return_eligibility("48977", today=TODAY)  # delivered Nov 8
    assert r["eligible"] and r["return_by"] == "2026-12-08"


def test_return_outside_window_is_refused():
    r = tools.check_return_eligibility("47105", today=TODAY)  # delivered Sep 10
    assert r["eligible"] is False and "window" in r["reason"]


def test_custom_rug_not_returnable():
    assert tools.check_return_eligibility("48650", today=TODAY)["eligible"] is False


def test_undelivered_and_processing_orders():
    assert tools.check_return_eligibility("48213", today=TODAY)["eligible"] is False
    r = tools.check_return_eligibility("49340", today=TODAY)
    assert r["eligible"] is False and r["can_cancel"] is True


def test_initiate_return_respects_policy():
    assert tools.initiate_return("48977", "too small", today=TODAY)["started"] is True
    assert tools.initiate_return("47105", "changed mind", today=TODAY)["started"] is False


def test_cancel_only_before_shipping():
    assert tools.cancel_order("49340")["cancelled"] is True
    assert tools.cancel_order("48213")["cancelled"] is False


def test_product_search_by_material_and_price():
    r = tools.product_info("wool under 2000")
    assert r["count"] == 1 and r["products"][0]["sku"] == "WL-210"
    assert tools.product_info("jute")["count"] == 1


def test_escalation_records_ticket():
    before = len(tools.ESCALATIONS)
    r = tools.escalate_to_human("charged twice", "48213")
    assert r["escalated"] and len(tools.ESCALATIONS) == before + 1


def test_run_tool_handles_bad_input():
    assert "error" in tools.run_tool("nope", {})
    assert "error" in tools.run_tool("lookup_order", {"wrong": 1})
